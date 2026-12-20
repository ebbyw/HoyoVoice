"""Pitch, vocal size and pace must be separate controls. Use tones with a
known fundamental and envelope so no pitch detector or TTS model is needed.
"""
import numpy as np

from voice_design import RATE, process, settings


def test_pitch_and_size():
    t = np.arange(RATE) / RATE
    x = (.3 * np.sin(2 * np.pi * 175 * t)).astype("float32")
    for pitch in (-5, -2, 2, 5):
        y = process(x, settings({"pitch": pitch}))
        peak = np.argmax(abs(np.fft.rfft(y)))
        assert abs(peak - 175 * 2 ** (pitch / 12)) < 2
        assert y.shape == x.shape and y.dtype == np.float32

    # A synthetic vowel with a 100 Hz fundamental and a 1600 Hz formant.
    vowel = sum(np.sin(2 * np.pi * f * t) * np.exp(-.5 * ((f - 1600) / 230) ** 2)
                for f in range(100, 4000, 100)) * .05
    for shift in (-3, 0, 3):
        y = process(vowel, settings({"formant": shift}))
        power = abs(np.fft.rfft(y)) ** 2
        assert np.argmax(power) % 100 == 0      # harmonics didn't move
        center = np.average(np.arange(len(power)), weights=power)
        assert abs(center - 1600 * 2 ** (shift / 12)) < 100
    for pitch in (-2, 2):
        y = process(vowel, settings({"pitch": pitch}))
        power = abs(np.fft.rfft(y)) ** 2
        assert abs(np.average(np.arange(len(power)), weights=power) - 1600) < 80


def test_identity_and_bounds():
    rng = np.random.default_rng(83)
    x = rng.normal(0, .1, RATE).astype("float32")
    original = x.copy()
    for design in (None, settings({}), settings({"speed": 1.12}),
                   settings({"effect": "mechanical", "mix": 0})):
        assert process(x, design) is x
    for changes in ({"tone": 5}, {"resonance": -4}, {"grit": 35},
                    {"effect": "mechanical", "mix": 80},
                    {"effect": "ethereal", "mix": 50},
                    {"effect": "phantom", "mix": 60}):
        y = process(x, settings(changes))
        assert not np.allclose(x, y)
        assert np.isclose(np.linalg.norm(y), np.linalg.norm(x), rtol=.05)
    assert np.array_equal(original, x)
    extreme = settings({"pitch": -5, "formant": 3, "tone": 6, "grit": 100,
                        "resonance": -6, "mix": 100, "effect": "phantom"})
    assert process(None, extreme) is None
    for n in (0, 1, 479, 480, 1537, RATE * 3):
        assert not process(np.zeros(n), extreme).any()
        y = process(rng.normal(size=n).astype("float32"), extreme)
        assert len(y) == n and np.isfinite(y).all() and (np.abs(y) <= 1).all()


if __name__ == "__main__":
    test_pitch_and_size()
    test_identity_and_bounds()
    print("voice controls preserve time, harmonics, loudness and dry audio")
