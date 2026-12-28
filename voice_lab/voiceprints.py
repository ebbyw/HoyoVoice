"""Make kokoro_voices.npz: every stock Kokoro voice as a Qwen speaker vector.

Qwen3-TTS CustomVoice ships nine speakers, each one row of an embedding
table. Its Base model's speaker encoder writes into the same space, so a
voice print of a Kokoro voice, placed in a spare row, is a tenth speaker
that still takes acting notes. This tool makes the prints. The reader and
its worker only read the finished file.

Run on an Apple Silicon Mac, after SetupVoiceLab.command:

    .voice-lab/venv/bin/python -m voice_lab.voiceprints

The first run downloads Qwen3-TTS Base (about 2.9 GB) for its encoder.
"""
import os
import sys

from . import HOME, ROOT

os.environ.setdefault("HF_HOME", str(HOME / "huggingface"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import numpy as np  # noqa: E402

from .engines import MacEngines, normalize_audio  # noqa: E402
from .qwen_worker import PRINTS  # noqa: E402

BASE = "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit"
# Original lines. Long enough to cover a voice's range, read sentence by
# sentence as the reader does.
PASSAGE = ["The roads are still quiet this morning.",
           "We should reach the harbor by noon, if the weather holds.",
           "Did you remember to bring the lantern, or is it still by the door?",
           "Never mind, I found it under the old blue coat!"]


def main():
    import mlx.core as mx
    from mlx_audio.tts.utils import load_model
    sys.path.append(str(ROOT / "tools"))
    from webui import VOICE_CATALOG
    kokoro = MacEngines().load("kokoro")
    encoder = load_model(BASE)
    prints = {}
    for voice in VOICE_CATALOG:
        audio = np.concatenate([normalize_audio(kokoro.synth(line, voice, 1.), 24000)
                                for line in PASSAGE])
        vector = encoder.extract_speaker_embedding(mx.array(audio)).astype(mx.float32)
        prints[voice] = np.array(vector).reshape(-1).astype(np.float16)
        print(f"{voice:14} {len(audio) / 24000:4.1f}s", flush=True)
    np.savez_compressed(PRINTS, **prints)
    print(f"Wrote {len(prints)} voice prints to {PRINTS}")


if __name__ == "__main__":
    main()
