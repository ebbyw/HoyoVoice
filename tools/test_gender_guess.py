"""Pins the auto-cast gender guess — documented gender beats name shape.

Session hoyovoice-20260812-084224 auto-cast Paimon as am_liam ("[auto-cast]
Paimon → am_liam (male guess)"): the guess was a name-shape suffix
heuristic and nothing else, so neither the roster's documented genders nor
an NPC table ever got a vote — "-on" is not a feminine suffix, and Genshin's
most common speaker read in a male voice until recast by hand. This file
keeps the lookup order fixed: settings.genders, then the shipped NPC table,
then a title or role word in the nameplate ("Aunt LePuy" was
auto-cast am_liam), then — only for genuinely unknown names — the suffix guess.

    python tools/test_gender_guess.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import live                                    # noqa: E402

fails = []


def check(want, got, why):
    if want != got:
        fails.append(f"  want {want}, got {got} — {why}")


# --- the reported failure ---------------------------------------------------
check("female", live.guess_gender("Paimon"),
      "Paimon is female; the -on suffix guess must not win")
# OCR case jitter must not lose the entry
check("female", live.guess_gender("PAIMON"), "case jitter keeps the entry")
# a nameplate's trailing quote glyph strips before the lookup
check("female", live.guess_gender('Paimon"'), "trailing quote stripped")

# --- documented beats heuristic in the other direction too ------------------
live.VOICES.setdefault("settings", {}).setdefault(
    "genders", {})["Venti"] = "male"
check("male", live.guess_gender("Venti"),
      "roster says male; the -i suffix heuristic says female and must lose")
live.VOICES["settings"]["genders"].pop("Venti")

# --- the shipped NPC table beyond Paimon ------------------------------------
check("male", live.guess_gender("Enjou"), "NPC table: Enjou")
check("female", live.guess_gender("Katheryne"),
      "Katheryne ends -yne, which the suffix list would call male")

# --- an honorific or role word outranks the name-shape guess ----------------
# The reported case: "Aunt LePuy" was auto-cast am_liam — no table knew
# her, and "-y" is not on the feminine suffix list.
check("female", live.guess_gender("Aunt LePuy"),
      "Aunt is female; the suffix guess said male")
check("female", live.guess_gender("AUNT LEPUY"), "case jitter keeps the cue")
# the other direction: male titles on names with a 'feminine' ending
check("male", live.guess_gender("Uncle Li"), "Uncle beats the -i suffix")
check("male", live.guess_gender("Mr. Reca"), "Mr. (dotted) beats -a")
check("male", live.guess_gender("Grandpa"), "Grandpa beats -a")
check("female", live.guess_gender("Granny Ping"), "Granny beats the default")
check("female", live.guess_gender("Ms Chen"), "undotted Ms")
# role nouns on Genshin's generic nameplates; the head noun is last
check("female", live.guess_gender("Young Lady"), "role noun Lady")
check("male", live.guess_gender("Old Man"), "role noun Man")
check("female", live.guess_gender("Fisherwoman"), "-woman compound")
check("male", live.guess_gender("Fisherman Akira"),
      "-man compound beats a name ending in -a")
check("female", live.guess_gender("Shaman Ilena"),
      "shaman is not a -man compound; the suffix rules")
# a possessive modifies the head noun and never names the speaker
check("female", live.guess_gender("Prince's Maid"),
      "the speaker is the Maid, not the Prince")
check("male", live.guess_gender("Lady’s Footman Ulrich"),
      "curly possessive skipped; Footman is not a cue, so the suffix rules")
# whole words only: "Sir" inside a name is not a title
check("female", live.guess_gender("Sirena"), "no substring match on Sir")
# a documented record still outranks the title
live.VOICES["settings"]["genders"]["Brother Aldo"] = "female"
check("female", live.guess_gender("Brother Aldo"),
      "documented gender outranks the title cue")
live.VOICES["settings"]["genders"].pop("Brother Aldo")

# --- unknown names still get the name-shape guess ---------------------------
check("female", live.guess_gender("Stella"), "unknown -a name guesses female")
check("male", live.guess_gender("Bartholomew"), "unknown name guesses male")

if fails:
    print(f"FAIL ({len(fails)})")
    print("\n".join(fails))
    sys.exit(1)
print("gender guess ok")
