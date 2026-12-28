"""Pins the continuation-row confidence fallback in Profile.classify().

A short trailing dialogue row (e.g. a lone 3-4 letter wrap-over word) can dip
below MIN_CONF (0.80) on either OCR engine. When a confirmed nameplate already
anchors confident dialogue rows directly above it, a row landing one row-pitch
underneath (inside the dialogue band, with letters, >= CONTINUATION_MIN_CONF)
is kept instead of silently dropping the final word of the sentence.

Geometry is taken from Genshin shot #14 (2026-12-27) with invented prose and a
placeholder UID. Run directly or under pytest:

    python tools/test_continuation_row.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from profiles import get_profile                # noqa: E402

GENSHIN = get_profile("genshin")

BASE_FRAME = [
    {"text": "Marin", "confidence": 0.9999,
     "x": 0.4630, "y": 0.2241, "w": 0.0755, "h": 0.0278},
    {"text": "The old lanterns along the harbor wall still burn through the winter storm, and every",
     "confidence": 0.9858,
     "x": 0.2000, "y": 0.1815, "w": 0.6010, "h": 0.0269},
    {"text": "watchman on the pier remembers the night we first swore to keep that same",
     "confidence": 0.9798,
     "x": 0.1901, "y": 0.1509, "w": 0.6214, "h": 0.0296},
    {"text": "oath—", "confidence": 0.6374,
     "x": 0.4781, "y": 0.1241, "w": 0.0453, "h": 0.0222},
    {"text": "3", "confidence": 0.8494,
     "x": 0.1646, "y": 0.0509, "w": 0.0401, "h": 0.0287},
    {"text": "D", "confidence": 0.5496,
     "x": 0.1328, "y": 0.0565, "w": 0.0188, "h": 0.0204},
    {"text": "Auto", "confidence": 0.9999,
     "x": 0.8313, "y": 0.0546, "w": 0.0286, "h": 0.0231},
    {"text": "Confirm", "confidence": 0.9998,
     "x": 0.8974, "y": 0.0546, "w": 0.0490, "h": 0.0241},
    {"text": "UID: 000000000", "confidence": 0.9985,
     "x": 0.8755, "y": 0.0028, "w": 0.0948, "h": 0.0241},
]


def _with_tail(text="oath—", conf=0.6374, y=0.1241):
    out = []
    for b in BASE_FRAME:
        b = dict(b)
        if b["text"] == "oath—":
            b["text"], b["confidence"], b["y"] = text, conf, y
        out.append(b)
    return out


def test_rescues_low_conf_trailing_row():
    st = GENSHIN.classify(BASE_FRAME)
    assert st["speaker"] == "Marin"
    assert st["dialogue"].endswith("keep that same oath—")
    # Weakest-row confidence propagates so live.py's CONF_SHAKY adds a frame.
    assert abs(st["conf"] - 0.6374) < 1e-6


def test_rejects_non_letter_or_too_low_conf_or_wrong_pitch():
    # Symbol/digit noise at the same spot is ignored.
    assert not GENSHIN.classify(_with_tail(text="---"))["dialogue"].endswith("---")
    assert not GENSHIN.classify(_with_tail(text="45"))["dialogue"].endswith("45")
    # Below CONTINUATION_MIN_CONF (0.50) is still dropped.
    assert not GENSHIN.classify(_with_tail(conf=0.45))["dialogue"].endswith("oath—")
    # Too far below (> 1.6 * LINE_H) is not a continuation row.
    assert not GENSHIN.classify(_with_tail(y=0.100))["dialogue"].endswith("oath—")


def test_weak_wide_ghost_cannot_replace_the_row_above():
    ghost = dict(BASE_FRAME[3], text="other text", x=.15, w=.70, y=.122, h=.055)
    rows = BASE_FRAME[:3]
    assert GENSHIN.classify(rows + [ghost]) == GENSHIN.classify(rows)


def test_requires_plate_and_confident_row_above():
    # Without a plate, low-conf blocks stay dropped.
    no_plate = [b for b in BASE_FRAME if b["text"] != "Marin"]
    assert not GENSHIN.classify(no_plate)["dialogue"].endswith("oath—")
    # With only a plate and no confident row above, a lone low-conf row is dropped.
    only_low = [b for b in BASE_FRAME if b["y"] not in (0.1815, 0.1509)]
    assert GENSHIN.classify(only_low)["dialogue"] == ""


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
