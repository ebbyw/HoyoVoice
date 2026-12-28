#!/usr/bin/env python3
"""Genshin Impact layout profile.

Calibrated against a 4-minute 1080p session recording (Natlan world
quest, Apple Vision OCR): 198 dialogue-box frames, 281 frames total. Every
number below is a measurement from that capture, not a guess; the source
figures are quoted in the comments so a later recording can be checked
against them.

How Genshin differs from Honkai: Star Rail, which the base layout came
from:

  * No '✕ Continue' hint on the dialogue box. Its story chrome is the
    auto-play toggle ("Auto", cx=0.844 cy=0.067) — but full-screen
    narration cards DO show 'Continue' (cx=0.909 cy=0.078), so
    `trusts_dialogue` accepts either.
  * 'Confirm' sits in the same corner during ordinary dialogue, so unlike
    Star Rail it is NOT evidence of a menu — it is ignored, not trusted.
  * The nameplate is drawn at TWO heights, in separate clusters: boxed
    NPC dialogue at cy 0.2261-0.253, and world dialogue — a companion
    talking while you walk, no box and no chrome at all — at
    cy 0.2093-0.2097. A band sized for the first misses the second by
    well under a thousandth, and the miss is not quiet: the line drops to
    the plate-less band, which reaches high enough to read the nameplate
    itself as words.
  * The nameplate is dead-centered (cx 0.493-0.504 across 210 reads) and
    can carry a second, smaller line under it: the speaker's role
    ("Pucli" / "Entertainment Supervisor"). That subtitle lands exactly
    where the first dialogue row would and was being read aloud as the
    opening words of every one of that NPC's lines.
  * Dialogue rows are centered too, but only once fully typed: the
    typewriter reveals a row left-to-right from its final left edge, so a
    half-typed row's center sits far left of the axis (measured 0.24 and
    0.38 on rows that finished at 0.50). Star Rail's centered-seed test
    drops those rows outright, so rows are accepted across the whole text
    column instead.
  * The UID sits bottom-right and is on screen in nearly every context
    (249 frames), which makes it a good game fingerprint but useless as a
    system-screen marker.
  * Since 6.x Genshin DOES have a phone-style chat panel (the Eye of
    Graeae's "Messages" device) — a different layout from Star Rail's
    (topic sidebar on the left, sender bubbles left / player bubbles
    right), hooked into the same incremental chat reader. See CHAT_*
    below. Readable articles (the "Investigative Report" panels) ARE a
    reading screen and are read incrementally the way Star Rail's Quick
    Read books are, but their layout is entirely their own — see
    READABLE_* below.
"""
import re

from .base import Profile, _bounds, in_region, split_camel


class Genshin(Profile):
    name = "genshin"
    label = "Genshin Impact"
    PLAYER_NAME = "Traveler"
    READER_LABEL = "readable"
    # Only screens whose geometry has been checked against real frames —
    # a wrong band does not fail quietly, it narrates menus. Every screen
    # here is calibrated, choices included (CHOICES below carries its own
    # measurement history); "lore" is Star Rail's card, which Genshin
    # doesn't draw.
    SCREENS = frozenset({"dialogue", "narration", "loading", "quickread",
                         "infoscreen", "chat"})

    # Box chrome that is never speech. 'Confirm' and 'Auto' both sit inside
    # the dialogue band's reach; without this they can join a row.
    IGNORE = frozenset({"Auto", "Confirm", "Continue", "→"})

    # A plate here is always a plate: the band starts at 0.21 and dialogue
    # rows were never seen above 0.194, so the Star Rail re-parse (drop the
    # plate, read the frame again) has nothing to rescue — and it actively
    # hurts, because a frame whose only line is still too faint to read
    # would fall back to the plate-less band and speak the role subtitle.
    REPARSE_PLATELESS = False

    # Stylized nameplates read weakly: across 197 dialogue frames the plate
    # came back at confidence 0.5 or below on 25 of them ('"Tenoyollotzin"'
    # on 22 of those), against 1.0 for the dialogue rows themselves. At the
    # 0.8 floor those frames lost their speaker AND fell back to the
    # plate-less band, which pulls the role subtitle in as the first words
    # of the line. The plate slot is geometrically constrained enough to
    # take the weaker read.
    PLATE_MIN_CONF = 0.3

    # measured row pitch: consecutive dialogue rows land 0.027-0.030 apart
    # (0.194/0.164/0.134), while fragments of one row agree to ~0.001
    LINE_H = 0.027

    # Two rows fused into one observation (see base.fused_rows). A real
    # Genshin dialogue row measures 0.031-0.034, and the tallest single row
    # in 6673 recorded blocks was 0.051 — a slightly loose box around one
    # line, still plainly one line. Every fusion measured 0.055 or more, and
    # the two-row fusions this was written for all measured 0.067 exactly.
    # 0.054 sits in the gap with room on both sides.
    FUSED_ROW_H = 0.054

    # Nameplate. Genshin draws it at two heights, and they are separate
    # clusters rather than a spread:
    #
    #   boxed dialogue (an NPC conversation)   cy 0.2261-0.253
    #   world dialogue (a companion talking
    #     while you walk, no box, no chrome)   cy 0.2093-0.2097
    #
    # The floor used to be 0.21, sized for the boxed layout alone, and the
    # world-dialogue plate misses it by seven ten-thousandths. Every one of
    # those lines lost its speaker, fell through to DIALOGUE_FALLBACK_Y —
    # which reaches up to 0.21 and so swallowed the nameplate as WORDS
    # ("Paimon These floaty lil' guys… They won't jump us out of nowhere,
    # will they?") — and was then dropped as an unknown speaker, because
    # world dialogue carries no story chrome either.
    #
    # 0.204 sits in the 0.0103 of clear air between the world plate and the
    # highest role subtitle ever measured (0.1990 over 79 sightings), which
    # is what the old floor was really defending against.
    PLATE_Y = (0.204, 0.28)
    PLATE_X = (0.45, 0.55)
    PLATE_MAX_W = 0.25
    # A role line belongs to the BOXED layout: it is the job title under an
    # NPC's name, and the world-dialogue plate never has one. Below this,
    # the subtitle test is off. It has to be, and not by a hair: the world
    # line sits 0.037 below its plate's baseline against a SUBTITLE_MAX_DROP
    # of 0.036, so on a frame where OCR reads it a shade shorter it would be
    # eaten as a role line — and with REPARSE_PLATELESS off, an eaten line
    # leaves the plate with nothing under it and vanishes without a log.
    # Placed between the two plate clusters, not next to either.
    SUBTITLE_PLATE_MIN_CY = 0.215

    # World dialogue's plate, located from the LINE rather than read. The
    # only evidence a chrome-less line has is its nameplate, and reading
    # the plate is the weak way to find it: `???` over a stained-glass
    # door was never returned at all (Windows, 2026-12-27 16:49, shots
    # #4/#5 — Apple Vision gives nothing for one and "121" for the other),
    # and a name that IS read proves nothing until someone has cast it —
    # a boss's six lines went unread mid-fight the same evening with the
    # plate read at 1.0 on every frame. So the profile says where the
    # plate must be and tools/plate_ink.py looks for its colour there.
    #
    # The plate rides a fixed height over the TOP row, whatever the row
    # count: 0.039-0.042 across those shots (one row: plate 0.208-0.2125
    # over 0.169-0.171; two rows: 0.225 over 0.183) and 0.036-0.040 on
    # nine 1080p frames of rec_20260812_083939. Its glyphs span +-0.015
    # of that; the slot is that span with the margin the rise varies by.
    WORLD_PLATE_RISE = (0.024, 0.058)
    # ...and a plate that was read has to sit at that rise too. A boxed
    # plate is 0.032-0.059 over its first row and can overlap, which is
    # fine: the boxed layout has its own chrome and never asks.
    WORLD_PLATE_READ_RISE = (0.030, 0.048)
    # The slot is the middle of the plate, not all of it. `???` is 0.022
    # wide and every name is wider, so +-0.02 is full of glyphs for any
    # plate — while a slot sized for a long name took in scenery: five of
    # fifty plate-less menu frames had 12-14 gold pixels at the far edge
    # of a +-0.06 slot.
    WORLD_PLATE_HALF_W = 0.02
    # The top row of a world line: 0.165-0.171 alone, 0.183 over a second
    # row. The floor keeps out the launcher's status line (cy 0.120, on
    # 21 of those fifty frames); the ceiling is the plate-less band's.
    WORLD_ROW_CY = (0.15, 0.21)
    # A finished world row is centered: cx 0.499-0.507, the widest miss
    # being a stray glyph OCR hung on the end of a three-word line. A row
    # still being typed is not — it grows rightward from its final left
    # edge, like the boxed rows — so the test is one-sided: the row may
    # sit left of the axis, never right of it. Demanding a centered row
    # held every line back until its last letter and logged the half-typed
    # frames as skips (40 of 367 world frames in the 2026-12-27 sweep).
    WORLD_ROW_MAX_DX = 0.02
    # Plate gold. Mean of the matching pixels on six shots was
    # (212-223, 187-196, 100-108); dialogue text is white, damage numbers
    # are the one other thing on screen in this colour (see the letters
    # test in world_plate_slot).
    PLATE_INK = {"r_min": 190, "g_min": 140, "b_max": 120, "rb_gap": 90}
    # Share of the slot in plate ink. Measured, 1080p frames: 11.8-20.9%
    # under 356 plated world frames from three recordings, 0.00% under
    # all 24 frames behind past no-speaker skips that get as far as this
    # test. The saved shots are 854x480 JPEGs, where chroma subsampling
    # smears small gold thin: 4.7-5.2% under a name, 3.4% and 1.6% under
    # the two `???`. The live frame is 1080p (the same plates re-encoded
    # at 480p lose a factor of 2-4), so the floor sits under the worst
    # 480p reading rather than between the 1080p clusters.
    PLATE_INK_FLOOR = 0.015

    # Dialogue: rows run from just under the plate down to cy=0.134 (the
    # deepest row seen, a 3-row line). The span is measured from the plate's
    # BOTTOM EDGE (`plate["y"]`), not its center — a distinction that cost a
    # word: at 0.10 the floor landed at 0.140 on a plate whose y was 0.240,
    # and the third row of a Pucli line (cy=0.136, the word "Asha.") fell
    # 0.005 outside the band and was never spoken. Row offsets below the
    # plate edge are stable at 0.045 / 0.076 / 0.105 (pitch 0.030), so 0.125
    # clears a 3-row line with margin. A 4-row line would sit at 0.135 and
    # need 0.15 — not raised speculatively, because the floor also has to
    # stay clear of the chrome row at cy~=0.067, where the bottom-left icon
    # strip misreads as text ("134)", cx=0.183) well inside DIALOGUE_X.
    # Rows are accepted across the whole text column rather than by Star
    # Rail's centered-seed test. Genshin centers each row, but only once it
    # is fully typed: the typewriter reveals a row rightward from its final
    # left edge, so a half-typed row's center sits anywhere left of the
    # axis (measured 0.24 and 0.38 on rows that finished at 0.50). Nothing
    # else lands in the band — the Auto/Confirm chrome row is at cy~=0.067,
    # well below its floor — so the column bounds are all that is needed.
    # Right-side combat HUD counters (ammo readouts "200", "240", "75", "184"
    # in the 6.x aiming/gun segments) sit at x=0.836-0.847 (cx=0.847-0.854)
    # at dialogue height (cy=0.177-0.200). Measured across 196 real Genshin
    # dialogue boxes in the 2026-12-27 session, dialogue rows stay within
    # x=0.180-0.820. Capping both the seed and row-mate columns at 0.83 keeps
    # every real dialogue fragment while blocking those HUD numbers from
    # either seeding a row or attaching as row-mates.
    DIALOGUE_X = (0.15, 0.83)
    DIALOGUE_WIDE_X = (0.15, 0.83)
    DIALOGUE_SPAN = 0.125
    # …but never below this, whatever the span works out to. The world
    # plate sits 0.018 lower than the boxed one, so the same span reaches
    # 0.018 further down — far enough to take in the permanent bottom HUD,
    # and "Whoa! Paimon thinks she heard a terrifying roar..." came back
    # with "Lv. 90" (cy=0.082) welded onto the end of it. The deepest
    # dialogue row ever measured is 0.134, so this costs nothing: below it
    # are only the level readout, the HP bar ("25577/25577", which the log
    # shows arriving as its own would-be line), the Chat tab and the UID.
    DIALOGUE_MIN_Y = 0.10
    DIALOGUE_FALLBACK_Y = (0.12, 0.21)

    # The role line under a name ("Pucli" / "Entertainment Supervisor").
    # What separates it from the first dialogue row is how close it hugs the
    # plate: measured across the capture, subtitles sit 0.023-0.031 below the
    # plate's baseline and first dialogue rows 0.041-0.063 below it. Font
    # size does NOT separate them — Vision returns 0.016-0.029 for the same
    # subtitle depending on which glyphs it picks up, overlapping the
    # 0.026-0.034 of dialogue rows — so height is only a damage bound here,
    # and the axis test is the second signal (subtitles are centered on the
    # plate to within 0.008).
    # The axis test is applied to the whole ROW (see Profile.subtitle_rows),
    # because a long role reaches Vision in pieces: "Shopkeeper, Mondstadt
    # General Goods" came back split, and neither half is centered on the
    # plate even though the line is — so per-piece the test cleared nothing
    # and Blanche's whole title was read as the opening words of "Please
    # have a look around."
    SUBTITLE_MAX_H = 0.032
    SUBTITLE_MAX_DX = 0.012         # from the plate's center axis
    SUBTITLE_MAX_DROP = 0.036       # below the plate's baseline

    # Choice options float to the right of the dialogue box, above it, each
    # row left-aligned past a chat-bubble icon (the icon is not text, so the
    # left edge is where the option text starts): measured x 0.686-0.689 on
    # the two-row prompts of the calibration capture, and x=0.6875 on every
    # row of the 7-option Katheryne prompt in rec_20260809_143259 — the
    # long-list capture the old CALIBRATE note was waiting for. The stack
    # grows UPWARD from a fixed bottom (~0.277): that prompt's rows sit at
    # cy 0.277/0.323-0.346/0.393/0.441-0.464/0.508/0.565/0.622, so the old
    # 0.62 ceiling (Star Rail's, kept while unverified) clipped the top
    # option out of the prompt — the session log shows it read as a
    # six-option list missing "Claim Daily Commission Reward". 0.66 clears
    # the measured top edge (0.636) by a full half-row; an 8th option
    # would sit at ~0.68 and need another +0.06 — not taken on faith, the
    # same way 0.62 wasn't.
    CHOICES = {"x": (0.66, 1.00), "y": (0.22, 0.66)}
    CHOICE_LEFT_EDGE = (0.66, 0.75)
    # What separates two OPTIONS from the wrapped rows of one, as an
    # absolute center-to-center gap. The height-relative rule (1.5x the
    # taller row) sits on a knife edge here: measured on the 7-option
    # prompt, wrapped rows of one option are 0.023 apart and adjacent
    # options 0.044-0.057, but Vision's heights for the same visual rows
    # span 0.018-0.034, putting 1.5xH anywhere from 0.027 to 0.052 — and
    # the session log shows three options fused into one ("Check Valiant
    # Chronicles information We meet again, Katheryne…"). The 0.044 floor
    # on the option side is itself an icon artifact: the bubble glyph
    # fused into the Dispatch row inflates its box, which is also why the
    # gap is measured between centers, not bottom edges. 0.034 is the
    # midpoint of the clear air between the two pitches.
    CHOICE_GROUP_GAP = 0.034
    # A wrapped option's second row is set smaller than its first (measured
    # 0.019 against 0.024); Star Rail's 0.020 floor dropped it and the
    # option read as a sentence fragment. Party-member names are the only
    # other text out here and they start at x~=0.83, well right of
    # CHOICE_LEFT_EDGE, so the floor is not what excludes them.
    CHOICE_MIN_HEIGHT = 0.014

    # Full-screen narration cards: measured at cy=0.512, cx=0.499, h=0.045,
    # with only the Continue hint and the UID elsewhere on screen.
    NARRATION_BAND = {"x": (0.15, 0.85), "y": (0.25, 0.75)}

    # UID:123456789 bottom-right, on screen in nearly every context. Digits
    # are required — "UID" alone appears in menus.
    _UID = re.compile(r"U\W?I\W?D\s*[:：]?\s*\d{6,}", re.I)
    # Story chrome: the dialogue box's auto-play toggle, or the Continue
    # hint that full-screen narration cards carry.
    _CHROME = re.compile(r"^[•\s]*(auto|continue)\s*$", re.I)
    # Everything the dialogue box draws for itself, trusted or not. Used to
    # rule OUT a screen, so it includes Confirm, which is not evidence of
    # story on its own.
    _BOX_CHROME = re.compile(r"^[•\s]*(auto|continue|confirm)\s*$", re.I)

    # Button hints, bottom-right. Every Genshin screen draws a hint cluster
    # there and WHAT IT SAYS is what separates a menu from a story frame:
    # dialogue shows Auto/Confirm and narration cards Continue, while the
    # crafting, shop and inventory screens show their own verbs ("Convert",
    # "Leave", "Item Details"). Nothing else about those screens rules them
    # out — the Convert screen's "Conversion Material" banner sits dead in
    # the plate band (cx=0.47, cy=0.27) and the item grid below it reads as
    # dialogue rows ("Shadow of… Dragon Lo… 9/1"), so a menu is one cast
    # name away from being spoken aloud. The UID shares the strip and must
    # not count as a hint, hence the letters-only word test.
    HINT_STRIP = {"x": (0.70, 1.00), "y": (0.00, 0.10)}
    _HINT_WORD = re.compile(r"^[A-Za-z][A-Za-z' ]{2,}$")

    def is_menu(self, blocks):
        """True if the hint strip advertises a menu's own actions.

        Deliberately one-sided: a frame that shows story chrome is never a
        menu no matter what else is down there, so the cost of a stray read
        in the strip is a menu that stays readable, not a line that goes
        unread.
        """
        other = False
        for b in self.confident(blocks):
            if not in_region(b, self.HINT_STRIP):
                continue
            text = b["text"].strip(" •✕×○()[]{}")
            if self._BOX_CHROME.match(text):
                return False
            other = other or bool(self._HINT_WORD.match(text))
        return other

    def inventory_detail(self, blocks):
        """Selected item and visible description on the Quest or Gadget tab."""
        # The grid itself mostly OCRs as quantities. Shots 387–388 put the
        # detail card at x=.714–.717, title cy=.853 and type cy=.813.
        # Require agreement with the active tab before trusting the title.
        conf = self.confident(blocks)
        tabs = [b["text"].strip().lower() for b in conf
                if .08 <= b["x"] <= .12 and .91 <= b["y"] + b["h"] / 2 <= .95]
        if len(tabs) != 1 or tabs[0] not in ("quest", "gadget"):
            return None
        if not any(.74 <= b["x"] <= .85 and .91 <= b["y"] + b["h"] / 2 <= .95
                   and re.search(r"inventory\s*capacity", b["text"], re.I) for b in conf):
            return None
        # A readable article leaves the inventory legible behind it, but
        # replaces Leave with Return and draws a new heading over the grid.
        hints = [b["text"] for b in conf if in_region(b, self.HINT_STRIP)]
        if (not any(self._is_hint(t, ("leave",)) for t in hints)
                or any(self._is_hint(t, ("return",)) for t in hints)
                or any(in_region(b, self.READABLE_TITLE) for b in conf)):
            return None

        card = [b for b in blocks if b["confidence"] >= self.READABLE_MIN_CONF
                and .703 <= b["x"] and b["x"] + b["w"] <= .95]
        # rec_20260809_080614 has an R3 glyph on the title row at x=.923.
        names = [b for b in card if b["x"] < .91 and .835 <= b["y"] + b["h"] / 2 <= .875]
        if (len(names) != 1 or names[0]["x"] > .73
                or names[0]["confidence"] < self.MIN_CONF
                or not self._WORD.search(names[0]["text"])):
            return None
        kinds = [b["text"].strip().lower() for b in card
                 if b["x"] <= .73 and .795 <= b["y"] + b["h"] / 2 < .83]
        # Re-reading shot 387 at thumbnail size joins the tail of the Q.
        expected = ("quest item", "ouest item") if tabs[0] == "quest" else ("gadget",)
        if len(kinds) != 1 or kinds[0] not in expected:
            return None

        # Stars sit at cy=.68. Descriptions start at .615, with a .023
        # pitch and .044 paragraph gaps. The separate Gameplay Tutorial
        # action shares the last body row's position on the Gadget tab.
        lines = []
        previous = .64
        body = [b for b in card if .12 <= b["y"] + b["h"] / 2 <= .64]
        for row in self._reading_rows(body):
            cy = row[0]["y"] + row[0]["h"] / 2
            if row[0]["x"] > .73 or previous - cy > .06:
                break
            line = " ".join(b["text"].strip() for b in row)
            if line.lower() == "gameplay tutorial":
                break
            lines.append(line)
            previous = cy
        return names[0]["text"].lstrip("> ").strip(), " ".join(lines)

    def interaction_prompt(self, blocks):
        """Return nearby actions or names in screen order, without button icons."""
        # Chat at bottom left separates the world HUD from similar lists on
        # the map. Vision sometimes joins its controller glyph to the word.
        if not any(b["x"] < .12 and b["y"] < .09
                   and re.search(r"\bchat\b", b["text"], re.I) for b in blocks):
            return ""

        # rec_20260809_143259 starts with two NPCs at cy .525 and .471,
        # then one at .499. Open and the key prompts in the Aug 12 shots
        # center at .497-.499. The glyphs can pull x from .631 to .575.
        rows = []
        for b in blocks:
            cy = b["y"] + b["h"] / 2
            if not (.565 <= b["x"] <= .64 and .022 <= b["h"] <= .041):
                continue
            label = re.sub(r"^[^A-Za-z0-9]+", "", b["text"]).strip()
            if b["x"] < .60:
                label = re.sub(r"^[QFO0]\s+", "", label)
            if not re.search(r"[A-Za-z]{2}", label):
                continue
            rows.append((cy, label))

        # A single offset label can be a floating reward or nameplate.
        # Require the pair when nothing sits on the center line.
        single = [label for cy, label in rows if .489 <= cy <= .506]
        if len(single) == 1:
            return single[0]
        upper = [label for cy, label in rows if .515 <= cy <= .535]
        lower = [label for cy, label in rows if .461 <= cy <= .481]
        if len(upper) == len(lower) == 1:
            return upper[0] + ". " + lower[0]
        return ""

    def tracked_objective(self, blocks):
        """Return the objective, preceded by a separate title line if expanded."""
        # Shots 306, 413 and 431 show a large title and a navigation hint.
        # The compact tracker puts the objective where the title was, with
        # distance or area status below it (434–439). All rows start at
        # x=.069–.073, first centers at y=.762–.767, row pitch .015–.030.
        # On 480p replays the diamond joins the first row at x=.054.
        # Require the footer too. Achievement names occupy this same band.
        rows = sorted(((b["y"] + b["h"] / 2, b["text"].lstrip("•*→> ◆◇").strip())
                       for b in self.confident(blocks)
                       if .052 <= b["x"] <= .08 and b["x"] + b["w"] < .39
                       and .65 <= b["y"] + b["h"] / 2 <= .78), reverse=True)
        if not rows or rows[0][0] < .752:
            return ""
        lines = []
        for i, (cy, text) in enumerate(rows):
            if i and not .009 <= rows[i-1][0] - cy <= .038:
                break
            key = re.sub(r"\s+", "", text.lower())
            if key.endswith("presstonavigate"):
                if len(lines) >= 2:
                    return lines[0] + "\n" + " ".join(lines[1:])
                break
            if key in {"questareareached", "locatedonanotherlevel"} or re.fullmatch(
                    r"[↑↓↗↘▲▼•]?[0-9][0-9,.]*k?m", key):
                return " ".join(lines)
            if not re.search(r"[a-z]{2}", key):
                break
            lines.append(text)
        return ""

    # --- Readable articles ---------------------------------------------
    # The reading panel ("Investigative Report: Bakunawa"): a gold title
    # centered under an ornate rule, prose in a fixed column below it, and
    # a 'Return' hint. Measured off two 1080p captures — one opened from the
    # world, one from the inventory: title cx=0.499/0.500 cy=0.924/0.925;
    # body rows all share a left edge at x=0.264-0.267 at a pitch of 0.033;
    # 'Return' cx=0.915; UID cy=0.014. The panel is the SAME either way,
    # which is why the column, not the screen around it, is what identifies
    # it.
    #
    # Opened from the inventory the article is an OVERLAY: the bag screen
    # stays on behind it and OCRs right through — 'Quest', 'Inventory
    # capacity 1185/2300', item counts, the item's own name and description
    # panel on the right. An earlier rule here demanded nothing be on screen
    # but the panel, which is true of the world-opened article and false of
    # this one, so the inventory-opened article went unread except on the
    # occasional frame where OCR happened to miss the dimmed chrome. What
    # holds in both is the COLUMN: several rows of prose sharing one left
    # edge, under a centered title. Nothing else in Genshin's UI is shaped
    # like that.
    #
    # This is NOT Star Rail's Quick Read layout — different bands, different
    # chrome — but it is the same KIND of screen, so it hooks in through
    # classify_quickread and gets the same incremental reading, scroll
    # tolerance and panel-close handling.
    READABLE_TITLE = {"x": (0.40, 0.60), "y": (0.90, 0.96)}
    # The article SCROLLS between the two ornate rules, and the rules are
    # where it is clipped. Measured off the same frame by scanning row
    # brightness across the column: the upper rule is a single bright line
    # at cy=0.896, the lower at cy=0.052 — well BELOW the Return hint
    # (cy=0.076), which floats inside the panel out at cx=0.915. So the
    # body band is the full span between the rules; anything narrower
    # silently swallows rows once the article is scrolled, which is the one
    # failure this screen cannot afford (a dropped row is never read again,
    # unlike a deferred one).
    READABLE_BODY = {"x": (0.20, 0.80), "y": (0.052, 0.896)}
    READABLE_RULE_Y = (0.052, 0.896)
    # A row sliding under a rule is drawn in half, and half a row OCRs as
    # garbage or as a fragment that dedupe cannot match against the whole
    # row it becomes — so it would be read, then read again complete. Defer
    # any row whose box reaches within this of a rule. Unscrolled, the
    # nearest row clears the upper rule by 0.023 (0.873 against 0.896) and
    # the article's own padding is a full row pitch (0.033), so a row this
    # close to a rule is one being scrolled past, not one at rest.
    READABLE_CLIP_MARGIN = 0.004
    # The column's left edge, and the whole of what identifies this screen.
    # Measured at x=0.264-0.267 across both captures; the tolerance is for
    # OCR's own left-edge jitter, not for a different column somewhere else.
    READABLE_LEFT_EDGE = (0.24, 0.30)
    # That edge is a FULL-WIDTH article's. The panel centers its text block
    # on the widest line, so a page of short lines — a poem — starts its
    # column further right: rec_20261225_173355 has eight rows on a left
    # edge of x=0.323-0.327, the widest 0.349 across, and a fixed edge read
    # none of them. For such a page the edge is found rather than assumed:
    # the left edge most rows share, anywhere from the article edge in to
    # INSET_MAX. Rows on it agree to 0.004 in that capture; TOL is twice
    # that either side.
    READABLE_INSET_MAX = 0.45
    READABLE_EDGE_TOL = 0.010
    # What stands in for the fixed edge is the block's SYMMETRY: a block
    # centered on its widest line never reaches past its own left edge
    # mirrored about the panel's center (measured: edge 0.327, widest row
    # ends at 0.676 against a mirror of 0.673). Rows that overrun it are a
    # list on some other screen. Checked against the right end only, so a
    # scrolled page whose widest line is off screen still reads.
    READABLE_MIRROR_TOL = 0.02
    # Rows on that edge before this is an article. One or two lines sharing
    # a left margin is just a menu; several rows of prose is a page. This
    # replaces the "nothing else on screen" rule, so it carries the weight
    # that rule used to — measured against 1030 frames of both games,
    # including 546 of the inventory screen this panel overlays.
    READABLE_MIN_ROWS = 3
    # Row pitch, measured at 0.033 across both captures. Blocks whose
    # centers are within ROW_TOL of each other are fragments of one drawn
    # row: real fragments agree to ~0.001, while the nearest text that is
    # NOT part of the row (the item panel beside the column) sits 0.018
    # away. Comfortably between the two.
    READABLE_LINE_H = 0.033
    READABLE_ROW_TOL = 0.010
    # Stylized proper nouns read weakly even here: "Tenochtzitoc." came
    # back at 0.50 on both frames of the capture while every other row
    # scored 1.00, and at the 0.8 floor the word was dropped SILENTLY from
    # the middle of a sentence. The column is as tightly constrained as the
    # nameplate slot, so it takes the same floor the plate does.
    READABLE_MIN_CONF = 0.3
    _WORD = re.compile(r"[A-Za-z]+")

    # The word in the panel's exit hint. Books and inventory articles say
    # Return; the world-object newspaper (Snezhnaya Vestnik,
    # rec_20260812_201648) draws the same column, same title slot, same
    # rules — but its hint says Leave (measured x=0.903 cy=0.076, the
    # exact slot Return occupies). One word is not enough to carry
    # detection either way: the title, the ≥3 prose rows on the column
    # edge and the digit guards do that; this list only names the exits.
    READABLE_HINT_WORDS = ("return", "leave")

    def _is_return_hint(self, text):
        """True if this block is the panel's Return/Leave hint.

        The button glyph beside it is not always a separate block: on the
        inventory-opened article Vision returned 'Return e', the ◯ read as
        a letter and merged into the word. The same thing happens all over
        this pipeline ('R Scroll', 'O Back', '5 Quick Read'), so match on
        the WORDS: an exit word must be there, and anything else in the
        block has to be single-glyph noise. 'Return to Title' and the like
        are still rejected.
        """
        return self._is_hint(text, self.READABLE_HINT_WORDS)

    def _is_hint(self, text, hint_words):
        """One of `hint_words`, plus nothing but single-glyph noise."""
        words = self._WORD.findall(text)
        return (any(w.lower() in hint_words for w in words)
                and all(len(w) <= 1 for w in words
                        if w.lower() not in hint_words))

    def _readable_unclipped(self, block):
        """True if this row is drawn WHOLE — clear of both scroll rules."""
        lo, hi = self.READABLE_RULE_Y
        m = self.READABLE_CLIP_MARGIN
        return block["y"] >= lo + m and block["y"] + block["h"] <= hi - m

    def classify_quickread(self, blocks):
        """Detect a readable article and return its title and body rows in
        reading order, or None.

        Articles scroll. Rows are returned per row rather than as one string
        so live.py can read the newly revealed ones and skip what it has
        already spoken, and a row still half-hidden behind a scroll rule is
        left out until it is drawn whole.

        The title comes back with a period appended when it has no sentence
        punctuation of its own, so it is spoken as a heading rather than
        running into the first line ("Investigative Report: Bakunawa. A
        gigantic beast that…").
        """
        if "quickread" not in self.SCREENS:
            return None
        conf = self.confident(blocks)
        if not any(self._is_return_hint(b["text"])
                   and in_region(b, self.HINT_STRIP) for b in conf):
            return None
        pool = [b for b in blocks
                if b["confidence"] >= self.READABLE_MIN_CONF
                and b["text"].strip() not in self.IGNORE]
        title = [b for b in pool if in_region(b, self.READABLE_TITLE)]
        if not title:
            return None
        # Rows of the COLUMN, and only those. Keep a row only when its
        # leftmost block starts on the column's edge — that is what leaves
        # the inventory behind the overlay out of the read: its item counts
        # sit left of the column and the item's name and description panel
        # to the right of it, so neither can start a row here.
        #
        # Rows are clustered by their own baselines rather than quantized
        # onto a grid. A grid put "ash itself." (cy=0.796) and the item
        # panel's "Quest Item" (cy=0.814) in one bucket — 0.018 apart, half
        # a row pitch, but either side of a bucket edge — and the panel text
        # rode into the read on the article row's ticket.
        band = [b for b in pool
                if in_region(b, self.READABLE_BODY)
                and self._readable_unclipped(b)]
        body, n_rows = self._column(band, self.READABLE_LEFT_EDGE)
        if n_rows < self.READABLE_MIN_ROWS:
            body, n_rows = self._inset_column(band, blocks)
        if n_rows < self.READABLE_MIN_ROWS or not self._is_prose(body):
            return None
        return [self._heading(title)] + [b["text"] for b in body]

    def _inset_column(self, band, blocks):
        """(blocks, row count) of a centered block of short lines: the rows
        sharing the most common left edge right of the article column, if
        they stay inside the block that edge implies.

        A page opened mid-conversation has the dimmed dialogue box behind
        it, and that OCRs at full confidence: a centered line can land its
        left edge on the block's by accident (0.320 against 0.325 in the
        capture). The dialogue path names those blocks itself — a plate
        with a line under it — so they are taken out before the edge is
        looked for. A full-width article never gets here, and its hint
        strip makes classify() see a menu anyway."""
        state = self.classify(blocks)
        if state["speaker"] and state["dialogue"]:
            behind = {id(b) for b in state["boxes"]}
            band = [b for b in band if id(b) not in behind]
        lo, hi = self.READABLE_LEFT_EDGE[1], self.READABLE_INSET_MAX
        tol = self.READABLE_EDGE_TOL
        lefts = [row[0]["x"] for row in self._reading_rows(band)
                 if lo < row[0]["x"] <= hi]
        if not lefts:
            return [], 0
        edge = max(lefts, key=lambda x: sum(abs(x - o) <= tol for o in lefts))
        body, n_rows = self._column(band, (edge - tol, edge + tol))
        reach = 1.0 - edge + self.READABLE_MIRROR_TOL
        if any(b["x"] + b["w"] > reach for b in body):
            return [], 0
        return body, n_rows

    def _column(self, band, left_edge):
        """(blocks, row count) of the rows in `band` that START on a column
        edge, in reading order. Shared by the readable article and the
        trial-guide panel: both are a prose column that other text sits
        beside, and the left edge is what keeps that text out."""
        body, n_rows = [], 0
        for row in self._reading_rows(band):
            if left_edge[0] <= row[0]["x"] <= left_edge[1]:
                body.extend(row)
                n_rows += 1
        return body, n_rows

    def _reading_rows(self, band):
        band = sorted(band, key=lambda b: -(b["y"] + b["h"] / 2))
        rows, cur, top = [], [], None
        for b in band:
            cy = b["y"] + b["h"] / 2
            if top is None or top - cy > self.READABLE_ROW_TOL:
                cur = []
                rows.append(cur)
                top = cy
            cur.append(b)
        for row in rows:
            yield sorted(row, key=lambda b: b["x"])

    def _is_prose(self, body):
        """Prose, not a stat block: the same guards the narration cards use."""
        text = " ".join(b["text"] for b in body).strip()
        return (len(text) >= self.NARRATION_MIN_CHARS
                and len(text.split()) >= self.NARRATION_MIN_WORDS
                and sum(c.isdigit() for c in text)
                <= self.NARRATION_MAX_DIGIT_RATIO * len(text))

    @staticmethod
    def _heading(title):
        """A title spoken as a heading rather than running into the first
        line: a period appended when it carries no punctuation of its own."""
        title = sorted(title, key=lambda b: (-(b["y"] + b["h"] / 2), b["x"]))
        head = split_camel(" ".join(b["text"] for b in title).strip())
        if head and head[-1] not in ".!?…:;,":
            head += "."
        return head

    # --- Trial guide ----------------------------------------------------
    # The paged guide a character trial opens with ("Character Summary",
    # "Elemental Skill: I"…, pager "1/5"): a band across the screen with a
    # looping clip on the left and a title over a prose column on the
    # right, the pager and a 'Close' button centered under it. Nothing but
    # the UID is in the hint strip, so is_menu stays out of it. Measured
    # off rec_20260925_122558 (1080p, 107 frames at 2 fps, all five pages):
    # title left edge x=0.5245-0.5247 cy 0.652-0.654; body rows share a
    # left edge at x=0.523-0.527, pitch 0.027-0.030; pager '2/5' cx=0.499
    # cy 0.284-0.287; '• Close' cx=0.501 cy 0.211-0.212.
    #
    # It reads through the incremental reader like an article, because the
    # long pages SCROLL — but it is paged, and pages repeat each other
    # ("Elemental Skill: I" / "II" / "III", each opening "When Vodyanitsa
    # uses her Elemental Skill…"), which the reader's fuzzy dedupe would
    # swallow as repeats. reader_page() gives it the pager, and live.py
    # dedupes within a page only.
    TUTORIAL_CLOSE = {"x": (0.44, 0.56), "y": (0.18, 0.24)}
    TUTORIAL_PAGER = {"x": (0.45, 0.55), "y": (0.26, 0.31)}
    _PAGER = re.compile(r"^(\d{1,2})\s*/\s*(\d{1,2})$")
    TUTORIAL_TITLE = {"x": (0.50, 0.90), "y": (0.635, 0.68)}
    TUTORIAL_LEFT_EDGE = (0.51, 0.54)
    # The prose viewport, from the ornate rule under the title (a bright
    # line at cy=0.628, pixel scan) down to where the text fades out. The
    # long page (4/5) draws its eleventh row half under that fade — box
    # bottom y=0.3359, h=0.016 against 0.021-0.028 for whole rows, read as
    # "characters in the nartv." on 7 of 8 frames — so it is deferred until
    # a scroll brings it up whole, like an article row under its rule. The
    # lowest WHOLE row measured bottoms at y=0.3590; 0.347 is the midpoint.
    # The top bound is the rule itself: the highest row's box tops out at
    # 0.609, and a row reaching past 0.620 is being scrolled under it (not
    # observed — the capture never scrolls — so this is the rule's position
    # less the row's own clearance, not a measured scroll).
    TUTORIAL_BODY = {"x": (0.50, 0.90), "y": (0.30, 0.628)}
    TUTORIAL_CLIP = (0.347, 0.620)

    def _tutorial_pager(self, conf):
        """The pager text ('2/5') if the guide's own chrome is on screen:
        the pager AND the Close button under it. Neither alone — 'Close' is
        an ordinary button, and a lone 'N/M' is a stack count."""
        if not any(in_region(b, self.TUTORIAL_CLOSE)
                   and self._is_hint(b["text"], ("close",)) for b in conf):
            return None
        for b in conf:
            m = self._PAGER.match(b["text"].strip())
            if m and in_region(b, self.TUTORIAL_PAGER) \
                    and 1 <= int(m.group(1)) <= int(m.group(2)):
                return f"{int(m.group(1))}/{int(m.group(2))}"
        return None

    # rec_20261219_184545: the illustration's caption starts at cy=.273,
    # then .248 and .216. Dialogue shares Confirm but its prose starts
    # below .20. Test whole rows so a split caption still centers and a
    # short last word survives even when it looks like a nameplate.
    FIELD_CONFIRM = {"x": (0.85, 0.96), "y": (0.05, 0.10)}
    FIELD_CAPTION = {"x": (0.21, 0.79), "y": (0.15, 0.29)}
    FIELD_FIRST = {"x": (0.48, 0.52), "y": (0.26, 0.29)}
    FIELD_ROW = {"x": (0.48, 0.52), "y": (0.15, 0.29)}

    def _field_tutorial(self, conf):
        if not any(in_region(b, self.FIELD_CONFIRM)
                   and self._is_hint(b["text"], ("confirm",)) for b in conf):
            return None
        if any(b["y"] < 0.10 and self._CHROME.match(b["text"].strip())
               for b in conf):
            return None
        band = [b for b in conf if in_region(b, self.FIELD_CAPTION)]
        rows = [_bounds(row) for row in self._reading_rows(band)]
        if not rows or not in_region(rows[0], self.FIELD_FIRST):
            return None
        if any(not in_region(b, self.FIELD_ROW) for b in rows[1:]):
            return None
        # Measured pitch .025–.032. A gap of a row could join a
        # centered label to the dialogue beneath it.
        centers = [b["y"] + b["h"] / 2 for b in rows]
        if any(a - b > 0.04 for a, b in zip(centers, centers[1:])):
            return None
        if not self._is_prose(rows):
            return None
        return [" ".join(b["text"].strip() for b in rows)]

    # Note card: a clue pinned up over the dimmed notebook, one centered
    # line of the Traveler's thoughts under it, 'Continue' in the corner.
    # Measured off rec_20261227_171431 (1080p, 11 frames at 2 fps, all
    # agreeing to 0.002): caption cx=0.5007 cy=0.3088 h=0.0233; 'Continue'
    # cx=0.9208 cy=0.0762; the card's lower edge at y=0.396 (pixel row 652).
    #
    # Nothing read it. The caption sits above the plate band (0.204-0.28),
    # so classify() has no line; and the narration fallback demands an
    # otherwise empty screen, which the notebook behind the card is not —
    # dimmed, its heading still came back at confidence 1.0 (cx=0.302
    # cy=0.7545). That heading is also why this is not left to the
    # narration reader with a wider band: on a page whose heading sat
    # 0.005 lower it would have been spoken as the caption's first word.
    #
    # So only CENTERED rows are looked at. The notebook is everywhere
    # behind the card, slot included, and its text is on the pages either
    # side of the spine, not on it.
    NOTE_CONTINUE = {"x": (0.86, 0.96), "y": (0.05, 0.10)}
    # From the dialogue rows' ceiling up to the card's lower edge. A
    # narration card shows the same Continue hint; its text is centered on
    # the screen (cy=0.512), and one long enough to reach down here has a
    # row above the caption's too — the band is 0.065 taller than the first
    # row's slot against a narration pitch of 0.045 — so the topmost row
    # falls outside NOTE_FIRST and the frame is refused.
    NOTE_CAPTION = {"x": (0.21, 0.79), "y": (0.20, 0.39)}
    NOTE_ROW = {"x": (0.48, 0.52), "y": (0.20, 0.39)}
    NOTE_FIRST = {"x": (0.48, 0.52), "y": (0.295, 0.325)}
    # Caption rows measure 0.0233, narration rows 0.045. Midpoint.
    NOTE_MAX_H = 0.034
    # The capture's caption fits one row, so a wrapped one is unmeasured:
    # following rows are taken at the field tutorial's pitch (0.025-0.032)
    # rather than left behind as the second half of a sentence.
    NOTE_MAX_PITCH = 0.04
    # A thought can be short ("What is this thing?"), so not _is_prose's
    # 40 characters — but more than a label.
    NOTE_MIN_CHARS = 12
    NOTE_MIN_WORDS = 3

    def _note_card(self, conf):
        if not any(in_region(b, self.NOTE_CONTINUE)
                   and self._is_hint(b["text"], ("continue",)) for b in conf):
            return None
        # a dialogue box draws Auto beside its hint; a card never does
        if any(b["y"] < 0.10 and self._is_hint(b["text"], ("auto",))
               for b in conf):
            return None
        band = [b for b in conf if in_region(b, self.NOTE_CAPTION)]
        rows = [r for r in map(_bounds, self._reading_rows(band))
                if in_region(r, self.NOTE_ROW)]
        if (not rows or not in_region(rows[0], self.NOTE_FIRST)
                or rows[0]["h"] > self.NOTE_MAX_H):
            return None
        centers = [b["y"] + b["h"] / 2 for b in rows]
        if any(a - b > self.NOTE_MAX_PITCH
               for a, b in zip(centers, centers[1:])):
            return None
        text = " ".join(b["text"].strip() for b in rows)
        if (len(text) < self.NOTE_MIN_CHARS
                or len(text.split()) < self.NOTE_MIN_WORDS
                or sum(c.isdigit() for c in text)
                > self.NARRATION_MAX_DIGIT_RATIO * len(text)):
            return None
        return [text]

    def classify_infoscreen(self, blocks):
        """Read a trial guide, or the caption under a field tutorial or a
        note card."""
        if "infoscreen" not in self.SCREENS:
            return None
        conf = self.confident(blocks)
        if self._tutorial_pager(conf) is None:
            return self._field_tutorial(conf) or self._note_card(conf)
        pool = [b for b in blocks
                if b["confidence"] >= self.READABLE_MIN_CONF
                and b["text"].strip() not in self.IGNORE]
        title = [b for b in pool
                 if in_region(b, self.TUTORIAL_TITLE)
                 and self.TUTORIAL_LEFT_EDGE[0] <= b["x"]
                 <= self.TUTORIAL_LEFT_EDGE[1]]
        if not title:
            return None
        lo, hi = self.TUTORIAL_CLIP
        band = [b for b in pool if in_region(b, self.TUTORIAL_BODY)
                and b["y"] >= lo and b["y"] + b["h"] <= hi]
        body, n_rows = self._column(band, self.TUTORIAL_LEFT_EDGE)
        if not n_rows or not self._is_prose(body):
            return None
        return [self._heading(title)] + [b["text"] for b in body]

    def reader_page(self, blocks):
        return self._tutorial_pager(self.confident(blocks))

    def _uid_corner(self, blocks):
        return any(self._UID.search(b["text"])
                   and b["y"] < 0.10 and b["x"] + b["w"] / 2 > 0.70
                   for b in self.confident(blocks))

    def classify_cryo_dragon(self, blocks, box):
        """Read only the words framed by the blue particle effect.

        The box supplies the speaker. The bottom instance in
        rec_20261227_214705 has Continue, but the timed ones can turn
        up anywhere over the HUD with no button or nameplate at all.
        """
        if not box:
            return None
        (left, right), (low, high) = box["x"], box["y"]
        # The lettering spans x=.435–.565 between broken strokes that
        # start as far in as .433. Allow one gap at the ends, but keep
        # the smaller ornament strokes above and below the text out.
        inside = [b for b in self.speakable(blocks)
                  if left - .016 <= b["x"] and b["x"] + b["w"] <= right + .016
                  and low + .02 <= b["y"] + b["h"] / 2 <= high - .02
                  and b["h"] < self.FUSED_ROW_H]
        rows = self._dialogue_rows(inside)
        if not rows:
            return None
        extent = _bounds(rows)
        # The two engines put the text center 0.003–0.006 below the
        # frame's. Test the whole line so OCR can split a row or wrap it.
        if (abs(extent["x"] + extent["w"] / 2 - (left + right) / 2) > .025
                or abs(extent["y"] + extent["h"] / 2 - (low + high) / 2) > .015
                or not any(c.isalpha() for c in extent["text"])):
            return None
        return {"speaker": "Cryo Dragon", "choices": [], "boxes": rows,
                "dialogue": " ".join(b["text"].strip() for b in rows),
                "conf": extent["confidence"]}

    # Keep the hint strip, speaker plate, wrapped rows, HP bar and UID in view.
    COMBAT_ROI = {"x": (0., 1.), "y": (0., .32)}

    def combat_hud(self, blocks):
        """A centered HP fraction below the dialogue band, away from UI counters."""
        return (any(.38 <= b["x"] + b["w"] / 2 <= .62
                    and .045 <= b["y"] + b["h"] / 2 < self.DIALOGUE_MIN_Y
                    and re.fullmatch(r"\d[\d,]{0,7}\s*/\s*\d[\d,]{2,7}", b["text"].strip())
                    for b in self.confident(blocks))
                and not self.is_menu(blocks) and not self.choice_blocks(blocks)
                and not any(b["y"] < .10 and b["x"] > .65
                            and self._BOX_CHROME.match(b["text"].strip())
                            for b in self.confident(blocks)))

    def combat_line(self, blocks, name, text, *, drawn=False):
        """Demand the actual plate, even when regular OCR can infer a speaker.

        A plate nobody could read (`???`) has no text to demand. `drawn`
        is the caller's word that its gold ink is on this frame — the
        pixel test behind world_plate_slot — and stands in for the match."""
        if (not text.endswith((".", "!", "?")) or text.endswith("..")
                or not 2 <= len(text) <= 100 or not any(c.isalpha() for c in text)
                or not self.combat_hud(blocks)):
            return False
        if not name:
            return drawn
        return any(b["text"].strip() == name and b["confidence"] >= .90
                   and self.PLATE_Y[0] <= b["y"] + b["h"] / 2 <= self.PLATE_Y[1]
                   and self.LEFT_PLATE_X[0] <= b["x"] + b["w"] / 2 <= self.PLATE_X[1]
                   and b["w"] <= self.PLATE_MAX_W for b in blocks)

    def trusts_dialogue(self, blocks):
        """Genshin has no Continue hint on the dialogue box. The auto-play
        toggle is the equivalent signal — drawn as part of the box, absent
        from menus and info popups — and narration cards show Continue.
        'Confirm' is deliberately NOT accepted: unlike Star Rail, Genshin
        shows it during ordinary dialogue, so it separates nothing.
        """
        if self.is_menu(blocks):
            return False
        if any(self._CHROME.match(b["text"].strip())
               and b["y"] < 0.10 and b["x"] + b["w"] / 2 > 0.70
               for b in self.confident(blocks)):
            return True
        # A pending choice HIDES the auto-play toggle — measured across both
        # prompts in the capture, neither frame carried an Auto or a
        # Confirm. Without this, a line whose speaker isn't cast yet is
        # skipped for want of chrome at exactly the moment the game is
        # asking the player something. The nameplate is required with it:
        # the teleport map lists waypoints in the same column, and has none.
        return bool(self.choice_blocks(blocks)) and self.find_plate(blocks) is not None

    def world_plate_slot(self, blocks, state):
        """The region a world-dialogue nameplate occupies over this
        frame's line, or None if the frame is not a world line.

        Not a trust decision — the caller still has to find plate ink in
        the region (tools/plate_ink.py). This is the half that can be
        said from the blocks: a row of words at world height, centered or
        still being typed toward it, with the plate (if one was read at
        all) at the world rise above it."""
        if not state.get("dialogue") or self.is_menu(blocks):
            return None
        # A damage number is drawn in plate-like orange and floats through
        # the dialogue band; "112" was read as a line with its neighbours
        # in the slot above it (shot #8, 2026-12-27 17:04). A line has
        # words.
        if sum(c.isalpha() for c in state["dialogue"]) < 3:
            return None
        plate = self.find_plate(blocks)
        rows = [b for b in state.get("boxes", ())
                if b is not plate and not in_region(b, self.CHOICES)]
        if not rows:
            return None
        top = _bounds(self._cluster_rows(rows)[0])
        cy = top["y"] + top["h"] / 2
        if not (self.WORLD_ROW_CY[0] <= cy <= self.WORLD_ROW_CY[1]
                and top["x"] < 0.5
                and top["x"] + top["w"] / 2 <= 0.5 + self.WORLD_ROW_MAX_DX):
            return None
        if state.get("speaker"):
            # a speaker classify() found some other way (the left-anchored
            # plate) is not this layout's
            if plate is None or not (
                    self.WORLD_PLATE_READ_RISE[0]
                    <= plate["y"] + plate["h"] / 2 - cy
                    <= self.WORLD_PLATE_READ_RISE[1]):
                return None
        return {"x": (0.5 - self.WORLD_PLATE_HALF_W,
                      0.5 + self.WORLD_PLATE_HALF_W),
                "y": (cy + self.WORLD_PLATE_RISE[0],
                      cy + self.WORLD_PLATE_RISE[1])}

    # Loading screens ("Elements", "Elemental Reaction"…): a centered
    # title with centered prose under it, low on an otherwise empty screen,
    # over the game's own art. Measured: title cy=0.185, body rows at 0.152
    # / 0.131 / 0.110, every one of them centered on cx=0.500.
    LOADING_BAND = {"x": (0.42, 0.58), "y": (0.08, 0.30)}
    # Below this is the permanent bottom strip — the UID, the element icon
    # row, button hints. It is on screen here in every context, so unlike
    # Star Rail it cannot be treated as evidence of anything.
    LOADING_STRIP_Y = 0.08

    def classify_loading(self, blocks):
        # A dialogue box has the SAME shape as a loading card once the
        # bottom strip is discounted — a short centered heading with
        # centered prose under it, in the same band — so geometry alone
        # cannot tell them apart, and a loose rule here does not merely
        # miss loading screens: it captures every line of dialogue and
        # narrates it, nameplate and all. Two independent signals separate
        # them: a dialogue box always draws its own chrome (Auto, Confirm),
        # and its nameplate sits above the plate floor, where a loading
        # title never does.
        conf = self.confident(blocks)
        if any(self._BOX_CHROME.match(b["text"].strip()) for b in conf):
            return None
        body = [b for b in conf
                if b["y"] + b["h"] / 2 >= self.LOADING_STRIP_Y]
        # a title plus at least one line of prose, and NOTHING else on
        # screen — any text outside the band means this is the world, a
        # menu, or a loading screen still fading in over one of those
        if len(body) < 2 or any(not in_region(b, self.LOADING_BAND)
                                for b in body):
            return None
        if max(b["y"] + b["h"] / 2 for b in body) >= self.PLATE_Y[0]:
            return None
        body.sort(key=lambda b: -(b["y"] + b["h"] / 2))
        title = body[0]["text"].strip()
        text = " ".join(b["text"] for b in body[1:]).strip()
        if (len(text) < self.NARRATION_MIN_CHARS
                or len(text.split()) < self.NARRATION_MIN_WORDS
                or sum(c.isdigit() for c in text)
                > self.NARRATION_MAX_DIGIT_RATIO * len(text)):
            return None
        return f"{split_camel(title)}. {text}"

    def is_system_screen(self, blocks):
        # Star Rail keys this on the build string it prints bottom-left on
        # loading and warning screens. Genshin prints no such string, and
        # its bottom-right UID is on screen everywhere, so nothing here
        # marks a screen as "system" — the loading layout is recognized on
        # its own shape instead, above.
        return False

    # Left-anchored dialogue (Snezhnaya 6.x): ordinary boxed dialogue —
    # Auto/Confirm chrome and all — but the whole box is left-aligned: the
    # nameplate sits at cx=0.223 (shots #32-#34, 2026-08-23 18:08) with
    # the rows under it left-aligned to the same edge (plate x 0.1797,
    # rows 0.1786-0.1797 — within 0.001). find_plate's centered band
    # can't take a plate there and comms owns 0.30-0.45, so the speaker
    # was lost and three Eye of Graeae lines read in the narrator's
    # voice. The x-band's ceiling is COMMS_PLATE_X's floor: a plate is
    # centered, comms, or left-anchored — never two of them.
    #
    # That ceiling holds only while the box has no chrome. The box is
    # CENTERED and its contents left-aligned (widest row cx 0.498 in shot
    # #32, 0.5007 in shot_20261227_154331), so the plate's cx is a function
    # of the line's width, not a constant: over a 0.4869-wide row it read
    # cx=0.3001, one ten-thousandth past this band, the comms path never
    # runs on a box with story chrome, and the second half of an Eye of
    # Graeae line went out in the narrator's voice after the first half
    # went out in hers (2026-12-27 15:42). With the box's own chrome on
    # screen the band therefore runs on to PLATE_X's floor, where
    # find_plate takes over for the shortest lines; the alignment test
    # below is what tells a plate from a stray label either way.
    LEFT_PLATE_X = (0.15, 0.30)
    # plate left edge relative to the rows': measured 0.0005-0.0011 across
    # the three shots; the same tolerance the comms alignment test uses,
    # for the same reason (stray world labels are not anchored to the box)
    LEFT_PLATE_ALIGN = (-0.02, 0.06)

    def _left_plate(self, blocks, dialogue_rows):
        """The left-anchored layout's nameplate, or None.

        Same evidence chain as the comms plate: exactly one plate-shaped
        block in the plate band's left reach, anchored to the left edge of
        the dialogue rows below it. The plate band itself does the rest —
        dialogue rows were never seen above cy 0.194, and the chat panel
        and reading screens are classified before this can run."""
        if not dialogue_rows:
            return None
        pool = [b for b in blocks if b["confidence"] >= self.PLATE_MIN_CONF
                and b["text"].strip() not in self.IGNORE]
        ceiling = (self.PLATE_X[0] if self.trusts_dialogue(blocks)
                   else self.LEFT_PLATE_X[1])
        plates = [b for b in pool
                  if self.PLATE_Y[0] <= b["y"] + b["h"] / 2 <= self.PLATE_Y[1]
                  and self.LEFT_PLATE_X[0] <= b["x"] + b["w"] / 2
                  < ceiling and b["w"] <= self.PLATE_MAX_W]
        if len(plates) != 1:
            return None
        plate = plates[0]
        left = min(b["x"] for b in dialogue_rows)
        if not (self.LEFT_PLATE_ALIGN[0] <= plate["x"] - left
                <= self.LEFT_PLATE_ALIGN[1]):
            return None
        return plate

    def classify(self, blocks, _no_plate=False):
        if self.is_menu(blocks):
            return {"speaker": None, "dialogue": "", "choices": [],
                    "boxes": [], "conf": 1.0}
        state = super().classify(blocks, _no_plate)
        # No centered plate but a line on screen: check the left-anchored
        # layout before the line is surrendered to the narrator. The rows
        # to align against are the ones the line was built from — they are
        # in state["boxes"], less the choice blocks (which sit far right).
        if state["dialogue"] and not state["speaker"]:
            rows = [b for b in state["boxes"]
                    if b["x"] + b["w"] / 2 <= self.CHOICES["x"][0]]
            plate = self._left_plate(blocks, rows)
            if plate is not None:
                state["speaker"] = plate["text"].strip()
        # A choice prompt only exists alongside a speaker. The teleport map
        # lists its waypoints ("Sea of Bygone Eras", "Temple of Space"…) in
        # the same column at the same left edge, and reads as a three-option
        # prompt otherwise; it has no nameplate. A comms message is the one
        # frame with a speaker this rule can't see: its plate is
        # left-anchored, outside find_plate's centered band, so the reply
        # bubble floating beside the message (shots #1340-#1398, 2026-08-23)
        # was cleared here every frame and logged "ignored — no speaker" —
        # while the sender was plainly on screen. classify_comms IS the
        # speaker check for that layout, so it keeps the prompt alive; the
        # map still clears, having no plate of either shape.
        if state["choices"] and not state["speaker"] \
                and not self.classify_comms(blocks):
            state["choices"] = []
        return state

    # Comms message (Snezhnaya 6.x): a line delivered over the top of open
    # gameplay — the Eye of Graeae's "You have a new message…" — with the
    # nameplate anchored to the LEFT edge of its line instead of centered.
    # Measured off shot #127 (2026-08-12): plate "Eye of Gnaeae" cy=0.213
    # cx=0.401, left edge 0.361, conf 0.5 (the stylized font reads weakly,
    # same as the quoted plates PLATE_MIN_CONF exists for); line cy=0.169
    # cx=0.500, left edge 0.337, conf 1.0. The plate's cx sits well left of
    # PLATE_X's 0.45 floor, so find_plate never takes it, the line falls to
    # the plate-less fallback band, and the no-story-chrome gate drops it.
    # The x-band's 0.45 ceiling is PLATE_X's floor, so a plate is either
    # centered or comms, never both.
    COMMS_PLATE_X = (0.30, 0.45)
    # plate left edge relative to the line's: the plate text starts 0.023
    # right of the line (the sender icon isn't OCR'd); centered plates over
    # a full-width line start far further in.
    COMMS_ALIGN = (-0.02, 0.06)

    def classify_comms(self, blocks):
        """(speaker, line) for a comms message overlay, or None.

        There is no chrome to demand — the message floats over the live HUD
        — so the geometry itself is the trust signal: exactly one short
        plate-shaped block in the plate band, anchored to the left edge of
        the dialogue rows below it, and nothing else in the band. Boards
        and shop grids fill their bands with more than one block."""
        if self.is_menu(blocks):
            return None
        pool = [b for b in blocks if b["confidence"] >= self.PLATE_MIN_CONF
                and b["text"].strip() not in self.IGNORE]
        # The reply bubble is exempt from the nothing-else-in-the-band rule.
        # A comms message that expects an answer floats the player's reply
        # option to the right of the line, and its lower row lands in the
        # plate band: measured on shots #1340/#1343/#1390/#1398 (2026-08-23),
        # '"ritual" again and again.' sits at cy=0.263 cx=0.757 — inside the
        # band, and dead inside the CHOICES region, where every other frame
        # classifies it as the choice prompt it is. Counting it here vetoed
        # the sender plate (cy=0.231) and the line fell to the no-chrome gate
        # unread. The board/menu defense the rule exists for is untouched:
        # label columns sit left of the choice column (BOARD_FRAME's in-band
        # labels are at cx 0.42 and cy 0.217, outside CHOICES either way).
        band = [b for b in pool
                if self.PLATE_Y[0] <= b["y"] + b["h"] / 2 <= self.PLATE_Y[1]
                and not in_region(b, self.CHOICES)]
        plates = [b for b in band
                  if self.COMMS_PLATE_X[0] <= b["x"] + b["w"] / 2
                  < self.COMMS_PLATE_X[1] and b["w"] <= self.PLATE_MAX_W]
        # one plate, and the band holds NOTHING else: a second block in the
        # band is a board/menu label column, not a sender
        if len(plates) != 1 or len(band) != 1:
            return None
        plate = plates[0]
        dlg_top = plate["y"] - 0.004
        dlg_bot = max(plate["y"] - self.DIALOGUE_SPAN, self.DIALOGUE_MIN_Y)
        rows = [b for b in self.speakable(blocks)
                if dlg_bot <= b["y"] + b["h"] / 2 <= dlg_top
                and self.DIALOGUE_X[0] <= b["x"] + b["w"] / 2
                <= self.DIALOGUE_X[1]]
        if not rows:
            return None
        if not (self.COMMS_ALIGN[0]
                <= plate["x"] - min(b["x"] for b in rows)
                <= self.COMMS_ALIGN[1]):
            return None
        rows = [b for row in self._cluster_rows(rows) for b in row]
        text = " ".join(b["text"] for b in rows)
        return (plate["text"], text) if len(text) >= 12 else None

    # --- Chat panel (Snezhnaya 6.x "Messages" device) -------------------
    # A phone-style messaging UI: topic sidebar on the left (x 0.155-0.31),
    # conversation on the right. Sender bubbles hang left with a small
    # sender label above each ("Unknown Sender"), the player's replies hang
    # right with the player's name above them ("Ebby"). Left untreated the
    # sidebar topics fused into the messages and were skipped — or worse:
    # the 2026-08-23 17:56 session spoke one such fusion and auto-cast
    # "completely lost it." and "them to you later." as SPEAKERS (shots
    # #19-#29, the calibration frames for every number here).
    #
    # The screen marker is the device header top-left ("Messages from the
    # Eye of Graeae", cx=0.227 cy=0.941-0.943 across all shots) — required,
    # so ordinary menus that merely have a left column can't read as chat.
    _CHAT_MARKER = re.compile(r"^Messages\b", re.I)
    CHAT_MARKER_REGION = {"x": (0.10, 0.40), "y": (0.89, 0.97)}
    # Conversation title above the thread ("Unknown Signal", cx 0.610-0.612
    # cy 0.874-0.876). The x floor keeps out the sidebar's copy of the same
    # text (the selected topic, cx=0.212); the y floor keeps out the
    # highest sender label measured (cy=0.840, shot #29).
    CHAT_HEADER = {"x": (0.50, 0.80), "y": (0.845, 0.91)}
    # The message column, sidebar excluded (its widest text reaches
    # cx=0.235). Ceiling sits between the highest message row (cy=0.843,
    # shot #23) and the panel title (0.875); the floor clears the Return
    # hint (cy=0.076) and the UID.
    CHAT_BODY = {"x": (0.40, 0.85), "y": (0.10, 0.855)}
    # Sender labels vs message rows, by LEFT edge — the same 'only just'
    # separation Star Rail's panel has: labels land at x 0.4125-0.4177,
    # message rows at 0.4255-0.4333. Midpoint of the clear gap; re-measure
    # from shots/<id>.json before changing it.
    CHAT_SENDER_MAX_X = 0.4216
    # The player's bubbles hang right: their name label at x=0.782, replies
    # right-aligned around x=0.72. Everything left of this is the NPC
    # column (widest NPC row ends at x=0.4333 + its width, but its LEFT
    # edge never passes 0.434). A maximum-width player reply would wrap
    # back to x~=0.43 and misread as an NPC row — not seen in practice;
    # replies here are the short choice texts the player clicked.
    CHAT_PLAYER_MIN_X = 0.55
    # Defer the bottom message while its deepest row is still rising from
    # under the panel edge: settled bottom rows measure cy 0.170-0.172,
    # never lower, so anything under this is mid-scroll and will be read
    # whole a frame later. The Return hint (drawn once the conversation is
    # over) lifts the deferral the way Star Rail's "Conversation Over"
    # does: nothing can still be scrolling in.
    CHAT_CLIP_Y = 0.155

    def classify_chat(self, blocks):
        """[(sender, text), …] for the Messages chat panel, or None.

        Same contract as Star Rail's: complete visible messages top-down,
        the bottom one dropped while it hugs the clip edge. live.py owns
        settling, dedupe, scrolled-tail suppression and per-sender voices.

        Sender labels keep MIN_CONF even though the plate slot takes 0.3:
        a garbled label read ("Unl nowwnS1", conf 0.56, shot #23) accepted
        here becomes a garbage SPEAKER and is auto-cast; dropped, the
        messages under it inherit the previous NPC sender, which in every
        observed frame is the same one the garbled label was."""
        if "chat" not in self.SCREENS:
            return None
        conf = self.confident(blocks)
        if not any(self._CHAT_MARKER.match(b["text"].strip())
                   and in_region(b, self.CHAT_MARKER_REGION) for b in conf):
            return None
        hdr = [b for b in conf if in_region(b, self.CHAT_HEADER)]
        hdr.sort(key=lambda b: -(b["y"] + b["h"] / 2))
        header_name = hdr[0]["text"].strip() if hdr else None
        ended = any(self._is_return_hint(b["text"])
                    and in_region(b, self.HINT_STRIP) for b in conf)
        body = [b for b in conf if in_region(b, self.CHAT_BODY)]
        body.sort(key=lambda b: -(b["y"] + b["h"] / 2))
        # `sender` follows the bubble being built; `npc_sender` remembers
        # the last NPC label so NPC rows that follow a player bubble with
        # no label of their own (the label was garbled away) don't read in
        # the player's voice.
        msgs, buf, last_y = [], [], 1.0
        sender = npc_sender = None
        zone = "npc"

        def flush():
            if buf:
                msgs.append((sender or header_name, " ".join(buf), last_y))
                buf.clear()

        for b in body:
            cy = b["y"] + b["h"] / 2
            if b["x"] < self.CHAT_SENDER_MAX_X:      # NPC sender label
                flush()
                sender = npc_sender = b["text"].strip()
                zone = "npc"
            elif b["x"] >= self.CHAT_PLAYER_MIN_X:   # player bubble column
                # every player bubble carries the name label as its top row
                # (measured at conf 0.999 on every shot — white on the
                # avatar bubble, unlike the small grey NPC labels)
                if zone != "player" or (buf and last_y - cy > 2.2 * b["h"]):
                    flush()
                    sender = b["text"].strip()
                    zone = "player"
                else:
                    buf.append(b["text"])
            else:                                     # NPC message row
                if zone == "player":
                    flush()
                    sender = npc_sender
                    zone = "npc"
                elif buf and last_y - cy > 2.2 * b["h"]:
                    flush()
                buf.append(b["text"])
            last_y = cy
        flush()
        if msgs and msgs[-1][2] < self.CHAT_CLIP_Y and not ended:
            msgs = msgs[:-1]
        return [(s, t) for s, t, _ in msgs]

    def is_plate_subtitle(self, block, plate):
        # boxed layout only — see SUBTITLE_PLATE_MIN_CY
        if plate["y"] + plate["h"] / 2 < self.SUBTITLE_PLATE_MIN_CY:
            return False
        cx = block["x"] + block["w"] / 2
        pcx = plate["x"] + plate["w"] / 2
        return (block["h"] <= self.SUBTITLE_MAX_H
                and abs(cx - pcx) <= self.SUBTITLE_MAX_DX
                and 0 < plate["y"] - block["y"] <= self.SUBTITLE_MAX_DROP)

    def fingerprint(self, blocks):
        return 1.0 if self._uid_corner(blocks) else 0.0
