"""Pins which game's layout an auto-detect session reads its FIRST frames
with.

A session started on a Genshin conversation spoke an NPC's role line as
the opening words of three lines in a row ("<role> <line>"), 36 seconds
of it, before the layout switched. Auto-detect opened on the default
profile — Star Rail, which has no role line and reads that row as
dialogue — and then asked for nine consecutive frames of Genshin chrome
before changing its mind. Nine frames is 1.5 s of an idle loop, but the
loop that counts them is the one that waits on each line's render, and
at ~10 s a render it saw nine frames only after the third line. Both
speakers were already cast, so the unknown-speaker chrome gate, which
would have refused the lines under the wrong layout, never applied.

The nine frames defend a profile that has EARNED its place against a
single misread. The opening profile has earned nothing: it is a default,
so the first frame of chrome from either game decides. Run directly or
under pytest:

    python tools/test_game_autodetect.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from profiles import ProfileSelector            # noqa: E402


def block(text, cx, cy, w=0.12, h=0.026, conf=1.0):
    """A block by CENTER, the way frames are measured off a screenshot."""
    return {"text": text, "confidence": conf,
            "x": cx - w / 2, "y": cy - h / 2, "w": w, "h": h}


# The frame from the report, measured off its 1080p screenshot: nameplate
# at cy=0.223, role line 0.021 under the plate's baseline, two dialogue
# rows, Auto/Confirm in the hint strip and the UID in the corner.
ROLE = "Placeholder Bureau Role"
LINE = "Placeholder first row of the line, long enough to fill it and"
LINE2 = "the short second row."
GENSHIN_FRAME = [
    block("Speaker", 0.500, 0.223, w=0.058, h=0.030),
    block(ROLE, 0.507, 0.196, w=0.151, h=0.021),
    block(LINE, 0.500, 0.168, w=0.637, h=0.042),
    block(LINE2, 0.500, 0.136, w=0.227, h=0.029),
    block("Auto", 0.843, 0.066, w=0.032, h=0.018),
    block("Confirm", 0.922, 0.066, w=0.048, h=0.019),
    block("UID: 000000000", 0.922, 0.013, w=0.094, h=0.021),
]
# The same conversation box with the corner unread: no chrome of either
# game, the way combat, overworld and menu frames arrive.
BARE_FRAME = GENSHIN_FRAME[:4]
# Star Rail's story chrome: the Continue hint, bottom-right.
HSR_FRAME = [
    block("Speaker", 0.500, 0.223, w=0.058, h=0.030),
    block(LINE, 0.500, 0.168, w=0.637, h=0.042),
    block("Continue", 0.927, 0.016, w=0.048, h=0.018),
]


def spoken(selector, frame):
    """What the reader would say for this frame: the profile `observe`
    hands back is the one the frame is classified with."""
    return selector.observe(frame).classify(frame)["dialogue"]


def first_frame_decides():
    sel = ProfileSelector("auto")
    got = spoken(sel, GENSHIN_FRAME)
    want = f"{LINE} {LINE2}"
    return (sel.profile.name, got) == ("genshin", want), (sel.profile.name, got)


def switch_is_announced_once():
    seen = []
    sel = ProfileSelector("auto", on_switch=lambda p: seen.append(p.name))
    for _ in range(3):
        sel.observe(GENSHIN_FRAME)
    return seen == ["genshin"], seen


def no_chrome_keeps_the_default():
    sel = ProfileSelector("auto")
    for _ in range(ProfileSelector.SWITCH_AFTER * 2):
        sel.observe(BARE_FRAME)
    return sel.profile.name == "hsr", sel.profile.name


def confirmed_profile_stays_sticky():
    """Once the current game's own chrome has been seen, one frame of the
    other's is a misread until proven otherwise."""
    sel = ProfileSelector("auto")
    sel.observe(HSR_FRAME)
    for _ in range(ProfileSelector.SWITCH_AFTER - 1):
        sel.observe(GENSHIN_FRAME)
    held = sel.profile.name
    sel.observe(GENSHIN_FRAME)
    return (held, sel.profile.name) == ("hsr", "genshin"), (held, sel.profile.name)


def first_evidence_switch_is_sticky_too():
    """The profile the first frame chose was chosen on that game's chrome,
    so it is defended like any confirmed one."""
    sel = ProfileSelector("auto")
    sel.observe(GENSHIN_FRAME)
    for _ in range(ProfileSelector.SWITCH_AFTER - 1):
        sel.observe(HSR_FRAME)
    return sel.profile.name == "genshin", sel.profile.name


def pinned_game_never_switches():
    sel = ProfileSelector("hsr")
    for _ in range(ProfileSelector.SWITCH_AFTER * 2):
        sel.observe(GENSHIN_FRAME)
    return sel.profile.name == "hsr", sel.profile.name


def back_to_auto_is_unconfirmed():
    """Pinning a game on the dashboard and returning to auto leaves a
    profile nobody detected; the next chrome decides it."""
    sel = ProfileSelector("auto")
    sel.observe(HSR_FRAME)
    sel.set_setting("hsr")
    sel.set_setting("auto")
    sel.observe(GENSHIN_FRAME)
    return sel.profile.name == "genshin", sel.profile.name


CASES = [first_frame_decides, switch_is_announced_once,
         no_chrome_keeps_the_default, confirmed_profile_stays_sticky,
         first_evidence_switch_is_sticky_too, pinned_game_never_switches,
         back_to_auto_is_unconfirmed]


def main():
    bad = 0
    for case in CASES:
        ok, got = case()
        if not ok:
            print(f"FAIL {case.__name__}: got {got}")
            bad += 1
    print(f"{len(CASES) - bad}/{len(CASES)} ok")
    return 1 if bad else 0


def test_game_autodetect():
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
