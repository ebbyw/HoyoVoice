"""Pins the dashboard's "always" box and its contract with "muted".

Muted (voices.json `always_voiced`) means never speak for a character;
always (`always_read`) means speak every line of theirs, past the VAD gate
and the late yield. A character in both lists has no meaning, so ticking
one has to clear the other — in live.py, not only in the page, because a
stale dashboard tab can post either one.

    python tools/test_always_read.py
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import live                                                      # noqa: E402
from live import always_read, handle_commands                   # noqa: E402

fails = []
live.save_voices = lambda: None      # never touch the real voices.json
live.UNKNOWN_LOG = Path(tempfile.mkdtemp()) / "unknown_speakers.log"


def check(want, got, why):
    if want != got:
        fails.append(f"  want {want!r}, got {got!r} — {why}")


def send(*cmd):
    live.commands.put(cmd)
    handle_commands(speech=None, recent_lines=[])


def lists():
    return (list(live.VOICES.get("always_voiced", [])),
            list(live.VOICES.get("always_read", [])))


live.VOICES.pop("always_read", None)
live.VOICES["always_voiced"] = []
check(False, always_read("Wagner"), "no always_read key: nobody is forced")
check(False, always_read(None), "a line with no speaker is never forced")
check(False, always_read(""), "nor an empty plate")

send("always", "Wagner", True)
check(True, always_read("Wagner"), "ticking always forces the read")
check(False, always_read("Wagne"), "by exact name — fuzzy matching is "
      "normalize_speaker's job, upstream of this")
send("always", "Wagner", True)
check(([], ["Wagner"]), lists(), "ticking twice adds once")

send("mute", "Wagner", True)
check((["Wagner"], []), lists(), "muting clears always")
check(False, always_read("Wagner"), "a muted character is not forced")

send("always", "Wagner", True)
check(([], ["Wagner"]), lists(), "always clears muted")

send("mute", "Wagner", False)
check(([], ["Wagner"]), lists(), "unmuting someone not muted leaves always")
send("always", "Wagner", False)
check(([], []), lists(), "unticking always clears it")

send("always", "Furb", True)
send("delete", "Furb")
check(([], []), lists(), "delete removes the character from always too")

if fails:
    print("FAIL test_always_read")
    print("\n".join(fails))
    sys.exit(1)
print("ok test_always_read")
