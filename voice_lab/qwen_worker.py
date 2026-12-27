"""One resident Qwen3-TTS model in a private environment. No network at runtime."""
import base64
import json
import os
import sys

from . import HOME

MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
REVISION = "0c0e3051f131929182e2c023b9537f8b1c68adfe"
WEIGHTS = HOME / "rtx" / "model"
MODEL_FILES = ("config.json", "model.safetensors", "speech_tokenizer/config.json",
               "speech_tokenizer/model.safetensors")
PREFIX = "HV_AUDIO "


def cuda_device():
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable. Check your NVIDIA driver and CUDA PyTorch install.")
    info = torch.cuda.get_device_properties(0)
    print(f"{info.name} | {info.total_memory / 2**30:.1f} GiB VRAM | "
          f"PyTorch {torch.__version__} | CUDA {torch.version.cuda}", flush=True)
    return torch.bfloat16 if info.major >= 8 else torch.float16


def prepare():
    cuda_device()
    from huggingface_hub import snapshot_download
    snapshot_download(MODEL, revision=REVISION, local_dir=WEIGHTS, max_workers=3,
                      allow_patterns=["*.safetensors", "*.json", "*.txt", "speech_tokenizer/*"])
    for name in MODEL_FILES:
        if not (WEIGHTS / name).is_file():
            raise RuntimeError(f"Missing {name}. Run Qwen.cmd setup again.")


def load():
    if sys.platform == "darwin":
        # Exercise the same worker protocol with the Mac lab's existing weights.
        from .engines import MacEngines
        engines = MacEngines()
        model = engines.load("qwen")

        def render(text, speaker, note, limit):
            return engines.generate(model, text=text, voice=speaker, lang_code="english",
                                    instruct=note, max_tokens=limit, verbose=False)
    else:
        dtype = cuda_device()
        from qwen_tts import Qwen3TTSModel
        model = Qwen3TTSModel.from_pretrained(str(WEIGHTS), device_map="cuda:0",
                                               dtype=dtype, attn_implementation="sdpa")

        def render(text, speaker, note, limit):
            waves, rate = model.generate_custom_voice(
                text=text, language="English", speaker=speaker, instruct=note,
                max_new_tokens=limit)
            return waves[0], rate
    return render


def serve():
    # Libraries can print progress on stdout. Reserve a framed line for replies.
    output = sys.stdout
    sys.stdout = sys.stderr
    import numpy as np
    from .engines import normalize_audio

    try:
        render = load()
        for request in sys.stdin:
            text, speaker, note = json.loads(request)
            samples, rate = render(text, speaker, note, min(720, max(120, len(text) * 3)))
            if rate != 24000:
                raise ValueError(f"Expected 24 kHz, got {rate} Hz")
            audio = normalize_audio(samples, rate)
            payload = base64.b64encode(np.asarray(audio, dtype="<f4")).decode("ascii")
            print(PREFIX + payload, file=output, flush=True)
    except Exception as exc:
        print(PREFIX + "ERROR " + type(exc).__name__ + " " + str(exc).split("\n")[0][:220],
              file=output, flush=True)
        raise


if __name__ == "__main__":
    os.environ.update(HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
    if sys.argv[1:] == ["setup"]:
        prepare()
    else:
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        serve()
