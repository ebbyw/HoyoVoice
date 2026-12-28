"""Pins that a nameplate starting with "The" is a name.

pick_voice sent every uncast speaker beginning "The " to the narrator and
gave it no Casting row. The rule dates from 0.2.0 and was written for an
organization's title card read as a speaker ("The Xianzhou Alliance").
Across 69 session logs it never once did that job: no line was ever
spoken under a "The ..." label. Faction cards reach the log as skips
with no story chrome ("Interastral Peace Co...", "Garden of
Recollecti..."), stopped a step earlier, and none of them starts with
"The". What the rule did catch was characters. A boss called "The
Shimmering One" spoke six lines on 2026-12-27 and would have had the
narrator's voice for all of them, and The Herta had to be cast by hand.

The sentence rules beside it stay: a fragment of a line misread as the
plate is long or wordy, and that is what they measure.

    python tools/test_the_names.py
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import live                                    # noqa: E402

fails = []
live.save_voices = lambda: None      # never touch the real voices.json
live.UNKNOWN_LOG = Path(tempfile.mkdtemp()) / "unknown_speakers.log"
NARRATOR = live.VOICES["defaults"]["narrator"]


def check(want, got, why):
    if want != got:
        fails.append(f"  want {want!r}, got {got!r} — {why}")


for name in ("The Glimmering Two", "The Harbormaster"):
    live.VOICES["characters"].pop(name, None)
    voice, speed = live.pick_voice(name)
    row = live.VOICES["characters"].get(name)
    check(True, row is not None, f"{name} earns a Casting row")
    check(True, bool(row and row.get("auto")), f"{name} is auto-cast")
    check(True, row is not None and voice == row["voice"],
          f"{name} speaks in the voice it was cast")
    check((voice, speed), live.pick_voice(name),
          f"{name} keeps that voice on the next line")
    live.VOICES["characters"].pop(name, None)

# a line misread as the plate is still nobody: more than four words, or
# longer than any nameplate (hoyovoice-20261112-161511.log skipped one
# that began "The stories that I c")
for fragment in ("The lantern that I could never light",
                 "The harbor office closes when the tide comes in"):
    live.VOICES["characters"].pop(fragment, None)
    check((NARRATOR, 1.0), live.pick_voice(fragment),
          "a sentence in the plate slot is the narrator")
    check(False, fragment in live.VOICES["characters"],
          "and never a Casting row")


def test_the_names():
    assert not fails, "\n".join(fails)


if __name__ == "__main__":
    if fails:
        print("FAIL test_the_names")
        print("\n".join(fails))
        sys.exit(1)
    print("ok test_the_names")
