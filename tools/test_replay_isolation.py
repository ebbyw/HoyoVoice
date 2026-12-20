"""A failed replay or OCR sweep must not leave private frames in temp."""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import replay
import sweep_frames


def test_isolation():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        source = root / "voices.json"
        config = {"settings": {"dashboard_bind": "0.0.0.0",
                               "recordings_dir": str(root), "game": "hsr"},
                  "characters": {"Mira": {"voice": "af_sky"}}}
        source.write_text(json.dumps(config), encoding="utf-8")
        args = ["replay.py", "sample.mp4", "--voices", str(source)]

        def extract(cmd, **kwargs):
            if "-vf" in cmd:
                Path(cmd[-2].replace("%06d", "000001")).write_bytes(b"frame")

        def child(cmd, **kwargs):
            state = Path(kwargs["env"]["HOYOVOICE_STATE_DIR"])
            copy = json.loads((state / "voices.json").read_text(encoding="utf-8"))
            assert copy["settings"] == {"game": "hsr"}
            assert copy["characters"] == config["characters"]
            assert kwargs["encoding"] == "utf-8"
            proc = MagicMock()
            proc.__enter__.return_value = proc
            proc.stdout = ["sample output\n"]
            proc.returncode = 7
            return proc

        with patch.object(tempfile, "tempdir", d), patch.object(sys, "argv", args), \
                patch.object(replay, "game_track", return_value=(0, True)), \
                patch("subprocess.run", side_effect=extract), \
                patch("subprocess.Popen", side_effect=child):
            try:
                replay.main()
            except SystemExit as exc:
                assert exc.code == 7
            else:
                raise AssertionError("replay reported success after the reader failed")
            assert list(root.iterdir()) == [source]
            assert json.loads(source.read_text(encoding="utf-8")) == config

        sweep = SimpleNamespace(out=root / "result", source="sample.mp4",
                                start=0, duration=1, fps=1)
        with patch.object(tempfile, "tempdir", d), \
                patch("subprocess.run", side_effect=OSError("extraction failed")):
            for fn in (lambda: sweep_frames.cmd_ocr(sweep), replay.main):
                with patch.object(sys, "argv", args):
                    try:
                        fn()
                    except OSError:
                        pass
                    else:
                        raise AssertionError("lost an extraction failure")
        assert sorted(p.name for p in root.iterdir()) == ["result", "voices.json"]


if __name__ == "__main__":
    test_isolation()
    print("ok    private replay paths, failure status, and temp cleanup")
