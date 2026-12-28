"""Pins Genshin right-edge HUD isolation and proximity row clustering.

Two separate OCR assembly bugs turned world-dialogue lines into mangled
text during the 2026-12-27 session (shots #55, #58, #62, #135, #208, #209,
#223):

  * Right-side weapon/ammo counters ("200", "240", "75", "184") sit at
    x=0.836-0.847 (cx=0.847-0.854) at dialogue height (cy=0.177-0.200).
    DIALOGUE_X (up to 0.85) let "200" seed its own row and DIALOGUE_WIDE_X
    (up to 0.92) pulled "240"/"75" in as row-mates.
  * Fixed-grid quantization (`round(cy / LINE_H)`) split a trailing "?"
    fragment (cy=0.1773) from its own sentence (cy=0.1722, only 0.0051
    lower) across the 6.5 * 0.027 = 0.1755 bucket edge, sorting "?" ABOVE
    the line and prepending "? 240 " to the utterance.

Geometry below is measured off shots #58, #208 and #223 with invented
prose and a placeholder UID. Run directly or under pytest:

    python tools/test_genshin_hud_bleed.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from profiles import get_profile  # noqa: E402

GENSHIN = get_profile("genshin")

UID = {"text": "UID: 000000000", "confidence": 0.99,
       "x": 0.8750, "y": 0.0028, "w": 0.0948, "h": 0.0241}

# Shot #223 geometry: sentence at cy=0.1722, split trailing "?" at cy=0.1773,
# right-side ammo counters "75" (cx=0.8534) and "240" (cx=0.8526).
SPLIT_PUNCT_AND_AMMO = [
    {"text": "Mira", "confidence": 0.9998,
     "x": 0.4729, "y": 0.1935, "w": 0.0542, "h": 0.0324},
    {"text": "75", "confidence": 0.9997,
     "x": 0.8443, "y": 0.1880, "w": 0.0182, "h": 0.0250},
    {"text": "That's odd. Why isn't the lantern lighting..",
     "confidence": 0.9815,
     "x": 0.3604, "y": 0.1565, "w": 0.2740, "h": 0.0315},
    {"text": "?", "confidence": 0.9253,
     "x": 0.6312, "y": 0.1713, "w": 0.0078, "h": 0.0120},
    {"text": "240", "confidence": 0.9978,
     "x": 0.8427, "y": 0.1685, "w": 0.0198, "h": 0.0176},
    UID,
]

# Shot #58 geometry: ammo counter "200" at cx=0.8477, cy=0.1778 above a
# single world-dialogue line at cy=0.1713.
AMMO_SEED_ROW = [
    {"text": "Mira", "confidence": 0.9994,
     "x": 0.4734, "y": 0.1935, "w": 0.0542, "h": 0.0306},
    {"text": "Quick, aim for the wooden crate!", "confidence": 0.9978,
     "x": 0.3984, "y": 0.1574, "w": 0.2031, "h": 0.0278},
    {"text": "200", "confidence": 0.9990,
     "x": 0.8380, "y": 0.1713, "w": 0.0193, "h": 0.0130},
    UID,
]

# Shot #208 geometry: two-row world line with "75" (cx=0.8542, cy=0.1991)
# and "240" (cx=0.8542, cy=0.1778) sitting beside the upper row.
TWO_ROW_WITH_AMMO = [
    {"text": "Mira", "confidence": 0.9990,
     "x": 0.4724, "y": 0.2083, "w": 0.0552, "h": 0.0296},
    {"text": "75", "confidence": 1.0,
     "x": 0.8464, "y": 0.1880, "w": 0.0156, "h": 0.0222},
    {"text": "Looking closely, this brass lantern seems much more elaborate",
     "confidence": 0.9857,
     "x": 0.2505, "y": 0.1722, "w": 0.4995, "h": 0.0259},
    {"text": "240", "confidence": 1.0,
     "x": 0.8432, "y": 0.1694, "w": 0.0219, "h": 0.0167},
    {"text": "than the ones from before...", "confidence": 0.9940,
     "x": 0.4073, "y": 0.1426, "w": 0.1854, "h": 0.0306},
    UID,
]


def test_trailing_question_mark_and_ammo_counter():
    st = GENSHIN.classify(SPLIT_PUNCT_AND_AMMO)
    assert st["speaker"] == "Mira"
    assert st["dialogue"] == "That's odd. Why isn't the lantern lighting.. ?", st["dialogue"]
    # world_plate_slot must see the full merged top row, not just the "?" box.
    slot = GENSHIN.world_plate_slot(SPLIT_PUNCT_AND_AMMO, st)
    assert slot is not None


def test_right_edge_ammo_does_not_seed_or_attach():
    st1 = GENSHIN.classify(AMMO_SEED_ROW)
    assert st1["dialogue"] == "Quick, aim for the wooden crate!", st1["dialogue"]

    st2 = GENSHIN.classify(TWO_ROW_WITH_AMMO)
    assert st2["dialogue"] == (
        "Looking closely, this brass lantern seems much more elaborate "
        "than the ones from before..."
    ), st2["dialogue"]


def main():
    test_trailing_question_mark_and_ammo_counter()
    test_right_edge_ammo_does_not_seed_or_attach()
    print("ok    Genshin HUD bleed and split-punctuation row clustering")
    return 0


if __name__ == "__main__":
    sys.exit(main())
