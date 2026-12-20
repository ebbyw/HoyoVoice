"""A playable partial output must never cost the user the original take."""
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import live

STAMP = "20261201_150000"
BPS = live.AUDIO_BYTES_PER_SEC


def make_video(path):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=size=160x90:rate=10:duration=2", "-c:v", "libx264",
                    str(path)], check=True)


def check_take(folder):
    raw, scratch = live.new_take(folder, STAMP)
    part = raw.with_suffix(".p2.mkv")
    make_video(raw)
    part.write_bytes(raw.read_bytes())
    other, scratch2 = live.new_take(folder, STAMP)
    assert other != raw and scratch2 != scratch
    out = folder / f"rec_{STAMP}.mp4"
    parts = [{"file": str(raw), "t": 0}, {"file": str(part), "t": 2}]
    audio = live.AUDIO_PCM
    audio.write_bytes(bytes(BPS * 4))
    clip = scratch / "0000.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "sine=frequency=880:duration=2", "-ar", "24000", str(clip)],
                   check=True)
    # This clip would run 1.5 seconds past Stop without a final trim.
    clips = [{"file": str(clip), "start": 3.5, "end": None}]
    check_batches(raw, audio, clip, folder)
    assert live.mux_recording(parts, clips, out, 0, BPS * 4, scratch)
    assert not any(p.exists() for p in [raw, part, scratch])
    data = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                    "stream=duration", "-of", "json", str(out)])
    streams = json.loads(data)["streams"]
    assert len(streams) == 4
    assert all(abs(float(s["duration"]) - 4) < 0.1 for s in streams), streams
    third, _ = live.new_take(folder, STAMP)
    assert third != raw and out.exists()


def check_batches(raw, audio, clip, folder):
    # The first and last speech windows straddle the batch boundary.
    # Compare decoded audio against the original one-graph mix.
    import numpy as np

    clips = [{"file": str(clip), "start": i / 16, "end": i / 16 + .05}
             for i in range(55)]
    def render(inputs, name):
        dst = folder / name
        cmd = live.mux_command(raw, audio, inputs, dst, 4)
        subprocess.run(cmd, check=True)
        data = subprocess.check_output(["ffmpeg", "-loglevel", "error", "-i",
                                        str(dst), "-map", "0:a:2",
                                        "-f", "f32le", "-"])
        return np.frombuffer(data, dtype="<f4")

    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        batched = live.batch_clips(clips, tmp)
        assert len(batched) == 2
        ref = render(clips, "reference.mp4")
        test = render(batched, "batched.mp4")
        assert len(test) == len(ref) and np.max(abs(test - ref)) < 0.001
        assert np.max(abs(test[3 * 96000:])) > 0.1


def check_failures(folder):
    raw, scratch = live.new_take(folder, STAMP)
    part = raw.with_suffix(".p2.mkv")
    out = folder / f"rec_{STAMP}.mp4"
    make_video(raw)
    parts = [{"file": str(raw), "t": 0}, {"file": str(part), "t": 2}]
    audio = live.AUDIO_PCM

    def failed(segments, end):
        _, work = live.new_take(folder, STAMP)
        assert not live.mux_recording(segments, [], out, 0, end, work)
        assert "FAILED" in live.events[-1]["action"]
        assert raw.stat().st_size and not out.exists()
        return work

    audio.write_bytes(b"")
    failed(parts[:1], 0)
    failed(parts[:1], 2 * BPS)
    audio.write_bytes(bytes(BPS))
    failed(parts[:1], 2 * BPS)
    audio.write_bytes(bytes(4 * BPS))
    failed(parts, 4 * BPS)  # missing part
    part.write_bytes(raw.read_bytes())
    with patch.object(live, "probe_duration", return_value=2), \
            patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(
                1, ["ffmpeg"], stderr=b"could not join segments")):
        work = failed(parts, 4 * BPS)
    assert part.stat().st_size and (work / "game.pcm").stat().st_size == 4 * BPS
    assert not list(folder.glob("*.parts.txt"))
    with patch.object(live, "probe_duration", return_value=2), \
            patch.object(subprocess, "run", side_effect=OSError("disk full")):
        failed(parts[:1], 2 * BPS)


def check_capture_ownership(folder):
    # Pause and Stop can coincide with a size rotation. Hold the worker at
    # the audio copy and check that neither restarts the capture under it.
    raw, scratch = live.new_take(folder, STAMP)
    rec = dict(live.recording, on=True, raw=str(raw), s0=0, clips=[],
               parts=[{"file": str(raw), "t": 0}], scratch=scratch)
    video = Mock()
    audio = Mock(alive=True)
    finished = threading.Event()
    started = threading.Event()

    def hold(*args):
        started.set()
        assert finished.wait(3)

    with patch.object(live, "recording", rec), patch.object(live, "mux_recording", hold), \
            patch.object(live, "observing", {"on": False}), \
            patch.object(live, "AUDIO_PCM", Mock()):
        live.AUDIO_PCM.stat.return_value.st_size = 1_500_000_004
        live.maintain_audio(audio)
        live.finish_recording(video)
        worker = live.video_swap["thread"]
        worker.join(timeout=3)
        try:
            assert started.wait(2) and rec["finalizing"] and not rec["on"]
            live.maintain_audio(audio)
            audio.restart.assert_not_called()
        finally:
            finished.set()
        for _ in range(100):
            if not rec["finalizing"]:
                break
            time.sleep(0.01)
        assert not rec["finalizing"]
        live.maintain_audio(audio)
        audio.restart.assert_called_once()


def test_recovery():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        with patch.object(live, "CLIPS", root / "work"), \
                patch.object(live, "AUDIO_PCM", root / "audio.pcm"):
            check_take(root / "Player's Videos_raw")
            check_failures(root / "broken")
            check_capture_ownership(root / "busy")


if __name__ == "__main__":
    test_recovery()
    print("ok    complete mux, source recovery, and paused audio rotation")
