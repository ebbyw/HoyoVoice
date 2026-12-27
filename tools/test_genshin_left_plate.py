"""Pins the left-anchored dialogue nameplate (Snezhnaya 6.x).

Ordinary boxed dialogue — Auto/Confirm chrome and all — but the whole box
is left-aligned: the nameplate at cx=0.223 with the rows under it sharing
its left edge. find_plate's centered band can't take a plate there and
comms owns cx 0.30-0.45, so the speaker was lost and the line read in the
narrator's voice (shots #32-#34, 2026-08-23 18:08).
Shot #32 supplies the geometry for an invented line.

The box is CENTERED on screen and only its contents are left-aligned, so
the plate's cx moves with the width of the line: the same speaker's plate
measured cx=0.3001 over a narrower line (shot_20261227_154331) — past the
0.30 the first three shots suggested as a ceiling — and the second half of
the line was read in the narrator's voice. Run directly or under pytest:

    python tools/test_genshin_left_plate.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from profiles import get_profile                # noqa: E402

GENSHIN = get_profile("genshin")

SHOT_32 = [
    {"text": "Eye of Graeae", "confidence": 0.9785,
     "x": 0.1797, "y": 0.2176, "w": 0.0865, "h": 0.0296},
    {"text": "I bring.. Color up before family at water will it two quite very one name final at, get did", "confidence": 0.9856,
     "x": 0.1786, "y": 0.1657, "w": 0.6385, "h": 0.0352},
    {"text": "an real for as building as shoulder. Your up he", "confidence": 0.9829,
     "x": 0.1797, "y": 0.1380, "w": 0.3427, "h": 0.0315},
    {"text": "C", "confidence": 0.5762,
     "x": 0.1323, "y": 0.0556, "w": 0.0187, "h": 0.0204},
    {"text": "L.3", "confidence": 0.7000,
     "x": 0.1641, "y": 0.0481, "w": 0.0422, "h": 0.0315},
    {"text": "Auto", "confidence": 0.9996,
     "x": 0.8307, "y": 0.0537, "w": 0.0297, "h": 0.0259},
    {"text": "Confirm", "confidence": 0.9987,
     "x": 0.8979, "y": 0.0537, "w": 0.0479, "h": 0.0250},
    {"text": "UID:000000000", "confidence": 0.9627,
     "x": 0.8755, "y": 0.0028, "w": 0.0958, "h": 0.0231},
]

# shot_20261227_154331: one row, 0.4869 wide and centered (cx=0.5007), the
# plate on its left edge. Geometry verbatim, the line invented.
SHOT_1227 = [
    {"text": "Eye of Graeae", "confidence": 1.0,
     "x": 0.2571, "y": 0.2160, "w": 0.0860, "h": 0.0282},
    {"text": "Bring color up before family... Water will wait. Two quite very one...", "confidence": 1.0,
     "x": 0.2573, "y": 0.1654, "w": 0.4869, "h": 0.0284},
    {"text": "\u2022 Auto", "confidence": 1.0,
     "x": 0.8095, "y": 0.0511, "w": 0.0496, "h": 0.0270},
    {"text": "Confirm", "confidence": 1.0,
     "x": 0.8982, "y": 0.0540, "w": 0.0480, "h": 0.0212},
    {"text": "UID:000000000", "confidence": 1.0,
     "x": 0.8750, "y": 0.0026, "w": 0.0945, "h": 0.0207},
]
# the same frame before the box's chrome has faded in
SHOT_1227_BARE = [b for b in SHOT_1227
                  if b["text"] not in ("\u2022 Auto", "Confirm")]


def moved(frame, dx):
    """The nameplate moved horizontally by dx, everything else as-is."""
    out = []
    for b in frame:
        b = dict(b)
        if b["text"] == "Eye of Graeae":
            b["x"] += dx
        out.append(b)
    return out


CASES = [
    ("left-anchored plate claims the line", SHOT_32, "Eye of Graeae"),
    # a narrower line: the box is centered, so its plate sits further right
    ("plate over a narrower line claims it too", SHOT_1227, "Eye of Graeae"),
    # no story chrome yet: that reach of the band is still the comms
    # path's to judge, by its stricter nothing-else-in-the-band rule
    ("without chrome the comms band is not a left plate",
     SHOT_1227_BARE, None),
    # pushed 0.15 right of the rows' edge: in reach now that the box has
    # chrome, but anchored to nothing — a stray label, narrator
    ("plate far right of the rows is not a left plate",
     moved(SHOT_32, 0.15), None),
    # still inside the x-band (cx=0.293) but 0.071 right of the rows'
    # edge, past the 0.06 alignment ceiling: a stray world label
    ("unaligned plate is not a left plate", moved(SHOT_32, 0.07), None),
    ("no plate at all stays narrator",
     [b for b in SHOT_32 if b["text"] != "Eye of Graeae"], None),
]


def main():
    bad = 0
    for label, frame, want in CASES:
        got = GENSHIN.classify(frame)["speaker"]
        if got != want:
            print(f"FAIL {label}: want {want!r}, got {got!r}")
            bad += 1
    # the bare frame is not lost: the comms path reads its sender
    got = GENSHIN.classify_comms(SHOT_1227_BARE)
    if not got or got[0] != "Eye of Graeae":
        print(f"FAIL comms path keeps the bare frame's sender: got {got!r}")
        bad += 1
    print(f"{len(CASES) + 1 - bad}/{len(CASES) + 1} ok")
    return 1 if bad else 0


def test_genshin_left_plate():
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
