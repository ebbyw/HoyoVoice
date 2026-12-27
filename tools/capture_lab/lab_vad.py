"""Measure real HoyoVoice VAD work without starting the live pipeline."""
from pathlib import Path
import sys

import numpy as np

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from vad import BoundedVAD, CHUNK

BLOCK = CHUNK * 3 * 2 * 2


def serve(source, reply, vad):
    reply("ready")
    while raw := source.read(BLOCK):
        if len(raw) != BLOCK:
            raise EOFError("short VAD block")
        # Match live._tail_audio's 48 kHz stereo -> 16 kHz mono conversion.
        stereo = np.frombuffer(raw, dtype="<i2").astype(np.float32).reshape(-1, 2)
        chunk = stereo.mean(axis=1).reshape(-1, 3).mean(axis=1) / 32768.0
        reply(vad.prob(chunk.astype(np.float32)))


if __name__ == "__main__":
    serve(sys.stdin.buffer, lambda value: print(value, flush=True),
          BoundedVAD(TOOLS / "silero_vad.onnx"))
