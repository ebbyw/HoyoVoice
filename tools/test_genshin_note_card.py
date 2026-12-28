"""Pins Genshin's note card: a clue pinned up over a dimmed notebook, with
one centered line of the Traveler's thoughts under it and a 'Continue' hint.

Every number is measured off rec_20261227_171431 at 1080p (11 frames at
2 fps, Apple Vision, all agreeing to 0.002): caption x=0.3227-0.3241
cy=0.3088 h=0.0233, centered on cx=0.5007; 'Continue' cx=0.9208 cy=0.0762;
the notebook's own heading, dimmed behind the card but read at confidence
1.0, at x=0.2513 cy=0.7545; a doodle on the card read as '?>' at 0.5; UID
bottom-right. The geometry is the measurement; the prose is invented.

Guarded: reading the caption at all (nothing did — it sits above every
band the dialogue reader looks in, and the notebook heading behind the
card stopped the narration fallback); reading the notebook behind the card
along with it; and reading a narration card, a dialogue line or a menu
that merely shows Continue. Run directly or under pytest:

    python tools/test_genshin_note_card.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from profiles import get_profile                # noqa: E402

GENSHIN = get_profile("genshin")
HSR = get_profile("hsr")


def blk(text, cy, x, w, h=0.0233, conf=1.0):
    return {"text": text, "confidence": conf,
            "x": x, "y": cy - h / 2, "w": w, "h": h}


THOUGHT = "The odd lantern-keeper... is that who left the door unlatched?"
CAPTION = blk(THOUGHT, 0.3088, 0.3227, 0.3547)
CONTINUE = blk("Continue", 0.0762, 0.8953, 0.0509, h=0.0184)
UID = blk("UID: 100000000", 0.0129, 0.8750, 0.0945, h=0.0207)
# the notebook behind the card: dimmed, and read at full confidence anyway
HEADING = blk("Lanternwick", 0.7545, 0.2513, 0.1006, h=0.0344)
DOODLE = blk("?>", 0.5732, 0.5237, 0.0817, h=0.1181, conf=0.5)
FRAME = [HEADING, DOODLE, CAPTION, CONTINUE, UID]


def test_caption_is_read_without_the_notebook_behind_it():
    assert GENSHIN.classify_infoscreen(FRAME) == [THOUGHT]
    assert GENSHIN.reader_page(FRAME) is None


def test_continue_with_the_glyph_merged_in():
    fused = blk("× Continue", 0.0762, 0.8750, 0.0712, h=0.0184)
    assert GENSHIN.classify_infoscreen(
        [HEADING, CAPTION, fused, UID]) == [THOUGHT]


def test_a_short_thought_is_still_read():
    short = blk("What is this thing?", 0.3088, 0.4400, 0.1200)
    assert GENSHIN.classify_infoscreen(
        [HEADING, short, CONTINUE, UID]) == ["What is this thing?"]


def test_a_wrapped_caption_is_one_passage():
    """Not in the capture — its caption fits one row. Rows are taken at
    the field tutorial's measured pitch, so a second row is joined rather
    than left behind as half a sentence."""
    rows = [blk("The odd lantern-keeper who waits by the harbor gate every", 0.3088,
                0.2900, 0.4200),
            blk("night... is that who left the door unlatched?", 0.2790,
                0.3400, 0.3200)]
    assert GENSHIN.classify_infoscreen(rows[::-1] + [CONTINUE, UID]) == [
        " ".join(b["text"] for b in rows)]


def test_notebook_text_beside_the_caption_slot_does_not_hide_it():
    """The notebook fills the screen behind the card. A page whose text
    lands level with the gap under the card is still just the page."""
    label = blk("Field notes", 0.3500, 0.2600, 0.0900)
    assert GENSHIN.classify_infoscreen(FRAME + [label]) == [THOUGHT]


def test_needs_continue_in_its_corner():
    for blocks in ([HEADING, CAPTION, UID],
                   [CAPTION, dict(CONTINUE, text="Continue playing"), UID],
                   [CAPTION, dict(CONTINUE, x=0.45), UID],
                   [CAPTION, dict(CONTINUE, y=0.50), UID]):
        assert GENSHIN.classify_infoscreen(blocks) is None, blocks


def test_dialogue_is_not_a_note_card():
    """A dialogue box draws Auto, and its rows sit below the caption slot."""
    auto = blk("Auto", 0.067, 0.83, 0.03, h=0.018)
    assert GENSHIN.classify_infoscreen([CAPTION, CONTINUE, auto, UID]) is None
    low = dict(CAPTION, y=0.18 - CAPTION["h"] / 2)
    assert GENSHIN.classify_infoscreen([low, CONTINUE, UID]) is None


def test_narration_card_is_left_to_the_narration_reader():
    """A full-screen narration card shows the same Continue hint. Its text
    is centered on the SCREEN (measured cy=0.512), and a long one runs down
    through the caption slot from above — which a caption, hanging under
    the card, never does."""
    one = blk("And so the long night over the harbor came to its end.",
              0.512, 0.30, 0.40, h=0.045)
    assert GENSHIN.classify_infoscreen([one, CONTINUE, UID]) is None
    tall = [blk("The lamps along the harbor wall went out one by one,", cy,
                0.31, 0.38) for cy in (0.3688, 0.3388, 0.3088, 0.2788)]
    assert GENSHIN.classify_infoscreen(tall + [CONTINUE, UID]) is None


def test_not_a_label_a_stat_or_text_off_the_axis():
    for caption in (blk("Inventory", 0.3088, 0.45, 0.10),
                    blk("ATK 1234 / 5678 / 90", 0.3088, 0.42, 0.16),
                    dict(CAPTION, x=0.12)):
        assert GENSHIN.classify_infoscreen(
            [caption, CONTINUE, UID]) is None, caption


def test_star_rail_never_reads_it():
    assert HSR.classify_infoscreen(FRAME) is None


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok    {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL  {name}: {e}")
    sys.exit(1 if failed else 0)
