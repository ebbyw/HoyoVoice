#!/usr/bin/env python3
"""Pins the drawn-nameplate test for Genshin world dialogue.

World dialogue has no box and no story chrome, so a line there used to be
read only if its nameplate was both found and already cast. Two Windows
sessions on 2026-12-27 lost every line that failed either half:

  * `???` over a stained-glass door (shots #4, #5, 16:49). The plate was
    never read — the log has no speaker for either line — and Apple
    Vision on the same shots returns nothing for one and "121" for the
    other, even from a 4x crop of the plate alone.
  * "The Shimmering One", a boss talking mid-fight (shots #3-#10, 17:03).
    Read perfectly on every frame, and skipped on every frame, because
    nobody had cast it yet.

What both have is the plate itself: gold glyphs, centered, a fixed rise
above the top row of the line. `world_plate_slot` says where that is and
`plate_drawn` looks at the pixels. Geometry below is from those shots;
the words are invented and the frames are synthetic, drawn here.

    python tools/test_world_plate.py
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image, ImageDraw                 # noqa: E402

from plate_ink import ink_fraction, plate_drawn  # noqa: E402
from profiles import get_profile                 # noqa: E402

GENSHIN = get_profile("genshin")
HSR = get_profile("hsr")

UID = {"text": "UID: 000000000", "confidence": 1.0,
       "x": 0.8735, "y": 0.0042, "w": 0.0984, "h": 0.025}
TRACKER = {"text": "Meet the stranger at the gate", "confidence": 1.0,
           "x": 0.0701, "y": 0.7169, "w": 0.1853, "h": 0.0338}

# shot #4: one row, the plate unread. Row cy=0.1707; the plate is drawn
# at cy~=0.2125.
ONE_ROW = [TRACKER, UID,
           {"text": "Well.. Walked the whole road here, did you?",
            "confidence": 1.0, "x": 0.3652, "y": 0.1536, "w": 0.2696,
            "h": 0.0341}]
# shot #5: two rows, and Vision's "121" where the plate is. Top row
# cy=0.1833, "121" cy=0.225 — the plate rides up with the row count.
TWO_ROW_JUNK_PLATE = [
    TRACKER, UID,
    {"text": "121", "confidence": 1.0,
     "x": 0.4918, "y": 0.2125, "w": 0.0211, "h": 0.025},
    {"text": "A long walk like that has earned something. I guess I ought "
             "to unbar the", "confidence": 1.0,
     "x": 0.26, "y": 0.1708, "w": 0.4824, "h": 0.025},
    {"text": "doors, so the two of us can talk properly.",
     "confidence": 1.0, "x": 0.3724, "y": 0.1417, "w": 0.2529, "h": 0.025}]
# shot #6 of the 17:03 session: a real name, read at 1.0, not cast.
NAMED = [UID,
         {"text": "The Glimmering Two", "confidence": 1.0,
          "x": 0.428, "y": 0.190, "w": 0.146, "h": 0.037},
         {"text": "Tch. Still on your feet, then?", "confidence": 1.0,
          "x": 0.403, "y": 0.151, "w": 0.192, "h": 0.037}]

fails = []


def check(want, got, why):
    if want != got:
        fails.append(f"  want {want!r}, got {got!r} — {why}")


def slot_of(frame, profile=GENSHIN):
    return profile.world_plate_slot(frame, profile.classify(frame))


def holds(slot, cx, cy):
    return (slot is not None and slot["x"][0] <= cx <= slot["x"][1]
            and slot["y"][0] <= cy <= slot["y"][1])


# --- where the plate would be ------------------------------------------
check(True, holds(slot_of(ONE_ROW), 0.50, 0.2125),
      "one row, no plate read: the slot covers where ??? was drawn")
check(True, holds(slot_of(TWO_ROW_JUNK_PLATE), 0.502, 0.225),
      "two rows: the slot rides up with the top row")
check(True, holds(slot_of(NAMED), 0.501, 0.208),
      "a plate that WAS read sits in the same slot")
check(None, slot_of(ONE_ROW, HSR),
      "Star Rail has story chrome on every line and no such layout")

# measured negatives (frames behind past no-speaker skips, 2026-08-07 to
# 2026-10-30): the launcher's status line sits at cy 0.120, below any
# world row, and a notice board's row is several labels, none centered
check(None, slot_of([UID, {"text": "Preparing to load data",
                           "confidence": 1.0, "x": 0.43, "y": 0.108,
                           "w": 0.14, "h": 0.025}]),
      "a status line under the world band is not a world line")
# a row still being typed grows rightward from its final left edge, so
# its center sits left of the axis until the last letter lands; the plate
# is already drawn over it, at the same place
HALF_TYPED = [UID, {"text": "Well.. Walked the wh", "confidence": 1.0,
                    "x": 0.3652, "y": 0.1536, "w": 0.13, "h": 0.0341}]
check(True, holds(slot_of(HALF_TYPED), 0.50, 0.2125),
      "a half-typed row already has its plate over it")
check(None, slot_of([UID, {"text": "Item Details Return",
                           "confidence": 1.0, "x": 0.52, "y": 0.178,
                           "w": 0.16, "h": 0.025}]),
      "a row that starts right of the axis was never typed toward it")
# shot #8, 17:04: a damage number read as the line. Damage numbers are
# drawn in plate-like orange, so the pixel test alone would pass them.
check(None, slot_of([UID, {"text": "112", "confidence": 1.0,
                           "x": 0.49, "y": 0.155, "w": 0.021,
                           "h": 0.03}]),
      "digits are not a line of dialogue")
# a boxed NPC plate sits higher over its first row (cy 0.226-0.253 over
# 0.194); that layout has its own chrome and is not this one
check(None, slot_of([UID,
                     {"text": "Blanche", "confidence": 1.0, "x": 0.47,
                      "y": 0.237, "w": 0.06, "h": 0.03},
                     {"text": "Rope at honest prices, every day!",
                      "confidence": 1.0, "x": 0.35, "y": 0.179,
                      "w": 0.30, "h": 0.03}]),
      "a boxed plate's rise is not the world plate's")


# --- is one drawn there -------------------------------------------------
GOLD = (222, 195, 101)            # mean of the plate pixels on shot #6
W, H = 1920, 1080
tmp = Path(tempfile.mkdtemp())


def frame(name, glyphs, bg=(60, 70, 120)):
    """A flat frame with `glyphs` — (cx, cy, w, h, rgb), normalized and
    bottom-left like the blocks — painted as stroke-thin bars, which is
    what a line of small text is to a pixel count: mostly background."""
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    for cx, cy, w, h, rgb in glyphs:
        x0, x1 = int((cx - w / 2) * W), int((cx + w / 2) * W)
        y0, y1 = int((1 - cy - h / 2) * H), int((1 - cy + h / 2) * H)
        for x in range(x0, x1, 8):
            d.rectangle([x, y0, x + 2, y1], fill=rgb)
    path = tmp / f"{name}.jpg"
    img.save(path, "JPEG", quality=85)
    return path


def drawn(path, slot):
    return plate_drawn(path, slot, GENSHIN.PLATE_INK,
                       GENSHIN.PLATE_INK_FLOOR)


slot = slot_of(ONE_ROW)
check(True, drawn(frame("qqq", [(0.50, 0.2125, 0.022, 0.025, GOLD)]), slot),
      "three gold glyphs on the axis are a nameplate")
check(True, drawn(frame("name", [(0.50, 0.2125, 0.146, 0.025, GOLD)]), slot),
      "so is a long name, of which the slot sees the middle")
check(False, drawn(frame("bare", []), slot),
      "nothing drawn, nothing trusted")
check(False, drawn(frame("white", [(0.50, 0.2125, 0.10, 0.025,
                                    (245, 245, 245))]), slot),
      "a white label is menu text, not a plate")
# five of the fifty measured negatives had 12-14 gold pixels at the far
# edge of a WIDE slot (scenery); the slot is narrow so they stay outside
check(False, drawn(frame("edge", [(0.556, 0.2125, 0.01, 0.025, GOLD)]),
                   slot),
      "gold beside the axis is scenery")
check(False, drawn(frame("bright", [], bg=(250, 250, 250)), slot),
      "a white-out is not gold")
check(False, drawn(tmp / "missing.jpg", slot),
      "an unreadable frame cannot vouch for anything")
torn = tmp / "torn.jpg"
torn.write_bytes(frame("whole", [(0.50, 0.2125, 0.022, 0.025, GOLD)])
                 .read_bytes()[:-400])
check(False, drawn(torn, slot), "nor can one caught mid-rewrite")
check(0.0, ink_fraction(Image.new("RGB", (W, H), (0, 0, 0)),
                        {"x": (0.5, 0.5), "y": (0.2, 0.2)},
                        GENSHIN.PLATE_INK),
      "an empty region measures zero rather than dividing by it")


# --- the gate in live.py -------------------------------------------------
import live                                      # noqa: E402

live.VOICES["characters"].pop("The Glimmering Two", None)
good = frame("named", [(0.50, 0.208, 0.146, 0.025, GOLD)])
bare = frame("named_bare", [])
state = GENSHIN.classify(NAMED)
check("The Glimmering Two", live.world_speaker(GENSHIN, NAMED, state, good),
      "an uncast name under a drawn plate keeps its name")
check(False, live.world_speaker(GENSHIN, NAMED, state, bare),
      "the same read with no plate drawn is still skipped")

state = GENSHIN.classify(ONE_ROW)
check(None, live.world_speaker(
    GENSHIN, ONE_ROW, state,
    frame("one", [(0.50, 0.2125, 0.022, 0.025, GOLD)])),
      "a plate nobody could read speaks as the narrator")
check(False, live.world_speaker(GENSHIN, ONE_ROW, state, bare),
      "no plate at all: skipped, as before")

state = GENSHIN.classify(TWO_ROW_JUNK_PLATE)
check("121", state["speaker"], "the fixture's premise: OCR read junk")
check(None, live.world_speaker(
    GENSHIN, TWO_ROW_JUNK_PLATE, state,
    frame("two", [(0.502, 0.225, 0.022, 0.025, GOLD)])),
      "a junk read of the plate is the narrator too, never '121'")
check(False, live.world_speaker(HSR, ONE_ROW, HSR.classify(ONE_ROW), good),
      "a profile with no world layout never asks the pixels")


def test_world_plate():
    assert not fails, "\n".join(fails)


if __name__ == "__main__":
    if fails:
        print("FAIL\n" + "\n".join(fails))
        sys.exit(1)
    print("ok    world dialogue trusts a drawn nameplate")
