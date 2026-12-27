"""Device-specific inference behind a small interface shared by auditions and tests."""
from pathlib import Path
from time import perf_counter

import numpy as np
import soundfile as sf

from . import HOME, MODELS
from .direction import CAST


def normalize_audio(samples, rate):
    """Make a level-matched, mono audition copy without compressing the performance."""
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not 8000 <= rate <= 96000 or not .12 * rate <= audio.size <= 60 * rate:
        raise ValueError("Unexpected render duration or sample rate.")
    if not np.isfinite(audio).all() or np.max(np.abs(audio)) < .001:
        raise ValueError("Engine returned silent or invalid audio.")
    # Estimate level from voiced windows so long pauses don't boost speech.
    chunks = np.array_split(audio, max(1, len(audio) // (rate // 50)))
    power = np.array([np.mean(chunk ** 2) for chunk in chunks])
    rms = np.sqrt(np.mean(power[power > power.max() * .001]))
    return audio * min(.105 / rms, .96 / np.max(np.abs(audio)))


def save_audio(path, samples, rate):
    audio = normalize_audio(samples, rate)
    dest = Path(path)
    temp = dest.with_suffix(".part")
    sf.write(temp, audio, rate, format="WAV", subtype="PCM_16")
    temp.replace(dest)
    peaks = [round(float(np.max(np.abs(x))), 3) for x in np.array_split(audio, 112)]
    return dict(seconds=round(len(audio) / rate, 3), rate=rate, peaks=peaks)


class MacEngines:
    """Load once on the single inference worker. No capture, cloud or live state."""

    def __init__(self, home=HOME):
        self.home = home
        self.loaded = {}

    def load(self, key):
        if key not in self.loaded:
            if key == "director":
                from mlx_lm import load
                model = load(MODELS[key])
            elif key == "kokoro":
                from hv_platform.darwin import Tts
                model = Tts()
            else:
                from mlx_audio.tts.utils import load_model
                model = load_model(MODELS[key])
            self.loaded[key] = model
        return self.loaded[key]

    def predict(self, system, user):
        from mlx_lm import generate
        model, tokenizer = self.load("director")
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True,
                                               enable_thinking=False)
        return generate(model, tokenizer, prompt=prompt, max_tokens=16, verbose=False)

    @staticmethod
    def generate(model, **options):
        chunks = []
        rate = None
        for part in model.generate(**options):
            if rate and rate != part.sample_rate:
                raise ValueError("Mixed sample rates from one engine.")
            rate = int(part.sample_rate)
            chunks.append(np.array(part.audio, dtype=np.float32).flatten())
        if not chunks:
            raise ValueError("No speech was generated.")
        return np.concatenate(chunks), rate

    def reference(self, model, actor):
        # Voice design alone can change identity on each call. Design an original
        # voice once, then reuse the recording independently of acting instructions.
        folder = self.home / "speakers"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{actor}.wav"
        if not path.is_file():
            audio, rate = self.generate(
                model, text="The roads are still quiet this morning. We should reach the harbor by noon.",
                instruct=CAST[actor]["timbre"], inference_timesteps=10, max_tokens=240)
            save_audio(path, audio, rate)
        return str(path)

    def render(self, key, scene, direction, path):
        start = perf_counter()
        model = self.load(key)
        ref = self.reference(model, scene["actor"]) if key == "vox" else None
        ready = perf_counter()
        text = scene["line"]
        note = direction["note"] or None
        if key == "kokoro":
            # Dry baseline through HoyoVoice's real adapter, no live rewriting or effects.
            samples, rate = model.synth(text, scene["kokoro"], 1.), 24000
        elif key == "qwen":
            samples, rate = self.generate(model, text=text, voice=scene["qwen"],
                                          instruct=note, lang_code="english",
                                          max_tokens=max(120, len(text) * 3), verbose=False)
        elif key == "vox":
            samples, rate = self.generate(model, text=text, instruct=note, ref_audio=ref,
                                          inference_timesteps=10, max_tokens=max(150, len(text) * 4))
        else:
            raise ValueError("Unknown engine.")
        elapsed = perf_counter() - ready
        result = save_audio(path, samples, rate)
        return dict(result, render=round(elapsed, 3), setup=round(ready - start, 3))
