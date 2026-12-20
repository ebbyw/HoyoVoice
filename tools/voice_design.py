"""Kokoro voice design, shared by the audition studio and live synthesis.

Controls are applied to individual speech clips, before recorded stage
directions and sentence gaps are spliced in. Only speed goes to Kokoro.
"""
import math

import numpy as np

RATE = 24000
# Minimum, neutral, maximum and slider step. Semitones for pitch and
# formants, dB for the two EQ controls and percentages for the two mixes.
CONTROLS = {
    "pitch": (-5, 0, 5, .25),
    "formant": (-3, 0, 3, .25),
    "speed": (.8, 1, 1.2, .01),
    "tone": (-6, 0, 6, .5),
    "resonance": (-6, 0, 6, .5),
    "grit": (0, 0, 100, 1),
    "mix": (0, 0, 100, 1),
}
EFFECTS = ("dry", "ethereal", "mechanical", "phantom")
POOLS = ("manual", "female", "male")


def number(value, low, high, name):
    if type(value) not in (float, int) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


def settings(raw):
    if not isinstance(raw, dict) or raw.keys() - CONTROLS.keys() - {"effect"}:
        raise ValueError("Invalid voice settings")
    effect = raw.get("effect", "dry")
    if effect not in EFFECTS:
        raise ValueError("Unknown voice effect")
    result = {"effect": effect}
    for key, (low, default, high, _) in CONTROLS.items():
        result[key] = number(raw.get(key, default), low, high, key)
    return result


def sources(parts, catalog):
    if not isinstance(parts, list) or not 1 <= len(parts) <= 8:
        raise ValueError("Choose one to eight source voices")
    result = []
    for part in parts:
        if not isinstance(part, dict) or part.get("voice") not in catalog:
            raise ValueError("Choose a voice from the current library")
        weight = number(part.get("weight"), .01, 1000, "Weight")
        result.append((part["voice"], weight))
    return result


def _pitch(x, ratio):
    """Resample to shift pitch, then restore length by waveform similarity
    overlap-add. Align the overlapping speech cycles before crossfading so
    they don't beat against one another. No phase reconstruction needed.
    """
    if ratio > 1:
        # Cut frequencies that would fold back across Nyquist on decimation.
        t = np.arange(-24, 25)
        kernel = np.sinc(t / ratio) * np.hanning(len(t))
        x = np.convolve(x, kernel / kernel.sum(), mode="same")
    shifted = np.interp(np.arange(0, len(x), ratio), np.arange(len(x)), x)
    hop = 480                  # 20 ms, two cycles even at 100 Hz
    radius = 240               # search one such cycle either side
    src = np.pad(shifted, (radius, 2 * hop + 2 * radius))
    energy = np.r_[0., np.cumsum(src ** 2)]
    out = np.zeros(len(x) + 2 * hop)
    out[:2 * hop] = src[radius:radius + 2 * hop]
    fade = .5 - .5 * np.cos(np.arange(hop) * np.pi / hop)
    for i in range(hop, len(x), hop):
        start = round(i / ratio)
        segment = src[start:start + hop + 2 * radius]
        prior = out[i:i + hop]
        score = np.correlate(segment, prior)
        sums = energy[start:start + len(segment) + 1]
        # Penalize big volume jumps as well as poor phase matches.
        score /= sums[hop:] - sums[:-hop] + np.dot(prior, prior) + 1e-12
        offset = start + int(score.argmax())
        grain = src[offset:offset + 2 * hop]
        prior += fade * (grain[:hop] - prior)
        out[i + hop:i + 2 * hop] = grain[hop:]
    return out[:len(x)]


def _filter(x, shift, tone, resonance):
    """Move the smooth spectral envelope relative to the harmonics.

    A resample alone moves vowels along with the fundamental. Undo that
    movement here, plus the requested formant change. Keep the high
    sibilants in place and cap gain in spectral valleys.
    """
    size, hop = 1024, 256
    padded = np.pad(x, (size, size))
    window = np.hanning(size + 1)[:-1]
    bins = np.arange(size // 2 + 1)
    hz = bins * RATE / size
    eq = 10 ** ((tone * np.tanh(np.log((hz + 50) / 1500))
                 + resonance * np.exp(-.5 * ((hz - 900) / 430) ** 2)) / 20)
    if shift:
        pos = np.minimum(bins / 2 ** (shift / 12), bins[-1] - 1e-6)
        lower = pos.astype(int)
        frac = pos - lower
        # Gaussian smoothing (~140 Hz) in frequency via a cepstral lifter.
        lifter = np.exp(-.5 * (2 * np.pi * 140 * np.fft.fftfreq(size, RATE / size)) ** 2)
        taper = np.clip((7500 - hz) / 2500, 0, 1)
    out = np.zeros_like(padded, dtype=float)
    frames = np.lib.stride_tricks.sliding_window_view(padded, size)[::hop]
    # Bound temporary storage even for a long page read aloud.
    for start in range(0, len(frames), 128):
        spectrum = np.fft.rfft(frames[start:start + 128] * window)
        if shift:
            cep = np.fft.irfft(np.log(np.abs(spectrum) + 1e-5))
            env = np.fft.rfft(cep * lifter).real
            moved = env[:, lower] * (1 - frac) + env[:, lower + 1] * frac
            spectrum *= np.exp(np.clip(moved - env, -1.5, 1.5) * taper)
        # Four overlapping squared Hann windows sum to 1.5.
        block = np.fft.irfft(spectrum * eq) * (window / 1.5)
        for i, row in enumerate(block, start):
            out[i * hop:i * hop + size] += row
    return out[size:size + len(x)]


def _effect(x, effect, amount):
    t = np.arange(len(x)) / RATE
    if effect == "mechanical":
        wet = x * np.cos(2 * np.pi * 72 * t)
    elif effect == "ethereal":
        # Two slowly detuning copies, still inside the original clip.
        wet = np.zeros_like(x)
        for delay, rate in ((.023, .63), (.049, -.91)):
            wet += .5 * np.interp(t - delay + .003 * np.sin(2 * np.pi * rate * t),
                                  t, x, left=0)
    else:  # phantom: a low, pulsing double and a short reflection
        delay = int(.063 * RATE)
        wet = x * np.sin(2 * np.pi * 28 * t)
        wet[delay:] += .55 * x[:-delay]
    return x * (1 - .55 * amount) + wet * amount


def process(audio, design):
    """Return mono float32 at the original length and comparable loudness.
    Neutral voices bypass all processing, including gain and clipping."""
    if audio is None or not len(audio) or not design:
        return audio
    pitch, shift = design["pitch"], design["formant"] - design["pitch"]
    tone, resonance = design["tone"], design["resonance"]
    grit = design["grit"] / 100
    mix = design["mix"] / 100 if design["effect"] != "dry" else 0
    if not any((pitch, shift, tone, resonance, grit, mix)):
        return audio
    x = np.asarray(audio, dtype=float)
    rms = math.sqrt(np.mean(x * x))
    if rms < 1e-8:
        return audio
    if pitch and len(x) >= 480:
        x = _pitch(x, 2 ** (pitch / 12))
    if shift or tone or resonance:
        x = _filter(x, shift, tone, resonance)
    if grit:
        x = x * (1 - grit) + grit * rms * np.tanh(2.5 * x / rms)
    if mix:
        x = _effect(x, design["effect"], mix)
    gain = min(rms / max(1e-8, math.sqrt(np.mean(x * x))),
               .98 / max(1e-8, np.max(np.abs(x))))
    return (x * gain).astype(np.float32)
