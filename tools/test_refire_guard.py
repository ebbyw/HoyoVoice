"""Pins that a line left on screen is not re-fired when its nameplate
read flickers, and that two characters saying one line are both read.

The flicker is real: Vision read the plate "Ebby" as Cyrillic "ЕЬЬу" two
seconds after the latin read, the line under it unchanged (2026-08-12
17:26). With the speaker part of the re-fire guard and window_verdict
same-character only, every flip between the two reads sent the static line
through the gate again — and the game's voiceover long over, the gate
spoke it, over and over, for as long as the player idled on it.

Run directly or under pytest:

    python tools/test_refire_guard.py
"""
import os
import sys
from collections import deque

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import live                                    # noqa: E402

LINE = live.normalize_text("Placeholder line the player idles on.")
OTHER = live.normalize_text("A different placeholder line.")


def test_static_line_flicker_is_blocked():
    fired = ("Ebby", LINE)
    # the plate read flips while the text never leaves the screen
    for spk in ("ЕЬЬу", "Ebby", "ЕЬЬу", "", "Ebby"):
        assert live.refire_blocked((spk, LINE), fired, text_left=False), spk


def test_second_character_same_line_is_read():
    # re-typed for the second speaker: the text left the screen first
    assert not live.refire_blocked(("Paimon", LINE), ("Ebby", LINE),
                                   text_left=True)


def test_same_character_same_line_still_blocked_after_gap():
    for spk in ("Ebby", "", "Ebb"):
        assert live.refire_blocked((spk, LINE), ("Ebby", LINE),
                                   text_left=True), spk


def test_different_text_never_blocked():
    for left in (False, True):
        assert not live.refire_blocked(("Ebby", OTHER), ("Ebby", LINE),
                                       text_left=left)
    assert not live.refire_blocked(("Ebby", LINE), None, text_left=False)


def test_held_dialogue_variants():
    # Eight letters with i/j jitter scored 0.875. The original voiced
    # verdict was followed by four reads in ten seconds (Windows, Nov 12).
    n = live.normalize_text
    held = live.HeldDialogue(n("My senior!"), None, ())
    for text in ("Mysenjor!", "My senior!", "My senjor!", "Myseniorl"):
        assert held.matches(n(text), None, ()), text
    for text in ("My junior!", "My senior! Come back.", "My senator!"):
        assert not held.matches(n(text), None, ()), text
    assert not live.HeldDialogue("route12", None, ()).matches("route13", None, ())
    assert not live.HeldDialogue("wait", None, ()).matches("want", None, ())
    assert not live.HeldDialogue(LINE * 4, None, ()).matches(
        LINE * 4 + "gohomenow", None, ())


def test_pixels_support_a_noisy_read_but_not_a_new_line():
    # The same OCR box can contain two entirely different lines. Compare
    # both the original and the newly detected rows, never just the layout.
    box = dict(x=.2, y=.45, w=.35, h=.1)
    gray = np.zeros((240, 400), dtype=np.float32)
    gray[112:126, 91:193:3] = 210
    held = live.HeldDialogue("attheport", gray, [box])
    assert held.matches("atthepon", gray.copy(), [box])
    assert not held.matches("atthepon", None, [box])
    assert not held.matches("atthepon", gray, [])
    assert not held.matches("atthepon", gray[:180], [box])
    changed = gray.copy()
    changed[112:126, 173:193] = 0
    assert not held.matches("atthepon", changed, [box])
    changed = gray.copy()
    changed[165:180, 91:193:3] = 210
    assert not held.matches("atthepon", changed, [box, dict(box, y=.25)])
    assert not held.matches("anotherday", gray, [box])


def test_prefix_accent_correction_does_not_restart_the_line():
    n = live.normalize_text
    win = deque(maxlen=live.DEDUP_WINDOW)
    base = n("Phew… Never mind.")
    live.remember_line(win, "Mira", base)
    new = n("Phew… Néver mind. We found the lantern.")
    assert live.window_verdict(new, "Mira", win) == (False, base)
    assert live.window_verdict(new, "Vera", win) == (False, None)
    assert live.window_verdict(n("Phew… Never mine. The claim expired."),
                               "Mira", win) == (False, None)


def test_remainder_keeps_the_speaker_when_the_plate_is_lost():
    n = live.normalize_text
    win = deque(maxlen=live.DEDUP_WINDOW)
    base = n("Signal found… Please wait.")
    live.remember_line(win, "Mira", base)
    new = n("Signal found… Please wait. Sorting the lanterns…")
    # the plate read dropped out while the line was still typing: the
    # remainder is still Mira's, not the narrator's
    assert live.window_verdict(new, None, win) == (False, base)
    assert live.extension_speaker(None, base, win) == "Mira"
    # a plate that did read is never overruled, and a new line has no
    # earlier speaker to borrow
    assert live.extension_speaker("Vera", base, win) == "Vera"
    assert live.extension_speaker(None, None, win) is None
    narrated = deque(maxlen=live.DEDUP_WINDOW)
    live.remember_line(narrated, None, base)
    assert live.extension_speaker(None, base, narrated) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok  {name}")
