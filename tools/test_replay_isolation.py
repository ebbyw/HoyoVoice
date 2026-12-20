"""A failed replay or OCR sweep must not leave private frames in temp."""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import replay
from hv_platform import replay as playback
import sweep_frames


def test_playback():
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(playback, "REPLAY_DIR", Path(tmp)), \
            patch.object(playback, "_done", {"audio": None, "video": None}):
        root = Path(tmp)
        data = bytes(10_004)  # one full block and a short tail
        (root / "audio.pcm").write_bytes(data)
        target = root / "out.pcm"
        audio = playback.AudioCapture({}, target)
        audio.restart()
        audio.thread.join(timeout=3)
        assert target.read_bytes() == data and not playback.finished()
        done = playback._done["audio"]
        playback._done["video"] = done
        with patch.object(playback.time, "monotonic", return_value=done + 13):
            assert playback.finished()
        assert not audio.thread.is_alive()
        audio.restart()
        assert not audio.thread.is_alive()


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


def test_sweep():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src, out = root / "images", root / "blocks"
        src.mkdir()
        out.mkdir()
        args = SimpleNamespace(corpus=[out], out=root / "snapshot.json")

        def rejected(callback, *params):
            try:
                callback(*params)
            except SystemExit as exc:
                assert exc.code
            else:
                raise AssertionError("incomplete sweep reported success")

        rejected(sweep_frames.ocr_frames, src, out)
        (src / "one.jpg").touch()
        cached = out / "one.json"
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.returncode = 0
        proc.poll.return_value = None
        proc.stdout.readline.side_effect = ["null\n", "[]\n"]
        with patch("subprocess.Popen", return_value=proc) as start:
            rejected(sweep_frames.ocr_frames, src, out)
            assert not cached.exists()
            cached.write_text("null", encoding="utf-8")
            rejected(sweep_frames.cmd_snapshot, args)
            assert not args.out.exists()
            sweep_frames.ocr_frames(src, out)
            assert json.loads(cached.read_text(encoding="utf-8")) == []
            sweep_frames.ocr_frames(src, out)
            assert start.call_count == 2
            sweep_frames.cmd_snapshot(args)
            assert len(json.loads(args.out.read_text(encoding="utf-8"))) == 1
            args.corpus.append(out)
            rejected(sweep_frames.cmd_snapshot, args)
            args.out.write_text("{}", encoding="utf-8")
            rejected(sweep_frames.cmd_diff, SimpleNamespace(before=args.out, after=args.out))


if __name__ == "__main__":
    test_playback()
    test_sweep()
    test_isolation()
    print("ok    private replay paths, failure status, and temp cleanup")
