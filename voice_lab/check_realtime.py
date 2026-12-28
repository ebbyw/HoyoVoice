"""Verify the actual local streaming worker before enabling the dashboard switch."""
from threading import Event
from time import perf_counter

from . import HOME
from .qwen import Qwen


class Probe:
    def __init__(self):
        self.cancelled = Event()
        self.arrivals = []

    def publish_pcm(self, block, speaker):
        self.arrivals.append((perf_counter(), len(block)))


def check():
    import soundfile as sf
    worker = Qwen(realtime=True)
    try:
        if worker.synth("Ready.", "Serena", "Speak naturally.") is None:
            raise SystemExit("Realtime warmup failed. Check the worker error above.")
        probe = Probe()
        start = perf_counter()
        audio = worker.synth(
            "The harbor is quiet. Where did everyone go? Wait, I see them!",
            "Vivian", "Bright, clear and conversational.", stream=probe)
        elapsed = perf_counter() - start
        if audio is None or len(probe.arrivals) < 2:
            raise SystemExit("Realtime did not produce multiple audio blocks. Check the GPU log.")
        first = probe.arrivals[0][0] - start
        duration = len(audio) / 24000
        path = HOME / "benchmark" / "realtime.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(path, audio, 24000)
        print(f"Qwen Realtime passed | {len(probe.arrivals)} blocks | first {first*1000:.0f} ms "
              f"| full {elapsed:.2f}s | speech {duration:.2f}s | RTF {elapsed/duration:.2f}")
        print(f"Listen to {path}")
        if elapsed >= duration:
            print("The GPU may struggle to keep up. Try regular Qwen with Combine sentences.")
    finally:
        worker.close()


if __name__ == "__main__":
    check()
