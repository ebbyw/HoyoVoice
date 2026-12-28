"""One resident Qwen3-TTS model in a private environment. No network at runtime."""
import base64
import json
import os
from pathlib import Path
import sys

from . import HOME

MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
REVISION = "0c0e3051f131929182e2c023b9537f8b1c68adfe"
WEIGHTS = HOME / "rtx" / "model"
MODEL_FILES = ("config.json", "model.safetensors", "speech_tokenizer/config.json",
               "speech_tokenizer/model.safetensors")
PREFIX = "HV_AUDIO "
VOICES = "HV_VOICES "
PRINTS = Path(__file__).with_name("kokoro_voices.npz")


def voice_prints(path=PRINTS):
    """The stock Kokoro voices as Qwen speaker vectors, by voice ID. Made by
    voice_lab.voiceprints with Qwen's own speaker encoder."""
    import numpy as np
    if not Path(path).is_file():
        return {}
    with np.load(path) as data:
        return {name: data[name].astype(np.float32) for name in sorted(data.files)}


def place(table, cfg, prints):
    """Name each print as a speaker and write it into a spare row.

    A preset is one row of the talker's codec embedding, looked up by name
    in spk_id. Qwen's fine-tuning script adds a speaker the same way: the
    speaker encoder's output goes into a row. Rows from 2900 hold nothing
    the model was released with (its presets sit at 2861-2878, 3010 and
    3061-3066), and nothing else in the config points there.
    """
    width = table.shape[1]
    if any(vector.shape != (width,) for vector in prints.values()):
        raise ValueError("Voice prints do not fit this model.")
    used = set(cfg.spk_id.values()) | set((getattr(cfg, "codec_language_id", None) or {}).values())
    used |= {v for k, v in vars(cfg).items() if k.startswith("codec_") and isinstance(v, int)}
    spare = [row for row in range(2900, len(table)) if row not in used][:len(prints)]
    if len(spare) < len(prints):
        raise ValueError("Not enough spare rows for the voice prints.")
    names = sorted(prints)
    for name, row in zip(names, spare):
        table[row] = prints[name]
        cfg.spk_id[name] = row
        cfg.spk_is_dialect[name] = False
    return names


def _mlx_voices(model, prints):
    import mlx.core as mx
    import numpy as np
    layer = model.talker.get_input_embeddings()
    table = np.array(layer.weight.astype(mx.float32))
    names = place(table, model.config.talker_config, prints)
    layer.weight = mx.array(table).astype(layer.weight.dtype)
    model.supported_speakers.extend(names)
    return names


def _torch_voices(model, prints):
    import torch
    inner = model.model
    weight = inner.talker.get_input_embeddings().weight
    table = weight.detach().float().cpu().numpy()
    names = place(table, inner.config.talker_config, prints)
    with torch.no_grad():
        weight.copy_(torch.from_numpy(table).to(weight))
    if not set(names) <= {str(name).lower() for name in model.get_supported_speakers()}:
        raise RuntimeError("The library did not list the new voices.")
    return names


def extra_voices(install, model):
    """The voices added to the presets. A library that will not take them
    leaves the presets working, and the reader casts from those."""
    prints = voice_prints()
    if not prints:
        return []
    try:
        return install(model, prints)
    except Exception as exc:
        print(f"Voice prints not loaded, using the presets: {type(exc).__name__} {exc}",
              file=sys.stderr, flush=True)
        return []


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
        voices = extra_voices(_mlx_voices, model)

        def render(text, speaker, note, limit):
            return engines.generate(model, text=text, voice=speaker, lang_code="english",
                                    instruct=note, max_tokens=limit, verbose=False)
    else:
        dtype = cuda_device()
        from qwen_tts import Qwen3TTSModel
        model = Qwen3TTSModel.from_pretrained(str(WEIGHTS), device_map="cuda:0",
                                               dtype=dtype, attn_implementation="sdpa")
        voices = extra_voices(_torch_voices, model)

        def render(text, speaker, note, limit):
            waves, rate = model.generate_custom_voice(
                text=text, language="English", speaker=speaker, instruct=note,
                max_new_tokens=limit)
            return waves[0], rate
    return render, voices


def load_realtime():
    if sys.platform == "win32":
        dtype = cuda_device()
        from faster_qwen3_tts import FasterQwen3TTS
        model = FasterQwen3TTS.from_pretrained(
            str(WEIGHTS), backend="torch", device="cuda", dtype=dtype,
            attn_implementation="sdpa", local_files_only=True)
        # The streaming library keeps the Qwen model it wraps as `model`
        # and looks a speaker up in that model's table on every call.
        voices = extra_voices(_torch_voices, model.model)

        def render_cuda(text, speaker, note, limit):
            for audio, rate, _ in model.generate_custom_voice_streaming(
                    text=text, speaker=speaker, language="English", instruct=note,
                    max_new_tokens=limit, chunk_size=8):
                yield audio, rate
        return render_cuda, voices

    from .engines import MacEngines
    model = MacEngines().load("qwen")
    voices = extra_voices(_mlx_voices, model)

    def render(text, speaker, note, limit):
        # Send the complete prompt to CustomVoice, bypassing the generic
        # line splitter. The codec keeps its state between output blocks.
        for result in model.generate_custom_voice(
                text=text, speaker=speaker, language="english", instruct=note,
                max_tokens=limit, stream=True, streaming_interval=.48, verbose=False):
            yield result.audio, result.sample_rate
    return render, voices


def realtime_blocks(render, text, speaker, note):
    """Keep one gain for the take. The last codec block may be empty."""
    import numpy as np
    gain = None
    total = 0
    limit = min(960, max(120, len(text) * 3))
    for samples, rate in render(text, speaker, note, limit):
        block = np.asarray(samples, dtype="<f4").reshape(-1)
        if not block.size:
            continue
        total += len(block)
        if rate != 24000 or total > 24000 * 80 or not np.isfinite(block).all():
            raise ValueError("Invalid Qwen Realtime output")
        peak = float(np.max(np.abs(block)))
        if gain is None:
            if peak < .001:
                continue
            gain = min(3., .105 / float(np.sqrt(np.mean(block ** 2))), .96 / peak)
        # Leave the quieter samples linear and soften exceptional peaks.
        audio = block * gain
        loud = np.abs(audio) > .85
        audio[loud] = np.sign(audio[loud]) * (
            .85 + .15 * np.tanh((np.abs(audio[loud]) - .85) / .15))
        yield audio
    if gain is None:
        raise ValueError("Qwen Realtime returned no speech")


def serve(realtime=False):
    # Libraries can print progress on stdout. Reserve a framed line for replies.
    output = sys.stdout
    sys.stdout = sys.stderr
    import numpy as np
    from .engines import normalize_audio

    try:
        render, voices = load_realtime() if realtime else load()
        print(VOICES + json.dumps(voices), file=output, flush=True)
        for request in sys.stdin:
            text, speaker, note = json.loads(request)
            if realtime:
                for block in realtime_blocks(render, text, speaker, note):
                    payload = base64.b64encode(block).decode("ascii")
                    print(PREFIX + "PCM " + payload, file=output, flush=True)
                    # A one-byte acknowledgement lets Stop and late game VO
                    # cancel at the next block without killing a warm worker.
                    if sys.stdin.readline() != "+\n":
                        break
                print(PREFIX + "END", file=output, flush=True)
                continue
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
        serve(realtime=sys.argv[1:] == ["--realtime"])
