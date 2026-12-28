"""Pins the ORDER a reading panel's rows are queued in: the page's own.

A row is queued once it reads the same on two frames running, and the
rows that pass on a frame are queued together as one spoken item. That
is per ROW, so a row that settles a frame late — caught mid fade-in as
the page opens, or misread once while the page scrolls — used to be
queued in a later item, behind the rows that sit BELOW it on the page.

Session 2026-12-27 17:39 (Windows, RapidOCR), a 19-row note: the first
item was the page with four rows missing from the middle of it, the
second was those four rows on their own, the third the rows a scroll
had revealed. 2026-08-13 08:45 has the same thing on a book page: an
item ending on the back half of a sentence, the next one starting with
its front half.

The row TEXT below is invented; the sequence of frames is what those
sessions did. Run directly or under pytest:

    python tools/test_reader_order.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import live                                    # noqa: E402

TITLE = "Surveyor's Ledger (II)."
PAGE = ["Ever since the tide gauge was set into the harbor wall, the",
        "readings have drifted a little further each morning.",
        "Is the wall itself sinking? Or is it the gauge?",
        "The old charts in this office were drawn from soundings taken",
        "long before the breakwater was raised.",
        "To the pilots, or to the crews whose boats once crowded the outer",
        "moorings, a channel shifting overnight was nothing strange, and",
        "running aground while learning its moods was merely the price of",
        "doing so...",
        '"They" had a way to read a restless channel, something neither the',
        "harbor office nor the guild that followed could ever have matched.",
        "Yet that knowledge is not impossible to recover, and these tally",
        "sticks are proof of that.",
        "Perhaps the ledger left behind will finally explain the rest."]
# what a scroll reveals under the page as first opened
TAIL = ["The keepers of the outer light, their record of the channel. With it",
        "in hand, and the gauge at my command, the survey can begin.",
        "Soon comes the season of the spring tides."]


def frames_to_items(frames, hold_frames=6):
    """Run `frames` (each a list of row strings in page order) through the
    reader the way the live loop does, and return the queued items — one
    list of rows per frame that queued anything."""
    prev, seen, items, held_for = set(), set(), [], 0
    for rows in frames:
        new, prev, held = live.reader_release(
            [(None, t) for t in rows], prev, seen,
            hold=held_for < hold_frames)
        held_for = held_for + 1 if held else 0
        if new:
            items.append([t for _, t in new])
    return items


def garble(row):
    """A row as a frame mid fade-in reads it: recognisably wrong."""
    return row[:9] + " ing (o" + row[20:31] + "ll"


def main():
    bad = 0

    def check(name, ok, got=None):
        nonlocal bad
        if not ok:
            print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))
            bad += 1

    whole = [TITLE] + PAGE

    # --- the page as opened --------------------------------------------
    # The first frame catches the page mid fade-in: four rows in the
    # middle read wrong. A frame later every row is clean. The four are a
    # frame behind the rest, and the page must still be read top to bottom.
    faded = list(whole)
    for i in (7, 8, 10, 11):
        faded[i] = garble(faded[i])
    got = frames_to_items([faded, whole, whole, whole])
    check("a page with rows that settle late is read in page order",
          sum(got, []) == whole, got)
    check("...as one item, so no sentence is cut where a row was late",
          len(got) == 1, [len(i) for i in got])

    # the same when the late rows were missing outright on the first frame
    holed = [r for i, r in enumerate(whole) if i not in (7, 8, 10, 11)]
    got = frames_to_items([holed, whole, whole, whole])
    check("rows missing from the first frame are still read in order",
          sum(got, []) == whole, got)

    # --- scrolling -----------------------------------------------------
    # The page settles, is queued, and then scrolls: the top three rows
    # leave, three new ones arrive. The middle new row reads wrong on the
    # first frame it is whole.
    scrolled = whole[:1] + whole[4:] + TAIL
    late = list(scrolled)
    late[-2] = garble(late[-2])
    got = frames_to_items([whole, whole, late, scrolled, scrolled])
    check("a row revealed by a scroll that settles late keeps its place",
          sum(got, []) == whole + TAIL, got)

    # The ordinary scroll must not get slower: the row that has just come
    # into view is always a frame behind, and it is the LAST row, so the
    # rows above it are queued without waiting for it.
    step1 = whole[:1] + whole[2:] + TAIL[:1]
    step2 = whole[:1] + whole[3:] + TAIL[:2]
    step3 = whole[:1] + whole[4:] + TAIL[:3]
    got = frames_to_items([whole, whole, step1, step2, step3, step3])
    check("rows scrolling into view are queued a frame after each appears",
          got == [whole, TAIL[:1], TAIL[1:2], TAIL[2:3]], got)

    # A row already read that reads wrong while the page moves — the top
    # row half under the clip edge, two rows the detector boxed as one —
    # is above rows that were read, and nothing below it waits on it.
    torn = list(scrolled)
    torn[1] = garble(torn[1])
    got = frames_to_items([whole, whole, scrolled, torn, scrolled])
    check("a misread of a row already read holds nothing back",
          got == [whole, TAIL], got)

    # --- a row that never settles --------------------------------------
    # Something on the page that reads differently every frame must not
    # silence everything under it: after the hold runs out the rest is
    # read without it, which is what happened before there was a hold.
    words = ["gull", "mast", "kelp", "buoy", "reef", "sand", "tide", "rope",
             "hull", "dock", "wave", "salt"]

    def flicker(k):
        return " ".join(words[(k * 5 + j * (k + 1)) % 12] for j in range(9))

    frames = [whole[:5] + [flicker(k)] + whole[5:] for k in range(12)]
    got = frames_to_items(frames)
    check("a row that never settles does not silence the rows under it",
          sum(got, []) == whole, got)

    # --- older messages above the ones already read --------------------
    # A chat opens on its newest messages and scrolls UP to older ones:
    # new rows above rows already read are still read.
    newest = ["Did the ferry leave on time this morning?",
              "It did, and the harbor master was not pleased."]
    older = ["Has anyone seen the tide tables for next week?",
             "They were pinned by the door when I last looked."]
    got = frames_to_items([newest, newest, older + newest, older + newest])
    check("older rows scrolled into view above read ones are still read",
          got == [newest, older], got)

    total = 7
    print(f"{total - bad}/{total} ok")
    return 1 if bad else 0


def test_reader_order():
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
