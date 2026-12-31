#!/usr/bin/env python3
"""HoyoVoice live loop v3 — VAD gate + web dashboard + sentiment delivery.

Run: .venv/bin/python live.py     (or ./hoyovoice.sh start)
Dashboard: http://127.0.0.1:8470
"""
import difflib
import functools
import io
import json
import os
import re
import queue
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from pathlib import Path

# Windows redirects stdout/stderr through cp1252 by default, and our log
# lines are full of '→' — reconfigure before anything prints or the first
# spoken line kills the process with UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent
# All mutable state (frames, PCM, casting, caches, TTS output) lives under
# STATE — normally the repo root. tools/replay.py points this somewhere
# disposable so replays can't touch real casting or dedupe state.
STATE = Path(os.environ.get("HOYOVOICE_STATE_DIR", str(ROOT)))
sys.path.insert(0, str(ROOT / "tools"))
from profiles import (ProfileSelector, narration_self_certain,  # noqa: E402
                      split_camel)
from adaptive_ocr import (AdaptiveOCR, BURST_FPS, NORMAL_FPS,  # noqa: E402
                          inspect_frame, read_dragon)
from change_gate import ChangeGate, MAX_SKIP_RUN  # noqa: E402
from combat_dialogue import REFRESH_AFTER, CombatDialogue  # noqa: E402
from dialogue_prediction import Prediction, Take  # noqa: E402
import timed_dialogue  # noqa: E402
from dialogue_render import DialogueRender  # noqa: E402
from anchors import AnchorPack, decode_half  # noqa: E402
from casting_filter import canonical_quotes, junk_speaker  # noqa: E402
from plate_ink import plate_drawn  # noqa: E402
from pronounce_names import NPC_GENDERS  # noqa: E402
from textmap import TextMap  # noqa: E402
from vad import CHUNK, BoundedVAD  # noqa: E402
from hud_reader import DESCRIPTION, FEATURES, ITEM, HudReader  # noqa: E402
from screen_reader import ScreenReader  # noqa: E402
import accessibility  # noqa: E402
import voicepack  # noqa: E402
from cast_list import Conflicts, combine_cast  # noqa: E402
import voice_design  # noqa: E402
from webui import VOICE_CATALOG, start_webui  # noqa: E402
from hv_platform import get_backend  # noqa: E402

backend = get_backend()

FRAME = STATE / "captures" / "live_frame.jpg"
# Continuous 48k stereo s16le stream (sox/CoreAudio on macOS, in-process
# WASAPI on Windows). Never route audio through ffmpeg on macOS — its
# AVFoundation input drops ~12% of samples.
AUDIO_PCM = STATE / "captures" / "game_audio_48k.pcm"
AUDIO_BYTES_PER_SEC = 48000 * 2 * 2   # 48k, stereo, s16
SHOTS = STATE / "captures" / "shots"
SHOTS_KEEP = 300
WAV = STATE / "tts_out" / "live.wav"
UNKNOWN_LOG = STATE / "unknown_speakers.log"
SPOKEN_CACHE = STATE / "captures" / "spoken_cache.json"
VOICES_PATH = STATE / "voices.json"
if not VOICES_PATH.exists():                      # first run: seed from example
    import shutil
    VOICES_PATH.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "voices.example.json", VOICES_PATH)
VOICES = json.loads(VOICES_PATH.read_text(encoding="utf-8"))


def save_voices(candidate=None):
    """Write voices.json, keeping settings added by hand since we loaded it.

    The app rewrites this file whenever casting changes — an auto-cast, a
    dashboard reassignment, an installed voice pack — from its in-memory
    copy, which is the file as it was at STARTUP. Editing it by hand during
    a session therefore lasted only until the next auto-cast, silently:
    settings.textmap and settings.player_name were added at 20:03 on
    2026-08-12, wiped by the session that had been running since 19:50, and
    the restart that was supposed to pick them up read a file that no
    longer had them.

    Re-reading first and keeping any settings key we do not have makes a
    hand edit survive. Only additions, and only under `settings`: a key the
    app knows about is the app's to write (the dashboard's device pickers
    and toggles live there too), and casting is rewritten wholesale by
    design.
    """
    try:
        on_disk = json.loads(
            VOICES_PATH.read_text(encoding="utf-8")).get("settings", {})
    except (OSError, ValueError):
        on_disk = {}
    candidate = VOICES if candidate is None else candidate
    settings = candidate.setdefault("settings", {})
    for k, v in on_disk.items():
        if k not in settings:
            settings[k] = v
    # Do not overwrite the only copy in place. A cast change is ordinary
    # mid-session work, so an interrupted write must leave the last good
    # configuration bootable rather than turn the next launch into a JSON
    # parse failure.
    tmp = VOICES_PATH.with_name(f".{VOICES_PATH.name}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(candidate, indent=2, ensure_ascii=False))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, VOICES_PATH)


# Installed voice packs (dashboard "Add voice file"). The canonical copy of
# every one lives here, so casting survives the original download being
# deleted, and a replay's throwaway STATE dir starts with none of them.
CUSTOM_VOICES = STATE / "voices_custom"
UPLOADS = STATE / "captures" / "uploads"

REC_DIR = {"path": Path(VOICES.get("settings", {}).get(
    "recordings_dir", str(STATE / "recordings"))).expanduser()}
CLIPS = STATE / "captures" / "rec_clips"    # temp TTS clips, cleaned after mux

# Devices BY NAME — indices can shift (index 0 once became the Mac webcam!)
# All three selectable from the dashboard; persisted in voices.json settings.
# "output" is where OUR speech goes: "" means whatever the OS default is, so
# a second set of speakers can take the reads without moving the whole system.
DEVICES = {
    "video": VOICES.get("settings", {}).get("video_device", "ShadowCast 3"),
    "audio": VOICES.get("settings", {}).get("audio_device", "ShadowCast 3"),
    "output": VOICES.get("settings", {}).get("output_device", ""),
}


list_devices = backend.list_devices


def _game_switched(p):
    print(f"[game] layout profile → {p.label}", flush=True)
    add_event(f"game detected: {p.label}", "always")


# Which game's screen layout to read. settings.game: "auto" (default),
# "hsr", "genshin" — see tools/profiles/. Auto starts on the default
# profile and switches only on chrome unique to another game.
game = ProfileSelector(VOICES.get("settings", {}).get("game", "auto"),
                       on_switch=_game_switched)

SAMPLE_FPS = NORMAL_FPS
STABLE_READS = 2
# OCR confidence thresholds for stabilization (classify() reports the
# weakest block that made the line; an engine without confidences reports
# a flat 0.90 — inside the neutral band below, where no rule fires).
# Measured on real captures: a
# settled line reads at 0.98+, a mid-fade / half-rendered one visibly lower.
CONF_TRUSTED = 0.97           # skip the sentence-streaming cushion read
CONF_SHAKY = 0.85             # earn one extra sighting before speaking
# Punctuation that ends a rendered line — used both to decide the typewriter
# has stopped and to find a streamable sentence boundary inside a line.
LINE_END = (".", "!", "?", "…", '"', "”", "’", ")")
# MID-LINE STREAMING: when the typewriter is still typing past a finished
# sentence, speak that sentence NOW instead of waiting out the whole line —
# the remainder arrives later as an extension. Guards: the head must be worth
# a separate utterance, and enough must be typed past the boundary to prove
# the line really is still growing (not just OCR dropping a final period).
STREAM_HEAD_MIN = 12          # normalized chars in the speakable prefix
STREAM_TAIL_MIN = 3           # chars visible past the sentence end
# consecutive frames where the detector loses an on-screen line before we
# give up on the candidate (~0.5s at 6fps). OCR misses are common on bright
# backgrounds; without this, a miss discards all accumulated stability.
MISS_TOLERANCE = 3
# how long a Quick Read / chat panel must stay undetected before we treat it
# as closed (drop the queue, stop reading). Scrolling briefly hides the
# hints the detector keys on, so a short count fires on ordinary scrolling.
READER_CLOSE_AFTER = 2.0
# How long a panel's settled rows wait for an unsettled row above them
# before they are read without it (see reader_release). A row caught mid
# fade-in or misread while the panel moves settles on the next frame or
# the one after — under a second at the slowest OCR measured (395 ms a
# frame with the synthesizer sharing the GPU). Past that it is something
# that will not settle, and it must not silence the rows under it.
READER_HOLD_MAX = 1.5
# A line is a repeat only against the line spoken IMMEDIATELY before it,
# and only when the same character said both. Anyone else speaking in
# between makes it a fresh line: characters really do say the same words
# again a moment later, and a 3-deep window swallowed those — the second
# "Let's go!" of a scene never got read. What the window is actually for is
# the line still on screen re-stabilizing after we spoke it, and one
# dialogue entry covers that completely — so a DIALOGUE line still clears
# the window before entering it (the maxlen-1 eviction it used to get for
# free). The extra room exists for choice reads, which append WITHOUT
# clearing: after one, the window must hold both the option texts (the
# game echoes the picked one as the next line) and the dialogue line still
# on screen. With one slot the option evicted that line, and its next OCR
# jitter variant ("Obviousk…", a mid-render "help us, bui") sailed past
# the exact-match fired key and an empty window and was spoken again —
# twice in the 2026-08-12 Snezhnaya sessions, right after choice reads.
DEDUP_WINDOW = 4
EXTENSION_MIN = 8             # shorter trailing scraps have always been jitter
# the persisted window only guards against a restart mid-scene; older than
# this, the same text is a new encounter (a loading screen seen every
# session was being skipped as a repeat). voiced_history is NOT aged out —
# that prior is meant to accumulate.
SPOKEN_CACHE_TTL = 600
SHORT_LINE = 15               # short lines (normalized chars) may echo across speakers
SILENCE = 0.012               # below this amplitude is padding, not speech
# Silence spliced between sentences. The trim keeps ~33ms of Kokoro's own
# padding either side, so the audible pause is roughly this plus 66ms.
SENTENCE_GAP = 0.08
# Of 94 multi-sentence samples, an 817 ms opening ran out before the
# next render. A full second covered all 60 qualifying reads even with
# OCR running. This is audio duration, never a delay to add.
STREAM_MIN_SAMPLES = 24000
# Bound the extra time to first audio when waiting for a whole dialogue box.
QWEN_COMBINE_LIMIT = 200
# Reader chunk size when Qwen speaks. Each chunk has to render inside the
# one sounding before it, and the first is a single sentence. The Mac lab
# renders at about half the audio's length (71 characters: 4.2 s of speech
# in 1.9 s), so a 240-character chunk left three seconds of silence after
# the opening sentence. Half that fits.
QWEN_CHUNK = 120
QWEN_TAKE_LIMIT = 480

VAD_THRESHOLD = 0.5
VAD_LOOKBACK = 2.0
VAD_WAIT = 0.2                # late VO beyond this is caught by the mid-play yield
VAD_MIN_HITS = 2
VAD_PEAK = 0.85               # a single decisive spike counts (robot voices
                              # register as brief spikes over a low floor)
# short/soft VO ("Which king?") peaks ~0.3 and never crosses 0.5 —
# sustained moderate probability also counts as voiced
VAD_WEAK_THRESHOLD = 0.25
VAD_WEAK_HITS = 8             # ~256ms of moderately speech-like audio
# Some VO sits below every audio threshold we can safely use: measured on a
# real capture, a voiced line peaked at 0.18 with 4 blocks >= 0.12, while an
# UNVOICED line in the same scene had 5 — no global threshold separates them,
# and lowering one silences the unvoiced lines this app exists to fill in.
# For a speaker whose lines have consistently turned out voiced, use that
# prior instead: accept much weaker evidence before talking over them.
# Staying silent is the safer error for a character who has a real voice.
VAD_SOFT_THRESHOLD = 0.12
VAD_SOFT_HITS = 3
SOFT_GATE_MIN_VOICED = 3      # observations before the prior is trusted
SOFT_GATE_RATIO = 0.75
# ...over the last this-many observations of that speaker, not their whole
# recorded life. A lifetime ratio cannot describe a character whose voicing
# CHANGES, and in these games it changes per quest: Paimon is unvoiced for
# hundreds of lines and then fully voiced for a scene. Her lifetime tally
# makes 0.75 unreachable no matter how thoroughly the current scene voices
# her, so she was judged at full-strength thresholds through a quest that
# voiced every one of her lines. Eight, because the ratio needs enough slots
# to express 0.75 (6 of 8) while still turning over inside a single
# conversation; measured across thirteen sessions and 944 spoken lines,
# windowing changes the gate on exactly four of them — the three Paimon
# talk-overs and one Sigewinne line — and nothing else moves.
PRIOR_WINDOW = 8
# The same prior, pointed the other way, and only ever used to decide
# whether to CUT our own playback. A speaker the game has never once been
# heard to voice — across sessions, the history outlives a restart — is a
# speaker whose lines the player is relying on us for, and a scene with the
# voice acting off has nothing but music and effects to offer the VAD.
# Measured on rec_20260808_161001: 400s, 47 lines, and every speech-like
# stretch in the capture was our own playback — yet one line was cut 0.8s in
# on three 32ms chunks peaking at 0.66. Sustained speech (or a decisive
# spike) may still take the line; a blip may not.
# Three, the same count the soft prior asks for in the other direction: a
# scene with the voice acting off declares itself in its first few lines,
# and waiting longer leaves the opening of every session on the old bar.
FIRM_GATE_MIN_SPOKEN = 3      # lines seen unvoiced before the prior is trusted
VAD_FIRM_HITS = 6             # ~192ms of confident speech
# Both priors above are BUILT FROM the VAD's own verdicts, which makes them
# unreachable for a character the VAD cannot hear. Paimon and Sparxie are
# processed high-register squeaks — Silero is trained on human speech and
# scores them at or near 0.00 — so the game voices them, we talk over them,
# the talk-over is recorded as an unvoiced observation, and the record that
# would have earned them a softer gate never accumulates. It gets worse with
# use: enough of those observations arm the FIRM gate, which then also
# refuses to cut our playback when their VO does start. Naming a speaker
# here breaks that loop by hand.
#
# What the name buys is corroboration for the centre-energy layer, and
# nothing else. That layer already measures a real event — a mid-channel
# burst 7dB over the pre-line baseline and 5dB over the side channel,
# coincident with the line — and it was the layer that caught the Paimon
# line that went out at mid+17.3 side+5.2. It is held back only by a
# corroboration test (faint speechiness, or a voiced record) that these
# characters can never satisfy. The VAD thresholds themselves stay at full
# strength: dropping them to the soft floor for a character who is unvoiced
# for hundreds of lines at a time would silence exactly the lines this app
# exists to fill in, since an unvoiced line in a loud scene clears 0.12 as
# readily as a voiced one.
#
# In code rather than only in voices.json because voices.json is gitignored
# and the Windows box tracks this repo — and because these two are the same
# characters in every save. settings.gate_prior extends and overrides it.
MODEL_DEAF = {"Paimon", "Sparxie"}
# settings.gate_prior: speaker -> one of
#   "model_deaf" — as above: grant the centre-energy layer its corroboration
#   "voiced"     — the game always voices them; arm the soft gate from line
#                  one instead of waiting for three observations
#   "unvoiced"   — the game never voices them; hold the firm gate so a blip
#                  can't cut our reading of their lines
# A hand-set prior wins over the observed record in both directions, so an
# entry here is also the way to undo a record that went wrong.
GATE_PRIORS = ("model_deaf", "voiced", "unvoiced")
# settings.late_yield: false stops HoyoVoice cutting its own playback when
# it thinks the game has started talking over it. Worth having as a switch
# rather than only a threshold: in a scene with no voice acting at all,
# every yield is a false one, and this is the one-line way to prove it.
LATE_YIELD = True
# the gate's lookback must never reach back before the line appeared on
# screen — otherwise the PREVIOUS speaker's VO tail counts as evidence that
# THIS line is voiced (false skip on fast auto-advance transitions, where
# the next subtitle lands <0.5s after the old VO ends). No backward margin:
# real VO keeps playing well past the OCR sighting, so post-appearance hits
# are always enough; only a sub-half-second grunt that ends before OCR sees
# the text would slip through, and the mid-play yield covers late starts.
VAD_LINE_MARGIN = 0.0
# How far back to listen for game VO before reading a choice option. The
# option shares the screen with a line the game may be voicing — including
# a line we deliberately stayed quiet for — so the read waits out the VO
# instead of landing on top of it.
CHOICE_VO_LOOKBACK = 1.0
# Give up on a held option after this long. Normally it is released the
# moment the line under it clears the gate, or dropped when the next line
# fires; this only catches the case where that line never gets there.
CHOICE_PENDING_TTL = 20.0
# Once the line under it has cleared the gate AND the option has left the
# screen, it waits this long for a gap in the talking before being dropped
# — past that, the read would arrive as an interruption several beats
# late. While the prompt is still visible the clock refreshes every frame:
# the game is paused waiting for the player, so no wait is "late", and
# counting from arming raced the under-line's own voiceover (armed at
# gate-fire ≈ VO start, so every option under a >8s voiced line lost).
CHOICE_STALE_AFTER = 8.0
# How long to keep looking for a line under the option before giving up and
# reading it anyway. There may be nothing to wait for: a wordless "..." (or
# a beat with the box empty) normalizes to nothing, and the "has the line
# below fired yet" test can never match an empty line — which held the
# option forever and it went unread. Long enough for a typing line to show
# up and be adopted instead.
CHOICE_EMPTY_GRACE = 2.0
# Beat of silence between the line above and the option, once our own voice
# has stopped. The option is the player answering, and answering the instant
# the other character's last syllable ends reads as one breathless run —
# both halves are ours, in different voices, with nothing between them. Long
# enough to hear as a turn taken, short enough that the player has usually
# not clicked through yet.
CHOICE_LEAD_IN = 0.5

vad_history = deque(maxlen=400)
vad_lag = {"s": 0.0}          # how far the VAD tail-reader trails the live edge
# speaker -> [times the game voiced them, times we spoke for them], over
# that speaker's last PRIOR_WINDOW observations. Derived from voiced_recent
# and kept in this shape because it is what the gates, the log line and the
# persisted state all read.
voiced_history = {}
# speaker -> the outcomes themselves, oldest first ("v" voiced, "s" spoken).
# The window is the source of truth; the counts above are a view of it.
voiced_recent = {}
# when anything at all was last heard to be voiced, whoever was speaking:
# "does this scene have voice acting in it" is a property of the scene
scene_vo = deque(maxlen=64)


def note_scene_vo():
    scene_vo.append(time.monotonic())


def scene_has_vo(window=None):
    """Has anything been heard to be voiced recently, by any speaker?"""
    window = SCENE_VO_WINDOW if window is None else window
    now = time.monotonic()
    return any(now - t <= window for t in scene_vo)


def record_voiced(speaker, was_voiced):
    """Add one observation and roll the window forward."""
    w = voiced_recent.setdefault(speaker, deque(maxlen=PRIOR_WINDOW))
    w.append("v" if was_voiced else "s")
    voiced_history[speaker] = [sum(1 for c in w if c == "v"),
                               sum(1 for c in w if c == "s")]
    if was_voiced:
        note_scene_vo()


def seed_window(speaker, v, s):
    """Rebuild a window from legacy lifetime counts, preserving the ratio.

    State written before the window existed is a pair of lifetime tallies
    with no order in it, so the honest reconstruction is the ratio it
    implies. A character with a long unvoiced history seeds to an all-spoken
    window, which is what their record actually says — and it re-arms the
    firm gate for them, which is the protection that record earns.
    """
    n = v + s
    nv = min(PRIOR_WINDOW, round(PRIOR_WINDOW * v / n)) if n else 0
    w = deque("v" * nv + "s" * (PRIOR_WINDOW - nv) if n else "",
              maxlen=PRIOR_WINDOW)
    voiced_recent[speaker] = w
    voiced_history[speaker] = [sum(1 for c in w if c == "v"),
                               sum(1 for c in w if c == "s")]
# per-block stereo energy: (t, mid_dB, side_dB). Game VO is center-panned
# (mid), music/ambience is wide (side) — a mid-only burst at line start is
# voiceover even when the VAD can't recognize the voice as speech.
energy_history = deque(maxlen=400)
ENERGY_MID_BURST = 7.0        # dB over pre-line baseline
ENERGY_MID_OVER_SIDE = 5.0    # mid must rise this much more than side
ENERGY_SIDE_FLAT = 2.5        # AND side must stay flat — music swells raise
                              # both channels; VO raises only the center
# Above this much mid-over-side, the burst is decisive on its own and neither
# the side-flat cap nor the speechiness floor applies. Both guards exist to
# keep center-panned SFX out; a burst this lopsided is not an explosion,
# which is broadband. Measured over 1107 spoken and 46 known-voiced lines
# from thirteen sessions: mid-over-side runs p50 0.5 / p90 4.2 on lines we
# read aloud and p50 8.8 / p90 11.4 on lines the VAD independently called
# voiced, so 8 sits between the populations rather than inside either. At
# this cut 18 of 1107 spoken lines (1.6%) become voiced, and 27 of the 46
# known-voiced ones are reachable without the VAD agreeing at all.
ENERGY_DECISIVE_OVER_SIDE = 8.0
# ...and what that cut is worth for a speaker named model-deaf, where the
# burst is the ONLY evidence there will ever be. 8.0 is a population split
# taken across all speakers, and it lands mid-distribution for these two:
# rec_20260812_083939 read "Wow, it's so majestic! Just flying from one side
# to the other…" four times over the game's own delivery of it, at 7.1, 6.4,
# 6.7 and 9.8dB of mid-over-side. Only the 9.8 crossed, so the app skipped
# the fourth read as voiced and talked over the first three — the same
# sentence, the same voiceover, seconds apart, is the ground truth that says
# the cut is inside the population and not beside it. At 6.0 all four land
# together, and across seventeen session logs the relaxed cut moves six
# Paimon lines in total (the four above, "They really had to build the
# railroad over a canyon" at 7.9dB in the same scene — the very next line
# was yielded to late VO at peak 0.60, so that scene was certainly voicing
# her — and two lines in sessions with no voice acting in them at all).
MODEL_DEAF_OVER_SIDE = 6.0
# Which is what those last two are for. The relaxed cut is allowed only
# while something in the scene has recently been heard to have a voice —
# ANY speaker, since voice acting is a property of the scene and not of the
# character. Both lines the relaxed cut would otherwise have silenced come
# from sessions where nothing was ever detected as voiced (the Leyla
# vegetable quest, 2026-08-08): with this guard they stay spoken, and the
# four in the Snezhnaya station scene — where other speakers were being
# skipped seconds earlier — still land. Six moved, two of them wrongly,
# becomes four moved and none wrongly.
#
# Ten minutes: long enough to cover a quiet stretch inside a voiced quest
# (the second Paimon line in rec_20260809 sat 100s after the previous
# skip), short enough that a voiced cutscene does not license a relaxed cut
# for the rest of the session. In memory only — a restart inside a voiced
# scene falls back to the strict cut, which is the safe direction.
SCENE_VO_WINDOW = 600
# What "lasts like speech" means for a centre burst: the dialogue-advance
# click is over in ~0.2s of elevated windows, a one-word VO line holds
# ~0.5s, and 0.35 sits between them with the overlap-inflation (~0.13s)
# already spent. NO LONGER A BELIEVE-GATE: a sustained burst once stood in
# for corroboration, and a loud scene sustains forever — the Snezhnaya
# train's engine rumble silenced four unvoiced NPC lines at peak 0.00
# (2026-08-13). No production decision consults this threshold anymore —
# the MEASUREMENT (sustain seconds) is what the center-energy log lines
# print, because "did it even last?" is the first question when reading a
# decision after the fact — but the line between transient and lasting
# stays pinned by test_center_sustain.py as the documented boundary the
# old arm used, in case a corroborated variant ever wants it back.
ENERGY_SUSTAIN_S = 0.35

# --- shared state for the dashboard ---
events = deque(maxlen=200)
event_seq = {"n": 0}
# `parts` are the recording's video segments — a capture respawn has to open
# a new one (see respawn_capture) — each stamped with the wall-clock offset
# it started at, which is what lets the mux measure the gaps between them.
recording = {"on": False, "t0": None, "clips": [], "raw": None,
             "parts": [], "finalizing": False}
record_request = {"want": None}
device_request = {"want": None}
# set by casting edits (assign/delete): the OCR lexicon file is stale.
# Only DASHBOARD edits raise it — auto-cast also adds characters, but
# restarting the daemon every time a new NPC speaks would be churn for a
# name the recognizer already managed to read once.
lexicon_stale = {"flag": False}
unknown_speakers = set()
if UNKNOWN_LOG.exists():
    unknown_speakers.update(
        n.strip() for n in UNKNOWN_LOG.read_text(encoding="utf-8")
        .splitlines() if n.strip())
commands = queue.Queue()
screen_read = ScreenReader()
# last "Add voice file" outcome, polled by the dashboard: verification runs
# on the orchestrator thread (it needs the TTS engine), so the upload
# request can only answer "accepted", not "worked"
voice_import = {"state": "", "voice": None, "msg": ""}
# start paused — resume from the dashboard (replays auto-resume)
observing = {"on": os.environ.get("HOYOVOICE_AUTORESUME") == "1"}
stats = {"spoken": 0, "skipped_voiced": 0, "yielded": 0, "always_voiced": 0,
         "fused_reads": 0, "snapped": 0, "synth_saved": 0,
         "synth_ms": deque(maxlen=100), "ocr_ms": deque(maxlen=200),
         "anchor_ms": deque(maxlen=200), "started": time.time()}

# UI anchors — pixel evidence of game chrome, matched before/without OCR.
# Phase (a) of plans/ANCHORS.md made matches log-only; phase (b) — behind
# settings.anchor_roi, ON by default since the 4b gate passed both halves
# (2026-08-13) — lets a matched anchor's ROI crop
# the frame before OCR, because detector cost scales with area. The rules
# that must hold (paid for once already, by the change gate): absence of
# an anchor is weak evidence, so no match → full frame, today's behavior;
# and a bounded crop run, because a wrong "crop here" latches exactly like
# a wrong "unchanged" — text appearing outside the crop is invisible, and
# nothing inside the crop will ever disagree. Packs are cached per game; a
# game without anchor data gets an empty pack and zero behavior change.
anchor_packs = {}
anchor_lock = threading.Lock()
anchor_state = {"enabled": True, "roi": True, "matched": (),
                "crop_run": 0, "crops": 0}
# Count every frame without a full read. Counting only fresh crops
# multiplied the two limits and could leave text outside the region
# invisible for 169 frames at 6 fps.
ANCHOR_MAX_CROP_RUN = MAX_SKIP_RUN
# Raw reads kept for the best-variant vote (~10s at 6fps): a line left on
# screen keeps appending after it fires, and the vote only wants the line
# as currently drawn. One constant, two construction sites.
CANDIDATE_VARIANTS_MAX = 60


def anchor_pack(profile_name):
    """The (cached) anchor pack for a game. Self-calibrated templates live
    under captures/anchors/ — the repo ships only cut rects, never the
    games' pixels."""
    pack = anchor_packs.get(profile_name)
    if pack is None:
        pack = anchor_packs[profile_name] = AnchorPack(
            profile_name, user_dir=STATE / "captures" / "anchors")
    return pack


def match_anchors(profile_name, gray=None):
    """Match the current frame against the active game's anchor pack, log
    when the SET of matched anchors changes, and return the ROI the
    matched set implies (Vision-normalized union, or None). Called only on
    frames about to pay for a fresh OCR — a gate-unchanged frame provably
    didn't change where text was, and chrome moves even less than text.

    `gray` is the change gate's half-scale decode of THIS frame
    (gate.last_gray) — the identical draft decode this matcher needs, so
    passing it saves a second file read + decode per fresh-OCR frame.
    When the gate didn't decode (disabled, skip-run break), the caller
    decodes the file ONCE and the anchors and the bootstrap judge that
    same decode. The daemon then reads the file itself for the OCR: the
    same frame, or under ffmpeg's atomic rename the next one, never a
    torn one. None (torn frame) matches nothing, which is the full-frame
    fallback."""
    pack = anchor_pack(profile_name)
    if not pack.anchors:
        return None
    t0 = time.perf_counter()
    try:
        hits = pack.match(gray)
    except Exception:
        return None                 # a torn frame is OCR's problem, not ours
    stats["anchor_ms"].append(int((time.perf_counter() - t0) * 1000))
    matched = tuple(sorted(hits))
    if matched != anchor_state["matched"]:
        anchor_state["matched"] = matched
        shown = "  ".join(f"{n}={hits[n]:.2f}" for n in matched) or "none"
        print(f"[anchors] {profile_name}: {shown}", flush=True)
    return pack.roi_for(matched)


def frame_is_dark(jpeg=None):
    """True black narration screens sometimes show only a ▼ glyph and no
    Continue text — accept them by checking the frame is nearly all black."""
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(jpeg) if jpeg else FRAME)
        # JPEG draft decode: the mean of a 1/8-scale DCT decode is the
        # mean of the full decode to within a count or two, and this runs
        # repeatedly on exactly the black narration screens it exists for
        # — no reason to decode 1920x1080 to average 48x48
        img.draft("L", (max(1, img.width // 8), max(1, img.height // 8)))
        img = img.convert("L")
        img.thumbnail((48, 48))
        # getdata() is deprecated and goes away in Pillow 14; its replacement
        # only exists from Pillow 11.3, so keep the old call as the fallback
        # rather than pinning a floor the rest of the app doesn't need.
        data = getattr(img, "get_flattened_data", None) or img.getdata
        px = list(data())
        return sum(px) / len(px) < 28
    except Exception:
        return False


def world_speaker(profile, blocks, state, frame=None):
    """Who to read a chrome-less line as, or False to leave it skipped.

    The unknown-speaker gate's last resort, after story chrome and the
    comms layout have both said no. World dialogue has neither, so the
    line was only ever read for a speaker who was already cast — and an
    unnamed `???`, or anyone met for the first time mid-fight, is by
    definition not. What such a line does have is a nameplate DRAWN over
    it, which a menu faking the layout does not: the profile says where,
    the frame's pixels say whether (tools/plate_ink.py).

    Returns the speaker to carry on with. A name the engine read stands;
    no read at all, or a junk one ("121" for `???`), is None — the
    narrator, and ONE identity for a plate that reads three different
    ways across the frames of a single line."""
    slot = profile.world_plate_slot(blocks, state)
    if slot is None or not plate_drawn(frame or FRAME, slot,
                                       profile.PLATE_INK,
                                       profile.PLATE_INK_FLOOR):
        return False
    spk = normalize_speaker(state["speaker"])
    return None if not spk or junk_speaker(spk) else spk


# raw blocks of the current frame (debug), plus the subset the last read
# built its line from — what the change gate watches
latest_ocr = {"blocks": None, "text_blocks": None}
lost_frames = {"n": 0}            # frames the OCR daemon couldn't read at all
# skips OCR while the text region is pixel-identical; see tools/change_gate.py
# for the contract (an "unchanged" verdict replays the previous blocks — it
# must never skip the iteration, or stabilization counting stalls)
gate = ChangeGate()


# Shot ids on disk, oldest first — seeded from one glob on first use, then
# maintained in-process so the per-shot prune is O(1) instead of a
# directory walk + ~300 stat() calls on the loop thread per logged event.
shot_ids = None


def save_shot(eid):
    """Downscaled screenshot of the current frame for the dashboard log,
    plus the raw OCR blocks (shots/<id>.json) for layout debugging —
    open /shots/<id>.json in the browser to see what the engine saw."""
    global shot_ids
    try:
        from PIL import Image
        jpeg = latest_ocr.get("jpeg")
        img = Image.open(io.BytesIO(jpeg) if jpeg else FRAME)
        # draft with the ASPECT-CORRECT target: (854, 854) would be a
        # silent no-op (1080//2 < 854 vetoes the scale), (854, 480) picks
        # the 1/2 DCT decode. Measured 21 → 9 ms for the same-size output;
        # the thumbnail below still does the final fit.
        img.draft("RGB", (854, 480))
        img.thumbnail((854, 854))       # ~480p, legible and small (~60 KB)
        SHOTS.mkdir(parents=True, exist_ok=True)
        if shot_ids is None:
            shot_ids = deque(p.stem for p in sorted(
                SHOTS.glob("*.jpg"), key=lambda p: p.stat().st_mtime))
        img.save(SHOTS / f"{eid}.jpg", quality=68)
        # event ids RESTART at 1 every session, so a fresh session's ids
        # collide with the seeded previous-session ids for its first
        # SHOTS_KEEP events — without this remove, appending the reused id
        # pushed the deque over the cap and popleft returned the SAME id,
        # deleting the file just written (and its 📷 with it), 300 times
        # per restart. Tracked immediately after the jpg lands, before the
        # json write can fail, so a half-saved shot still gets pruned.
        sid = str(eid)
        try:
            shot_ids.remove(sid)
        except ValueError:
            pass
        shot_ids.append(sid)
        if latest_ocr["blocks"] is not None:
            (SHOTS / f"{eid}.json").write_text(json.dumps(
                latest_ocr["blocks"], indent=1), encoding="utf-8")
        while len(shot_ids) > SHOTS_KEEP:
            old = shot_ids.popleft()
            # the block dump rides with its frame — pruning only the JPEG
            # left the JSONs accumulating across every session ever run
            (SHOTS / f"{old}.jpg").unlink(missing_ok=True)
            (SHOTS / f"{old}.json").unlink(missing_ok=True)
        return True
    except Exception:
        return False


def take_screenshot():
    """One full-size frame into the recordings folder, for when a clip is
    more than the question needs ("why didn't this screen read?").

    Copied byte-for-byte rather than re-encoded: the file IS the frame the
    OCR engine reads (1920-wide, as the capture writes it), so a classifier
    fix measured on it measures the real input. The OCR blocks ride along
    as a .json — the same dump shots/<id>.json carries — because the
    pixels alone can't say which band a row landed in."""
    try:
        d = REC_DIR["path"]
        d.mkdir(parents=True, exist_ok=True)
        stem = f"shot_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        out, n = d / f"{stem}.jpg", 1
        while out.exists():          # two presses inside one second
            n += 1
            out = d / f"{stem}_{n}.jpg"
        # on Windows the capture replaces the frame by rename, and opening
        # it in that instant raises PermissionError (see /live.jpg)
        for attempt in range(3):
            try:
                out.write_bytes(latest_ocr.get("jpeg") or FRAME.read_bytes())
                break
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(0.05)
        if latest_ocr["blocks"] is not None:
            out.with_suffix(".json").write_text(json.dumps(
                {"game": game.profile.name, "blocks": latest_ocr["blocks"]},
                indent=1), encoding="utf-8")
        add_event("screenshot saved", "spoken", None, out.name)
        print(f"[screenshot] {out}", flush=True)
    except OSError as e:
        # FileNotFoundError before the capture's first frame lands
        add_event(f"screenshot FAILED: {e}", "yield")


def add_event(action, cls, speaker=None, text="", voice=None, speed=None,
              can_replay=False, shot=False, extend=False, synth_text=None,
              actor=None, mixed=False, combine=False, realtime=False):
    """Append a log event — or, with `extend`, GROW the one just written.

    A line is handled twice by design: the first finished sentence goes
    through, then the typewriter's remainder follows as an extension. For a
    line that gets spoken those are two real events, because two pieces of
    audio were played. For a line that gets SKIPPED they are one fact
    written twice — "we saw this and stayed quiet" — and they filled the log
    with pairs whose only difference was the tail of the sentence
    (2026-08-12 18:10-18:21: 44 of 77 events were a skip and its own
    growth). With `extend`, a skip whose text simply grew rewrites the row
    it grew from, so the log keeps one row per line carrying the FULLEST
    text. Same action and same speaker required, and the old text has to be
    a prefix of the new one — anything else is a different fact.
    """
    if extend and events:
        prev = events[-1]
        pn, nn = normalize_text(prev["text"]), normalize_text(text)
        if (prev["action"] == action and prev["speaker"] == speaker
                and pn and nn.startswith(pn)):
            prev["text"] = text[:160]
            return prev["id"]
    event_seq["n"] += 1
    parts = speech_parts(spoken_form(synth_text if synth_text is not None else text))
    # The dashboard's replay button uses this text. A display-only
    # abbreviation here used to cut longer dialogue off mid-sentence.
    limit = None if can_replay and realtime else 160
    said = format_spoken_parts(parts)[:limit]
    events.append({
        "id": event_seq["n"], "t": datetime.now().strftime("%H:%M:%S"),
        # what the synthesizer was handed, when that isn't the line as
        # written. Respellings and delivery fixes are invisible everywhere
        # else by design, which makes "is the fix even running?" unanswerable
        # from a session log — the one question a bug report has to settle.
        "speaker": speaker, "text": text[:limit], "voice": voice,
        # The Qwen preset that spoke instead of the saved Kokoro voice.
        "actor": actor, "mixed": mixed,
        "sentence_mode": qwen_sentence_mode(parts, combine, realtime) if actor else None,
        "spoken": said if said != text[:limit] else None,
        "speed": round(speed, 2) if speed else None,
        "action": action, "cls": cls, "can_replay": can_replay,
        "shot": shot and save_shot(event_seq["n"]),
    })
    return event_seq["n"]


def metrics():
    up = int(time.time() - stats["started"])
    synth = stats["synth_ms"]
    ocr = list(stats["ocr_ms"])
    anchor_samples = list(stats["anchor_ms"])
    mins = max(up / 60, 1e-6)
    now = time.monotonic()
    recent = [p for t, p in list(vad_history) if t >= now - 3.0]
    # signal level (mid-channel dB) separates "no speech" from true
    # silence: ~-60dB = digital silence (wrong input?), higher = audio
    recent_db = [m for t, m, s in list(energy_history) if t >= now - 3.0]
    lvl = f" {max(recent_db):.0f}dB" if recent_db else ""
    lag = f" LAG {vad_lag['s']:.1f}s" if vad_lag["s"] > 0.5 else ""
    return {
        "vad": (f"{len(recent)}ch max={max(recent):.2f}{lvl}{lag}" if recent
                else "NO AUDIO"),
        "uptime": f"{up // 3600}h{(up % 3600) // 60:02d}m",
        "spoken": stats["spoken"],
        "skipped_voiced": stats["skipped_voiced"],
        "yielded": stats["yielded"],
        "synth_avg_ms": int(sum(synth) / len(synth)) if synth else 0,
        # voiced lines of usually-voiced speakers that were never rendered
        "synth_saved": stats["synth_saved"],
        "ocr_avg_ms": int(sum(ocr) / len(ocr)) if ocr else 0,
        "ocr_skipped": gate.skips,
        "anchor_avg_ms": (int(sum(anchor_samples) / len(anchor_samples))
                          if anchor_samples else 0),
        "roi_crops": anchor_state["crops"],
        "lost_frames": lost_frames["n"],
        "fused_reads": stats["fused_reads"],
        "snapped": stats["snapped"],
        "lines_per_min": round(stats["spoken"] / mins, 1),
    }


def audio_thread():
    """Tail the 48k stereo PCM the audio backend appends to; downmix +
    decimate to 16k mono chunks for the VAD. File writes never block on a
    consumer, so nothing here can cause capture drops. Handles truncation
    on respawn.

    Nothing restarts this thread, so it must not die: with it gone the
    dashboard says NO AUDIO and every line is spoken ungated after the 5s
    grace, which looks like a gate verdict rather than a crash. A failed
    read rejoins at the live edge instead."""
    vad = BoundedVAD(ROOT / "tools" / "silero_vad.onnx")
    if game.profile.name == "genshin":
        threading.Thread(target=timed_dialogue.warm_up, daemon=True).start()
    held = {"fh": None}
    while True:
        try:
            _tail_audio(vad, held)
        except Exception as exc:
            print(f"[vad: reader failed ({type(exc).__name__}: {exc}) — "
                  "rejoining]", flush=True)
            if held["fh"] is not None:
                held["fh"].close()
                held["fh"] = None
            time.sleep(1.0)


def _tail_audio(vad, held):
    import numpy as np
    BLOCK = CHUNK * 3 * 2 * 2   # 512@16k = 1536 stereo frames @48k = 6144 B
    warmup = 32
    fh, pos = None, 0
    while True:
        held["fh"] = fh
        try:
            size = AUDIO_PCM.stat().st_size
        except OSError:         # not there yet, or mid-recreate by the backend
            time.sleep(0.1)
            continue
        if fh is None:
            timed_dialogue.samples.clear()
            fh = open(AUDIO_PCM, "rb")
            pos = size          # join at the live edge
            fh.seek(pos)
            vad.reset()         # fresh stream: no usable prior context
            warmup = 32
        if size < pos:          # capture respawned and truncated the file
            fh.close()
            fh, pos = None, 0
            continue
        backlog = size - pos
        vad_lag["s"] = backlog / AUDIO_BYTES_PER_SEC
        if backlog > AUDIO_BYTES_PER_SEC:      # reader fell >1s behind
            # stale audio with fresh timestamps poisons the gate: it judges
            # "now" using minutes-old sound. Drop the backlog, rejoin near
            # the live edge, re-prime the VAD.
            print(f"[vad: reader lagged {vad_lag['s']:.1f}s — "
                  "skipping to live]", flush=True)
            pos = size - AUDIO_BYTES_PER_SEC // 2
            pos -= pos % 4                     # stereo s16 frame alignment
            fh.seek(pos)
            timed_dialogue.samples.clear()
            vad.reset()        # discarded audio is not adjacent to what's next
            warmup = 8
            continue
        if backlog < BLOCK:
            time.sleep(0.02)
            continue
        buf = fh.read(BLOCK)
        if len(buf) < BLOCK:    # truncated between stat() and read(): respawn
            fh.close()
            fh, pos = None, 0
            continue
        pos += len(buf)
        stereo = np.frombuffer(buf, dtype=np.int16).astype(np.float32)
        lr = stereo.reshape(-1, 2)
        mono48 = lr.mean(axis=1)
        mid_rms = float(np.sqrt(np.mean(mono48 ** 2))) + 1e-3
        side = (lr[:, 0] - lr[:, 1]) / 2
        side_rms = float(np.sqrt(np.mean(side ** 2))) + 1e-3
        energy_history.append((time.monotonic(),
                               20 * np.log10(mid_rms),
                               20 * np.log10(side_rms)))
        chunk = mono48.reshape(-1, 3).mean(axis=1) / 32768.0   # → 16k
        p = vad.prob(chunk.astype(np.float32))
        if warmup > 0:
            warmup -= 1
            continue
        stamp = time.monotonic()
        vad_history.append((stamp, p))
        timed_dialogue.samples.append((stamp, chunk, p))


def speech_hits(since, threshold=None):
    threshold = VAD_THRESHOLD if threshold is None else threshold
    return sum(1 for t, p in list(vad_history) if t >= since and p >= threshold)


def center_energy_voiced(mid_up, side_up, vad_peak, decisive_over=None):
    """Is this centre-channel burst voiceover rather than a sound effect?

    Game VO is mixed to the stereo centre; music and ambience are wide. The
    side-flat cap and the speechiness floor both exist to keep centre-panned
    SFX out — but a burst this lopsided is not an explosion, which is
    broadband, so above the decisive cut neither applies. Kept as a pure
    function so tools/test_center_energy.py can pin it.

    decisive_over overrides that cut, which is how a model-deaf speaker in a
    scene with voice acting in it is judged — see MODEL_DEAF_OVER_SIDE.
    """
    if decisive_over is None:
        decisive_over = ENERGY_DECISIVE_OVER_SIDE
    if mid_up < ENERGY_MID_BURST or mid_up - side_up < ENERGY_MID_OVER_SIDE:
        return False
    if mid_up - side_up >= decisive_over:
        return True
    return side_up <= ENERGY_SIDE_FLAT and vad_peak >= 0.15


def continues_spoken_line(ext_base, last_spoken_norm):
    """Is this the remainder of a line we already read aloud?

    Then the centre-energy layer may not skip it. The game voices a line
    from its first word or not at all; it does not start halfway through a
    line it left silent. So a burst at the remainder is the scene — a
    paper rustle, a chime, music — and the layer, which measures energy
    rather than speech, reads it as voiceover and cuts the line in half.
    Across 590 remainders of spoken lines in 43 session logs, it did that
    four times and the VAD six; the four are the letter in rec_20261112_
    152020 ("Otherwise, don't blame me for bringing a van full of
    muscle…", whose game track has no speech in it at all), two Paimon
    remainders on 2026-11-10 (one on a 0.03s click) and one on 2026-08-23.
    The VAD keeps its say, and so does the mid-play yield — which, when it
    fires, clears last_spoken_norm, because then the game WAS voicing it.
    """
    return bool(ext_base) and ext_base == last_spoken_norm


def decisive_cut(speaker):
    """The mid-over-side a burst must reach to answer for itself, in dB.

    Relaxed for a speaker the model cannot hear, but only while the scene
    has recently been heard to voice SOMEBODY: without that guard the looser
    cut reaches into quests that have no voice acting at all, where every
    skip is a line lost and the player has nothing else reading it.
    """
    if model_deaf(speaker) and scene_has_vo():
        return MODEL_DEAF_OVER_SIDE
    return ENERGY_DECISIVE_OVER_SIDE


def center_burst_corroborated(speaker, vad_peak):
    """May a centre-channel burst decide this line on its own?

    Only WITH corroboration: faint speechiness (the model heard
    something), a usually-voiced record, or a hand-set prior. Energy alone
    is not enough no matter how long it lasts — a sustained-burst arm used
    to stand in for corroboration, and on a loud scene it read the SCENE as
    voiceover: the Snezhnaya train (61dB ambience, 2026-08-13 09:56 log)
    silenced four unvoiced NPC lines at peak 0.00, mid+13.7 to +27.3, every
    burst 'decisive' and sustained, because engine rumble sustains forever.
    Each false skip also RECORDED a voiced observation for a just-met
    speaker, feeding the prior that makes the next skip easier — a spiral
    for exactly the characters the game never voices. Without corroboration
    the line is spoken: a rare talk-over beats a skipped line. (The brief
    dialogue-advance click that once silenced "I was a disappointment." is
    covered the same way: no corroboration → spoken.)

    A named prior is corroboration of the same kind arrived at another way.
    A character whose voice the model demonstrably cannot score has no
    route to an observed record — every mis-hear is filed as evidence
    AGAINST them — so for those characters the record is supplied by name
    and the exception stays reserved, as before, for characters known to
    have a voice.
    """
    return (vad_peak >= 0.15 or model_deaf(speaker)
            or usually_voiced(speaker))


def gate_prior(speaker):
    """A hand-set prior for this speaker, or None to judge them on record.

    settings.gate_prior wins over the built-in MODEL_DEAF list, so a name in
    both can still be turned off with "" (or any value not in GATE_PRIORS).
    """
    if not speaker:
        return None
    named = VOICES.get("settings", {}).get("gate_prior", {}).get(speaker)
    if named is not None:
        return named if named in GATE_PRIORS else None
    return "model_deaf" if speaker in MODEL_DEAF else None


def model_deaf(speaker):
    """True if the VAD cannot be expected to hear this character's voice.

    Every hand-set prior implies it: a speaker declared voiced or unvoiced is
    one whose record we have stopped reading off the VAD.
    """
    return gate_prior(speaker) is not None


def usually_voiced(speaker):
    """True once a speaker has a consistent record of the game voicing them."""
    prior = gate_prior(speaker)
    if prior in ("voiced", "unvoiced"):
        return prior == "voiced"
    v, s = voiced_history.get(speaker, (0, 0))
    return v >= SOFT_GATE_MIN_VOICED and v >= SOFT_GATE_RATIO * (v + s)


def line_audio_start(now, appeared):
    # Audio before this line first appeared belongs to the previous line.
    return max(now - VAD_LOOKBACK, appeared - VAD_LINE_MARGIN)


def audio_ready(now):
    return bool(vad_history) and now - vad_history[0][0] >= VAD_LOOKBACK


def speculate_synth(speaker, appeared=None):
    """Render a line's audio BEFORE the VAD verdict, or only after it?

    Synthesis normally runs on a thread while the gate listens, so a line
    that turns out unvoiced plays the moment the verdict lands. For a
    speaker the game has consistently voiced that render is almost
    always thrown away — 25 of the last 30 voiced skips in the 2026-08-12
    17:41 session were soft-gate skips, each one a synth nobody heard —
    and on the Windows box synthesis is CPU time taken from the loop. So
    a usually-voiced speaker waits for the verdict and pays the synth
    only on the rare line of theirs the game left silent: by the soft
    gate's own definition (SOFT_GATE_RATIO) that is at most a quarter of
    their lines, and the price on each is one synth, ~200 ms on the Mac.
    For everyone else, start the render unless the audio we already
    have for this line clears the usual voiceover threshold."""
    if usually_voiced(speaker):
        return False
    # On the Star Rail replay, seven renders could be avoided before
    # launching a single thread. This is only a scheduling hint. The gate
    # still decides, and can request a render if its verdict is clear.
    now = time.monotonic()
    return (appeared is None or always_read(speaker) or not audio_ready(now)
            or not is_voiced(line_audio_start(now, appeared)))


def skip_muted(speaker, text):
    """Apply the cast setting to automatic reads. Auditions stay manual."""
    if not speaker or speaker not in VOICES.get("always_voiced", []):
        return False
    stats["always_voiced"] += 1
    add_event("muted char", "always", speaker, text, shot=True)
    return True


def always_read(speaker):
    """True if the dashboard's "always" box is ticked for this speaker:
    read every line of theirs, whatever the VAD hears, and never yield.

    The opposite of the muted list (voices.json `always_voiced`, named for
    the game always voicing them), and stronger than gate_prior "unvoiced",
    which still skips a line on sustained speech. For a character whose
    lines the gate keeps eating — usually music or ambience under a scene
    the game never voices — where a talk-over is the cheaper mistake."""
    return bool(speaker) and speaker in VOICES.get("always_read", [])


def never_voiced(speaker):
    """True once a speaker has a consistent record of the game NOT voicing
    them — every line so far has been ours to read.

    A model-deaf speaker never arms this by record, however long their run of
    unvoiced observations: the observations are the VAD's failure to hear
    them, not the game's silence, and holding the firm gate on that evidence
    would keep us reading over the VO we just failed to detect.
    """
    prior = gate_prior(speaker)
    if prior is not None:
        return prior == "unvoiced"
    v, s = voiced_history.get(speaker, (0, 0))
    return v == 0 and s >= FIRM_GATE_MIN_SPOKEN


def vad_evidence(since, soft=False):
    """(strong hits, weak hits, peak) in the VAD history since `since`.

    Split out of is_voiced so a decision can SAY what it heard: a yield
    that cuts a line off mid-sentence is indistinguishable in the log from
    one that was right to fire, and the two want opposite fixes."""
    weak_threshold = VAD_SOFT_THRESHOLD if soft else VAD_WEAK_THRESHOLD
    strong = weak = 0
    peak = 0.0
    for t, p in list(vad_history):
        if t >= since:
            if p >= VAD_THRESHOLD:
                strong += 1
            if p >= weak_threshold:
                weak += 1
            peak = max(peak, p)
    return strong, weak, peak


def is_voiced(since, soft=False, firm=False):
    """soft: this speaker is usually voiced, so accept weaker evidence.
    firm: the game has never been heard to voice them, and this evidence
    would cut a line we are already reading — demand sustained speech."""
    weak_hits = VAD_SOFT_HITS if soft else VAD_WEAK_HITS
    strong, weak, peak = vad_evidence(since, soft)
    if firm:
        return strong >= VAD_FIRM_HITS or peak >= VAD_PEAK
    return (strong >= VAD_MIN_HITS or peak >= VAD_PEAK
            or weak >= weak_hits)


# HSR renders capital I without serifs, so Vision reads it as l/L constantly.
# Standalone l/L (incl. l've, L-L'm stutters) and lt/lts are never real words.
_OCR_FIXES = [
    (re.compile(r"\b[lL]\b"), "I"),   # I / I've / I'm / I-I'm stutters
    (re.compile(r"\b[lL]t\b"), "It"),
    (re.compile(r"\b[lL]ts\b"), "Its"),
    (re.compile(r"\bi\b"), "I"),
    (re.compile(r"tild[ae]", re.IGNORECASE), ""),  # OCR reads ~ as "tilda" or "tilde"
]
# decorative glyphs TTS would read aloud ("tilde") or spell out. Asterisks
# are NOT in here: *cough* is a stage direction, handled at synthesis.
# tilde variants: U+007E ~, U+02DC ˜, U+2248 ≈
# ® and © are an inline ICON misread: Genshin's trial guide draws the
# skill's icon mid-sentence ("uses her Elemental Skill [icon], she…") and
# Vision returned it as "®" on 14 of the 20 frames of rec_20260925_122558
# showing it — which misaki reads as "registered". Neither game writes
# either sign.
_STRIP_GLYPHS = re.compile(r"[~˜≈♪♡♥★☆®©]+")
# *cough*, *sigh* — a sound the character makes, written out. Kept through
# OCR repair with a canonical spelling so the TTS path can act on it.
_STAGE_DIRECTION = re.compile(r"[*＊]\s*([^*＊]{1,24}?)\s*[*＊]")
# Vision drops apostrophes in this font ("youre" → Kokoro says "yo-ray").
# Restore only bare forms that aren't real English words — can't misfire.
_CONTRACTIONS = {
    "youre": "you're", "youll": "you'll", "youve": "you've", "youd": "you'd",
    "theyre": "they're", "theyve": "they've", "theyll": "they'll",
    "werent": "weren't", "wasnt": "wasn't", "isnt": "isn't",
    "arent": "aren't", "dont": "don't", "doesnt": "doesn't",
    "didnt": "didn't", "wont": "won't", "cant": "can't",
    "couldnt": "couldn't", "wouldnt": "wouldn't", "shouldnt": "shouldn't",
    "mustnt": "mustn't", "havent": "haven't", "hasnt": "hasn't",
    "hadnt": "hadn't", "im": "I'm", "ive": "I've", "hes": "he's",
    "shes": "she's", "whats": "what's", "thats": "that's",
    "theres": "there's", "heres": "here's", "whos": "who's",
    "wheres": "where's", "hows": "how's", "aint": "ain't",
}
_CONTRACTION_RE = re.compile(
    r"\b(" + "|".join(_CONTRACTIONS) + r")\b", re.IGNORECASE)
# Interjections the phonemizer spells letter-by-letter, or reads as the wrong
# vowel → the nearest spelling it says correctly. Checked with
# tools/pronounce_names.py, which runs the same phonemizer Kokoro does:
#   Shh   ˌɛsˌAʧˈAʧ ("S-H-H")  → shush  ʃˈʊʃ
#   Hmph  ˌAʧˌɛmpˌiˈAʧ         → humph  hˈʌmf
#   Tsk   tˈəsk ("tuhsk")      → tisk   tˈɪsk
#   Tch   tˌiːsˌiːˈeɪtʃ ("T-C-H" on Windows; ʧ, a bare consonant, on macOS)
#         → tisk, the same tut "Tsk" already maps to — Kokoro can't click
#   Uhm   ˈum ("oom")          → um     ˈʌm
#   Ugh   ˈʌh on macOS, ˈʌɡ on Windows → ug ˈʌɡ on both
#   Urgh  ˈɜɹɡ ("erg", a word)         → ug ˈʌɡ on both
#   Aah   fine, but Aaah is ˈææə       → ah     ˈɑ
# "Pfft" is deliberately absent: it phonemizes to ˈft, a short puff that is
# roughly the right noise, and the "pfff" respelling this list used to carry
# came out as "P-E-F-E-F" — worse than leaving it alone.
_INTERJECTIONS = [
    (re.compile(r"\bshh+\b", re.IGNORECASE), "shush"),
    (re.compile(r"\bhmph+\b", re.IGNORECASE), "humph"),
    # The affirmative grunt, and it has to come BEFORE the plain hum below:
    # "Mm-hmm" is ˌɛmˈɛmhəm to espeak and "Mhm" is ˌɛmˌAʧˈɛm to both —
    # "em-em-hum" and "em-AITCH-em". Respelled to "uh huh" (ˈʌ hˈʌ on both)
    # rather than to a doubled "hmm-hmm", which _STUTTER would then read as a
    # stammer and turn into "Hmmuh-hmm". The SPACE is load-bearing for the
    # same reason: a hyphen here would put it back in the stammer's way.
    (re.compile(r"\bm+[-‐‑–—]?h+m+\b", re.IGNORECASE), "uh huh"),
    # tools/textmap_words.py found this one: "Mmm" is ˌɛmˌɛmˈɛm on BOTH
    # engines, "EM-EM-EM", where the line is a hum — 506 of them across the
    # two dumps. "hmm" is hmm / həm, a hum either way. Bare "Mm" is spelled
    # out too (espeak ˌɛmˈɛm) and takes the same repair; a lone "M" is left
    # alone, since a single letter is more often an initial than a hum.
    (re.compile(r"\bmm+\b", re.IGNORECASE), "hmm"),
    (re.compile(r"\btsk\b", re.IGNORECASE), "tisk"),
    (re.compile(r"\btch+\b", re.IGNORECASE), "tisk"),
    (re.compile(r"\buh+m+\b", re.IGNORECASE), "um"),
    (re.compile(r"\bugh+\b", re.IGNORECASE), "ug"),
    # espeak spells this one out as pˌiˌɛfˌɛftˈi — "P-E-F-E-F-T-EE" — where
    # misaki's bare ft is roughly the right noise. No respelling keeps the
    # ft AND fixes Windows ("ft" on its own is ˌɛftˈi, "EF-tee"), so this
    # trades macOS's reading for one both engines say: "puft" is pˈʌft.
    (re.compile(r"\bpf+t*\b", re.IGNORECASE), "puft"),
    (re.compile(r"\bu+r+gh+\b", re.IGNORECASE), "ug"),
    (re.compile(r"\ba+h+\b", re.IGNORECASE), "ah"),
    # "Uhh" is ˈu on both engines — "oo", not the hesitation. Sits AFTER
    # the uh+m+ rule above, so "Uhm" is still "um".
    (re.compile(r"\bu+h+\b", re.IGNORECASE), "uh"),
    # "Aww" is ˈɔwə, "AW-uh", where the sound is one vowel.
    (re.compile(r"\ba+w+\b", re.IGNORECASE), "aw"),
]

# A stammer is written as a repeated initial — "W-what", "N-no", "A-aah" —
# and the phonemizer reads that lone letter as its NAME: "DOUBLE-YOU-what",
# "EN-no", "AY-ah". Spelling the stammer as a syllable fixes it. Only when
# the initial matches the word it precedes, so "X-ray", "T-shirt" and "e-mail"
# are left alone.
#
# The initial can be the whole ONSET rather than one letter — "Wh-What's",
# "Sh-She's", "Th-That's", "Str-Strange" — and then it is spelled out letter
# by letter: "Wh-What's" is dˌʌbᵊljˌuˈAʧ—wˌʌts, "DOUBLE-YOU-AITCH-what's".
# Same repair, with the same "uh" ending: "Whuh-What's" (wˈʌ—wˌʌts).
# A multi-letter onset has to be ALL CONSONANTS, which is what separates a
# stammer from an ordinary prefix that happens to repeat the word's opening:
# "re-read", "co-conspirator" and "de-dent" all carry a vowel and are left
# alone. An all-caps onset is title-cased first — "WHuh" is read as letters
# again (dˈʌbᵊljuhˌʌ), "Whuh-WHAT!" is wˈʌwˈʌt.
#
# The dash can be an EM dash: Genshin writes "A—Ahh!" that way and the
# hyphen-only pattern walked straight past it, so the lone "A" was read as
# the letter. Any of the dashes count, and all of them are respelled to a
# plain hyphen — including for the letters whose reading is left alone, since
# the dash is a fault of its own (see _unstutter). A spaced dash (" — ", the
# punctuation kind) can't match: the letter and the dash have to be adjacent.
_STUTTER = re.compile(r"\b([A-Za-z]{1,3})[-‐‑–—]([A-Za-z]+)")
# E/I/O already read as sounds rather than names ("I-I'm" → ˌIˌIm), and every
# respelling tried for them was worse. A and U are not: "A-" is "AY", "U-" is
# "YOU".
_STUTTER_KEEP = "eio"
_STUTTER_TAIL = {"a": "h", "u": "h"}
_VOWELS = set("aeiou")


def _unstutter(m):
    """A letter that keeps its own reading still gets the dash normalized.

    An em dash is punctuation to the phonemizer, a hyphen is not: espeak —
    the g2p behind kokoro-onnx, so this is the Windows reading — says
    aɪ ɪts for "I—It's" (two words, a punctuation pause between them: "Aye.
    It's Enjou!?") and aɪɪts for "I-It's", the run-together the stammer
    actually is. Misaki reads both as ˌI—ˌɪts, the same break "Wuh-what"
    already gets, so macOS is unchanged either way.
    """
    onset, word = m.group(1), m.group(2)
    if onset.lower() != word[:len(onset)].lower():
        return m.group(0)
    if len(onset) == 1:
        if onset.lower() in _STUTTER_KEEP:
            return f"{onset}-{word}"
        return f"{onset}{_STUTTER_TAIL.get(onset.lower(), 'uh')}-{word}"
    if _VOWELS & set(onset.lower()):     # a prefix ("re-read"), not a stammer
        return m.group(0)
    return f"{onset.capitalize() if onset.isupper() else onset}uh-{word}"


# "Haha" (one pair) is already hɑhˈɑ, "hah-HAH", on both engines. Past two
# pairs the phonemizer flattens the middle vowels — "Hahaha" is hæhˈɑhə,
# "HA-hah-huh" — and ALL-CAPS "HAHAHA" is worse, spelled out as letters
# (ˌAʧˌAˌAʧˌA…). Hyphenating into repeated "hah" units fixes every length at
# once (measured with tools/pronounce_names.py: "Hah-hah-hah" is hˌɑhˈɑhˈɑ,
# "Hah-hah-hah-hah" is hˌɑhˌɑhˈɑhˈɑ, both engines) — a fixed-string table
# entry can't cover a repeat count a text dump varies line to line.
_LAUGH = re.compile(r"\b(?:[Hh][Aa]){2,}[Hh]?\b")


def _unlaugh(m):
    text = m.group(0)
    units = -(-len(text) // 2)                  # ceil: ~2 letters per "hah"
    if units < 3:                                # "Haha" already reads right
        return text
    first = "Hah" if text[0].isupper() else "hah"
    return "-".join([first] + ["hah"] * (units - 1))


# RapidOCR's default recognition model is Chinese-trained, and Chinese
# doesn't use spaces — so it drops the space after punctuation
# ("Patience,Sparxie,patience.Once"). Vision spaces correctly, so these
# are no-ops there. Guards keep numbers ("1,000", "2.5") and initials
# ("U.S.A") intact.
_ELLIPSIS_RUN = re.compile(r"\.{2,}")
_SPACE_AFTER_PUNCT = re.compile(r"(?<=[a-zA-Z])([,;:!?…])(?=[A-Za-z])")
_SPACE_AFTER_DOT = re.compile(r"(?<=[a-z])\.(?=[A-Za-z])")
# a lone period between two lowercase words is a misread comma — real
# sentences start with a capital. Wrong pauses hurt TTS delivery most.
_COMMA_MISREAD = re.compile(r"(?<=[a-z])\.(?=\s+[a-z])")


# Run-on repair. The Windows recognition model is Chinese-trained and
# Chinese has no spaces, so it fuses word pairs ("mercyis", "thingandbring")
# that no punctuation rule can catch. wordfreq scores candidate splits;
# optional import so the macOS/Vision path (which spaces correctly) and
# installs without it simply skip this.
try:
    from wordfreq import zipf_frequency
    # cached: the same line is re-processed on every frame it sits on
    # screen, and zipf lookups dominate that pass; the vocabulary of a
    # session is small, so the cache converges fast
    _zipf = functools.lru_cache(maxsize=16384)(zipf_frequency)
except ImportError:                                   # pragma: no cover
    _zipf = None
_RUNON_MIN_PART = 3.2     # both halves must be this common (zipf)
# Stricter floor for 3-way splits ("thingandbring" → "thing and bring"):
# three short words have many more cut combinations than two, so every piece
# must be unmistakably common English.
_RUNON_MIN_PART_3 = 3.8
# Floor for the FIRST part of a sentence-initial capitalized split
# ("Theinformant" → "The informant", "Ithink" → "I think"): high enough to
# admit function words/pronouns/contractions while refusing invented compound
# proper nouns like "Wishpower" or "Starlight" even when uncast.
_RUNON_CAP_FIRST = 5.6
# A token this common is left alone. Measured over the repo's own prose:
# at 2.0 the splitter mangled real words with common affixes — "tolerantly"
# (zipf 1.32) → "tolerant ly", "misreads" (1.68) → "mis reads". Genuine OCR
# fusions ("mercyis", "thingandbring", "shaning") all score 0.00, so
# dropping the bar to 1.0 keeps every true split and drops the damage.
_RUNON_IS_WORD = 1.0
_PROPER_CACHE = {"key": None, "words": frozenset(), "by_len": {}}


def _lexicon_state():
    """Known game proper nouns (characters, pronunciations, custom words,
    NPC genders) — cached on settings content. Used both to protect proper
    nouns from sentence-initial splitting and to repair 1-edit OCR slips
    on Windows where the daemon ignores custom_words.txt."""
    settings = VOICES.get("settings", {})
    chars = tuple(VOICES.get("characters", ()))
    pron = tuple(settings.get("pronunciations", ()))
    cw = tuple(settings.get("custom_words", ()))
    fixes = tuple(settings.get("text_fixes", {}).values())
    key = (chars, pron, cw, fixes)
    if _PROPER_CACHE["key"] != key:
        lower = set()
        proper = set()
        for src in (chars, pron, cw, fixes, NPC_GENDERS.keys()):
            for entry in src:
                for w in re.findall(r"[A-Za-z]+", str(entry)):
                    lower.add(w.lower())
                    if len(w) >= 5 and w[0].isupper():
                        proper.add(w)
        by_len = {}
        for w in proper:
            by_len.setdefault(len(w), []).append(w)
        _PROPER_CACHE["key"] = key
        _PROPER_CACHE["words"] = frozenset(lower)
        _PROPER_CACHE["by_len"] = by_len
    return _PROPER_CACHE["words"], _PROPER_CACHE["by_len"]


def _at_sentence_start(s, pos):
    j = pos - 1
    while j >= 0 and s[j] in " \t\"'“”‘’([{<*—-":
        j -= 1
    return j < 0 or s[j] in ".!?…:;"


def _valid_piece(p):
    return len(p) > 1 or p in "ai"


def _split_runon(tok, min_first=_RUNON_MIN_PART):
    """['mercyis'] → ['mercy', 'is'], ['thingandbring'] → ['thing', 'and',
    'bring']; unsplittable tokens come back as-is."""
    if (_zipf is None or len(tok) < 4 or not tok.isalpha()
            or _zipf(tok.lower(), "en") >= _RUNON_IS_WORD):
        return [tok]
    low = tok.lower()
    best = None
    for i in range(1, len(low)):
        a, b = low[:i], low[i:]
        if not (_valid_piece(a) and _valid_piece(b)):
            continue
        fa, fb = _zipf(a, "en"), _zipf(b, "en")
        if fa >= min_first and fb >= _RUNON_MIN_PART:
            if best is None or min(fa, fb) > best[0]:
                best = (min(fa, fb), tok[:i], tok[i:])
    if best:
        return [best[1], best[2]]
    if len(low) >= 7:
        f1_floor = max(min_first, _RUNON_MIN_PART_3)
        best3 = None
        for i in range(1, len(low) - 1):
            a = low[:i]
            if not _valid_piece(a):
                continue
            fa = _zipf(a, "en")
            if fa < f1_floor:
                continue
            for j in range(i + 1, len(low)):
                b, c = low[i:j], low[j:]
                if not (_valid_piece(b) and _valid_piece(c)):
                    continue
                fb, fc = _zipf(b, "en"), _zipf(c, "en")
                if fb >= _RUNON_MIN_PART_3 and fc >= _RUNON_MIN_PART_3:
                    score = min(fa, fb, fc)
                    if best3 is None or score > best3[0]:
                        best3 = (score, tok[:i], tok[i:j], tok[j:])
        if best3:
            return [best3[1], best3[2], best3[3]]
    return [tok]


def repair_runons(s):
    if _zipf is None:
        return s
    protected, _ = _lexicon_state()
    out, pos = [], 0
    for tok in re.split(r"(\W+)", s):
        if not tok:
            continue
        if not tok.isalpha():
            out.append(tok)
        elif tok[0].isupper():
            # Mid-sentence capitals are proper nouns ("Wishpower", "Cindearth")
            # — never split them. Sentence-initial capitals can be fused
            # openers ("Theinformant", "Ithink"): split only when un-protected
            # and led by a function-word-frequency piece.
            if (_at_sentence_start(s, pos) and not tok.isupper()
                    and tok.lower() not in protected):
                parts = _split_runon(tok.lower(), min_first=_RUNON_CAP_FIRST)
                if len(parts) > 1:
                    parts[0] = parts[0].capitalize()
                    out.append(" ".join(parts))
                else:
                    out.append(tok)
            else:
                out.append(tok)
        else:
            out.append(" ".join(_split_runon(tok)))
        pos += len(tok)
    return "".join(out)


def _edit_dist_1(a, b):
    """True if lowercase strings a and b differ by exactly one edit
    (substitution, insertion, deletion, or adjacent transposition)."""
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diffs = [i for i in range(la) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        return (len(diffs) == 2 and diffs[1] == diffs[0] + 1
                and a[diffs[0]] == b[diffs[1]]
                and a[diffs[1]] == b[diffs[0]])
    short, long = (a, b) if la < lb else (b, a)
    i = j = 0
    skipped = False
    while i < len(short) and j < len(long):
        if short[i] == long[j]:
            i += 1
            j += 1
        elif skipped:
            return False
        else:
            skipped = True
            j += 1
    return True


def repair_lexicon(s):
    """Snap 1-edit OCR slips on capitalized proper nouns to known game names
    (Windows only, where RapidOCR ignores custom_words.txt). Only fires when
    the token is not an English word and has a UNIQUE 1-edit match."""
    if _zipf is None:
        return s
    _, by_len = _lexicon_state()
    if not by_len:
        return s

    def repl(m):
        tok = m.group(0)
        low = tok.lower()
        if _zipf(low, "en") >= _RUNON_IS_WORD:
            return tok
        n = len(tok)
        cands = [w for k in (n - 1, n, n + 1) for w in by_len.get(k, ())]
        if any(w.lower() == low for w in cands):
            return tok
        hits = [w for w in cands if _edit_dist_1(low, w.lower())]
        return hits[0] if len(hits) == 1 else tok

    return re.sub(r"\b[A-Z][a-z]{4,}\b", repl, s)


def text_quality(s):
    """Fraction of tokens that are real words — used to pick the best of
    several OCR reads of the SAME line. A read with 'mercy is' scores above
    one with 'mercyis' even when the fused version is far more common."""
    if _zipf is None:
        return 0.0
    toks = re.findall(r"[A-Za-z']+", s)
    if not toks:
        return 0.0
    protected, _ = _lexicon_state()

    def is_good(w):
        low = w.lower()
        if "'" in w:
            # Contractions starting with a capital ("I'u" vs "I'll") must be
            # scored as words rather than passing as proper nouns; possessives
            # of known cast names ("Paimon's") still pass.
            return (w.split("'")[0].lower() in protected
                    or _zipf(low, "en") >= _RUNON_IS_WORD)
        return w[:1].isupper() or _zipf(low, "en") >= _RUNON_IS_WORD

    good = sum(1 for w in toks if is_good(w))
    return good / len(toks)


def best_variant(variants, target_norm):
    """Pick the cleanest OCR read among variants of the same line.

    Includes jitter reads (0.90 similarity — same cutoff as window_verdict),
    not only byte-identical normalizations — otherwise a single-character
    jitter on the firing frame ("I'u take it all…" after "I'll take it all…")
    dropped the clean frame from the vote. Real-word fraction wins first;
    engine confidence breaks ties (and decides on macOS where wordfreq is
    absent)."""
    pool = [v for v in variants
            if same_line(normalize_text(v[0]), target_norm, 0.90)]
    if len(pool) <= 1:
        return pool[0][0] if pool else None
    return max(pool, key=lambda v: (text_quality(v[0]), v[1]))[0]


def repair_punctuation(s):
    s = _ELLIPSIS_RUN.sub("…", s)          # ".." / "..." → one ellipsis glyph
    s = _SPACE_AFTER_PUNCT.sub(r"\1 ", s)
    s = _SPACE_AFTER_DOT.sub(". ", s)
    return _COMMA_MISREAD.sub(",", s)


def _keep_case(rep):
    return lambda m: rep.capitalize() if m.group(0)[0].isupper() else rep


def mark_stage_directions(s):
    """Normalize *cough* to one spelling and drop asterisks used as decoration.

    A paired asterisk around a short phrase is the games' notation for a
    sound the character makes rather than a word they say; an unpaired one
    is emphasis or ornament, and TTS reads it as "asterisk"."""
    s = _STAGE_DIRECTION.sub(lambda m: f"\0{m.group(1)}\0", s)
    s = re.sub(r"[*＊]+", "", s)
    return s.replace("\0", "*")


def fix_ocr_text(s):
    s = re.sub(r"[‘’`´ʼ]", "’", s)      # normalize apostrophe glyph variants
    s = re.sub(r"(\d),(\d)", r"\1\2", s)  # remove commas from numbers (400,000 → 400000)
    s = repair_punctuation(s)           # before word fixes: \b needs spaces
    s = repair_runons(s)                # 'mercyis' → 'mercy is'
    for pat, rep in _OCR_FIXES:
        s = pat.sub(rep, s)
    s = _STRIP_GLYPHS.sub("", s)
    s = mark_stage_directions(s)
    s = _CONTRACTION_RE.sub(
        lambda m: (_CONTRACTIONS[m.group(0).lower()].capitalize()
                   if m.group(0)[0].isupper()
                   else _CONTRACTIONS[m.group(0).lower()]), s)
    # user lexicon for proper nouns OCR keeps mangling ("lason" → "Iason")
    for wrong, right in VOICES.get("settings", {}).get("text_fixes", {}).items():
        s = re.sub(rf"\b{re.escape(wrong)}\b", right, s, flags=re.IGNORECASE)
    s = repair_lexicon(s)
    return re.sub(r"  +", " ", s).strip()


def spoken_form(text):
    """Apply settings.pronunciations — what the TTS hears, not what we log.

    Kokoro phonemizes English spelling rules, so pinyin and romaji names come
    out wrong in predictable ways ("Xiao" → "ZY-ah-oh"); the respellings live
    in voices.json, audited by tools/pronounce_names.py. Matching is
    case-insensitive so OCR case jitter can't miss a name — a name that is
    ALSO an ordinary English word ("Gaming") goes in
    settings.pronunciations_exact, or every "gaming" in prose is respelled too.

    Interjections and stammers are respelled here for the same reason and by
    the same rule: it is what the line SOUNDS like, not what it says, so the
    log, dedupe and casting all keep "Shh" and "W-what" as written. The
    "synth heard:" line in the log is where the respelling shows up.
    """
    for pat, spoken in _pron_patterns():
        text = pat.sub(spoken, text)
    for pat, rep in _INTERJECTIONS:
        text = pat.sub(_keep_case(rep), text)
    text = _LAUGH.sub(_unlaugh, text)
    return _STUTTER.sub(_unstutter, text)


# Compiled per settings-content, not per call: spoken_form runs at least
# twice per spoken line over ~85+ entries, and the f-string + re.escape +
# regex-cache lookup per entry per call was most of its cost. The key is
# the settings CONTENT (the dashboard edits pronunciations live), and
# building it is one dict iteration — far cheaper than what it replaces.
_PRON_CACHE = {"key": None, "pats": []}


def _pron_patterns():
    settings = VOICES.get("settings", {})
    pron = settings.get("pronunciations", {})
    exact = settings.get("pronunciations_exact", [])
    key = (tuple(pron.items()), tuple(exact))
    if _PRON_CACHE["key"] != key:
        ex = set(exact)
        pats = []
        for word, spoken in pron.items():
            # a key ending in "." ("Ms.") can't take a trailing \b: between
            # the period and the following space there is no word boundary,
            # so the entry would never fire. The period is its own right
            # edge.
            tail = r"\b" if word[-1:].isalnum() else ""
            pats.append((re.compile(rf"\b{re.escape(word)}{tail}",
                                    0 if word in ex else re.IGNORECASE),
                         spoken))
        _PRON_CACHE["key"], _PRON_CACHE["pats"] = key, pats
    return _PRON_CACHE["pats"]


# what mark_stage_directions() leaves behind, and the extensions that make a
# settings.sound_effects value a file to play rather than words to speak
_MARKED_DIRECTION = re.compile(r"\*([^*]+)\*")
_EFFECT_SUFFIXES = (".wav", ".mp3", ".flac", ".ogg", ".oga", ".aiff", ".aif")


def speech_parts(text):
    """A line split into ("say", text) and ("play", sound file) pieces.

    `settings.sound_effects` maps the inside of a stage direction to either an
    audio file — Kokoro can't cough, so the only convincing cough is a
    recording — or to a respelling to speak in its place ("cough": "Ahem.").
    A direction with no entry keeps the old behavior and is read as the bare
    word, which for "*sigh*" is what you want anyway.
    """
    effects = {str(k).strip().lower(): v for k, v in
               VOICES.get("settings", {}).get("sound_effects", {}).items()}
    parts, at = [], 0

    def say(s):
        s = re.sub(r"\s+", " ", s.replace("*", " ")).strip()
        if s:
            parts.append(("say", s))

    for m in _MARKED_DIRECTION.finditer(text):
        repl = effects.get(m.group(1).strip().lower())
        if repl is None:
            continue                        # unmapped: stays in the spoken text
        say(text[at:m.start()])
        if str(repl).lower().endswith(_EFFECT_SUFFIXES):
            parts.append(("play", str(repl)))
        else:
            say(str(repl))
        at = m.end()
    say(text[at:])
    return parts


# The health/legal notice both games show at startup. Matched on content, not
# position: it renders as a chrome-free title + prose card, which is exactly
# what a real lore card looks like, so nothing structural tells them apart.
# Several markers rather than one, because a single OCR slip shouldn't hand
# you the whole wall of text read aloud — and it is a wall, ~150 words.
# Kept short deliberately: "epilepticseizures" loses to one l/I slip inside a
# word, which fix_ocr_text only repairs for standalone letters. "epilep" does
# not, and nothing in either game's script says it.
#
# All medical, none from the title. "beforeplaying" would catch "READ BEFORE
# PLAYING" too, but it also catches "Read the notice before playing" — and
# silently eating a real line is a worse failure than reading a four-word
# title, which is all the title alone would ever cost.
_NOTICE_MARKERS = (
    "epilep", "consultyourphysician", "seekmedicalattention",
    "immediatelystopplaying",
)


def boot_notice(text):
    """True for the epilepsy/health warning shown before the title screen."""
    n = normalize_text(text)
    return any(m in n for m in _NOTICE_MARKERS)


def sentences(text):
    """A line split at sentence ends, punctuation kept.

    Kokoro predicts prosody for a whole utterance in one pass, so a long line
    degrades its own opening: "Huh?! You… You're Pell, sailing companion of
    the great captain Ebby!" (shape of the measured real line) hisses through the interjection and into the word
    after it, while "Huh?!" and the rest of the line each come out clean
    synthesized alone. Measured by bisection against the failing line — it is
    not the "!?", not the ellipsis, and not the name's respelling, all of
    which A/B'd identical. Short utterances survive; long ones don't.

    "…" is deliberately not a boundary, exactly as in stream_prefix(): in
    these games it's a pause the typewriter runs straight through, and
    splitting there would chop one spoken thought in half.
    """
    out, at = [], 0
    for m in _SENT_END.finditer(text):
        head = text[at:m.end()]
        if abbrev_end(head, text[m.end():]):
            continue                       # "Mr. Ito" is not two sentences
        out.append(head.strip())
        at = m.end()
    tail = text[at:].strip()
    if tail:
        out.append(tail)
    return out or [text]


def realtime_takes(text):
    """Keep wrapped rows and punctuation together. Bound unusually long reads
    by the codec budget, packing sentences and then splitting at words."""
    group = ""
    for sentence in sentences(text):
        if group and len(group) + len(sentence) + 1 > QWEN_TAKE_LIMIT:
            yield group
            group = ""
        while len(sentence) > QWEN_TAKE_LIMIT:
            end = sentence.rfind(" ", 0, QWEN_TAKE_LIMIT + 1)
            if end <= 0:
                end = QWEN_TAKE_LIMIT
            yield sentence[:end]
            sentence = sentence[end:].lstrip()
        group = (group + " " + sentence).strip()
    if group:
        yield group


def qwen_sentence_mode(parts, combine, realtime=False):
    """One speaker, one short line, no effects or stage-direction boundaries."""
    if len(parts) != 1 or parts[0][0] != "say":
        return None
    if realtime:
        return "realtime"
    text = parts[0][1]
    if sum(1 for s in sentences(text) if _PRONOUNCEABLE.search(s)) < 2:
        return None
    return "combined" if combine and len(text) <= QWEN_COMBINE_LIMIT else "split"


def reader_chunks(text, target=240):
    """A readable page cut into sentence groups the pump can speak as it
    synthesizes, instead of synthesizing the whole page before any sound.

    A full inventory page is ~340 words; synthesized as one utterance the
    voice starts only after every sentence of it has run through Kokoro —
    several seconds of dead air on this Mac, more on Windows, and exactly
    the silence that reads as "it isn't going to read this" (a session sat
    3s on rec_20260812_201800 before the first word, and the user's hand
    was already on the scroll wheel). The first chunk is one sentence, so
    the first sound costs one sentence's synth; later chunks pack to
    ~240 chars — small enough that the synth-ahead in the pump finishes
    well inside the previous chunk's playback, big enough that a page
    stays a handful of clips rather than twenty.

    Boundaries are sentence ends (the sentences() split Kokoro already
    gets), so a chunk handoff lands where a pause belongs anyway; the
    pump's synth-ahead is what keeps that pause from stretching."""
    sents = sentences(text)
    chunks, cur, size = [], [], 0
    for s in sents:
        if cur and (not chunks or size + len(s) > target):
            chunks.append(" ".join(cur))
            cur, size = [], 0
        cur.append(s)
        size += len(s) + 1
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def tts_text(text):
    """The whole TTS-side transform of a line, flattened back to one string
    for logs: respellings, and stage directions with a sound file shown as
    [path] where the synthesizer is handed silence and the file is spliced in
    instead."""
    return format_spoken_parts(speech_parts(spoken_form(text)))


def format_spoken_parts(parts):
    return " ".join(v if kind == "say" else f"[{v}]" for kind, v in parts)


def center_burst(t_line):
    """(mid_delta_dB, side_delta_dB, sustain_s): energy rise after the line
    appeared vs the pre-line baseline, and for how long the mid channel held
    that rise. VO shows as mid rising with side staying flat.

    sustain_s is what tells a centre-panned SFX transient from voiceover
    when neither carries any speechiness: the dialogue-advance click that
    skipped "I was a disappointment." (2026-08-12, mid+13.0 side+1.8,
    VAD peak 0.00) is over in a few 32ms blocks, while even a one-word VO
    line holds its rise for half a second. Counted as smoothed 160ms
    windows sitting ENERGY_MID_BURST over baseline — overlapping windows,
    so a transient's tail inflates the count by up to ~0.13s, which the
    threshold accounts for."""
    # The audio thread appends while we decide. All three windows must
    # see one snapshot, and a deque iterator cannot survive an append.
    history = list(energy_history)
    base_m = [m for t, m, s in history if t_line - 9 <= t < t_line - 1.5]
    base_s = [s for t, m, s in history if t_line - 9 <= t < t_line - 1.5]
    cur = [(m, s) for t, m, s in history if t >= t_line - 1.2]
    if len(base_m) < 30 or len(cur) < 8:
        return 0.0, 0.0, 0.0
    base_m.sort()
    base_s.sort()
    bm, bs = base_m[len(base_m) // 2], base_s[len(base_s) // 2]
    mids = [m for m, s in cur]
    sides = [s for m, s in cur]

    def smoothed(xs):
        return [sum(xs[i:i + 5]) / 5 for i in range(max(1, len(xs) - 4))]

    sm, ss = smoothed(mids), smoothed(sides)
    sustain = sum(1 for x in sm if x - bm >= ENERGY_MID_BURST) * 0.032
    return max(sm) - bm, max(ss) - bs, sustain


def normalize_text(s):
    return "".join(c for c in s.lower() if c.isalnum())


# A sentence end is terminal punctuation (plus any closing quote/bracket)
# followed by whitespace and the start of a new sentence. "3.5" fails the
# lookahead, "Mr. Ito" is caught by _ABBREV. "…" is deliberately NOT a
# boundary: in these games it is a pause the typewriter runs straight
# through, so splitting there would chop one spoken thought in half.
# something the phonemizer can voice: a letter or a digit in any script.
# Punctuation-only pieces produce no phonemes, and kokoro-onnx raises on those.
_PRONOUNCEABLE = re.compile(r"[^\W_]")
_SENT_END = re.compile(r'[.!?]["”’)]?(?=\s+["“‘(]?[A-Z0-9])')
_ABBREV = {"mr", "mrs", "ms", "dr", "st", "sr", "jr", "vs", "etc"}
_ABBREV_RE = re.compile(r"([A-Za-z']+)[.!?]$")


def abbrev_end(head, rest):
    """Does `head` end in an abbreviation's period rather than a sentence's?

    "No." used to be on the list for "No. 7", and that made "No. You
    can't!" one utterance — in dialogue it is a refusal far more often
    than a numbering, so it is an abbreviation only when a number follows.
    """
    m = _ABBREV_RE.search(head.rstrip())
    if not m:
        return False
    w = m.group(1).lower()
    if w == "no":
        return rest.lstrip()[:1].isdigit()
    return w in _ABBREV


def stream_prefix(s):
    """Longest complete-sentence prefix of a line still being typed, or None.

    HSR/Genshin type a line out over a second or more; waiting for the last
    character means the read always lags the game. Once a sentence inside the
    line has closed we can speak that much immediately — the rest is spoken
    afterwards through the extension path, which diffs against what we said.
    """
    best = None
    for m in _SENT_END.finditer(s):
        head = s[:m.end()]
        if len(s[m.end():].strip()) < STREAM_TAIL_MIN:
            continue                       # nothing typed past the boundary
        if abbrev_end(head, s[m.end():]):
            continue
        if len(normalize_text(head)) >= STREAM_HEAD_MIN:
            best = head.rstrip()
    return best


def similar_speaker(a, b):
    """True if two nameplate reads are plausibly the same character.
    OCR drops leading words on stylized plates ('MysteriousGoldy' →
    'Goldy'), so containment counts, not just fuzzy equality."""
    if a == b:
        return True
    na, nb = normalize_text(a or ""), normalize_text(b or "")
    if not na or not nb:
        return not na and not nb
    return na in nb or nb in na or difflib.SequenceMatcher(
        None, na, nb).ratio() >= 0.8


def same_line(a, b, cutoff=0.9):
    """Fuzzy equality for normalized lines — used to collapse repeated log
    entries when OCR jitter makes the same on-screen line read slightly
    differently on each pass."""
    if not a or not b:
        return False
    if a == b:
        return True
    # quick_ratio()/real_quick_ratio() are documented upper bounds on
    # ratio(), so a below-cutoff answer here cannot flip any verdict — it
    # only skips the quadratic pass for pairs that could never match. This
    # runs per row per frame while a chat or readable panel is open, and
    # most pairs are nothing alike.
    sm = difflib.SequenceMatcher(None, a, b)
    if sm.real_quick_ratio() < cutoff or sm.quick_ratio() < cutoff:
        return False
    return sm.ratio() >= cutoff


def _reader_known(n, keys):
    """True if row key `n` is one of `keys`, a clipped piece of one, or
    the same row read slightly differently."""
    if n in keys:
        return True
    if isinstance(n, tuple):
        # Identical comments by two different accounts are both real.
        who, text = n
        return _reader_known(text, {t for user, t in keys if user == who})
    # A scrolled panel clips its TOP message, so the tail of one already
    # read comes back as its own bubble ("City right now" from "…is in
    # Seafeld City right now"). Fuzzy ratio can't see that — a short
    # fragment scores low against the long original — so test containment.
    # The length floor keeps genuine short replies ("Okay").
    if len(n) >= 8 and any(n in o for o in keys):
        return True
    return any(same_line(n, o, 0.9) for o in keys)


def post_continuation(items, previous, known):
    """Keep the sender of a comment whose label just scrolled off the top."""
    if not previous or not same_line(normalize_text(previous[0][1]),
                                     normalize_text(items[0][1])):
        known.clear()
        previous = []
    # At 27s a reply's last line disappeared for three reads, then
    # returned without its label. Prefer remembered text to the tail.
    # The same handle appeared as DreamToNaught and Dream ToNaught.
    # Preserve punctuation and digits: No Copypasta and NoCopypasta+1
    # are two different commenters in this recording.
    handles = {name.replace(" ", ""): name for name, _ in previous if name}
    tail = previous[-1][0] if len(previous) > 1 else None
    for i, (name, text) in enumerate(items):
        old = known.get(normalize_text(text))
        if name is None:
            tail = old or tail
            items[i] = (tail, text)
        else:
            name = handles.setdefault(name.replace(" ", ""), name)
            # A thin initial I can vanish as the thread moves. Only
            # reconcile the label when the same comment overlaps.
            if i and old and len(name) >= 8 and old.lstrip("I") == name.lstrip("I"):
                name = old
            items[i] = (name, text)
    known.update((normalize_text(t), name) for name, t in items[1:] if name)
    return items


def reader_release(items, prev, seen, hold=True, sender=None, *, post=False):
    """One frame of a reading panel → (rows to queue, this frame's rows,
    whether a row is being waited for).

    `items` are the panel's (sender, text) rows in reading order, `prev`
    the normalized rows of the frame before, `seen` the keys already
    queued on this page — added to here. `sender` resolves a row's sender
    label and is called only for rows that are about to be judged for
    reading: a label caught mid fade-in must not be learned as a name.

    A row is queued once it has SETTLED, i.e. read the same on two frames
    running. A row seen the instant it appears is caught mid fade-in and
    read verbatim — that is where "started shan ing (ocation" came from;
    the same text reads at 0.98+ confidence a frame later. The same goes
    for a row caught mid-SCROLL, drawn in half as it slides under the
    panel's clip edge: it OCRs as garbage, or as a fragment dedupe can't
    match against the whole row it becomes. A half-drawn row reads
    differently every frame while it moves, so it can't settle until it
    is whole. Moving is not itself the problem — a row that is fully
    drawn reads the same text wherever it sits and is queued while the
    panel is still moving, which is what we want.

    Settling is per row, and the rows that pass are queued together as
    one spoken item, so a row that settles a frame LATE must not be left
    behind: it would be queued in the next item, after the rows that sit
    below it on the page. Session 2026-12-27 17:39 opened a 19-row note
    and queued it as the page with four rows missing from its middle,
    then those four rows on their own. So while a new row is still
    unsettled and settled new rows sit below it, nothing is queued; the
    frame that settles it queues them all, in page order. With `hold`
    false the rows below go without it, which is how a row that never
    settles is kept from silencing the rest of the page — the caller
    drops `hold` once the wait has run READER_HOLD_MAX.

    Only a row BELOW everything already read can hold the frame. An
    unsettled row above rows that were read is a row already read coming
    back misread (the top row sliding under the clip edge), or an older
    message scrolling into view; either way the rows after it have been
    spoken and waiting cannot put it back in front of them.
    """
    def identity(spk, text):
        return (spk, text) if post else text

    def matches(a, b):
        if type(a) is not type(b):
            return False
        if post:
            return a[0] == b[0] and same_line(a[1], b[1], 0.92)
        return same_line(a, b, 0.92)

    cur = {identity(spk, normalize_text(t)) for spk, t in items}
    # exact membership first: on a motionless panel every row is
    # byte-identical to last frame, and the fuzzy scan is O(rows²)
    settled = {c for c in cur
               if c in prev or any(matches(c, p) for p in prev)}
    rows = []               # (ready to queue, sender, text, key), unread only
    batch = set()           # their keys: a row repeated on this frame is one
    behind = 0              # rows[:behind] have a row already read under them
    for spk, t in items:
        tn = normalize_text(t)
        ready = identity(spk, tn) in settled
        if ready and sender is not None:
            spk = sender(spk)
        # dedupe on text alone for substantial messages — sender label
        # jitter must not requeue the same message; keep sender in the key
        # only for short echoes ("ok")
        n = tn if len(tn) >= 12 else normalize_text((spk or "") + t)
        if len(n) <= 2 or (post and not tn):
            continue
        n = identity(spk, n)
        if _reader_known(n, seen):
            behind = len(rows)
        elif not _reader_known(n, batch):
            batch.add(n)
            rows.append((ready, spk, t, n))
    held = any(not ready and any(r[0] for r in rows[i + 1:])
               for i, (ready, *_) in enumerate(rows) if i >= behind)
    if held and hold:
        return [], cur, True
    new = []
    for ready, spk, t, n in rows:
        if ready:
            seen.add(n)
            new.append((spk, t))
    return new, cur, held


def dialogue_synthesis_text(speaker, text, extension=False):
    if speaker and not extension and accessibility_on("speaker_names"):
        return f"{speaker}. {text}"
    return text


def choice_parts(opts):
    """A prompt as one piece per option, the count spoken with the first."""
    if not accessibility_on("number_choices"):
        return list(opts)
    count = "One choice." if len(opts) == 1 else f"{len(opts)} choices."
    parts = [f"Option {i}, {option}" for i, option in enumerate(opts, 1)]
    return [f"{count} {parts[0]}", *parts[1:]]


def choice_synthesis_text(opts):
    return " … ".join(choice_parts(opts))


def choice_features(opts):
    return ("number_choices",) if accessibility_on("number_choices") else ()


def choice_watched(opts):
    """True for a prompt that must still be on screen when it is read, and
    whose read stops when it leaves: a list of three or more, or a numbered
    one. A plain one- or two-option reply may trail the screen."""
    return len(opts) > 2 or bool(choice_features(opts))


def choice_take(opts):
    """True for a prompt short enough to be one Qwen take. One or two options
    are the player's reply, read with the beat between them. Three or more
    are a menu: Qwen renders a take whole before its first word, and a
    seven-option list is 20 seconds of audio, so choice_stream() renders it
    one option at a time."""
    return len(opts) <= 2


def choice_stream(speech, spk, opts, voice, base_speed):
    """A menu in Qwen, started on its first option: (audio, stream, render).

    Each option is its own take, rendered while the ones before it play, so
    the first word waits for one option and never for the whole list. `audio`
    is what is ready now and `stream` hands the rest to the player, or is
    None when nothing more is coming. No audio at all is logged the way
    try_synth logs it."""
    render = DialogueRender()
    parts = choice_parts(opts)

    def work():
        try:
            for part in parts:
                if render.cancelled.is_set():
                    break
                audio, speed, _ = speech.synth(part, voice, base_speed, dialogue=True)
                # Read after the render: a worker failure has already put
                # the rest of the list on Kokoro.
                render.publish(audio, speed, qwen_actor(speech, voice))
        except Exception as exc:
            render.error = f"{type(exc).__name__}: {exc}"
            if render.ready.is_set() and not render.cancelled.is_set():
                print(f"[choice list stopped — {render.error}]", flush=True)
        finally:
            render.finish()

    threading.Thread(target=work, daemon=True).start()
    render.ready.wait()
    clips, done = render.take()
    if not clips:
        err = render.error or "synthesizer returned no audio"
        text = " … ".join(opts)
        add_event(f"synth failed — {err[:80]}", "yield", spk, text, voice, shot=True)
        print(f"[synth failed — {err}] {text[:60]}", flush=True)
        return None, None, render
    return speech.join(clips), None if done else render, render


def remember_options(recent_lines, speaker, opts):
    # Four slots normally hold the underlying line and up to two replies.
    # A seven-option menu would evict both the line and the first replies.
    # Grow for this prompt only, then return to normal on the next read.
    size = max(DEDUP_WINDOW, len(opts) + 1)
    if recent_lines.maxlen != size:
        recent_lines = deque(recent_lines, maxlen=size)
    for opt in opts:
        remember_line(recent_lines, speaker, normalize_text(opt), stack=True)
    return recent_lines


# An option's tail has to be this many characters before it may stand in for
# the whole option: "Yes." and "No." differ only in their first word, and
# collapsing two short options onto each other would silently drop one.
OPTION_TAIL_MIN = 12


def same_option(a, b):
    """same_line for choice options, and blind to the first word.

    Vision fuses Genshin's choice bullet into the first word of the option
    and returns a different blob almost every pass. One static prompt —
    "I'll go rescue them." — came back as T'ul / @ILL / I'I / TIL / TU /
    rIgo / TIl across ten reads in 40s (2026-08-12 15:48, shots 795-804),
    the screen never changing: the gate re-OCRs because the controller
    hints beside the bubble flicker, and the mangling lands on "I'll" every
    time. An option is short, so a wrong first word drags the whole-string
    ratio under same_line's 0.9 (tu… vs rI… is 0.86) — the prompt then
    reads as a NEW option, re-arms and is spoken a second and third time.
    The tail is the part OCR gets right, so it decides.
    """
    if same_line(normalize_text(a), normalize_text(b)):
        return True
    ta, tb = option_tail(a), option_tail(b)
    return (len(ta) >= OPTION_TAIL_MIN and len(tb) >= OPTION_TAIL_MIN
            and same_line(ta, tb))


def option_tail(s):
    """An option's normalized text with its first word dropped."""
    return normalize_text(" ".join(s.split()[1:]))


def same_spelling(a, b):
    """Compare in place so an accent correction never moves the split
    point used for a spoken prefix. Leave the text and cast keys alone."""
    if a == b:
        return True
    if len(a) != len(b) or (a.isascii() and b.isascii()):
        return False

    def plain(s):
        return "".join(c for c in unicodedata.normalize("NFD", s)
                       if not unicodedata.combining(c))

    return plain(a) == plain(b)


@dataclass
class HeldDialogue:
    """The observation that fired, never the last variant of that read."""
    norm: str
    gray: object
    boxes: tuple

    def same_pixels(self, gray, boxes):
        return gate.still_visible(self.gray, gray, self.boxes, boxes)

    def matches(self, norm, gray, boxes):
        old = self.norm
        if not norm or len(norm) - len(old) >= EXTENSION_MIN:
            return False
        if same_spelling(old, norm) or same_line(old, norm):
            return True
        # "My senior!" / "Mysenjor!" alternated four times in ten seconds
        # after a voiced skip. At eight letters a single i/j swap scores
        # 0.875. The same prompt also read its trailing ! as an l. Don't
        # lower the cutoff for all short replies or numbers.
        short, long = sorted((old, norm), key=len)
        if len(short) >= 8 and long[len(short):] in ("", "l", "i"):
            diff = [(a, b) for a, b in zip(short, long) if a != b]
            if len(diff) == 1 and all(c in "ijl" for c in diff[0]):
                return True
        # In the unstable OCR band, require unchanged pixels in both sets
        # of boxes. Layout alone can't distinguish two successive replies.
        return same_line(old, norm, .70) and self.same_pixels(gray, boxes)


def refire_blocked(key, fired_key, text_left):
    """True if a settled (speaker, norm) key is the line that already went
    through the gate, and must not go through it again.

    The speaker only counts once the fired TEXT has left the screen. It is
    there so two characters answering with one identical line both get read
    — and the second of those is always re-typed, so its text leaves the
    screen first. A nameplate that changes under text that never moved is
    the plate read flickering instead ("Ebby" read as Cyrillic "ЕЬЬу",
    2026-08-12 17:26), and with the speaker counted there, each flip fired
    the static line again. window_verdict is same-character too, so the
    window couldn't catch it either: the flipped read replaced the window,
    the game had long finished its voiceover, and a line the player idled
    on was spoken over and over."""
    if fired_key is None or key[1] != fired_key[1]:
        return False
    if not text_left:
        return True
    return (similar_speaker(key[0], fired_key[0])
            or not key[0] or not fired_key[0])


def remember_line(recent_lines, speaker, norm, stack=False):
    """Put a line into the dedupe window. A DIALOGUE line replaces the
    window — "immediately before" is the contract (see DEDUP_WINDOW), and
    replacing is what lets a character repeat their own line once anyone
    else has spoken in between. A choice read stacks alongside instead
    (stack=True): after one, the window must hold both the option texts
    (the game echoes the picked one as the next line) and the dialogue
    line still on screen — with a one-slot window the option evicted that
    line, and its next OCR jitter variant was spoken a second time."""
    if not stack:
        recent_lines.clear()
    recent_lines.append({"speaker": speaker, "norm": norm})


def extension_speaker(speaker, ext_base, recent_lines):
    """Who speaks the remainder of a line that grew.

    The typewriter never changes speaker mid-line, so a remainder whose
    own nameplate read came back empty belongs to whoever spoke the
    prefix. window_verdict already lets an unread plate continue a named
    speaker's line; without this the remainder was then cast from the
    empty plate, and one line went out in two voices — the speaker's,
    then the narrator's (2026-12-27 15:42). A plate that DID read is never
    overruled."""
    if speaker or not ext_base:
        return speaker
    for e in recent_lines:
        if e["norm"] == ext_base and e["speaker"]:
            return e["speaker"]
    return speaker


def short_followup(text, key, fired_key, yielded):
    """Allow a complete short sentence such as 'Wait!' after a long
    typewriter pause. Require the exact, just-spoken box and nameplate."""
    if not fired_key or key[0] != fired_key[0] or yielded["speaker"] != key[0]:
        return False
    old = fired_key[1]
    if (old != yielded["last_spoken_norm"] or not key[1].startswith(old)
            or not 2 <= len(key[1]) - len(old) < EXTENSION_MIN
            or not text.rstrip().endswith(LINE_END)):
        return False
    return any(normalize_text(text[:m.end()]) == old
               and not abbrev_end(text[:m.end()], text[m.end():])
               for m in _SENT_END.finditer(text))


def window_verdict(new_norm, speaker, recent_lines, *, short_tail=False):
    """Judge a settled line against the recent window. Returns
    (dup, ext_base):

        dup       — jitter variant / repeat → skip
        ext_base  — the prefix we already spoke: the line grew after we
                    spoke a stable prefix (typewriter race), so only the
                    remainder is new
        neither   — a new line, speak it in full
    """
    ext_base = None
    for e in recent_lines:
        o = e["norm"]
        same_spk = similar_speaker(e["speaker"], speaker)
        # SAME CHARACTER only. A repeat is one character saying the same
        # words twice running; two characters saying the same words is a
        # scene, not a duplicate, and it has to be read for both. An
        # unknown nameplate on either side still counts as the same
        # character: the plate flickers out mid-line, and the re-read that
        # follows is the same line, not a new speaker's.
        if not (same_spk or not e["speaker"] or not speaker):
            continue
        # extension FIRST: with sentence streaming, a grown line's
        # remainder can be short enough that the 0.90 fuzzy check below
        # would classify the whole thing as a repeat and the remainder
        # would never be spoken.
        #
        # The same-character gate above is what protects this: a line grows
        # by typewriter and the typewriter never changes speaker mid-line,
        # so before that gate covered extensions too, Paimon's "And then?"
        # made Leyla's own "And then I…" answer look
        # like a continuation of it, and Leyla was cut off at the front.
        if len(new_norm) > len(o) and same_spelling(new_norm[:len(o)], o):
            if not short_tail and len(new_norm) - len(o) < EXTENSION_MIN:
                return True, None
            if ext_base is None or len(o) > len(ext_base):
                ext_base = o
            continue
        if (difflib.SequenceMatcher(None, new_norm, o).ratio() >= 0.90
                or new_norm in o):   # substring too: VFX flicker can
            return True, None        # drop a row, leaving just a tail
        if len(o) >= 30 and o in new_norm and len(new_norm) - len(o) <= 25:
            return True, None   # long recent line wrapped in OCR ghost-junk
        # pure insertion: the new line IS the recent line with junk spliced
        # into the middle — an OCR ghost box re-reading a row it already
        # read lands between the real rows and breaks the contiguity the
        # substring check above needs ("…leave Paimon [Wow, its so majestic
        # Just Flyin] out of breath"). A 25-char splice into an 83-char line
        # also scores 0.869, under the 0.90 ratio. Only equal/delete opcodes
        # means the recent line survives IN ORDER and IN FULL; ≤3 equal runs
        # keeps this to real splices — a coincidental subsequence of a
        # genuinely new line would be shredded into many fragments.
        if len(o) >= 30 and len(o) < len(new_norm) <= 2 * len(o):
            ops = difflib.SequenceMatcher(None, new_norm, o,
                                          autojunk=False).get_opcodes()
            if (all(op[0] in ("equal", "delete") for op in ops)
                    and sum(1 for op in ops if op[0] == "equal") <= 3):
                return True, None
        # fuzzy tail: OCR jitter re-reads the last visual row with a
        # near-miss ("thereetoo" vs "thereatoo") that exact substring
        # checks can't catch
        if len(o) > len(new_norm) >= 12:
            tail = o[-(len(new_norm) + 6):]
            if difflib.SequenceMatcher(None, new_norm, tail).ratio() >= 0.85:
                return True, None
    return False, ext_base


def normalize_speaker(speaker):
    """Normalize quote glyphs but KEEP quotes: a character literally named
    '"Narrator"' is distinct from true narration. Fuzzy-match only within the
    same quoting class so the two can't merge."""
    if not speaker:
        return None
    speaker = speaker.strip()
    for a, b in (("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'")):
        speaker = speaker.replace(a, b)
    # OCR reads the opening quote of a quoted plate with the wrong glyph
    # often enough that `'Tenoyollotzin"` cast as a SECOND character next
    # to `"Tenoyollotzin"` — canonicalize both ends before the quoting
    # class is decided, so the fuzzy match below can see them as one
    speaker = canonical_quotes(speaker)
    if speaker in VOICES["characters"]:
        return speaker
    quoted = len(speaker) >= 2 and speaker[0] == '"' and speaker[-1] == '"'
    known = [k for k in (list(VOICES["characters"].keys()) + ["Narrator"]
                         + VOICES.get("always_voiced", [])
                         + VOICES.get("always_read", []))
             if (k.startswith('"') and k.endswith('"')) == quoted]
    m = difflib.get_close_matches(speaker, known, n=1, cutoff=0.8)
    if m:
        return m[0]
    # OCR drops leading words on stylized plates ("Mysterious Goldy" reads
    # as "Goldy"), which fuzzy matching misses — without this the partial
    # read auto-casts as a SEPARATE character with a different voice
    n_spk = normalize_text(speaker)
    if len(n_spk) >= 4:
        hits = [k for k in known
                if n_spk in normalize_text(k) or normalize_text(k) in n_spk]
        if hits:
            return max(hits, key=len)
    return speaker


# Auto-casting pools: each newly met character claims the next voice not
# already in use, so scenes with several new speakers stay distinguishable.
# Order is claim order: the original 11-per-gender English lineup stays first
# and untouched (so existing casts replay identically), then the rest of
# VOICE_CATALOG in rough order of how cleanly each reads English text — the
# non-English-prefix voices speak English with an accent, not a language
# switch (see the catalog note in tools/webui.py). Left out: bm_george
# (reserved as the narrator default and its release_voice fallback), and the
# pt/es near-duplicates pf_dora/pm_alex/pm_santa/em_santa, whose en-us
# renderings are too close to ef_dora/em_alex/am_santa to tell speakers apart.
VOICE_POOLS = {
    "female": ["af_nova", "af_bella", "af_sarah", "af_sky", "bf_emma",
               "af_jessica", "af_kore", "af_aoede", "bf_alice", "bf_lily",
               "af_alloy",
               "af_heart", "ff_siwis", "jf_alpha", "bf_isabella", "if_sara",
               "hf_alpha", "hf_beta", "ef_dora", "af_river", "jf_gongitsune",
               "zf_xiaoxiao", "zf_xiaobei", "zf_xiaoni", "zf_xiaoyi",
               "jf_nezumi", "jf_tebukuro"],
    "male": ["am_michael", "am_liam", "am_eric", "am_onyx", "am_puck",
             "bm_daniel", "bm_fable", "bm_lewis", "am_fenrir", "am_santa",
             "am_adam",
             "im_nicola", "hm_omega", "hm_psi", "em_alex", "am_echo",
             "jm_kumo", "zm_yunjian", "zm_yunxi", "zm_yunxia", "zm_yunyang"],
}


def auto_cast(speaker, gender, *, avoid=()):
    used = {c["voice"] for c in VOICES["characters"].values()}
    used.update(VOICES["defaults"].values())
    # An opt-in voice participates immediately, even before the built-in
    # pool is exhausted. Existing characters keep their assignments.
    approved = [v for v, pack in VOICES.get("custom_voices", {}).items()
                if pack.get("pool") == gender]
    pool = approved + VOICE_POOLS[gender]
    # A populated cast can exhaust the pool before the post opens.
    # Reuse a voice outside this thread first.
    if avoid:
        pool = [voice for voice in pool if voice not in avoid] or pool
    voice = next((v for v in pool if v not in used), None)
    if voice is None:   # pool exhausted: reuse the least-assigned voice
        counts = {v: sum(1 for c in VOICES["characters"].values()
                         if c["voice"] == v) for v in pool}
        voice = min(pool, key=counts.get)
    VOICES["characters"][speaker] = {"voice": voice, "speed": 1.0, "auto": True}
    save_voices()
    print(f"[auto-cast] {speaker} → {voice} ({gender} guess)", flush=True)
    return voice


SMOKE_LINE = "Voice check, one two three."


def release_voice(voice_id, cast):
    """Undo every reference to a voice that no longer exists.

    A dangling id is not a cosmetic problem: the character cast to it goes
    silent at the moment they speak, and a *default* pointing at one takes
    every unnamed speaker or every narration line with it. Characters go
    back to the auto-caster (which claims a packaged voice on their next
    line); defaults are put back to a packaged voice outright."""
    for char, c in list(cast["characters"].items()):
        if c.get("voice") == voice_id:
            cast["characters"].pop(char)
    fallback = {"female": VOICE_POOLS["female"][0],
                "male": VOICE_POOLS["male"][0], "narrator": "bm_george"}
    for slot, voice in cast.get("defaults", {}).items():
        if voice == voice_id:
            cast["defaults"][slot] = fallback.get(slot, VOICE_POOLS["female"][0])


def remove_voice(speech, voice_id):
    packs = VOICES.get("custom_voices", {})
    if voice_id not in packs:
        return
    cast = {k: dict(VOICES.get(k, {}))
            for k in ("characters", "defaults", "custom_voices")}
    pack = cast["custom_voices"].pop(voice_id)
    release_voice(voice_id, cast)
    try:
        save_voices({**VOICES, **cast})
    except OSError as exc:
        voice_import.update(state="error", voice=None,
                            msg=f"could not remove {voice_id}: {exc}")
        return
    VOICES.update(cast)
    lexicon_stale["flag"] = True
    with speech._lock("_synth_lock"):
        speech.tts.forget_voice(voice_id)
    msg = f"removed {voice_id}"
    # A hand-edited config can refer to the original download, or to a
    # pack shared with another voice. Only remove our own installed copy.
    dest = CUSTOM_VOICES / f"{voice_id}.safetensors"
    try:
        shared = any((STATE / p["file"]).resolve() == dest.resolve()
                     for p in cast["custom_voices"].values())
        if (dest.parent == CUSTOM_VOICES and STATE / pack["file"] == dest
                and CUSTOM_VOICES.resolve() == STATE.resolve() / "voices_custom"
                and not dest.is_symlink() and not shared):
            dest.unlink(missing_ok=True)
        else:
            msg += " (kept shared or external file)"
    except OSError as exc:
        msg += f" (file cleanup failed: {exc})"
    print(f"[voice] {msg}", flush=True)
    voice_import.update(state="ok", voice=None, msg=msg)


def register_custom_voices(speech):
    """Hand every installed voice pack to the TTS engine at startup.

    A pack whose file has gone missing is dropped rather than left to fail
    at the moment a character speaks: an entry that can't synthesize is
    worse than no entry, because the character it is cast to goes silent
    with the reason buried in a traceback."""
    packs = VOICES.get("custom_voices", {})
    dropped = False
    for voice_id in list(packs):
        path = (STATE / packs[voice_id]["file"]).resolve()
        try:
            pack = packs[voice_id]
            if "design" in pack:
                try:
                    pack["design"] = voice_design.settings(pack["design"])
                except ValueError as exc:
                    # A bad knob should not cost the underlying voice or cast.
                    pack.pop("design")
                    print(f"[voice] {voice_id} using dry voice: {exc}", flush=True)
            speech.tts.register_voice(voice_id, path)
            print(f"[voice] {voice_id} ← {path.name}", flush=True)
        except Exception as exc:
            packs.pop(voice_id)
            release_voice(voice_id, VOICES)
            dropped = True
            print(f"[voice] dropped {voice_id}: {exc}", flush=True)
    if dropped:
        save_voices()


def save_packs(packs):
    # Publish a new library to the dashboard only after the disk write.
    save_voices({**VOICES, "custom_voices": packs})
    VOICES["custom_voices"] = packs


def install_voice(speech, src, name=None, key=None, source=None, *,
                  design=None, pool="manual", parts=None):
    """Verify a voice-pack file, install it, and prove it makes sound.

    Two halves of verification, and the second is the one that matters: the
    file can parse to a correctly shaped tensor and still be noise, a
    zeroed pack, or a style vector from a different model — none of which
    is visible until something is synthesized with it. So the pack is only
    written into voices.json after a real line has been synthesized through
    the real engine and come back as audible audio. Anything short of that
    is rolled back, leaving no half-installed voice behind.
    """
    voice_id, dest = voicepack.install(
        src, CUSTOM_VOICES, name=name, key=key, source=source,
        taken=set(VOICE_CATALOG) | set(VOICES.get("custom_voices", {})))
    try:
        with speech._lock("_synth_lock"):
            speech.tts.register_voice(voice_id, dest)
            speed = design["speed"] if design else 1.0
            audio = speech.tts.synth(SMOKE_LINE, voice_id, speed)
        audio = voice_design.process(audio, design)
        if audio is None or len(audio) < 4000:          # <0.17s isn't a line
            raise voicepack.VoiceError(
                "the engine produced no audio from that voice")
        rms = float(speech.np.sqrt(speech.np.mean(
            speech.np.square(speech.np.asarray(audio, dtype="float32")))))
        if not speech.np.isfinite(rms) or rms < 0.005:
            raise voicepack.VoiceError(
                f"that voice synthesizes near-silence (rms {rms:.4f}) — the "
                "data is shaped like a voice but isn't one")
        pack = {"file": dest.relative_to(STATE).as_posix(),
                "source": source or Path(src).name}
        if design:
            pack.update(design=design, pool=pool,
                        parts=[{"voice": v, "weight": w} for v, w in parts])
        save_packs({**VOICES.get("custom_voices", {}), voice_id: pack})
    except Exception:
        speech.tts.forget_voice(voice_id)
        dest.unlink(missing_ok=True)
        raise
    print(f"[voice] installed {voice_id} from {Path(src).name}", flush=True)
    return voice_id, audio


def studio_style(speech, parts, path):
    """Freeze a mix as an independent pack. A source contributes its
    Kokoro tensor only. The designer applies one set of controls per mix."""
    styles = []
    with speech._lock("_synth_lock"):
        for voice, _ in parts:
            if voice not in VOICE_CATALOG and voice not in VOICES.get("custom_voices", {}):
                raise ValueError("A source voice was removed. Choose a new source.")
            styles.append(speech.tts.voice_style(voice))
    if len(parts) == 1:
        arr, weights = styles[0], [1.]
    else:
        arr, weights = voicepack.blend(styles, [w for _, w in parts])
    recipe = " + ".join(f"{w:.3g}*{v}" for (v, _), w in zip(parts, weights))
    voicepack.write_safetensors(path, arr, {"source": recipe})
    return recipe


def studio_change(speech, action, data):
    """Only the orchestrator writes casting, including studio changes."""
    if action == "pool":
        voice, pool = data
        packs = VOICES.get("custom_voices", {})
        if voice not in packs:
            raise ValueError("That voice has been removed")
        save_packs({**packs, voice: dict(packs[voice], pool=pool)})
        return voice
    return install_design(speech, *data)[0]


def install_design(speech, name, parts, design, pool):
    with tempfile.TemporaryDirectory(prefix="hv_design_") as folder:
        path = Path(folder) / "design.safetensors"
        recipe = studio_style(speech, parts, path)
        return install_voice(speech, path, name=name, source=recipe,
                             design=design, pool=pool, parts=parts)


# Honorifics, kinship terms and role nouns that put a gender on a nameplate
# no table lists: "Aunt LePuy" was auto-cast am_liam because "-y" isn't a
# feminine suffix. Titles used for either gender are left out on purpose —
# "Master", "Elder", "Captain", "Doctor" — as are "Young"/"Little"/"Old",
# which only modify the noun after them.
FEMALE_CUES = frozenset("""
    lady madam madame maam miss mrs ms mistress dame aunt auntie aunty
    granny grandma grandmother gran nana mother mom mum mama sister
    daughter wife bride widow queen princess duchess empress countess
    baroness matriarch maiden maid priestess nun girl lass lassie woman
    women gal""".split())
MALE_CUES = frozenset("""
    sir lord mr mister uncle grandpa grandfather gramps father dad papa
    brother son husband groom widower king prince duke emperor count baron
    patriarch monk boy lad man men guy gentleman""".split())
# Words ending "-man" that are not a man: checked before the compound rule.
NOT_MAN = frozenset("human shaman talisman roman german caiman".split())


def title_gender(name):
    """Gender from a title or role word in the nameplate, or None.

    Whole words only, so "Sirena" isn't a "Sir". A possessive ("Prince's
    Maid") describes someone else and is skipped. When cues disagree the
    last one wins: English puts the title first and the head noun last, and
    the head noun is who is speaking. Compounds ending "-woman" count as
    female and "-man" as male ("Fisherman Akira" is not female for her
    "-a"), except the words in NOT_MAN."""
    g = None
    for w in re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)*", name):
        w = w.lower()
        if w.endswith(("'s", "’s")):
            continue
        w = w.replace("'", "").replace("’", "")
        if w in FEMALE_CUES or w.endswith("woman"):
            g = "female"
        elif w in MALE_CUES or (w.endswith("man") and w not in NOT_MAN):
            g = "male"
    return g


def guess_gender(speaker):
    """Documented gender first; name shape only as a last resort.

    settings.genders carries the playable roster's own gender record
    (bodyType, written by tools/pronounce_names.py --write) and NPC_GENDERS
    ships the named NPCs no roster lists. The suffix guess below stays for
    genuinely unknown speakers, but it must never outrank a documented
    entry: it read Paimon — "-on", so "male" — in a male voice for a whole
    session before she was recast by hand. Between the two sits a title or
    role word in the name (title_gender), which is evidence; the suffix
    is a guess."""
    n = speaker.rstrip('"”').strip()
    table = {**NPC_GENDERS, **VOICES.get("settings", {}).get("genders", {})}
    g = {k.lower(): v for k, v in table.items()}.get(n.lower())
    if g in ("female", "male"):
        return g
    g = title_gender(n)
    if g:
        return g
    fem = n.lower().endswith(("a", "ia", "ie", "elle", "ette", "ina",
                              "yn", "i"))
    return "female" if fem else "male"


def pick_voice(speaker):
    # No nameplate, or the game's own unquoted narrator label → narrator.
    # Sentence fragments (misparsed screens) also go to narrator and are
    # never registered as characters.
    if not speaker or speaker.lower() == "narrator":
        return VOICES["defaults"]["narrator"], 1.0
    c = VOICES["characters"].get(speaker)
    if c:
        return c["voice"], c.get("speed", 1.0)
    # A cast assignment beats the sentence heuristics just as it beats
    # junk_speaker. There used to be a third test here, a leading "The ",
    # meant for an organization's title card read as a speaker ("The
    # Xianzhou Alliance"). In 69 session logs it never caught one — those
    # cards are stopped earlier, for want of story chrome, and none seen
    # starts with "The" — while "The Shimmering One" and "The Herta" are
    # nameplates. Length and word count are what a misread line has that
    # a name does not.
    if len(speaker) > 30 or len(speaker.split()) > 4:
        return VOICES["defaults"]["narrator"], 1.0
    # OCR garbage in the speaker slot (`iii`, `Lv. 90`, `???`) must not
    # earn a permanent casting row and a pooled voice — but the LINE is
    # still spoken, as the narrator. Checked only after the cast lookup,
    # so casting a name by hand always beats the filter. The rules and
    # the session-log strings behind them: tools/casting_filter.py.
    if junk_speaker(speaker):
        return VOICES["defaults"]["narrator"], 1.0
    with open(UNKNOWN_LOG, "a", encoding="utf-8") as f:
        f.write(speaker + "\n")
    # documented gender (roster/NPC table) or name-shape guess, then claim
    # a distinct voice; shows as "(auto)" in Casting — override anytime
    return auto_cast(speaker, guess_gender(speaker)), 1.0


class Speech:
    """Owns the TTS engine, sentiment analyzer, and playback."""

    def __init__(self):
        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
        import numpy as np
        import soundfile as sf
        self.np, self.sf = np, sf
        self.tts = backend.create_tts()
        from voice_lab.qwen import Qwen, start_realtime, start_with_qwen
        self.qwen = Qwen(realtime=start_realtime()) if start_with_qwen() else None
        self.prediction = Prediction()
        self.combat = CombatDialogue()
        self.timed = deque()
        # Retain only scalar timings, never the audio, render or transcript.
        self.match_timings = deque(maxlen=1000)
        self.adaptive = AdaptiveOCR()
        self.combine_sentences = False
        if self.qwen:
            print("Qwen3-TTS enabled for dialogue and Test TTS", flush=True)
        else:
            print("Kokoro enabled for dialogue and Test TTS", flush=True)
        self.player = backend.create_player(DEVICES)
        self._stream = None
        self._pcm = None
        self.sia = SentimentIntensityAnalyzer()
        self.t_play = None
        self._qr = False
        self._features = ()
        self.hud_cue = None
        self._prompt = None
        self._effects = {}                # sound file → decoded 24k mono
        self._synth_lock = threading.Lock()
        self._play_lock = threading.RLock()

    def switch_dialogue(self, engine, *, realtime=False):
        """Change only the running reader, without altering the saved cast."""
        from voice_lab.qwen import Qwen, setup_hint
        if os.environ.get("HOYOVOICE_BACKEND") == "replay":
            raise RuntimeError("Engine changes are unavailable during replay.")
        if engine not in ("qwen", "kokoro"):
            raise ValueError("Choose Qwen3-TTS or Kokoro.")
        old = self.qwen
        if engine == "qwen":
            if old and not old.failed and old.realtime == realtime:
                return
            from voice_lab.qwen import realtime_hint
            hint = setup_hint() or (realtime and realtime_hint())
            if hint:
                raise RuntimeError(hint)
        if self.playing:
            raise RuntimeError("Wait for the current line to finish or pause the reader.")
        self.prediction.reset()
        self.combat.reset()
        self.qwen = Qwen(realtime=realtime) if engine == "qwen" else None
        if old:
            old.close()
        print(f"[dialogue engine] {engine} realtime={realtime}", flush=True)
        self.warm_qwen()

    def warm_qwen(self):
        # The worker has its own lock. Loading the GPU model should neither
        # block Kokoro menus nor depend on the reader starting paused.
        if self.qwen:
            threading.Thread(target=self.qwen.synth,
                             args=("Ready.", "Serena", "Speak naturally."), daemon=True).start()

    def warm_up(self):
        """Do the first inference while paused. Don't queue behind a real read."""
        if not self._synth_lock.acquire(blocking=False):
            return
        try:
            if not observing["on"]:
                self.tts.synth("Ready.", "af_heart", 1.0)
        except Exception as exc:
            # A cold read can still succeed after a transient load error.
            print(f"[speech warm-up skipped: {exc}]", flush=True)
        finally:
            self._synth_lock.release()

    @property
    def playing(self):
        # A choice, HUD prompt or extension must not steal a sentence gap.
        return bool(getattr(self, "timed", None)) or self._sounding()

    def _sounding(self):
        return getattr(self, "_stream", None) is not None or self.player.playing

    @property
    def qr_playing(self):
        """True only while a reader-queue item is ACTUALLY sounding. The
        raw flag survives natural end-of-playback, which made 'is a read in
        flight?' checks lie."""
        return self._qr and self.player.playing

    @property
    def screen_playing(self):
        return "read_screen" in self._features and self.playing

    def screen_audio(self, text):
        # Menu labels are literal text. Don't interpret them as stage
        # directions or log a failed chunk through try_synth.
        voice = VOICES["defaults"]["narrator"]
        design = VOICES.get("custom_voices", {}).get(voice, {}).get("design")
        return self._render(text, voice, 1., design, literal=True)[0]

    def sentiment_speed(self, text):
        """Map sentiment to delivery pace: excited slightly faster, somber slower."""
        comp = self.sia.polarity_scores(text)["compound"]
        mult = 1.0 + 0.06 * comp
        if text.count("!") >= 1 and comp >= 0:
            mult += 0.03
        if "…" in text or "..." in text:
            mult -= 0.03
        return max(0.9, min(1.12, mult))

    def _lock(self, name, reentrant=False):
        lock = self.__dict__.get(name)
        if lock is None:
            lock = threading.RLock() if reentrant else threading.Lock()
            self.__dict__[name] = lock
        return lock

    def stop(self, *, keep_timed=False):
        with self._lock("_play_lock", reentrant=True):
            if not keep_timed and getattr(self, "timed", None):
                for line in self.timed:
                    line.render.cancelled.set()
                    if not line.started:
                        line.event.update(action="queue cleared", cls="skip")
                        line.timing["outcome"] = "cleared"
                self.timed.clear()
            if not keep_timed and hasattr(self, "prediction"):
                self.prediction.reset()
            if getattr(self, "_stream", None) is not None:
                self._stream.cancelled.set()
                self._stream = None
            if getattr(self, "_pcm", None) is not None:
                self._pcm.close()
                self.flush_realtime_recording()
                self._pcm = None
            interrupted = self.player.stop()
            self._features = ()
            self.hud_cue = None
            self._prompt = None
            self._qr = False
            # if a recorded clip was cut short (yield/interrupt), trim it in the mix
            if interrupted and recording["on"] and recording["clips"]:
                last = recording["clips"][-1]
                if last.get("end") is None:
                    last["end"] = time.monotonic() - recording["t0"]
            self.t_play = None

    def stop_disabled_features(self):
        with self._play_lock:
            if any(not accessibility_on(key) for key in self._features):
                self.stop()

    def check_prompt(self, visible):
        # Two misses, just like settling a new prompt. A single OCR miss
        # should not cut a long menu in half. Manual repeats have no prompt.
        with self._play_lock:
            if self._prompt is None:
                return
            if not self.playing:
                self._prompt = None
            elif same_option(visible, self._prompt):
                self._prompt_missed = False
            elif self._prompt_missed:
                self.stop()
            else:
                self._prompt_missed = True

    def effect(self, path):
        """A stage-direction sound, decoded once and resampled to the synth
        rate. A file that won't load isn't worth losing the line over: the
        read goes ahead without it, and the failure is logged once."""
        if path not in self._effects:
            p = Path(path).expanduser()
            try:
                audio, sr = self.sf.read(str(p if p.is_absolute() else STATE / p),
                                         dtype="float32", always_2d=True)
                audio = audio.mean(axis=1)
                if sr != 24000:             # linear is plenty for a one-shot
                    n = round(len(audio) * 24000 / sr)
                    audio = self.np.interp(
                        self.np.linspace(0, len(audio) - 1, n),
                        self.np.arange(len(audio)), audio).astype("float32")
                self._effects[path] = audio
            except Exception as e:
                print(f"sound effect {path!r}: {e}", flush=True)
                self._effects[path] = None
        return self._effects[path]

    def trim(self, audio, lead=800):
        """Kokoro's silence padding off both ends. Cheap on its own, but the
        point is control: a spliced line's pauses should be the ones we chose,
        not two clips' padding back to back."""
        if audio is None or not len(audio):
            return audio
        loud = self.np.where(self.np.abs(audio) > SILENCE)[0]
        if not len(loud):
            return audio
        return audio[max(loud[0] - lead, 0):loud[-1] + lead * 2]

    def join(self, pieces):
        """Splice synthesized pieces with a sentence-length pause between
        them. One piece is the common case and passes through untouched."""
        if not pieces:
            return None
        if len(pieces) == 1:
            return pieces[0]
        gap = self.np.zeros(int(24000 * SENTENCE_GAP), dtype="float32")
        return self.np.concatenate(
            [x for p in pieces for x in (p, gap)][:-1])

    def try_synth(self, spk, text, voice, base_speed=1.0, *, dialogue=False, note=None):
        """synth() for the callers on the orchestrator thread, where an
        exception is the whole session: the reading pump and the choice
        reader synthesize inline, and one chunk kokoro rejected took the
        process down with `need at least one array to concatenate`. The
        failure is logged the way the speculative path logs its own, and
        the caller gets (None, None, 0) — the line is dropped, not the
        app."""
        try:
            return self.synth(text, voice, base_speed, dialogue=dialogue, note=note)
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            add_event(f"synth failed — {err[:80]}", "yield", spk, text,
                      voice, shot=True)
            print(f"[synth failed — {err}] {text[:60]}", flush=True)
            return None, None, 0

    def synth(self, text, voice, base_speed=1.0, *, stream=None, dialogue=False, note=None):
        pack = VOICES.get("custom_voices", {}).get(voice, {})
        actor, shade = None, ""
        qwen = getattr(self, "qwen", None) if dialogue else None
        if qwen and not qwen.failed:
            actor, shade = qwen_cast(voice, qwen)
        audio, speed, elapsed = self._render(text, voice, base_speed, pack.get("design"),
                                             stream=stream, actor=actor, note=note, qwen=qwen,
                                             shade=shade)
        if audio is not None:
            stats["synth_ms"].append(elapsed)
        return audio, speed, elapsed

    def _render(self, text, voice, base_speed, design, *, preview=False,
                literal=False, stream=None, actor=None, note=None, qwen=None, shade=""):
        # Sentiment sees the original words, before name respelling.
        pace = design["speed"] if design else 1.
        speed = kokoro_speed = round(base_speed * pace * self.sentiment_speed(text), 3)
        t0 = time.monotonic()
        audible = False
        pieces = []
        parts = [("say", text)] if literal else speech_parts(spoken_form(text))
        from voice_lab.qwen import delivery, label, shaded
        realtime = actor and getattr(qwen, "realtime", False) and len(parts) == 1
        combined = (actor and self.combine_sentences
                    and qwen_sentence_mode(parts, True) == "combined")
        if actor and note is None:
            note = delivery(text, self.sia.polarity_scores(text)["compound"])
        for kind, val in parts:
            if kind == "play":
                pieces.append(self.effect(val))
                continue
            if realtime and _PRONOUNCEABLE.search(val):
                clip = None
                with self._lock("_synth_lock"):
                    for take in realtime_takes(val):
                        clip = qwen.synth(take, actor, note, stream=stream)
                        if stream and stream.cancelled.is_set():
                            return None, 1., 0
                        if clip is None:
                            break
                        pieces.append(clip)
                if clip is None and not (stream and stream.pcm):
                    # Nothing was released. A complete fallback is still safe.
                    return self._render(text, voice, base_speed, design)
                # Never repeat an already-published opening in another voice.
                audio = self.np.concatenate(pieces) if pieces else None
                return audio, 1., int((time.monotonic() - t0) * 1000)
            lines = [val] if combined else [s for s in sentences(val) if _PRONOUNCEABLE.search(s)]
            # An effect, a split stage direction, or a short opening keeps
            # the old single-buffer path. Pace was computed for the whole
            # utterance above and never changes at sentence boundaries.
            streaming = stream is not None and len(parts) == 1 and len(lines) > 1
            for sentence in lines:
                with self._lock("_synth_lock"):
                    if stream and stream.cancelled.is_set():
                        return None, speed, 0
                    clip = qwen.synth(sentence, actor, note) if actor else None
                    # A combined Qwen failure must also restore Kokoro's
                    # sentence splitting, even if this was the first clip.
                    retry_line = actor and clip is None and (combined or (pieces and not streaming))
                    if clip is None and not retry_line:
                        actor = None
                        clip = self.tts.synth(sentence, voice, kokoro_speed)
                if retry_line:
                    # Nothing has been published. Redo the whole line in one
                    # voice after releasing the lock, including the opening.
                    audio, speed, _ = self._render(text, voice, base_speed, design, stream=stream)
                    return audio, speed, int((time.monotonic() - t0) * 1000)
                # Qwen controls its own pace. Only Kokoro uses saved voice
                # effects: a Qwen clip gets its voice's shade instead.
                speed = 1. if actor else kokoro_speed
                clip = self.trim(clip)
                clip = shaded(clip, shade) if actor else voice_design.process(clip, design)
                if streaming and not pieces:
                    streaming = clip is not None and len(clip) >= STREAM_MIN_SAMPLES
                if streaming:
                    stream.publish(clip, speed, label(actor, shade) if actor else None)
                pieces.append(clip)
                if preview and clip is not None and self.np.any(self.np.abs(clip) > SILENCE):
                    audible = True
        # A recorded sound effect alone is not a successful voice audition.
        if preview and not audible:
            raise ValueError("No audible speech. Try a line with words or another voice.")
        audio = self.join([p for p in pieces if p is not None and len(p)])
        return audio, speed, int((time.monotonic() - t0) * 1000)

    def preview(self, text, parts, design):
        # A private pack keeps a preview independent of a concurrent delete.
        # Never go through play(): no stop, recording clip or gameplay stats.
        with tempfile.TemporaryDirectory(prefix="hv_audition_") as folder:
            path = Path(folder) / "preview.safetensors"
            studio_style(self, parts, path)
            voice = "_audition_" + path.parent.name
            try:
                self.tts.register_voice(voice, path)
                audio, _, _ = self._render(text, voice, 1., design, preview=True)
            finally:
                self.tts.forget_voice(voice)
        if not self.np.isfinite(audio).all():
            raise ValueError("Invalid audio. Try another voice.")
        buf = io.BytesIO()
        self.sf.write(buf, self.trim(audio), 24000, format="WAV", subtype="PCM_16")
        return buf.getvalue()

    def _play_clip(self, audio, *, pcm=False):
        # If the continuous device failed to open, even a mid-word block
        # can land here. Only complete sentences have padding to trim.
        if not pcm:
            audio = self.trim(audio)
        self.sf.write(WAV, audio, 24000)
        self.player.play(WAV, audio, 24000)
        started = time.monotonic()
        self._next_clip = started + len(audio) / 24000 + (0 if pcm else SENTENCE_GAP)
        if recording["on"]:
            offset = started - recording["t0"]
            clip = recording["scratch"] / f"{len(recording['clips']):04d}.wav"
            import shutil
            shutil.copy(WAV, clip)
            recording["clips"].append(
                {"file": str(clip), "start": offset, "end": None})
        return started

    def flush_realtime_recording(self):
        """Freeze only the audio given to the device, including underruns.
        Called under _play_lock at end, interruption or recording stop."""
        pcm = getattr(self, "_pcm", None)
        if pcm is None or pcm.recorded is None or not recording["on"]:
            return
        blocks, pcm.recorded = pcm.recorded, None
        if not blocks:
            return
        clip = recording["scratch"] / f"{len(recording['clips']):04d}.wav"
        self.sf.write(clip, self.np.concatenate(blocks), pcm.rate)
        recording["clips"].append({"file": str(clip),
                                   "start": self.t_play - recording["t0"],
                                   "end": time.monotonic() - recording["t0"]})

    def play(self, audio, qr=False, *, features=(), prompt=None, listen_since=None,
             stream=None, timed=False):
        if audio is None or not len(audio):
            return
        with self._lock("_play_lock", reentrant=True):
            self.stop(keep_timed=timed)
            self._qr = qr
            self._features = features
            self._prompt = prompt
            self._prompt_missed = False
            pcm = getattr(stream, "pcm", False)
            if pcm:
                from realtime_output import RealtimeOutput
                try:
                    self._pcm = RealtimeOutput(self.player, audio, recording["on"])
                except Exception as exc:
                    print(f"[Qwen Realtime] output unavailable, using clip playback: {exc}",
                          flush=True)
            self.t_play = (time.monotonic() if getattr(self, "_pcm", None) is not None
                           else self._play_clip(audio, pcm=pcm))
            self._stream = stream
            self.listen_since = self.t_play + 0.2 if listen_since is None else listen_since

    def enqueue_timed(self, line, *, engine="Kokoro"):
        with self._play_lock:
            if self.timed:
                self.timed[-1].close(line.start)
            else:
                self.stop(keep_timed=True)
            line.queued = time.monotonic()
            line.timing.update(id=line.event.get("id"), time=line.event.get("t"),
                               engine=engine, queued_ms=line.ms(line.queued),
                               predicted=line.predicted, confirmed_ms=line.ms(line.confirmed),
                               ahead=len(self.timed), outcome="queued")
            self.match_timings.append(line.timing)
            self.timed.append(line)
            self.advance_timed()

    def advance_timed(self):
        # Listen while each subtitle is visible, even behind a long take.
        # Only the head may touch the player. The watcher also drains
        # streams, so never wait for synthesis or recognition here.
        for line in self.timed:
            if not line.started or LATE_YIELD:
                line.waiting = line.check(allow_preview=LATE_YIELD)
        while self.timed:
            line = self.timed[0]
            if line.head is None:
                line.head = time.monotonic() if line.timing["ahead"] else line.queued
            if line.started and not self._sounding():
                self.timed.popleft()
                continue
            if line.matched and (not line.started or LATE_YIELD):
                line.timing["outcome"] = "yielded" if line.started else "skipped"
                line.render.cancelled.set()
                if line.started:
                    self.stop(keep_timed=True)
                    stats["yielded"] += 1
                    line.event.update(action="yielded to matching VO", cls="yield")
                else:
                    stats["skipped_voiced"] += 1
                    line.event.update(action="skipped (matching VO)", cls="skip")
                    if line.fast:
                        self.combat.voiced += 1
                    if line.predicted:
                        self.prediction.discarded += 1
                self.timed.popleft()
                continue
            render = line.render
            if not line.started and line.waiting and render.first_audio is not None:
                line.timing["held"] = True
            if line.started or line.waiting or not render.ready.is_set():
                return
            allowed = time.monotonic()
            clips, done = render.take()
            if not clips and line.retry:
                # A speculative Qwen take failed before publishing audio.
                # Keep its place while the normal fallback renders.
                self.prediction.discarded += 1
                line.predicted = False
                line.timing["retry"] = True
                line.render = DialogueRender()
                threading.Thread(target=line.render.run, args=(self, *line.retry, False),
                                 kwargs={"note": line.note}, daemon=True).start()
                line.retry = None
                return
            if not clips:
                line.timing["outcome"] = "synth_failed"
                line.event.update(action=f"synth failed — {render.error or 'no audio'}", cls="yield")
                self.timed.popleft()
                continue
            path = line.release_path(allowed)
            self.play(self.join(clips), features=line.features,
                      stream=None if done else render, timed=True)
            line.started = True
            line.log_start(allowed, self.t_play, path)
            if line.timing["engine"] == "Qwen-Realtime":
                line.timing["pcm"] = render.pcm
            line.event.update(action=line.kind, cls="spoken", speed=render.speed,
                              mixed=render.mixed)
            if line.fast:
                self.combat.accelerated += 1
            if line.observed_at is not None and render.pcm:
                self.prediction.played(line.observed_at, self.t_play, line.predicted)
            name = line.event["speaker"]
            story = remember_story(name, line.text, dialogue=True, acted=True)
            if line.note is not None and self.qwen and not self.qwen.failed:
                story.note = line.note
                if not line.continuation:
                    self.qwen.continuity.played(name, line.cue, self.t_play)
            render.event = line.event
            stats["spoken"] += 1
            return

    def advance_dialogue(self):
        """Called after the late VO check under the same lock. Never wait
        for the render here, or the watcher couldn't interrupt playback."""
        if self._stream is None:
            return
        if getattr(self, "_pcm", None) is not None:
            if self._pcm.feed(self._stream):
                self._pcm.close()
                self.flush_realtime_recording()
                self._pcm = self._stream = None
            return .02
        remaining = self._next_clip - time.monotonic()
        if remaining > 0:
            return min(.05, remaining)
        if self.player.playing:
            return .01
        clips, done = self._stream.take()
        if clips:
            # Keep the original t_play, VO window, log entry and Repeat.
            due = self._next_clip
            started = self._play_clip(self.join(clips), pcm=self._stream.pcm)
            if self._stream.event is not None:
                self._stream.event["mixed"] = self._stream.mixed
            if started - due > .1:  # two watcher ticks beyond the planned gap
                print(f"[dialogue stream] next clip {(started - due) * 1000:.0f} ms late",
                      flush=True)
        if done:
            self._stream = None
        elif not clips:
            return .01

    def say(self, text, voice, base_speed=1.0, *, note=None, features=()):
        if getattr(getattr(self, "qwen", None), "realtime", False) and qwen_actor(self, voice):
            started = time.monotonic()
            self.stop()
            render = DialogueRender()
            threading.Thread(target=render.run, args=(self, text, voice, base_speed, True),
                             kwargs={"note": note}, daemon=True).start()
            render.ready.wait()
            clips, done = render.take()
            if not clips:
                print(f"[Qwen Realtime] {render.error or 'No speech to play'}", flush=True)
                return None
            self.play(self.join(clips), features=features, stream=None if done else render)
            return round(1000 * (time.monotonic() - started)), render.speed
        audio, speed, synth_ms = self.synth(text, voice, base_speed, dialogue=True, note=note)
        self.play(audio, features=features)
        return synth_ms, speed


def shift_offset(t, gaps):
    """A wall-clock offset moved onto the recorded timeline.

    The video loses every capture gap; the audio stream doesn't, and the
    mux cuts the same windows out of it. So a clip stamped in wall time
    has to come back by everything that was removed before it. A clip that
    started *inside* a gap collapses onto its leading edge."""
    shift = 0.0
    for g in gaps:
        if t >= g["t1"]:
            shift += g["t1"] - g["t0"]
        elif t > g["t0"]:
            shift += t - g["t0"]
    return max(0.0, t - shift)


def probe_duration(path):
    """Seconds of video in a file, or None if ffprobe can't say."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "format=duration:stream=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=20)
        for line in r.stdout.split():
            if line not in ("N/A", ""):
                return float(line)
    except (subprocess.SubprocessError, ValueError, OSError):
        pass
    return None


def measure_gaps(parts, s0, durations=None):
    """Where the capture was down, measured rather than assumed.

    Each part records the wall-clock offset it STARTED at. How much video
    it then actually contains only ffprobe knows — the frame file can stop
    updating well before the encoder does, so the stall the watchdog timed
    is longer than the video that went missing (measured: 10.4s waited,
    6.2s of video lost, and the 4.2s difference came straight off the sync
    of everything after it). The gap before part i is therefore the wall
    time between the end of part i-1's video and the start of part i."""
    gaps, prev_end = [], None
    for i, p in enumerate(parts):
        dur = durations[i] if durations is not None else probe_duration(p["file"])
        if prev_end is not None:
            g = max(0.0, p["t"] - prev_end)
            if g > 0.05:
                gaps.append({
                    "t0": prev_end, "t1": p["t"],
                    "a0": s0 + int(prev_end * AUDIO_BYTES_PER_SEC) // 4 * 4,
                    "a1": s0 + int(p["t"] * AUDIO_BYTES_PER_SEC) // 4 * 4})
        if dur is None:
            return gaps          # can't measure further; cut nothing more
        prev_end = p["t"] + dur
    return gaps


def audio_keep_ranges(s0, s1, gaps):
    """Byte ranges of the PCM stream that have video behind them.

    The capture can die and be respawned mid-take; the audio stream never
    stops. Pairing the whole of one with the gapped other is what made a
    28s video carry 265s of sound, so the windows where nothing was
    captured come out of the audio as well."""
    keep, cursor = [], s0
    for g in sorted(gaps, key=lambda g: g["a0"]):
        a0, a1 = min(max(g["a0"], s0), s1), min(max(g["a1"], s0), s1)
        if a0 > cursor:
            keep.append((cursor, a0))
        cursor = max(cursor, a1)
    if s1 > cursor:
        keep.append((cursor, s1))
    return keep


def new_take(folder, stamp):
    """Reserve separate work files for each take, including failed ones."""
    folder.mkdir(parents=True, exist_ok=True)
    CLIPS.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        stem = f"rec_{stamp}" + (f"_{n}" if n > 1 else "")
        if not (any(folder.glob(f"{stem}*.mp4")) or
                any(folder.glob(f"{stem}_raw*.mkv"))):
            break
        n += 1
    scratch = Path(tempfile.mkdtemp(dir=CLIPS, prefix=stem + "-"))
    return folder / f"{stem}_raw.mkv", scratch


def concat_parts(parts):
    """The complete video, or an error. Never substitute a single segment."""
    paths = [Path(p) for p in parts]
    if not paths or any(not p.stat().st_size for p in paths):
        raise OSError("empty or missing video segment")
    if len(paths) == 1:
        return paths[0]
    first = paths[0]
    listing = first.with_suffix(".parts.txt")
    joined = first.with_suffix(".joined.mkv")
    # ffmpeg resolves these generated leaf names against the list's folder.
    # A quote in the user's home or video path must not break its syntax.
    with listing.open("x", encoding="utf-8") as fh:
        for path in paths:
            fh.write(f"file '{path.name}'\n")
    try:
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-xerror",
             "-f", "concat", "-i", str(listing), "-c", "copy", "-n", str(joined)],
            capture_output=True, check=True)
    finally:
        listing.unlink(missing_ok=True)
    return joined


# Audio tracks of a saved recording, in order. The mix is first and the
# default, so any player that plays one track plays what the session sounded
# like. The other two exist for diagnosis: with our own speech mixed in, a
# replay hears every line we read as if the game had voiced it, and a gate
# change can only be compared against the old gate, never against what the
# game actually played (2026-11-12, measuring the VAD on rec_20261112_145744).
# tools/replay.py picks the "game" track by this title.
RECORDING_TRACKS = ("mix", "game", "tts")


def clip_mix(cmd, clips, first, base_ms=0):
    """Return the speech filter graph and append its inputs to cmd."""
    filters, labels = [], []
    for i, c in enumerate(clips, first):
        cmd += ["-i", c["file"]]
        if "mixed_ms" in c:
            ms, prep = c["mixed_ms"], ""
        else:
            ms = int(c["start"] * 1000)
            trim = (f"atrim=0:{max(c['end'] - c['start'], 0.05):.3f},"
                    if c.get("end") is not None else "")
            prep = (f"{trim}aresample=48000,aformat=channel_layouts=stereo,"
                    "volume=2.5,alimiter=limit=0.95,")  # Kokoro is quiet
        ms -= base_ms
        filters.append(f"[{i}:a]{prep}adelay={ms}|{ms}[a{i}]")
        labels.append(f"[a{i}]")
    filters.append("".join(labels) + f"amix=inputs={len(clips)}:normalize=0")
    return ";".join(filters)


def batch_clips(clips, work):
    """Bound both open inputs and the Windows command line.

    186 ordinary clip paths already filled CreateProcess's 32,767 chars.
    A 48-input batch leaves room for 260-character paths and the graph.
    Each temporary mix starts at its first clip, so later batches need
    no hours of leading silence. Preserve float precision and apply the
    voice gain and limiter only once, before combining the batches.
    """
    level = 0
    while len(clips) > 48:
        mixed = []
        for i in range(0, len(clips), 48):
            group = clips[i:i + 48]
            start = min(c["mixed_ms"] if "mixed_ms" in c
                        else int(c["start"] * 1000) for c in group)
            path = Path(work) / f"mix-{level}-{i}.wav"
            cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-xerror"]
            graph = clip_mix(cmd, group, 0, start)
            subprocess.run(cmd + ["-filter_complex", graph + "[batch]",
                                  "-map", "[batch]", "-c:a", "pcm_f32le",
                                  "-rf64", "auto", str(path)],
                           check=True, capture_output=True)
            mixed.append({"file": str(path), "mixed_ms": start})
            for c in group:
                if "mixed_ms" in c:
                    Path(c["file"]).unlink()
        clips = mixed
        level += 1
    return clips


def mux_command(raw, game_slice, clips, out, game_s):
    """The ffmpeg call that writes a recording: video, then mix / game / tts.

    With no clips there is nothing to mix, and the file carries the game
    audio alone, titled "game" — a silent tts track and a mix identical to
    the game would be two copies of nothing. Pure, so
    tools/test_recording_tracks.py can pin the layout.
    """
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error",
           "-xerror", "-abort_on", "empty_output_stream", "-i", str(raw),
           "-f", "s16le", "-ar", "48000", "-ac", "2", "-i", str(game_slice)]
    if not clips:
        return cmd + ["-map", "0:v", "-map", "1:a",
                      "-metadata:s:a:0", "title=game",
                      "-metadata:s:a:0", "handler_name=game",
                      "-c:v", "copy", "-c:a", "aac", "-y", str(out)]
    graph = clip_mix(cmd, clips, 2)
    # Pad silence after the last read, but also trim speech crossing Stop.
    graph += (f",apad=whole_dur={game_s:.6f},atrim=end={game_s:.6f},"
              "asplit[tts_mix][tts];"
              "[1:a][tts_mix]amix=inputs=2:normalize=0:duration=first[mix]")
    cmd += ["-filter_complex", graph,
            "-map", "0:v", "-map", "[mix]", "-map", "1:a", "-map", "[tts]"]
    for k, title in enumerate(RECORDING_TRACKS):
        cmd += [f"-metadata:s:a:{k}", f"title={title}",
                f"-metadata:s:a:{k}", f"handler_name={title}",
                f"-disposition:a:{k}", "default" if k == 0 else "0"]
    return cmd + ["-c:v", "copy", "-c:a", "aac", "-y", str(out)]


def copy_game_audio(dst_path, keep):
    """A partial read can still produce a playable MP4 with a missing track."""
    n = 0
    with open(AUDIO_PCM, "rb") as src, open(dst_path, "xb") as dst:
        for a0, a1 in keep:
            src.seek(a0)
            remaining = a1 - a0
            while remaining > 0:
                b = src.read(min(1 << 20, remaining))
                if not b:
                    raise OSError("incomplete game audio")
                dst.write(b)
                n += len(b)
                remaining -= len(b)
    if not n or n % 4:
        raise OSError("empty or incomplete game audio")
    return n


def mux_recording(parts, clips, out, s0, s1, scratch=None):
    """Publish only a finished take. Keep the sources on every failure."""
    out = Path(out)
    staged = out.with_suffix(".partial.mp4")
    try:
        if scratch is None:
            CLIPS.mkdir(parents=True, exist_ok=True)
            scratch = Path(tempfile.mkdtemp(dir=CLIPS, prefix=out.stem + "-"))
        game_slice = scratch / "game.pcm"
        durations = [probe_duration(p["file"]) for p in parts]
        gaps = measure_gaps(parts, s0, durations)
        n = copy_game_audio(game_slice, audio_keep_ranges(s0, s1, gaps))
        raw = concat_parts([p["file"] for p in parts])
        shifted = [dict(c, start=shift_offset(c["start"], gaps),
                        end=(None if c.get("end") is None
                             else shift_offset(c["start"], gaps)
                             + max(c["end"] - c["start"], 0.05)))
                   for c in clips]
        game_s = n / AUDIO_BYTES_PER_SEC
        dropped = (s1 - s0 - n) / AUDIO_BYTES_PER_SEC
        print(f"[recording] game audio slice: {game_s:.1f}s"
              + (f" ({dropped:.1f}s cut across {len(gaps)} capture gap(s))"
                 if gaps else "")
              + f"; muxing {len(clips)} TTS clips into {out}", flush=True)
        with tempfile.TemporaryDirectory(dir=scratch) as work:
            mixed = batch_clips(shifted, work)
            cmd = mux_command(raw, game_slice, mixed, staged, game_s)
            subprocess.run(cmd, capture_output=True, check=True)
        if len(parts) > 1 and all(durations):
            video_s = probe_duration(staged)
            # Allow several frames of container time-base rounding.
            if video_s is None or video_s + 0.1 < sum(durations):
                raise OSError("joined video is missing footage")
        if out.exists() or not staged.stat().st_size:
            raise OSError("output exists or mux produced an empty file")
        staged.rename(out)
    except (OSError, subprocess.SubprocessError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            exc = (exc.stderr or b"").decode("utf-8", errors="replace").strip()[-500:]
        add_event("recording FAILED (raw kept)", "yield", None, out.name)
        print(f"[recording] FAILED: {exc}. Kept sources in {out.parent} "
              f"and {scratch}", flush=True)
        return False
    add_event("recording saved", "spoken", None, out.name)
    print(f"[recording] mux ok: {out}", flush=True)
    try:
        for path in {raw, *(Path(p["file"]) for p in parts)}:
            path.unlink(missing_ok=True)
        for c in clips:
            Path(c["file"]).unlink(missing_ok=True)
        game_slice.unlink(missing_ok=True)
        scratch.rmdir()
    except OSError as exc:
        print(f"[recording] saved, but cleanup failed: {exc}", flush=True)
    return True


def finish_recording(video):
    # The device picker and the size watchdog both restart audio capture
    # by truncating its file. Reserve it BEFORE the video worker starts.
    recording.update(finalizing=True, on=False)
    raw = Path(recording["raw"])
    out = raw.with_name(raw.name.removesuffix("_raw.mkv") + ".mp4")
    parts = list(recording["parts"])
    clips = [dict(c) for c in recording["clips"]]
    s0 = recording["s0"]
    scratch = recording["scratch"]

    def finish():
        try:
            mux_recording(parts, clips, out, s0, s1, scratch)
        finally:
            recording["finalizing"] = False

    try:
        s1 = AUDIO_PCM.stat().st_size if AUDIO_PCM.exists() else 0
        # The handoff only starts the worker once the encoder releases the
        # last segment. Neither closing the MKV nor muxing blocks the reader.
        worker = threading.Thread(target=finish, daemon=True)
        swap_video_async(video, finalize_first=True, on_finalized=worker.start)
    except OSError as exc:
        recording["finalizing"] = False
        add_event("recording FAILED (raw kept)", "yield", None, str(exc))
        swap_video_async(video, finalize_first=True)


def maintain_audio(audio_cap):
    if recording["on"] or recording["finalizing"]:
        return
    if not audio_cap.alive:
        if observing["on"]:
            print("[audio capture died — respawning]", flush=True)
            audio_cap.restart()
    elif AUDIO_PCM.exists() and AUDIO_PCM.stat().st_size > 1_500_000_000:
        # Audio capture continues during Pause, growing by ~690 MB/hour.
        print("[truncating audio stream]", flush=True)
        audio_cap.restart()


# One owner of the capture process at a time. A single ffmpeg holds BOTH the
# capture device and the live frame file, so two of them must never overlap —
# every restart/finalize, on the loop or off it, goes through this lock.
video_lock = threading.Lock()
video_swap = {"thread": None}


def respawn_capture(video):
    """Restart the capture, keeping an in-progress recording alive.

    One ffmpeg owns both the capture device and the recording, so every
    respawn ends the MKV it was writing — and a respawn that asks for no
    recording amputates the take silently. That is what a stalled capture
    did mid-session: video stopped at the stall, `recording["on"]` stayed
    true, clips and the audio slice kept running on wall clock, and the
    mux paired a 28s video with 265s of sound. The recording continues
    into the next segment instead.

    All that is recorded here is WHEN each segment started, in wall time.
    How much video was actually lost is not knowable yet and must not be
    guessed: the first attempt inferred it from how long the watchdog had
    been waiting, which overshot by 4.2s on a real stall — the frame file
    stops updating before the encoder does — and everything after the gap
    came out that far off. mux_recording measures each segment instead.

    Caller must hold video_lock.
    """
    if not recording["on"]:
        video.restart()
        return
    part = Path(recording["raw"]).with_suffix(
        f".p{len(recording['parts']) + 1}.mkv")
    video.restart(record_path=part)
    recording["parts"].append(
        {"file": str(part), "t": time.monotonic() - recording["t0"]})
    print(f"[recording] capture respawned — continuing into {part.name}",
          flush=True)


def swap_video_async(video, finalize_first=False, on_finalized=None):
    """Tear down and respawn the capture WITHOUT blocking the reading loop.

    finalize() waits for ffmpeg to flush the recording MKV — seconds on a
    long take — and restart() then re-negotiates the device. Run inline on
    recording stop, they froze OCR for that whole window, so a line already
    on screen could not stabilise until capture came back; that is the tail
    of the late "The beach!" read. The two steps cannot be overlapped with
    each other, so they move to a worker together. The loop needs no other
    change — a frame file that stops changing is already a no-op — beyond
    holding off the stall watchdog while the swap is in flight.

    on_finalized runs once the MKV is closed and before the respawn. The
    mux MUST be sequenced here rather than fired from the caller: ffmpeg is
    still writing the file until finalize returns, so a mux kicked off in
    parallel would read a half-written recording.
    """
    def run():
        with video_lock:
            try:
                if finalize_first:
                    video.finalize(timeout=8)
                if on_finalized is not None:
                    on_finalized()
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                recording["finalizing"] = False
                add_event("recording FAILED (raw kept)", "yield", None, str(exc))
                print(f"[recording] failed to close take: {exc}", flush=True)
            # normally the recording is already off here (this IS the stop
            # path); respawn_capture keeps one alive if it isn't
            respawn_capture(video)

    video_swap["thread"] = threading.Thread(target=run, daemon=True)
    video_swap["thread"].start()


def video_swapping():
    t = video_swap["thread"]
    return t is not None and t.is_alive()


def save_spoken_cache(recent_lines):
    """Keep crash recovery and the latest speaker verdict in the same file."""
    tmp = SPOKEN_CACHE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(
            {"window": [[e["speaker"], e["norm"]] for e in recent_lines],
             "saved_at": time.time(), "voiced_history": voiced_history,
             "voiced_recent": {k: "".join(w) for k, w in voiced_recent.items()}}),
            encoding="utf-8")
        tmp.replace(SPOKEN_CACHE)
    except OSError as exc:
        print(f"[cannot save recent lines: {exc}]", flush=True)


def accessibility_on(key):
    return accessibility.active(VOICES.get("settings", {}).get("accessibility"), key)


@dataclass
class Story:
    speaker: str | None
    text: str
    options: list[str] | None
    dialogue: bool
    repeated: bool = False
    note: str | None = None
    # Spoken by the dialogue engine. A card, a bubble or a reply is, without
    # being a dialogue-box line that takes the speaker's name in front.
    acted: bool = False
    # Came off the reader queue, where one item can be a whole page.
    reader: bool = False


# Log entries are clipped at 160 characters. A seven-option list needs the
# complete text and its original boundaries, even after a test or a re-read.
last_story = deque(maxlen=1)


def remember_story(speaker, text, *, options=None, dialogue=False, acted=None,
                   reader=False):
    story = Story(speaker, text, options, dialogue,
                  acted=dialogue if acted is None else acted, reader=reader)
    last_story.append(story)
    return story


def repeat_story(speech):
    if not last_story:
        raise RuntimeError("No story line to repeat yet.")
    story = last_story[-1]
    speaker, text, options = story.speaker, story.text, story.options
    features = ("repeat",)
    if options:
        spoken = choice_synthesis_text(options)
        features += choice_features(options)
    elif story.dialogue:
        spoken = dialogue_synthesis_text(speaker, text)
        if spoken != text:
            features += ("speaker_names",)
    else:
        spoken = text
    voice, base = pick_voice(speaker)
    realtime = getattr(getattr(speech, "qwen", None), "realtime", False)
    # Repeat plays an item whole. Regular Qwen renders a take before its
    # first word, so a page off the reader queue would be silent for half
    # its length. It stays on Kokoro. Realtime plays it as it arrives.
    acted = story.acted and not (
        story.reader and not realtime and len(spoken) > QWEN_COMBINE_LIMIT)
    if acted and options and not choice_take(options) and qwen_actor(speech, voice):
        audio, stream, render = choice_stream(speech, speaker, options, voice, base)
        if audio is None:
            raise RuntimeError("Could not repeat this line. Check the reader log.")
        speed = render.speed
        speech.play(audio, features=features, stream=stream)
    elif acted and realtime and qwen_actor(speech, voice):
        result = speech.say(spoken, voice, base, note=story.note, features=features)
        if result is None:
            raise RuntimeError("Could not repeat this line. Check the reader log.")
        _, speed = result
    else:
        if acted:
            audio, speed, _ = speech.try_synth(speaker, spoken, voice, base, dialogue=True,
                                              note=story.note)
        else:
            audio, speed, _ = speech.try_synth(speaker, spoken, voice, base)
        if audio is None or not len(audio):
            raise RuntimeError("Could not repeat this line. Check the reader log.")
        speech.play(audio, features=features)
    story.repeated = True
    add_event("re-read", "spoken", speaker, text, voice, speed, synth_text=spoken,
              **dialogue_log(speech, voice, acted))


def qwen_cast(voice, qwen=None):
    """The Qwen speaker and shade for this saved voice's dialogue, (None, "")
    for a voice that stays on Kokoro. A voice whose print the worker loaded
    speaks as itself. Any other borrows a preset and takes a shade, except
    in Realtime: its blocks play as they arrive, so the preset stays plain."""
    from voice_lab.qwen import actor_for, shade_for
    overrides = VOICES.get("settings", {}).get("qwen_voices")
    prints = getattr(qwen, "voices", ())
    actor = actor_for(voice, overrides, prints)
    if not actor or getattr(qwen, "realtime", False):
        return actor, ""
    return actor, shade_for(voice, overrides, VOICE_CATALOG, prints)


def qwen_actor(speech, voice, dialogue=True):
    """The Qwen preset and shade that have just spoken a line cast to this
    voice, as the log names them, or None for Kokoro. Read after the
    render: a worker failure has already set `failed`."""
    qwen = getattr(speech, "qwen", None)
    if dialogue and qwen and not qwen.failed:
        from voice_lab.qwen import label
        return label(*qwen_cast(voice, qwen))
    return None


def dialogue_log(speech, voice, dialogue=True):
    return dict(actor=qwen_actor(speech, voice, dialogue),
                combine=getattr(speech, "combine_sentences", False),
                realtime=getattr(getattr(speech, "qwen", None), "realtime", False))


def wait_for_qwen_line(speech, speaker, text):
    """Defer early OCR prefixes without allocating a voice for a partial nameplate."""
    qwen = getattr(speech, "qwen", None)
    if not getattr(qwen, "realtime", False) and (
            not getattr(speech, "combine_sentences", False) or len(text) > QWEN_COMBINE_LIMIT):
        return False
    if not qwen or qwen.failed:
        return False
    if not speaker or speaker.lower() == "narrator":
        voice = VOICES["defaults"]["narrator"]
    else:
        voice = VOICES["characters"].get(speaker, {}).get("voice")
    # A previously unseen character gets a voice only after confirmation.
    return not voice or qwen_actor(speech, voice) is not None


def dialogue_direction(speech, name, voice, text):
    """Plan without updating history. Only playback commits a cue."""
    qwen = getattr(speech, "qwen", None)
    if (qwen and not qwen.failed and name and name in VOICES["characters"]
            and name.casefold() != "narrator"):
        actor = qwen_cast(voice, qwen)[0]
        if actor:
            sentiment = speech.sia.polarity_scores(text)["compound"]
            return qwen.continuity.plan(name, actor, text, sentiment, time.monotonic())
    return None, None


def prediction_take(qwen, voice, rendered, note):
    """Mirror the single-take Realtime path, including voice prints and pronunciation."""
    if not qwen or qwen.failed or not note:
        return None
    actor = qwen_cast(voice, qwen)[0]
    parts = speech_parts(spoken_form(rendered))
    if (not actor or len(parts) != 1 or parts[0][0] != "say"
            or not _PRONOUNCEABLE.search(parts[0][1])):
        return None
    takes = list(realtime_takes(parts[0][1]))
    if len(takes) == 1:
        return Take(qwen, voice, actor, takes[0], note)
    return None


def prepare_dialogue(speech, name, text, appeared, recent_lines):
    # Never assign a cast member, interrupt the player or log a guess.
    cast = VOICES["characters"].get(name)
    if (not cast or name in VOICES.get("always_voiced", [])
            or not speculate_synth(name, appeared)
            or any(window_verdict(normalize_text(text), name, recent_lines))):
        return None
    voice = cast["voice"]
    note, _ = dialogue_direction(speech, name, voice, text)
    return prediction_take(speech.qwen, voice, dialogue_synthesis_text(name, text), note)


def clear_direction(speech):
    if hasattr(speech, "prediction"):
        speech.prediction.reset()
    if getattr(speech, "qwen", None):
        speech.qwen.continuity.clear()


def set_observing(speech, on):
    observing["on"] = on
    if not on:
        clear_direction(speech)
        screen_read.cancel(speech)
        speech.stop()
    print(f"[observation {'resumed' if on else 'paused'}]", flush=True)


def set_scan_mode(scan, enabled):
    """Only switch ffmpeg's JPEG output rate between takes, never per line."""
    if os.environ.get("HOYOVOICE_BACKEND") == "replay" or scan.video is None:
        raise RuntimeError("Adaptive OCR needs a live capture.")
    if enabled == scan.enabled and not scan.error:
        return
    if recording["on"] or recording["finalizing"] or video_swapping():
        raise RuntimeError("Finish recording or switching capture before changing OCR.")
    scan.stop()
    with video_lock:
        video = scan.video
        old = video.fps
        video.fps = BURST_FPS if enabled else SAMPLE_FPS
        if video.fps != old:
            try:
                video.restart()
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                video.fps = old
                video.restart()
                raise RuntimeError("Could not change capture speed.") from exc
    scan.enabled, scan.error = enabled, False
    print(f"[ocr] Adaptive OCR {enabled}, capture {video.fps} fps", flush=True)


def reader_command(speech, cmd):
    if cmd[0] == "adaptive_ocr":
        set_scan_mode(speech.adaptive, cmd[1])
        return {"ok": True}
    if cmd[0] == "qwen_combat":
        if (os.environ.get("HOYOVOICE_BACKEND") == "replay" or not speech.qwen
                or speech.qwen.failed or not speech.qwen.realtime):
            raise RuntimeError("Select Qwen Realtime to change Genshin combat mode.")
        speech.combat.reset()
        speech.combat.enabled = cmd[1]
        gate.reset()
        print(f"[combat] Genshin combat mode {cmd[1]}", flush=True)
        return {"ok": True}
    if cmd[0] == "qwen_predict":
        if (os.environ.get("HOYOVOICE_BACKEND") == "replay" or not speech.qwen
                or speech.qwen.failed or not speech.qwen.realtime):
            raise RuntimeError("Select Qwen Realtime to change dialogue prediction.")
        speech.prediction.reset()
        speech.prediction.enabled = cmd[1]
        return {"ok": True}
    if cmd[0] == "qwen_realtime":
        if not speech.qwen or speech.qwen.failed:
            raise RuntimeError("Select Qwen3-TTS before changing Realtime.")
        speech.switch_dialogue("qwen", realtime=cmd[1])
        return {"ok": True}
    if cmd[0] == "qwen_combine":
        if os.environ.get("HOYOVOICE_BACKEND") == "replay" or not speech.qwen or speech.qwen.failed:
            raise RuntimeError("Select Qwen3-TTS to change sentence delivery.")
        if speech.qwen.realtime:
            raise RuntimeError("Turn off Qwen Realtime to compare sentence settings.")
        speech.combine_sentences = cmd[1]
        print("[Qwen sentences] " + ("combined" if cmd[1] else "split"), flush=True)
        return {"ok": True}
    if cmd[0] == "dialogue_engine":
        speech.switch_dialogue(cmd[1])
        return {"ok": True}
    if cmd[0] == "accessibility":
        prefs = accessibility.validate(cmd[1])
        # Compare inside the queue. Another tab may have disabled a feature
        # after this form was edited, even while the POST waited for OCR.
        current = accessibility.normalize(VOICES.get("settings", {}).get("accessibility"))
        if current != cmd[2]:
            raise RuntimeError("Settings changed in another tab. Reload before saving.")
        settings = {**VOICES.get("settings", {}), "accessibility": prefs}
        save_voices({**VOICES, "settings": settings})
        VOICES["settings"] = settings
        if not accessibility_on("read_screen"):
            screen_read.cancel(speech)
        speech.stop_disabled_features()
        return prefs
    _, action, shortcut, _ = cmd
    raw = VOICES.get("settings", {}).get("accessibility")
    if not accessibility.action_allowed(raw, action, shortcut):
        raise ValueError("This control is disabled. Check your settings.")
    if action == "pause":
        set_observing(speech, not observing["on"])
    elif action == "stop":
        screen_read.cancel(speech)
        speech.stop()
    elif action == "read_screen":
        if not observing["on"]:
            raise RuntimeError("Reader paused. Resume before reading the screen.")
        screen_read.request(speech)
    else:
        screen_read.cancel(speech)
        repeat_story(speech)
    return {"ok": True}


def handle_commands(speech, recent_lines):
    """Dashboard actions: assign voice (+re-read), replay event, test speech."""
    stopped = False
    while not commands.empty():
        cmd = commands.get_nowait()
        if hasattr(speech, "prediction"):
            speech.prediction.reset()
        if hasattr(speech, "combat"):
            speech.combat.reset()
        if cmd[0] in ("accessibility", "reader_action", "dialogue_engine", "adaptive_ocr",
                      "qwen_combine", "qwen_realtime", "qwen_predict", "qwen_combat"):
            result = cmd[-1]
            if not result.set_running_or_notify_cancel():
                continue
            try:
                response = reader_command(speech, cmd)
            except (ValueError, OSError, RuntimeError) as exc:
                result.set_exception(exc)
            else:
                if cmd[0] == "reader_action" and cmd[1] == "stop":
                    stopped = True
                result.set_result(response)
        elif cmd[0] == "importcast":
            _, incoming, mode, review, result = cmd
            if not result.set_running_or_notify_cancel():
                continue
            try:
                catalog = set(VOICE_CATALOG) | set(VOICES.get("custom_voices", {}))
                cast = combine_cast(VOICES, incoming, mode, catalog, review)
                save_voices({**VOICES, **cast})
            except (Conflicts, ValueError, OSError) as exc:
                result.set_exception(exc)
            else:
                VOICES.update(cast)
                lexicon_stale["flag"] = True
                result.set_result(len(cast["characters"]))
        elif cmd[0] == "assign":
            _, char, voice = cmd
            if voice not in VOICE_CATALOG and voice not in VOICES.get("custom_voices", {}):
                continue  # removal can be ahead of this assignment in the queue
            VOICES["characters"].setdefault(char, {})["voice"] = voice
            VOICES["characters"][char].setdefault("speed", 1.0)
            VOICES["characters"][char].pop("auto", None)   # now user-chosen
            save_voices()
            lexicon_stale["flag"] = True
            print(f"[cast] {char} → {voice}", flush=True)
            for e in reversed(events):
                if e["speaker"] == char and e["can_replay"]:
                    if speech.say(e["text"], voice,
                                  VOICES["characters"][char].get("speed", 1.0)) is not None:
                        add_event("re-read", "spoken", char, e["text"], voice,
                                  **dialogue_log(speech, voice))
                    break
        elif cmd[0] == "setdefault":
            # narrator / female / male slots, from the dashboard's pinned
            # default rows. The webui validated slot and voice; keep the
            # guard anyway — a bad id in `defaults` doesn't fail loudly, it
            # silences every line that falls back to the slot.
            _, slot, voice = cmd
            if (slot in VOICES.get("defaults", {})
                    and voice in set(VOICE_CATALOG)
                    | set(VOICES.get("custom_voices", {}))):
                VOICES["defaults"][slot] = voice
                save_voices()
                print(f"[cast] default {slot} → {voice}", flush=True)
                # audition like a re-cast character: the narrator re-reads
                # its last line so the voice is heard in context; the
                # other defaults have no lines of their own, so they
                # speak the smoke line
                last = next((e for e in reversed(events)
                             if not e["speaker"] and e["can_replay"]),
                            None) if slot == "narrator" else None
                if last:
                    if speech.say(last["text"], voice) is not None:
                        add_event("re-read", "spoken", None, last["text"], voice,
                                  **dialogue_log(speech, voice))
                else:
                    speech.say(SMOKE_LINE, voice)
        elif cmd[0] == "replay":
            e = next((x for x in events if x["id"] == cmd[1]), None)
            if e and e["can_replay"]:
                voice, base = pick_voice(e["speaker"])
                if speech.say(e["text"], voice, base) is not None:
                    add_event("re-read", "spoken", e["speaker"], e["text"], voice,
                              **dialogue_log(speech, voice))
        elif cmd[0] == "say":
            _, text, voice = cmd
            if voice not in VOICE_CATALOG and voice not in VOICES.get("custom_voices", {}):
                continue
            if speech.say(text, voice) is not None:
                add_event("test", "spoken", None, text, voice,
                          **dialogue_log(speech, voice))
        elif cmd[0] == "qwen_voice":
            # The Casting picker. The webui validated both values; keep the
            # guard, as for the default slots.
            _, voice, actor = cmd
            from voice_lab.direction import QWEN
            if (voice in set(VOICE_CATALOG) | set(VOICES.get("custom_voices", {}))
                    and actor in ("", "kokoro", *QWEN)):
                settings = VOICES.setdefault("settings", {})
                picks = settings.get("qwen_voices")
                if not isinstance(picks, dict):
                    picks = settings["qwen_voices"] = {}
                # Keep the key when it empties: save_voices restores any
                # settings key that is missing here from the file.
                if actor:
                    picks[voice] = actor
                else:
                    picks.pop(voice, None)
                save_voices()
                print(f"[cast] Qwen voice for {voice} → {actor or 'auto'}", flush=True)
        elif cmd[0] == "mute":
            _, char, muted = cmd
            av = VOICES.setdefault("always_voiced", [])
            if muted and char not in av:
                av.append(char)
            if not muted and char in av:
                av.remove(char)
            # muted and always-read are opposites: ticking one clears
            # the other, here rather than only in the dashboard, so a
            # stale page can't leave a character in both lists
            if muted and char in VOICES.get("always_read", []):
                VOICES["always_read"].remove(char)
            save_voices()
            print(f"[mute] {char} = {muted}", flush=True)
        elif cmd[0] == "always":
            _, char, on = cmd
            ar = VOICES.setdefault("always_read", [])
            if on and char not in ar:
                ar.append(char)
            if not on and char in ar:
                ar.remove(char)
            if on and char in VOICES.get("always_voiced", []):
                VOICES["always_voiced"].remove(char)
            save_voices()
            print(f"[always read] {char} = {on}", flush=True)
        elif cmd[0] == "record":
            record_request["want"] = cmd[1]
        elif cmd[0] == "screenshot":
            take_screenshot()
        elif cmd[0] == "setdevice":
            # An output-only change can arrive while a capture change
            # is queued behind a recording. Preserve the other fields.
            pending = device_request["want"] or {}
            pending.update({k: v for k, v in cmd[1].items() if v is not None})
            device_request["want"] = pending
        elif cmd[0] == "recdir":
            try:
                p = Path(cmd[1]).expanduser()
                p.mkdir(parents=True, exist_ok=True)
                REC_DIR["path"] = p
                VOICES.setdefault("settings", {})["recordings_dir"] = cmd[1]
                save_voices()
                print(f"[recordings dir] {p}", flush=True)
            except (OSError, ValueError, RuntimeError) as e:
                add_event(f"bad recordings dir: {e}", "yield", None, cmd[1])
        elif cmd[0] == "delete":
            char = cmd[1]
            VOICES["characters"].pop(char, None)
            for lst in ("always_voiced", "always_read"):
                if char in VOICES.get(lst, []):
                    VOICES[lst].remove(char)
            unknown_speakers.discard(char)
            save_voices()
            if UNKNOWN_LOG.exists():
                UNKNOWN_LOG.write_text("\n".join(
                    n for n in UNKNOWN_LOG.read_text(
                        encoding="utf-8").splitlines()
                    if n.strip() and n.strip() != char) + "\n",
                    encoding="utf-8")
            lexicon_stale["flag"] = True
            print(f"[deleted] {char}", flush=True)
        elif cmd[0] == "studio":
            _, action, data, result = cmd
            if result.set_running_or_notify_cancel():
                try:
                    result.set_result(studio_change(speech, action, data))
                except Exception as exc:
                    result.set_exception(exc)
        elif cmd[0] == "addvoice":
            _, src, name, key = cmd
            src = Path(src)
            try:
                voice_id, audio = install_voice(speech, src, name, key)
                # audition it immediately: hearing the voice is the only
                # check that tells you whether it's the one you wanted
                speech.play(audio)
                add_event(f"added voice {voice_id}", "spoken", None,
                          SMOKE_LINE, voice_id)
                voice_import.update(state="ok", voice=voice_id,
                                    msg=f"added {voice_id} — auditioning it now")
            except voicepack.VoiceError as exc:
                voice_import.update(state="error", voice=None, msg=str(exc))
                print(f"[voice] rejected {src.name}: {exc}", flush=True)
            except Exception as exc:                  # engine/IO failure
                voice_import.update(state="error", voice=None,
                                    msg=f"{type(exc).__name__}: {exc}")
                print(f"[voice] failed on {src.name}: {exc}", flush=True)
            finally:
                if src.parent == UPLOADS:             # browser upload: temp
                    src.unlink(missing_ok=True)
        elif cmd[0] == "blendvoice":
            _, name, parts = cmd
            try:
                # Older dashboard tabs can still submit the original blend API.
                voice_id, audio = install_design(
                    speech, name or "blend", parts, voice_design.settings({}), "manual")
                recipe = VOICES["custom_voices"][voice_id]["source"]
                speech.play(audio)
                add_event(f"blended voice {voice_id} = {recipe}", "spoken",
                          None, SMOKE_LINE, voice_id)
                voice_import.update(state="ok", voice=voice_id,
                                    msg=f"added {voice_id} ({recipe}) — "
                                        "auditioning it now")
            except voicepack.VoiceError as exc:
                voice_import.update(state="error", voice=None, msg=str(exc))
                print(f"[voice] blend rejected: {exc}", flush=True)
            except Exception as exc:                  # engine/IO failure
                voice_import.update(state="error", voice=None,
                                    msg=f"{type(exc).__name__}: {exc}")
                print(f"[voice] blend failed: {exc}", flush=True)
        elif cmd[0] == "delvoice":
            remove_voice(speech, cmd[1])
        elif cmd[0] == "clearlog":
            # The dedupe window goes with it. It outlives a restart on
            # purpose, so a crash mid-scene doesn't re-read the line still on
            # screen — but that also means replaying a quest inside the TTL
            # is silently skipped as a repeat, and Clear is what you reach for
            # when you want the next lines read as if they were new. The line
            # ALREADY on screen is not re-read: `fired_key` still holds it,
            # so pressing Clear can't make the app start talking at you.
            events.clear()
            if hasattr(speech, "match_timings"):
                speech.match_timings.clear()
            last_story.clear()
            clear_direction(speech)
            n = len(recent_lines)
            recent_lines.clear()
            save_spoken_cache(recent_lines)
            print(f"[log cleared — dedupe window of {n} cleared too]",
                  flush=True)
        elif cmd[0] == "game":
            p = game.set_setting(cmd[1])
            VOICES.setdefault("settings", {})["game"] = cmd[1]
            save_voices()
            print(f"[game] {cmd[1]} (reading as {p.label})", flush=True)
        elif cmd[0] == "observe":
            set_observing(speech, cmd[1])
    return stopped


def poll_frame(video, last_mtime, last_change, now, replay):
    """Return a fresh mtime or None, and the updated stall timer."""
    # A slow OCR request can hold the loop past the watchdog deadline
    # while capture continues. Check the file before restarting a healthy
    # device and splitting a recording in two.
    try:
        mtime = FRAME.stat().st_mtime
    except FileNotFoundError:
        mtime = None
    if mtime is not None and mtime != last_mtime:
        return mtime, now
    if video_swapping() or replay:
        # A device handover and the tail of a replay both stop writing
        # frames on purpose. Neither needs another capture process.
        return None, now
    if now - last_change > 10:
        print(f"[capture stalled {now - last_change:.0f}s — respawning]",
              flush=True)
        with video_lock:
            respawn_capture(video)
        gate.reset()
        return None, time.monotonic()
    return None, last_change


def hud_enabled():
    return game.profile.name == "genshin" and any(accessibility_on(k) for k in FEATURES)


def read_frame(ocr, combat=None, *, confirm_prediction=False):
    """Return blocks, whether OCR ran, and any gray image for calibration."""
    # cheap pixel gate first: while the text region is identical to
    # the previous frame, REPLAY the previous blocks through the
    # normal path instead of paying for OCR. Replaying (not
    # skipping) keeps stabilization counting, chat settle checks
    # and panel-close detection ticking exactly as before.
    # Gate ONLY while a line is on screen, watching that line's own
    # blocks. Falling back to every block when there was no line
    # looked like the safe direction — more boxes, more ways to
    # notice a change — but the gate can only see where text ALREADY
    # was, so a line appearing on a screen that had none lands
    # outside every box it is watching and reads as unchanged.
    # Measured over 1650 frames of a Genshin conversation: that
    # fallback accounted for 10 of the 17 stale verdicts, and
    # dropping it costs 11% of the skips to remove 76% of them.
    # Dialogue pixels can stay fixed while a new prompt appears elsewhere.
    # Cap deferral at two frames (~0.5 s per full read at 6 fps) only while
    # tracking HUD text. Open-world frames already run full OCR by default.
    limit = 2 if hud_enabled() else ANCHOR_MAX_CROP_RUN
    if combat and combat.scanning:
        limit = min(limit, REFRESH_AFTER)
    due = anchor_state["crop_run"] >= limit
    # The pixel gate watches existing boxes. A second row can appear
    # outside them, so confirm a prediction or combat call with a fresh OCR read.
    confirm = confirm_prediction or (combat is not None and combat.seen == 1)
    same, frame_gray, dragon_box = inspect_frame(
        gate, FRAME, latest_ocr["text_blocks"], force=due or confirm,
        anchors=anchor_state["enabled"],
        watch_dragon=game.auto or game.profile.name == "genshin")
    latest_ocr["dragon"] = None
    if same:
        anchor_state["crop_run"] += 1
        return latest_ocr["blocks"], False, None

    # Anchors are matched BEFORE OCR so a match can pay for its
    # cost: with settings.anchor_roi on, matched chrome implies
    # a screen kind and OCR reads only that kind's ROI. The
    # pack is the STICKY game's — pre-OCR there is no fresh
    # classify — which is right: during a game switch the old
    # game's chrome stops matching, so the frames the switch
    # decision needs are read whole.
    # One decode, shared by the gate, the anchors and the
    # bootstrap: when the gate decoded, its gray is used; when
    # it didn't (disabled, skip-run break), the file is decoded
    # ONCE here so they still judge the same frame. The daemon
    # reads the file itself for the OCR, a few ms later; with
    # ffmpeg's atomic rename that is a whole frame, at worst
    # the next one, never a torn one.
    roi = (match_anchors(game.profile.name, frame_gray)
           if anchor_state["enabled"] else None)
    # The region rides on the request line and the daemon
    # reads only that part of the frame, remapping its boxes
    # to the whole frame before answering — so nothing
    # downstream ever sees region-relative coordinates, and
    # the frame is decoded once, in one process. This used to
    # be a full decode + grayscale PNG write here (~10ms and
    # 1.3MB of disk per fresh frame at 1080p) and a PNG
    # decode in the daemon, for the same Vision/RapidOCR
    # call on the same pixels.
    # Prefer existing calibrated regions. Between full refreshes, an
    # observed combat HUD can supply a region even without story anchors.
    if combat and combat.scanning and roi is None:
        roi = game.profile.COMBAT_ROI
    t0 = time.monotonic()
    if dragon_box:
        blocks, roi, latest_ocr["dragon"] = read_dragon(
            functools.partial(ocr.recognize, FRAME), dragon_box,
            crop=not due and anchor_state["roi"] and ocr.supports_regions())
    else:
        if due or not (roi is not None and anchor_state["roi"]
                       and ocr.supports_regions()):
            roi = None
        blocks = ocr.recognize(FRAME, roi)
    if combat:
        bottom = roi is game.profile.COMBAT_ROI
        if blocks is not None and (bottom or roi is None):
            samples = combat.bottom_ms if bottom else combat.full_ms
            samples.append((time.monotonic() - t0) * 1000)
        combat.scanning = bool(blocks and (roi is None or bottom)
                               and game.profile.combat_hud(blocks))
        if bottom and not combat.scanning:
            # A menu, a choice or missing HP could change the meaning of
            # this crop. Never classify the partial screen in that case.
            gate.reset()
            anchor_state["crop_run"] = ANCHOR_MAX_CROP_RUN
            latest_ocr.update(blocks=None, text_blocks=None, full=False)
            if blocks is None:
                lost_frames["n"] += 1
            return None, True, frame_gray
    latest_ocr.update(blocks=blocks, text_blocks=None, full=roi is None)
    if blocks is None:
        # The gate just stored the NEW pixels. Pairing them with the
        # previous read after a lost frame would replay the wrong line.
        gate.reset()
        lost_frames["n"] += 1
    else:
        stats["ocr_ms"].append(int((time.monotonic() - t0) * 1000))
        if roi is not None:
            anchor_state["crops"] += 1
        elif not blocks:
            # An empty crop is a valid observation. A blank full read
            # can be a torn frame and must not close a reader panel.
            lost_frames["n"] += 1
    if blocks and roi is None:
        anchor_state["crop_run"] = 0
    else:
        anchor_state["crop_run"] = min(anchor_state["crop_run"] + 1,
                                       ANCHOR_MAX_CROP_RUN)
    return blocks, True, frame_gray


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print("loading Kokoro…", flush=True)
    speech = Speech()
    prediction = getattr(speech, "prediction", None)
    if not isinstance(prediction, Prediction):
        prediction = None
    combat = getattr(speech, "combat", None)
    if not isinstance(combat, CombatDialogue):
        combat = None
    scan = getattr(speech, "adaptive", None)
    if not isinstance(scan, AdaptiveOCR):
        scan = AdaptiveOCR()
    active_game = game.profile.name
    print("model ready", flush=True)

    FRAME.parent.mkdir(exist_ok=True)
    WAV.parent.mkdir(exist_ok=True)

    recent_lines = deque(maxlen=DEDUP_WINDOW)
    if SPOKEN_CACHE.exists():
        try:
            obj = json.loads(SPOKEN_CACHE.read_text(encoding="utf-8"))
            # The window exists so a restart MID-SCENE doesn't re-read the
            # line still on screen. After a real break the same text is a
            # fresh encounter — a loading screen you see every session was
            # being silently skipped as a repeat — so let it go stale.
            age = time.time() - obj.get("saved_at", 0)
            if age <= SPOKEN_CACHE_TTL:
                for spk, norm in obj.get("window", []):
                    recent_lines.append({"speaker": spk, "norm": norm})
            else:
                print(f"dedupe window discarded ({age / 60:.0f} min old)",
                      flush=True)
            recent = obj.get("voiced_recent", {})
            for spk, outcomes in recent.items():
                if isinstance(outcomes, str):
                    voiced_recent[spk] = deque(
                        [c for c in outcomes if c in "vs"][-PRIOR_WINDOW:],
                        maxlen=PRIOR_WINDOW)
                    w = voiced_recent[spk]
                    voiced_history[spk] = [sum(1 for c in w if c == "v"),
                                           sum(1 for c in w if c == "s")]
            # state written before the window existed carries lifetime
            # tallies only — seed from the ratio they imply
            for spk, counts in obj.get("voiced_history", {}).items():
                if spk not in voiced_recent and \
                        isinstance(counts, list) and len(counts) == 2:
                    seed_window(spk, counts[0], counts[1])
            print(f"restored dedupe window of {len(recent_lines)}"
                  f"; voiced history for {len(voiced_history)} speaker(s)",
                  flush=True)
        except (json.JSONDecodeError, ValueError, TypeError):
            pass

    register_custom_voices(speech)
    speech.warm_qwen()

    def live_metrics():
        data = metrics()
        data["ocr_skipped"] += scan.skips
        data["roi_crops"] += scan.crops
        if scan.enabled or scan.error:
            data.update({"adaptive_" + k: v for k, v in scan.status().items()})
        return data

    port = start_webui({"events": events, "voices": VOICES,
                        "match_timings": getattr(speech, "match_timings", ()),
                        "speech": speech,
                        "voice_import": voice_import, "preview_voice": speech.preview,
                        "uploads_dir": str(UPLOADS),
                        "unknown": unknown_speakers, "metrics_fn": live_metrics,
                        "commands": commands, "observing": observing,
                        "frame": FRAME, "screen_read": screen_read,
                        "shots_dir": str(SHOTS), "frame_dir": str(FRAME.parent),
                        "rec_dir": REC_DIR,
                        "log_path": str(STATE / "live.log"),
                        "recording": recording, "game": game,
                        "devices": DEVICES, "list_devices_fn": list_devices})
    print(f"dashboard: http://127.0.0.1:{port}", flush=True)

    threading.Thread(target=audio_thread, daemon=True).start()
    video = backend.create_video_capture(DEVICES, FRAME, SAMPLE_FPS)
    scan.video = video
    audio_cap = backend.create_audio_capture(DEVICES, AUDIO_PCM)
    video.restart()
    audio_cap.restart()

    def custom_words_file():
        words = set()
        for name in VOICES["characters"]:
            words.update(name.strip('"“”').split())
        words.update(VOICES.get("settings", {}).get("text_fixes", {}).values())
        words.update(VOICES.get("settings", {}).get("custom_words", []))
        cw = STATE / "captures" / "custom_words.txt"
        cw.parent.mkdir(exist_ok=True)
        cw.write_text("\n".join(sorted(w for w in words if w)),
                      encoding="utf-8")
        return cw

    # settings.ocr_engine (Windows): auto | rapid | windows. auto measures
    # the accurate engine's speed on this machine and falls back if needed
    os.environ.setdefault("HOYOVOICE_OCR_ENGINE",
                          VOICES.get("settings", {}).get("ocr_engine", "auto"))
    ocr = backend.create_ocr(ROOT, custom_words_file())
    # settings.change_gate: false disables the pixel gate entirely;
    # settings.change_gate_frac tunes what share of a box's text pixels may
    # move before it counts as changed (lower = more suspicious = more OCR)
    gate.enabled = bool(VOICES.get("settings", {}).get("change_gate", True))
    gate.frac = float(VOICES.get("settings", {}).get("change_gate_frac",
                                                     gate.frac))
    # settings.anchors: false silences anchor matching entirely;
    # settings.anchor_roi: false stops a matched anchor from CROPPING the
    # frame to its screen kind's ROI before OCR. On by default since the
    # phase 4b trust gate passed on both halves: replay decisions within
    # the harness's own noise floor on/off (plans/ANCHORS.md), and the
    # Windows box measured ocr_avg_ms 321 with crops against its ~554
    # dialogue baseline — a ~42% cut, from the 2026-08-13 09:56 session
    # (530 crops, 0 lost frames, anchors self-calibrated at auto=1.00).
    anchor_state["enabled"] = bool(VOICES.get("settings", {})
                                   .get("anchors", True))
    anchor_state["roi"] = bool(VOICES.get("settings", {})
                               .get("anchor_roi", True))
    global LATE_YIELD
    LATE_YIELD = bool(VOICES.get("settings", {}).get("late_yield", True))

    # Optional local text supplied with permission. No source database
    # ships with the application. See tools/textmap.py for match rules.
    #
    # Per game, and built on a BACKGROUND thread on first use of that game.
    # Not at startup, because the auto-detect profile means the other game's
    # map would be built for a session that never reads a line of it — and
    # not inline, because indexing a current dump takes ~9s (398k lines,
    # Genshin) and the capture loop would stop dead in the middle of the
    # first line of the session, which is the one moment the loop cannot
    # afford to be away. Until a map is ready, snapping is simply off; the
    # lines read in those first seconds are read exactly as they are today.
    textmaps = {}
    tm_setting = VOICES.get("settings", {}).get("textmap") or {}
    if isinstance(tm_setting, str):
        # one path, no game named: it belongs to whichever game is read
        tm_setting = {game.profile.name: tm_setting}
    nickname = VOICES.get("settings", {}).get("player_name", "")

    def load_textmap(name, path):
        tm = TextMap.load(path, nickname=nickname,
                          cache=os.environ.get("HOYOVOICE_BACKEND") != "replay")
        print(f"textmap[{name}]: {len(tm)} lines from {path}" if tm
              else f"textmap[{name}]: {path} unreadable — snapping off "
                   f"for {name}", flush=True)
        textmaps[name] = tm

    def textmap_for(name):
        """The map for this game once it is built, or None until then."""
        if name not in textmaps:
            path = tm_setting.get(name)
            textmaps[name] = None          # claims the slot: one thread only
            if path:
                print(f"textmap[{name}]: indexing {path}…", flush=True)
                threading.Thread(target=load_textmap, args=(name, path),
                                 daemon=True).start()
        return textmaps[name]

    def snap_text(name, text, log_guard=None):
        """Snap `text` to the game's TextMap if loaded; returns the repaired
        string or `text` unchanged. Logs and counts only word-level changes."""
        tm = textmap_for(name)
        if tm is None:
            return text
        snapped = tm.snap(text)
        if not snapped:
            return text
        fixed = normalize_text(snapped)
        if fixed != normalize_text(text) and not (
                log_guard is not None and same_line(fixed, log_guard)):
            print(f"[snap] {text[:80]}\n"
                  f"    -> {snapped[:80]}", flush=True)
            stats["snapped"] += 1
        return snapped

    candidate, candidate_count = None, 0
    candidate_growing = False
    candidate_t0 = 0.0          # when the current line was FIRST seen on screen
    last_dup_logged = None
    last_unknown_logged = None
    last_notice_logged = None
    last_fused_logged = None    # last two-rows-in-one-box read written down
    choice_ignored_logged = None  # last prompt dropped for want of a speaker
    choice_prev = ""            # last frame's options (settle check)
    choice_logged = None        # last prompt handled — RAW words, not a norm
    choice_misses = 0
    choice_watching = False

    def watch_prompt(visible):
        nonlocal choice_misses, choice_logged, choice_prev, pending_choice, choice_watching
        if not full_read and not visible:
            return
        speech.check_prompt(visible)
        if visible:
            choice_misses = 0
        elif choice_watching:
            # The player can open the same menu twice. Only independent,
            # full reads confirm an exit, never a cached miss or a crop.
            choice_misses += 1
            if choice_misses >= 2:
                choice_logged = pending_choice = None
                choice_prev = ""
                choice_watching = False

    stopped_norm = None
    pending_choice = None       # lone option waiting for the line below it
    # long ago: an option held before we have ever spoken shouldn't wait
    speech_busy_t = time.monotonic() - 60.0
    # the line the loop last DEALT with — spoken, or skipped as voiced.
    # Suppresses repeat-logs for the line still on screen; named for
    # handling rather than speaking because a deliberate silence is just as
    # much a decision, and its repeats are just as uninteresting.
    last_handled_norm = None
    # (speaker, norm) of the line already pushed through the gate once. The
    # speaker is part of it: this only has to stop the line still on screen
    # from re-firing, and a plain text match also stopped the NEXT character
    # from saying the same words — a real scene, two characters answering
    # with one identical line, and the second stayed silent.
    fired_key = None
    held_dialogue = None
    # whether the fired line's TEXT has left the screen since it fired — see
    # refire_blocked() for why the speaker only counts once it has
    fired_text_left = False
    unstable_count = 0
    miss_streak = 0             # consecutive frames the detector lost the line
    last_raw_norm = None        # previous frame's UNCLIPPED read (growth check)
    # raw reads of the current line, for the best-variant vote at fire
    # time. Bounded: a line left ON SCREEN keeps appending long after it
    # fired (fired_key blocks the re-fire, not the append), and a
    # two-minute dialogue pause accumulated ~700 entries the vote then
    # normalized in full. The last ~10s of reads is what the vote wants
    # anyway — it votes on the line as currently drawn.
    candidate_variants = deque(maxlen=CANDIDATE_VARIANTS_MAX)
    last_mtime = 0.0
    last_frame_change = time.monotonic()
    # Shared between the main loop and the 50ms late-VO yield watcher thread:
    # on Windows, synchronous ocr.recognize() blocks the main loop for
    # 300-550ms, during which late VO would otherwise talk over our playback.
    yield_state = {"event_id": None, "last_spoken_norm": None,
                   "speaker": None, "stop": threading.Event()}

    hud = HudReader()

    def interrupt_hud():
        hud.cancel()
        if speech.hud_cue:
            speech.stop()

    def check_hud_playback():
        with speech._play_lock:
            if speech.hud_cue and hud.invalidated(*speech.hud_cue):
                speech.stop()

    def announce_hud():
        if not full_read or not hud.cues or pending_choice or opts or read_active:
            return
        now = time.monotonic()
        previous = speech.hud_cue
        inventory = previous and previous[0] in (ITEM, DESCRIPTION)
        if (speech.playing or (not inventory and now - speech_busy_t < CHOICE_LEAD_IN)
                or is_voiced(now - CHOICE_VO_LOOKBACK)):
            return
        result = hud.poll(speech.screen_audio, reader_chunks)
        if not result:
            return
        feature, key, text, audio = result
        if audio is None or not len(audio):
            add_event("HUD synthesis failed", "yield")
            return
        voice = VOICES["defaults"]["narrator"]
        with speech._play_lock:
            speech.play(audio, features=(feature,))
            speech.hud_cue = (feature, key)
            stats["spoken"] += 1
            yield_state["speaker"] = None
            label = {ITEM: "item", DESCRIPTION: "item description"}.get(feature, "HUD")
            yield_state["event_id"] = add_event(label, "spoken", None, text, voice)
        print(f"[{label} → {voice}] {text}", flush=True)

    def check_late_yield():
        """Cut our own playback promptly if game VO starts while we speak.
        Serialized with Speech._play_lock so the 50ms watcher thread and the
        main loop can never race play()/stop()."""
        with speech._play_lock:
            if getattr(speech, "timed", None) and isinstance(speech.timed, deque):
                return
            spk = yield_state["speaker"]
            if not (speech.playing and speech.t_play
                    and not speech.qr_playing and LATE_YIELD
                    and not always_read(spk)):
                return
            yield_soft = usually_voiced(spk) if spk else False
            yield_firm = bool(not yield_soft and spk and never_voiced(spk))
            t_play = speech.t_play
            since = speech.listen_since
            if not is_voiced(since, soft=yield_soft, firm=yield_firm):
                return
            s, w, pk = vad_evidence(since, soft=yield_soft)
            speech.stop()
            stats["yielded"] += 1
            note_scene_vo()
            yield_state["last_spoken_norm"] = None
            eid = yield_state["event_id"]
            if eid:
                for e in list(events):
                    if e["id"] == eid:
                        e["action"], e["cls"] = "yielded to VO", "yield"
            print(f"[yielded to late VO — {time.monotonic() - t_play:.1f}s in,"
                  f" peak {pk:.2f}, strong {s}, weak {w}"
                  f"{', soft' if yield_soft else ''}"
                  f"{', firm' if yield_firm else ''}]", flush=True)

    def yield_watcher():
        delay = .05
        while not yield_state["stop"].wait(delay):
            with speech._play_lock:
                delay = .05
                try:
                    check_late_yield()
                except Exception:
                    # Retry the VO check before handing off another clip.
                    continue
                try:
                    # The next sentence must start even during slow OCR,
                    # but only after newly arrived VO had a chance to win.
                    delay = speech.advance_dialogue() or .05
                    if getattr(speech, "timed", None) and isinstance(speech.timed, deque):
                        speech.advance_timed()
                except Exception as exc:
                    print(f"[dialogue playback failed: {exc}]", flush=True)
                    speech.stop()

    threading.Thread(target=yield_watcher, daemon=True).start()
    qr_absent = 99                      # Quick Read incremental-reading state
    reader_document = None
    previous_heading = None
    previous_post = None
    post_senders = {}
    qr_pages = {}                       # reader page → rows already read on it
    qr_gone_t0 = 0.0                    # when the reader panel first vanished
    reader_prev = set()                 # last frame's panel rows (settle check)
    reader_hold_t0 = None               # since when rows wait on one above them
    reader_closed = True                # panel-closed handling already done
    read_queue = deque()
    # The item being spoken off read_queue, unpacked into sentence chunks
    # (reader_chunks). One queue item stays one logged event, one spoken
    # count and one dedupe entry — the chunks only govern how much text
    # each synth call waits on before there is sound.
    read_active = None                  # {chunks, spk, voice, speed, kind,
                                        #  text, story}
    read_next = None                    # (audio, speed) synthesized ahead
    read_synth = None                   # in-flight background chunk synth job
    read_gen = 0                        # bumped on panel close to drop stale synth
    chat_senders = []                   # session canon: OCR jitters the tiny
                                        # sender labels (Ashveil/Ashvell/Ashval)

    def discard_current_read():
        nonlocal read_gen, read_active, read_next, read_synth
        read_gen += 1
        read_active = read_next = read_synth = None

    def canon_sender(name):
        """Snap a jittered sender label to this chat session's canonical
        spelling (or a cast name) so one character can't multiply."""
        known = list(VOICES["characters"].keys()) + chat_senders
        m = difflib.get_close_matches(name, known, n=1, cutoff=0.75)
        if m:
            return m[0]
        chat_senders.append(name)
        return name

    def chat_sender(spk):
        """The sender a chat row is read as."""
        if spk:
            return canon_sender(spk.strip())
        if spk is None and chat_senders:
            # label scrolled off the top (or was missed): a run of
            # messages only labels its first, so inherit the last known
            # sender rather than reading in the narrator's voice — which
            # is what a None sender falls back to
            return chat_senders[-1]
        return spk

    print(f"game: {'auto-detect' if game.auto else 'fixed'} — reading as "
          f"{game.profile.label}", flush=True)
    print("live — watching feed + listening for VO", flush=True)

    def scan_anchors(name, gray):
        with anchor_lock:
            return match_anchors(name, gray)

    def reset_observations():
        # A dropped scan can hide a different prompt or a page turn.
        # Keep the spoken history, but require consecutive observations again.
        nonlocal candidate, candidate_count, candidate_growing, last_raw_norm
        nonlocal choice_prev, reader_prev, reader_hold_t0, previous_heading, previous_post
        previous_heading = previous_post = None
        candidate, candidate_count, candidate_growing, last_raw_norm = None, 0, False, None
        choice_prev, reader_prev, reader_hold_t0 = "", set(), None
        if prediction:
            prediction.reset()

    def reset_scan():
        nonlocal last_sequence
        scan.stop()
        last_sequence = 0
        gate.reset()
        anchor_state["crop_run"] = ANCHOR_MAX_CROP_RUN
        latest_ocr.update(blocks=None, text_blocks=None, jpeg=None, full=False, dragon=None)
        reset_observations()
        if combat:
            combat.reset()

    replay = os.environ.get("HOYOVOICE_BACKEND") == "replay"
    scan_context = None
    last_sequence = 0
    candidate_sample = 0.
    if not replay and not observing["on"]:
        threading.Thread(target=speech.warm_up, daemon=True).start()
    try:
        while not replay or not backend.finished():
            if scan.thread:
                scan.resume()
            time.sleep(.008 if scan.thread else .03)
            if prediction:
                with speech._play_lock:
                    prediction.expire()
            if handle_commands(speech, recent_lines):
                hud.cancel(dismiss=True)
                stopped_norm = last_handled_norm
                pending_choice = None
                read_queue.clear()
                discard_current_read()
            if lexicon_stale["flag"]:
                # casting changed: rewrite the lexicon and, where the OCR
                # engine actually reads it (Apple Vision), restart the
                # daemon so a newly cast name helps recognition NOW rather
                # than after the next app restart
                lexicon_stale["flag"] = False
                custom_words_file()
                if getattr(ocr, "uses_custom_words", False):
                    if scan.thread:
                        reset_scan()
                    ocr.restart()
                    print("[ocr] lexicon refreshed — daemon restarted",
                          flush=True)
            now = time.monotonic()
            if speech.playing:
                # when our voice was last busy — a held choice option waits
                # a beat past this before answering
                speech_busy_t = now

            if device_request["want"] is not None:
                want = device_request["want"]
                # The output device is only where OUR speech goes — nothing
                # to restart, so it lands immediately (and safely mid-
                # recording, unlike a capture swap). "" = system default,
                # which is a real choice: don't drop it as empty.
                out = want.pop("output", None)
                if out is not None:
                    DEVICES["output"] = out
                    VOICES.setdefault("settings", {})["output_device"] = out
                    save_voices()
                    print(f"[devices] output={out or 'system default'}",
                          flush=True)
                capture = {k: v for k, v in want.items() if v and v != DEVICES[k]}
                if not capture:
                    device_request["want"] = None
                elif not recording["on"] and not recording["finalizing"]:
                    device_request["want"] = None
                    DEVICES.update(capture)
                    VOICES.setdefault("settings", {}).update(
                        video_device=DEVICES["video"],
                        audio_device=DEVICES["audio"])
                    save_voices()
                    print(f"[devices] video={DEVICES['video']} "
                          f"audio={DEVICES['audio']}", flush=True)
                    if scan.thread:
                        reset_scan()
                    with video_lock:    # waits out an in-flight swap
                        video.restart()
                    audio_cap.restart()
                    last_frame_change = time.monotonic()

            if record_request["want"] is not None:
                want, record_request["want"] = record_request["want"], None
                if want and recording["finalizing"]:
                    add_event("wait for recording to finish", "yield")
                elif want and not recording["on"]:
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    try:
                        raw, scratch = new_take(REC_DIR["path"], ts)
                    except OSError as exc:
                        add_event("cannot start recording", "yield", None, str(exc))
                        continue
                    # stays INLINE: t0/s0 must be sampled at the moment the
                    # video starts, or every TTS clip is muxed at the wrong
                    # offset. The lock waits out a swap from a just-stopped
                    # recording rather than racing it for the device.
                    with video_lock:
                        video.restart(record_path=raw)
                        for _ in range(40):      # align t0 with the video start
                            if raw.exists():
                                break
                            time.sleep(0.1)
                    s0 = AUDIO_PCM.stat().st_size if AUDIO_PCM.exists() else 0
                    with speech._play_lock:
                        recording.update(on=True, t0=time.monotonic(), clips=[],
                                         raw=str(raw), s0=s0, scratch=scratch,
                                         parts=[{"file": str(raw), "t": 0.0}])
                    last_frame_change = time.monotonic()
                    print("[recording started]", flush=True)
                elif not want and recording["on"]:
                    with speech._play_lock:
                        speech.flush_realtime_recording()
                        finish_recording(video)
                    last_frame_change = time.monotonic()
                    print("[recording stopped — finalizing]", flush=True)

            # Mid-play yield (also polled every 50ms by yield_watcher so slow
            # Windows OCR calls cannot delay cutting over late game VO).
            check_late_yield()
            maintain_audio(audio_cap)

            if not observing["on"]:
                if scan_context is not None:
                    reset_scan()
                    scan_context = None
                if combat:
                    combat.reset()
                if prediction:
                    prediction.reset()
                hud.configure(None, accessibility_on)
                candidate, candidate_count = None, 0
                # keep the stall timer fresh while paused, or resuming
                # instantly trips the "capture stalled" watchdog
                last_frame_change = now
                continue

            mtime, last_frame_change = poll_frame(
                video, last_mtime, last_frame_change, now, replay)
            if mtime is not None:
                last_mtime = mtime
            # Manual reads must also run on an unchanged or missing frame.
            # Give narration the player until it finishes or is cancelled.
            if screen_read.active:
                if scan_context is not None:
                    reset_scan()
                    scan_context = None
                interrupt_hud()
                screen_read.advance(speech, ocr, FRAME)
                continue

            fast = bool(combat and combat.enabled and game.profile.name == "genshin"
                        and speech.qwen and speech.qwen.realtime and not speech.qwen.failed
                        and not replay)
            if scan.error and scan.enabled:
                scan.stop()
                scan.enabled = False
                with video_lock:
                    video.fps = SAMPLE_FPS
                    if not recording["on"] and not recording["finalizing"] and not video_swapping():
                        video.restart()
            context = ((game.profile.name, fast, hud_enabled(), game.auto)
                       if scan.enabled and not replay else None)
            if context != scan_context:
                reset_scan()
                scan_context = context
            item = None
            if context:
                # Capture and recognition proceed even while the main loop
                # waits for VAD or the first audio block. Only this loop votes,
                # manages dialogue history and owns playback.
                if scan.thread is None:
                    match = functools.partial(scan_anchors, context[0])
                    scan.start(FRAME, ocr, game.profile, combat=fast, hud=context[2],
                               gate=gate, regions=anchor_state["roi"],
                               anchors=match if anchor_state["enabled"] else None,
                               samples=stats["ocr_ms"], auto=game.auto)
                item = scan.take()
                if item is None:
                    continue
                if item.sequence != last_sequence + 1:
                    reset_observations()
                    if combat:
                        combat.miss()
                last_sequence = item.sequence
                if not item.fresh and (not candidate or (prediction and prediction.matches == 1)
                                       or (fast and combat.seen == 1)):
                    # A new row may be outside the previous line's boxes.
                    # A cached observation cannot verify a predicted ending.
                    scan.confirm.set()
                    continue
                blocks, fresh_read, frame_gray = item.blocks, item.fresh, item.gray
                latest_ocr.update(blocks=blocks, text_blocks=None, full=item.full,
                                  jpeg=item.jpeg, dragon=item.dragon)
                if fast:
                    combat.scanning = item.hud
                if blocks is None or (item.full and not blocks):
                    lost_frames["n"] += 1
            elif mtime is None:
                continue
            else:
                blocks, fresh_read, frame_gray = read_frame(
                    ocr, combat if fast else None,
                    confirm_prediction=bool(prediction and prediction.matches == 1))
            full_read = fresh_read and latest_ocr.get("full", True)
            # A dashboard game change takes effect even on a blank frame.
            # Only nonempty reads can vote for an automatic profile switch.
            dragon = latest_ocr.get("dragon")
            screens = (game.observe(blocks, visual="genshin" if dragon else None)
                       if blocks else game.profile)
            if screens.name != active_game:
                fast = False
                if combat:
                    combat.reset()
                clear_direction(speech)
                active_game = screens.name
                if active_game == "genshin" and not replay:
                    threading.Thread(target=timed_dialogue.warm_up, daemon=True).start()
            if hud.cues or hud_enabled():
                hud.configure(screens.name, accessibility_on)
                if full_read and blocks is not None:
                    hud.observe(screens, blocks)
                check_hud_playback()
            if prediction and prediction.enabled and getattr(speech.qwen, "realtime", False):
                index = textmap_for(screens.name)
                prediction.map_status = ("TextMap ready" if index else
                                         "Loading or unavailable" if tm_setting.get(screens.name)
                                         else "No TextMap configured")
            if fast and not blocks:
                combat.miss()
            if prediction and not blocks:
                prediction.reset()
            if not blocks:
                if blocks is not None:
                    watch_prompt("")
                continue
            if dragon:
                # Don't teach the Auto anchor a piece of scenery under a
                # Continue prompt, or take the framed line for a note card.
                # Keep the original blocks in latest_ocr for screenshots.
                if screens.name != "genshin":
                    continue  # a previously confirmed game is still switching
                blocks = dragon["boxes"]

            # Anchor self-calibration: template PNGs don't ship (the
            # games' pixels are HoYoverse's), so a pack with pending
            # entries cuts them from THIS capture once the classifier
            # trusts the game's dialogue chrome — the same OCR-text
            # ground truth the shipped thresholds were measured against.
            # Post-OCR by necessity (trust needs text), one-time by
            # design: once templates exist, pending is empty and this
            # costs a truthiness check per frame.
            if fresh_read and anchor_state["enabled"]:
                _bp = anchor_pack(screens.name)
                if _bp.pending:
                    # decode only on TRUSTED frames — maybe_bootstrap
                    # checks trust before gray, so passing None on the
                    # (majority) untrusted frames keeps the hold-reset
                    # exact and skips a ~5ms decode per frame. The gray
                    # is this frame's shared decode (gate's, or the one
                    # read in the fresh-OCR branch above), so the cut
                    # comes from the same frame the trust verdict's OCR
                    # ran on whenever that decode exists.
                    _trusted = screens.trusts_dialogue(blocks)
                    _gray = frame_gray if _trusted else None
                    if _trusted and _gray is None:
                        try:
                            _gray = decode_half(item.jpeg if item else FRAME)
                        except Exception:
                            _gray = None
                    with anchor_lock:
                        msg = _bp.maybe_bootstrap(_gray, _trusted)
                    if msg:
                        print(f"[anchors] {screens.name}: {msg}", flush=True)

            # A read that fused two dialogue rows into one box is not this
            # line — it is the two rows woven together (see
            # profiles.base.fused_rows). Drop the frame the way a lost one
            # is dropped: the clean read alternates with it on the same
            # motionless screen, usually within a second, and a dropped
            # frame costs nothing but that wait. Deliberately NOT a partial
            # rescue — there is no honest way to unweave the box, and the
            # text it produced was spoken forty times as if it were the
            # game's own. Never on a REPLAY: those blocks came from a read
            # already judged here.
            fused = screens.fused_rows(blocks) if fresh_read else []
            if fused:
                if fast:
                    combat.miss()
                    if prediction:
                        prediction.reset()
                lost_frames["n"] += 1
                stats["fused_reads"] += 1
                # One event per fused LINE, not per fused frame. The
                # alternation runs at the sampling rate for as long as the
                # player leaves the line up — a count-based limit still put
                # an event in the log every few seconds, which is the noise
                # this drop exists to remove. Keyed on the text, like the
                # unknown-speaker skip: the weave differs slightly on every
                # read ("god a" / "godma"), so same_line collapses them and
                # a genuinely different line still logs once.
                ftext = " · ".join(b["text"] for b in fused)
                fnorm = normalize_text(ftext)
                if not same_line(fnorm, last_fused_logged):
                    add_event("OCR fused two rows — frame dropped", "yield",
                              None, ftext, shot=True)
                    # anchored on what the LOG already says, not on the last
                    # frame: the weave drifts, and comparing to the previous
                    # frame lets it drift past the cutoff a step at a time.
                    # Over the 106 fused frames recorded so far (four
                    # distinct lines) this writes 7 events; the old
                    # one-in-twelve rule wrote 380 in two minutes.
                    last_fused_logged = fnorm
                latest_ocr["blocks"] = []       # never replay a fused read
                continue

            # --- Reading-mode screens (Quick Read books, info/profile
            # screens, message/group-chat panels): incremental reading ---
            gray = frame_gray if fresh_read or item else gate.last_gray
            post = screens.classify_post(blocks, gray)
            if post is not None and gray is None:
                try:
                    gray = decode_half(item.jpeg if item else FRAME)
                except (OSError, ValueError):
                    pass
                if gray is not None:
                    post = screens.classify_post(blocks, gray)
            qr = None if post is not None else screens.classify_quickread(blocks)
            if qr is None and post is None:
                qr = screens.classify_infoscreen(blocks)
            chat = post
            if qr is None and post is None:
                chat = screens.classify_chat(blocks)
            if qr is not None or chat is not None:
                if fast:
                    combat.reset()
                if prediction:
                    prediction.reset()
                if hud.cues:
                    interrupt_hud()
                qr_absent = 0
                reader_closed = False
                items = [(None, t) for t in qr] if qr is not None else chat
                # Back to the post grid and into another post can take
                # less than the close grace period. Wait for a settled
                # heading before retiring the previous post and its audio.
                heading = screens.reader_document(blocks) if qr else None
                if post:
                    heading = post[0][1]
                key = normalize_text(heading) if heading else None
                if key and same_line(key, previous_heading, 0.92):
                    if reader_document and not same_line(key, reader_document):
                        read_queue.clear()
                        discard_current_read()
                        if speech.qr_playing:
                            speech.stop()
                        qr_pages.clear()
                        reader_hold_t0 = None
                    reader_document = key
                previous_heading = key
                if post is not None:
                    items = post_continuation(post, previous_post, post_senders)
                previous_post = post
                # Dedupe is per PAGE. A paged screen repeats itself from
                # page to page — Genshin's trial guide titles three pages
                # "Elemental Skill: I", "II", "III", which same_line
                # scores 0.97 apart — so one set across the whole panel
                # swallowed each later page's title as a repeat. Screens
                # that aren't paged are all page None, one set as before.
                qr_seen = qr_pages.setdefault(
                    "post" if post is not None else
                    screens.reader_page(blocks) if qr is not None else None,
                    set())
                new, reader_prev, held = reader_release(
                    items, reader_prev, qr_seen,
                    hold=(reader_hold_t0 is None
                          or now - reader_hold_t0 < READER_HOLD_MAX),
                    sender=chat_sender if chat is not None and post is None else None,
                    post=post is not None)
                if not held:
                    reader_hold_t0 = None
                elif reader_hold_t0 is None:
                    reader_hold_t0 = now
                if post is not None:
                    # Keep exact handles. Fuzzy chat matching merges similar
                    # accounts, and the NPC filter rejects long or numeric
                    # usernames. Only settled, attributed rows can cast.
                    for spk, group in groupby(new, key=lambda row: row[0]):
                        rows = [snap_text(screens.name, fix_ocr_text(t)) for _, t in group]
                        if spk and spk not in VOICES["characters"]:
                            cast = VOICES["characters"]
                            used = {cast[name]["voice"] for name, _ in qr_seen
                                    if name in cast}
                            auto_cast(spk, guess_gender(spk), avoid=used)
                        read_queue.append((spk, " ".join(rows)))
                elif qr is not None:
                    if new:
                        rows = [snap_text(screens.name, fix_ocr_text(t))
                                for _, t in new]
                        read_queue.append((None, " ".join(rows)))
                else:
                    # chat messages queue individually — each sender reads
                    # in their own cast (or auto-cast) voice
                    for spk, t in new:
                        read_queue.append(
                            (normalize_speaker(spk),
                             snap_text(screens.name, fix_ocr_text(t))))
                candidate, candidate_count = None, 0
            elif not reader_closed and screens.holds_reader(blocks):
                # a modal over the panel, not the panel closing: restart
                # the close timer so it counts only time with neither up
                qr_absent = 0
            else:
                if qr_absent < 99:
                    qr_absent += 1
                if qr_absent == 1:
                    qr_gone_t0 = now
                # Treat the panel as CLOSED only after it has been missing
                # for a sustained stretch. Scrolling briefly hides the
                # Scroll/Back hints this detector keys on, and the old
                # 3-frame rule (~0.5s) fired on that: it cleared the queue
                # and cut the read in progress just as the user scrolled.
                # Wall-clock is the whole test — a frame count would only
                # restate it, and badly, since the loop rate varies with
                # OCR and synth load.
                if (not reader_closed
                        and now - qr_gone_t0 >= READER_CLOSE_AFTER):
                    reader_closed = True
                    reader_hold_t0 = None
                    dropped = len(read_queue)
                    read_queue.clear()
                    # the item mid-speech goes too: its unspoken chunks and
                    # any audio synthesized ahead belong to the closed panel
                    if read_active is not None:
                        dropped += 1
                    discard_current_read()
                    if speech.qr_playing:
                        print(f"[reader panel closed — stopping mid-read, "
                              f"{dropped} queued dropped]", flush=True)
                        speech.stop()
                if qr_absent == 40:             # gone a while: forget progress
                    qr_pages.clear()
                    reader_document = previous_heading = previous_post = None
                    chat_senders.clear()
                    # Held until here ON PURPOSE, with the rest of the
                    # panel's state. Cleared on every frame that failed to
                    # see the panel, a detector that merely FLICKERS — one
                    # frame missed to a confidence dip or a stray block —
                    # can never satisfy the settle check, because the row
                    # it should be matched against was thrown away in
                    # between. Nothing is then read for as long as the
                    # flicker lasts, which looks exactly like the panel
                    # being ignored. Two seconds of grace here costs
                    # nothing: the rows are only ever used as the thing a
                    # later frame is compared AGAINST.
                    reader_prev = set()
                    reader_hold_t0 = None

            # pump the reading queue. An item is spoken in sentence chunks
            # (reader_chunks): the first chunk goes to the synthesizer
            # alone, so the voice starts after one sentence's synth rather
            # than a whole page's, and the NEXT chunk synthesizes on a
            # background thread while the current one is still sounding —
            # keeping the main loop (OCR, panel-close, commands) responsive
            # on Windows where CPU Kokoro takes ~1s per chunk.
            # Repeat plays the whole item. Drop only that item's remaining
            # chunks, including any rendered ahead. A failed repeat leaves
            # the original reading intact, as does repeating an older item.
            if read_active and read_active["story"] and read_active["story"].repeated:
                discard_current_read()
            elif read_active and skip_muted(read_active["spk"], read_active["text"]):
                # A chat may already have a sentence playing and another
                # rendered ahead when the user checks Mute.
                discard_current_read()
                if speech.qr_playing:
                    speech.stop()
            if read_synth is not None and not read_synth["thread"].is_alive():
                res = read_synth["result"]
                if read_synth["gen"] == read_gen and res is not None:
                    read_next = res
                read_synth = None
            while read_queue and read_active is None:
                spk, text = read_queue.popleft()
                if skip_muted(spk, text):
                    continue
                voice, base_speed = pick_voice(spk)
                # A chat or a page is spoken by the dialogue engine too.
                # Qwen takes smaller chunks, see QWEN_CHUNK.
                read_active = {
                    "chunks": deque(reader_chunks(text, QWEN_CHUNK)
                                    if qwen_actor(speech, voice)
                                    else reader_chunks(text)), "spk": spk,
                    "voice": voice, "speed": base_speed, "text": text,
                    "kind": ("chat" if spk else
                             "chat notice" if chat is not None
                             else screens.READER_LABEL),
                    "story": None}
            if (read_active is not None and read_next is None
                    and read_synth is None):
                if read_active["chunks"]:
                    chunk = read_active["chunks"].popleft()
                    job = {"gen": read_gen, "result": None, "thread": None}

                    def _synth_chunk(job=job, spk=read_active["spk"],
                                     chunk=chunk, voice=read_active["voice"],
                                     spd=read_active["speed"]):
                        audio, speed, _ = speech.try_synth(
                            spk, chunk, voice, spd, dialogue=True)
                        if audio is not None and len(audio):
                            job["result"] = (audio, speed)

                    t_s = threading.Thread(target=_synth_chunk, daemon=True)
                    job["thread"] = t_s
                    t_s.start()
                    read_synth = job
                elif not speech.qr_playing:
                    read_active = None      # last chunk has finished sounding
            if read_next is not None and not speech.playing:
                audio, speed = read_next
                read_next = None
                speech.play(audio, qr=True)
                if read_active["story"] is None:
                    stats["spoken"] += 1
                    spk, text = read_active["spk"], read_active["text"]
                    kind, voice = read_active["kind"], read_active["voice"]
                    last_handled_norm = normalize_text(text)  # suppress repeats
                    read_active["story"] = remember_story(
                        spk, text, acted=True, reader=True)
                    # Read after the first chunk rendered: a worker failure
                    # has already put this voice back on Kokoro.
                    add_event(kind, "spoken", spk, text, voice, speed,
                              can_replay=True, shot=True,
                              actor=qwen_actor(speech, voice))
                    print(f"[{kind}{' ' + spk if spk else ''} → {voice}] "
                          f"{text[:70]}", flush=True)
            if qr is not None or chat is not None:
                watch_prompt("")
                if pending_choice and pending_choice["watched"]:
                    pending_choice = None
                continue

            state = dragon or screens.classify(blocks)
            # A skipped OCR still decoded the current frame for the pixel
            # gate. Never fetch a second frame just for repeat detection.
            dialogue_gray = frame_gray if fresh_read or item else gate.last_gray
            # Narrow the gate to the blocks this line was built from. Handed
            # every block on the frame it watches the HUD and the UID too,
            # which sit over open world — see tools/change_gate.py.
            # ONLY when there is a line: a screen with no dialogue can still
            # leave a lone nameplate-shaped block behind, and narrowing onto
            # that one box pointed the gate at a scrap of static UI, which
            # then reported "unchanged" for as long as it sat there. With no
            # line to watch, watch everything and let the gate fail open.
            latest_ocr["text_blocks"] = (state.get("boxes")
                                         if state["dialogue"] else None)

            # Choice prompts. Up to TWO options are read aloud: a lone
            # option is the game putting words in the player character's
            # mouth, and a pair still reads as the player weighing their
            # answer — both land as part of the scene (the two-option read
            # is a user preference, 2026-08-12; it was previously lone-only).
            # Three or more ARE a menu — reading those would narrate a UI —
            # so they're logged and left unspoken unless explicitly enabled.
            #
            # Either way it takes the same read twice: the option list renders
            # all at once rather than typing, but OCR still jitters the first
            # sighting. Handled before the branches below so a prompt is
            # logged even when the line under it is skipped.
            opts = state["choices"]
            if opts and hud.cues:
                interrupt_hud()
            # A prompt the profile REFUSED is invisible otherwise, and a
            # missing read is the hardest thing to diagnose from a log —
            # there is nothing in it to notice. Genshin drops a prompt that
            # has no nameplate beside it (the teleport map lists its
            # waypoints in the same column at the same left edge and has
            # none), so a genuine prompt over an empty dialogue box is
            # dropped with it. Reported once per distinct prompt: a map on
            # screen would otherwise write a row per frame.
            if not opts and not dragon:
                shown = " · ".join(b["text"]
                                   for b in screens.choice_blocks(blocks))
                snorm = normalize_text(shown)
                if snorm and not same_line(snorm, choice_ignored_logged):
                    choice_ignored_logged = snorm
                    add_event("choice prompt (ignored — no speaker)", "choice",
                              None, shown, shot=True)
            opts_raw = " ".join(opts)
            watch_prompt(opts_raw)
            if opts and choice_watched(opts) and latest_ocr["text_blocks"]:
                # Watch the bubbles too. Clicking through can remove them
                # while the dialogue underneath stays pixel-identical.
                latest_ocr["text_blocks"] = (list(latest_ocr["text_blocks"])
                                             + screens.choice_blocks(blocks))
            opts_norm = normalize_text(opts_raw)
            settled = bool(opts_norm) and opts_norm == choice_prev
            # `choice_logged` keeps the WORDS of the prompt already handled,
            # not its norm: same_option has to be able to drop the first one
            # (see there — the bullet is fused into it and re-read the same
            # prompt aloud).
            fresh = settled and not (choice_logged
                                     and same_option(opts_raw, choice_logged))
            if fresh:
                choice_watching = choice_watched(opts)
                # Held, not read yet: it has to land AFTER the line it sits
                # above, and it beats that line onto the screen — the bubble
                # appears whole while the line is still typing. Remember
                # which line that is; the read waits for it.
                #
                # Marked as seen HERE, not when it is finally read. The
                # bubble stays on screen for as long as the player takes to
                # click it, and every one of those frames is another
                # "settled and not seen before" — so the hold was rebuilt
                # from scratch several times a second, resetting its arm
                # flag and its clock. Nothing that has to survive a frame
                # could: the read only ever landed if arming and a gap in
                # the talking happened to fall on the same pass.
                choice_logged = opts_raw
                # Two options join with an ellipsis: punctuation only, no
                # invented words, and Kokoro reads it as the beat between
                # alternatives. `opts` (not the joined text) rides along so
                # each option can enter the dedupe window separately — the
                # game echoes whichever ONE the player picks as the next
                # dialogue line, and the joined norm would never match it.
                pending_choice = {"text": " … ".join(opts), "opts": opts,
                                  "features": choice_features(opts),
                                  "watched": choice_watched(opts),
                                  "seen": opts_raw, "armed": False,
                                  "line": normalize_text(state["dialogue"]),
                                  "t": time.monotonic()}
            prompt_present = True
            if pending_choice and pending_choice["watched"]:
                # Ordinary one/two-choice reads can trail the screen by
                # design. A list or a numbered prompt must still be on it.
                prompt_present = same_option(opts_raw, pending_choice["seen"])
                if (any(not accessibility_on(k) for k in pending_choice["features"])
                        or (full_read and not prompt_present and pending_choice.get("missed"))):
                    pending_choice = None
                elif full_read or prompt_present:
                    pending_choice["missed"] = not prompt_present
            if pending_choice:
                if not pending_choice["armed"]:
                    # The bubble floats above whatever the box below shows
                    # RIGHT NOW, and it renders whole while that line is
                    # still typing — or while the PREVIOUS line is still up.
                    # A norm frozen at the option's first settle therefore
                    # never matches the completed line that fires, and the
                    # option sat unarmed to its 20s TTL and dropped as "too
                    # late" while the player was still on the screen
                    # (12:02:49, 2026-08-12: option over "It must be a
                    # pretty powerful one…" — the line fired at 12:02:30,
                    # but against a mid-typewriter snapshot). Track the
                    # line as it grows instead of freezing the first
                    # sighting; the empty case ("…", or OCR reading
                    # nothing) keeps its grace-then-arm.
                    below = normalize_text(state["dialogue"])
                    if below:
                        pending_choice["line"] = below
                    elif (not pending_choice["line"]
                            and time.monotonic() - pending_choice["t"]
                            >= CHOICE_EMPTY_GRACE):
                        pending_choice["armed"] = True
                        pending_choice["t"] = time.monotonic()
                # ARMED once the line below has been through the gate —
                # `fired_key` covers it whether it was spoken, deduped or
                # skipped as voiced. Deliberately NOT conditional on the
                # option still being on screen: the player often clicks
                # through while we're still reading the line under it, and
                # dropping the option then would mean it is almost never
                # read at a natural pace.
                below = pending_choice["line"]
                if (not pending_choice["armed"]
                        and (same_line(fired_key and fired_key[1], below)
                             or (held_dialogue and not fired_text_left
                                 and held_dialogue.matches(
                                     below, dialogue_gray, state.get("boxes"))))):
                    pending_choice["armed"] = True
                    pending_choice["t"] = time.monotonic()
                # While the option is still ON SCREEN the read cannot be
                # "late" — the game is paused waiting for the player. The
                # stale clock must measure time since the option LEFT the
                # screen (the scene moved on), so it refreshes on every
                # frame that still shows the prompt. Without this the 8s
                # window raced the under-line's own voiceover: arming
                # happens at gate-fire, which is the START of the VO, so
                # any option under a line voiced longer than ~8s was
                # dropped as too late while the NPC was still speaking —
                # two in a row in the 2026-08-12 11:52 Snezhnaya session.
                if (pending_choice["armed"]
                        and same_option(opts_raw, pending_choice["seen"])):
                    pending_choice["t"] = time.monotonic()
                if time.monotonic() - pending_choice["t"] > (
                        CHOICE_STALE_AFTER if pending_choice["armed"]
                        else CHOICE_PENDING_TTL):
                    if (not pending_choice["armed"]
                            and same_option(opts_raw, pending_choice["seen"])):
                        # 20s and the line under it never cleared the gate —
                        # but the prompt is STILL ON SCREEN, so the game is
                        # waiting on the player and OCR may simply never
                        # manage that line. A rare talk-over beats a skipped
                        # line: arm it and read at the next quiet gap, same
                        # as if the line had fired.
                        pending_choice["armed"] = True
                        pending_choice["t"] = time.monotonic()
                    else:
                        # armed but never found a gap to speak in (the scene
                        # ran on), or the line never fired and the prompt is
                        # already gone
                        add_event("choice prompt (not read — too late)",
                                  "choice", None, pending_choice["text"])
                        choice_logged = pending_choice["text"]
                        pending_choice = None
            if (pending_choice and pending_choice["armed"]
                    and prompt_present
                    and not speech.playing
                    and now - speech_busy_t >= CHOICE_LEAD_IN
                    and not is_voiced(time.monotonic() - CHOICE_VO_LOOKBACK)):
                # our own voice has been idle for a beat and the game's has
                # stopped — the line under it may be voiced even when the
                # option is not
                snapped_opts = [snap_text(screens.name, fix_ocr_text(opt))
                                for opt in pending_choice["opts"]]
                text = " … ".join(snapped_opts)
                # The option is the player character's own words, and the
                # game gives it no nameplate. Cast it under their name —
                # Traveler, Trailblazer — so it gets a Casting row with a
                # voice to change, rather than falling to the narrator and
                # showing up in the log with no speaker at all.
                spk = normalize_speaker(
                    VOICES.get("settings", {}).get("choice_speaker")
                    or screens.PLAYER_NAME)
                features = choice_features(snapped_opts)
                prompt = pending_choice["seen"] if pending_choice["watched"] else None
                rendered = choice_synthesis_text(snapped_opts)
                # The player's words take the dialogue engine. A reply is
                # one take. A menu Qwen speaks comes an option at a time.
                audio = stream = render = None
                if not skip_muted(spk, text):
                    voice, base_speed = pick_voice(spk)
                    if choice_take(snapped_opts) or not qwen_actor(speech, voice):
                        audio, speed, _ = speech.try_synth(
                            spk, rendered, voice, base_speed, dialogue=True)
                    else:
                        audio, stream, render = choice_stream(
                            speech, spk, snapped_opts, voice, base_speed)
                        speed = render.speed
                choice_logged = text
                last_handled_norm = normalize_text(text)
                # into the dedupe window: picking an option usually makes
                # the game say it back as a dialogue line, which would
                # otherwise be read a second time. Each option enters
                # SEPARATELY — the echo is whichever one the player picked,
                # and a joined two-option norm matches neither. Stacked,
                # not replacing: the dialogue line still on screen keeps
                # its slot (see remember_line).
                recent_lines = remember_options(recent_lines, spk, snapped_opts)
                pending_choice = None
                if audio is not None:
                    with speech._play_lock:
                        speech.play(audio, features=features, prompt=prompt,
                                    stream=stream)
                        remember_story(spk, text, options=snapped_opts, acted=True)
                        stats["spoken"] += 1
                        yield_state["speaker"] = spk
                        yield_state["event_id"] = add_event(
                            "choice (read)", "spoken", spk, text, voice, speed,
                            can_replay=True, shot=True, synth_text=rendered,
                            **(dict(actor=render.actor, mixed=render.mixed)
                               if render else dialogue_log(speech, voice)))
                        if stream is not None:
                            stream.event = events[-1]
                    print(f"[choice → {voice}] {text[:70]}", flush=True)
                    if rendered != text:
                        print(f"  ↳ synth heard: {tts_text(rendered)}", flush=True)
            choice_prev = opts_norm

            loading = None if dragon else screens.classify_loading(blocks)
            # chrome-free lore/loading cards (title + prose, no story-chrome
            # hint, no UID strip, no HUD) — classify() sees the title as a
            # nameplate, so without this they're skipped as unknown speakers
            lore = None if loading else screens.classify_lore_screen(blocks)
            if lore and normalize_speaker(lore[0]) in VOICES["characters"]:
                lore = None       # a cast member really is speaking
            # what KIND of screen this line came from — surfaced in the log
            # so a loading screen, lore card, narration and ordinary dialogue
            # are told apart instead of all reading as "spoken"
            screen_kind = "spoken"
            # Keep row confidence even if the comms classifier replaces the plate.
            row_conf = state.get("conf", 0.)
            # Set only by the unknown-speaker gate below, when the frame's
            # own pixels showed a nameplate drawn over this line.
            plate_ink = False
            if loading:
                if fast:
                    combat.reset()
                clear_direction(speech)
                # loading-screen lore: read as narration, never as dialogue
                state = {"speaker": None, "dialogue": loading, "choices": []}
                screen_kind = "loading screen"
            elif lore:
                title, body = lore
                state = {"speaker": None, "choices": [],
                         "dialogue": f"{split_camel(title)}. {body}"}
                screen_kind = "lore card"
            elif not state["dialogue"]:
                overlay = screens.classify_overlay(blocks)
                narration = screens.classify_narration(blocks)
                if overlay:
                    # floating host bubble — voice set by settings.overlay_speaker
                    state = {"speaker": VOICES.get("settings", {}).get(
                                 "overlay_speaker"),
                             "dialogue": overlay, "choices": []}
                    screen_kind = "overlay"
                elif narration and (screens.trusts_dialogue(blocks)
                                    or frame_is_dark(item.jpeg if item else None)
                                    or narration_self_certain(narration)):
                    # narration requires the game's story chrome — menu
                    # banners and event-hub screens must not be narrated
                    state = {"speaker": None, "dialogue": narration, "choices": []}
                    screen_kind = "narration"
                else:
                    # OCR MISS, not necessarily a screen change: the detector
                    # drops a line on some frames (bright backgrounds). A hard
                    # reset here means every miss discards accumulated
                    # stability, so a line that never gets N consecutive hits
                    # is never spoken at all. Ride out a short gap; a real
                    # screen change lands on the branches above instead.
                    announce_hud()
                    if fast:
                        combat.miss()
                    if prediction:
                        prediction.reset()
                    miss_streak += 1
                    if miss_streak > MISS_TOLERANCE:
                        candidate, candidate_count = None, 0
                        fired_text_left = True
                    continue
            elif not dragon:
                # dialogue from an UNKNOWN speaker needs the game's story
                # chrome (HSR's Continue hint, Genshin's Auto toggle);
                # boards/menus fake the layout but show other hints
                spk = normalize_speaker(state["speaker"])
                known = (spk in VOICES["characters"]
                         or (spk or "").lower() == "narrator"
                         or spk in VOICES.get("always_voiced", [])
                         or spk in VOICES.get("always_read", []))
                if not known and not screens.trusts_dialogue(blocks):
                    # a comms message floats over the live HUD with no
                    # chrome at all — its left-anchored plate geometry is
                    # the trust signal instead, and it carries the speaker
                    # find_plate's centered band can't take
                    comms = screens.classify_comms(blocks)
                    # world dialogue has no chrome either, but it does
                    # have a nameplate drawn over it — asked last, and
                    # only of a frame already shaped like a world line,
                    # because the answer costs a full frame decode
                    drawn = (False if comms
                             else world_speaker(screens, blocks, state,
                                                item.jpeg if item else None))
                    if comms:
                        state = {"speaker": comms[0], "dialogue": comms[1],
                                 "choices": []}
                        screen_kind = "comms"
                    elif drawn is not False:
                        state = dict(state, speaker=drawn)
                        plate_ink = True
                    else:
                        # visible in the log (once per line): silent drops
                        # here made missing-speaker/missing-hint issues
                        # undiagnosable. Keyed on TEXT ONLY — the speaker
                        # read jitters too ("Goldy" / "MysteriousGoldy")
                        # and would defeat this.
                        utext = normalize_text(state["dialogue"])
                        if utext and not same_line(utext, last_unknown_logged):
                            last_unknown_logged = utext
                            add_event(
                                "skipped (unknown speaker, no story chrome)",
                                "skip", spk, state["dialogue"], shot=True)
                        if fast:
                            combat.miss()
                        if prediction:
                            prediction.reset()
                        candidate, candidate_count = None, 0
                        announce_hud()
                        continue

            if hud.cues:
                interrupt_hud()
            miss_streak = 0          # a real read: the line is on screen
            if not dragon:  # an identified box supplies an exact cast name
                state["speaker"] = normalize_speaker(state["speaker"])
            state["dialogue"] = fix_ocr_text(state["dialogue"])
            # BEFORE streaming: the health warning is long enough that the
            # first sentence would be spoken while the rest is still being
            # matched, and there is no taking that back.
            if boot_notice(state["dialogue"]):
                if fast:
                    combat.miss()
                if prediction:
                    prediction.reset()
                ntext = normalize_text(state["dialogue"])
                if not same_line(ntext, last_notice_logged):
                    last_notice_logged = ntext
                    add_event("skipped (legal notice)", "skip", None,
                              state["dialogue"], shot=True)
                candidate, candidate_count = None, 0
                continue
            conf = state.get("conf", 1.0)   # 1.0 = engine has no confidences
            # MID-LINE STREAMING: only while the raw read is actually GROWING
            # frame over frame. Clipping a static line would be a trap — its
            # text never changes again, so the tail would never arrive as an
            # extension and the second half would be lost.
            raw_norm = normalize_text(state["dialogue"])
            typing = (last_raw_norm is not None and raw_norm != last_raw_norm
                      and raw_norm.startswith(last_raw_norm))
            last_raw_norm = raw_norm
            dialogue = screen_kind in ("spoken", "comms")
            # Everything read on this path is part of the scene: a spoken
            # line, the narrator's cards (narration, lore, loading tips) or
            # a host's bubble. All of it takes the dialogue engine, so the
            # voice does not change engines between two lines. `dialogue`
            # still means a dialogue-box line: the box tracking, the name
            # prefix and the wait for a whole line stay with it.
            # Waiting through a period can outlive the nameplate. Retain a
            # known speaker while this same box grows, even before it fires.
            # Once confirmed, extension_speaker also handles late additions.
            if (dialogue and not state["speaker"] and candidate and candidate[0]
                    and candidate[1] and raw_norm.startswith(candidate[1])
                    and getattr(getattr(speech, "qwen", None), "realtime", False)
                    and wait_for_qwen_line(speech, candidate[0], state["dialogue"])):
                state["speaker"] = candidate[0]
            wait_for_line = dialogue and wait_for_qwen_line(
                speech, state["speaker"], state["dialogue"])
            if typing and not wait_for_line and not state["dialogue"].rstrip().endswith(LINE_END):
                head = stream_prefix(state["dialogue"])
                if head:
                    # the clipped head repeats identically while the rest is
                    # typed, so it stabilizes in STABLE_READS frames (~0.3s)
                    # instead of waiting out the patient mid-sentence hold
                    state["dialogue"] = head
            key = (state["speaker"], normalize_text(state["dialogue"]))
            short_tail = (wait_for_line and getattr(speech.qwen, "realtime", False)
                          and not fired_text_left
                          and short_followup(state["dialogue"], key, fired_key, yield_state))
            if (dialogue and held_dialogue and not fired_text_left and not short_tail
                    and key[1] != held_dialogue.norm
                    and held_dialogue.matches(key[1], dialogue_gray, state.get("boxes"))):
                # Keep the original decision, including a voiced skip, even
                # if the nameplate and the line both flicker. A real gap or
                # retyping releases it through fired_text_left below.
                if fast:
                    combat.miss()
                if prediction:
                    prediction.reset()
                if candidate != fired_key:
                    # An isolated outlier on either side of this match
                    # must not count as two consecutive observations.
                    candidate, candidate_count = None, 0
                continue
            same_text = candidate is not None and key[1] == candidate[1]
            # a strict prefix is the typewriter growing, not jitter
            growing = (candidate is not None and not same_text
                       and (key[1].startswith(candidate[1])
                            or candidate[1].startswith(key[1])))
            jitter = (candidate is not None and key != candidate
                      and not growing
                      and (same_text
                           or same_line(key[1], candidate[1], 0.95))
                      # the nameplate read jitters independently of the line
                      # ("Goldy" vs "MysteriousGoldy"); only treat unrelated
                      # speakers as distinct, and only for short lines that
                      # two characters could plausibly both say
                      and (similar_speaker(key[0], candidate[0])
                           or len(key[1]) >= SHORT_LINE))
            if key == candidate:
                candidate_count += 1
                candidate_variants.append((state["dialogue"], conf))
            elif jitter:
                # Same on-screen line, slightly different read (". mongrel."
                # vs ".mongrel."). Restarting the count here made lines
                # re-stabilize forever: they'd re-enter dedupe and log a
                # skip every few seconds. Keep counting, adopt the latest.
                candidate = key
                candidate_count += 1
                candidate_variants.append((state["dialogue"], conf))
            else:
                if (fired_key is not None and not fired_text_left
                        and not same_line(key[1], fired_key[1])):
                    # One bad read can be too garbled to match the line.
                    # Let it try to settle, but unchanged text pixels are
                    # evidence the original line hasn't left the screen.
                    fired_text_left = not (
                        dialogue and held_dialogue
                        and held_dialogue.same_pixels(dialogue_gray, state.get("boxes")))
                candidate_variants = deque([(state["dialogue"], conf)],
                                           maxlen=CANDIDATE_VARIANTS_MAX)
                # if the text GREW from the previous candidate, the typewriter
                # is mid-render (it pauses at sentence ends!) — stay patient
                candidate_growing = (candidate is not None
                                     and candidate[0] == key[0]
                                     and key[1].startswith(candidate[1]))
                if not candidate_growing:
                    # genuinely new line (not the typewriter extending the
                    # current one) — anchor the VAD gate window here
                    candidate_t0 = item.sampled if item else time.monotonic()
                # Reads too different for the jitter branch to absorb (>5%
                # apart) yet clearly the same line still churning. KEPT
                # deliberately: the jitter branch and MISS_TOLERANCE cover
                # everything milder, so this narrow 0.70–0.95 band is the
                # remaining way a line can fail to stabilise, and it is the
                # only warning that would say so.
                if (candidate is not None and candidate[1] and key[1]
                        and not candidate_growing
                        and 0.70 <= difflib.SequenceMatcher(
                            None, key[1], candidate[1]).ratio() < 0.95):
                    unstable_count += 1
                    if unstable_count == 6:
                        add_event("OCR unstable — text won't stabilize",
                                  "yield", state["speaker"],
                                  state["dialogue"], shot=True)
                        unstable_count = 0
                else:
                    unstable_count = 0
                candidate, candidate_count = key, 1
                candidate_sample = item.sampled if item else 0.
            # Short battle calls often disappear before the four-read
            # story hold. Only accelerate intact HUD lines, and only for a
            # speaker something vouches for: a Casting row, or — for a boss
            # met mid-fight and for `???`, who by definition have none —
            # the plate's ink on this very frame. An uncast name must still
            # be read off the plate exactly; an unread plate has only ink.
            quick = False
            quick_since = None
            tm = None
            if fast:
                raw_line = state["dialogue"].strip()
                quick = (wait_for_line and (not item or fresh_read)
                         and (key[0] in VOICES["characters"] or plate_ink)
                         and row_conf >= .90 and not candidate_growing and not short_tail
                         and not refire_blocked(key, fired_key, fired_text_left)
                         and screens.combat_line(blocks, key[0], raw_line,
                                                 drawn=plate_ink))
                if quick:
                    tm = textmap_for(screens.name)
                    quick = not (tm and tm.has_continuation(raw_line))
                if quick:
                    quick_since = combat.observe(key[0], raw_line,
                                                 sampled=item.sampled if item else None)
                else:
                    combat.miss()
            verified = False
            observed_at = None
            if prediction:
                with speech._play_lock:
                    if wait_for_line and getattr(speech.qwen, "realtime", False):
                        observed_at = prediction.time_read(key[0], state["dialogue"])
                    if (observed_at is not None and prediction.enabled and speech.qwen.ready
                            and (quick or conf >= CONF_TRUSTED) and key[0]
                            and not refire_blocked(key, fired_key, fired_text_left)
                            and (quick or (tm := textmap_for(screens.name)))):
                        verified = prediction.observe(
                            key[0], state["dialogue"], tm,
                            lambda text: prepare_dialogue(
                                speech, key[0], text, candidate_t0, recent_lines),
                            visible=quick)
                    elif prediction.render or prediction.rejected:
                        prediction.reject()
            if item and ((prediction and prediction.matches == 1)
                         or (fast and combat.seen == 1)):
                scan.confirm.set()
            # a line ending mid-sentence is probably still typing its next
            # visual row — hold a few extra reads so we speak it whole
            complete = state["dialogue"].rstrip().endswith(LINE_END)
            if complete and (verified or quick_since is not None):
                required = STABLE_READS
            elif (complete and prediction and prediction.render
                    and prediction.conflicts(state["dialogue"])):
                # The map knows a continuation. Allow a longer typewriter
                # pause, but fall back to visible words if it never comes.
                required = STABLE_READS + 4
            elif complete and dragon and not candidate_growing:
                # A self-dismissing call can be gone by Realtime's fourth
                # read. Two fresh sightings of the complete box suffice.
                required = STABLE_READS
            elif complete and wait_for_line and getattr(speech.qwen, "realtime", False):
                # A typewriter can pause at ANY period, including the very
                # first screen read. Keep the whole box for two more reads.
                required = STABLE_READS + 2
            elif complete and not candidate_growing:
                required = STABLE_READS
            elif complete and wait_for_line and len(sentences(state["dialogue"])) == 1:
                # A typewriter often pauses on the first period. Give the
                # next sentence two more frames to appear, then move on.
                required = STABLE_READS + 2
            elif complete:
                # SENTENCE STREAMING: the text is still growing but pauses at
                # a sentence boundary (HSR's typewriter pauses exactly there).
                # Speak what's complete now instead of waiting the patient +4;
                # if more text follows, it arrives as growth and the extension
                # path speaks only the remainder — after the prefix finishes.
                # A high-confidence read doesn't need the extra cushion — the
                # cushion exists to ride out shaky mid-render reads, and the
                # recognizer already vouches for this one.
                required = STABLE_READS + (0 if conf >= CONF_TRUSTED else 1)
            else:
                required = STABLE_READS + 4
            if conf < CONF_SHAKY:
                # mid-fade / half-rendered text scores visibly below settled
                # text (a settled chat line reads at 0.98+; the mid-fade
                # "started shan ing (ocation" class doesn't) — make a shaky
                # read earn one extra sighting before it can be spoken
                required += 1
            # `>=`, not `==`: `required` can DROP mid-count (a jittered read
            # adds the closing period, so `complete` flips and the patient
            # +4 allowance disappears). With exact equality the count sails
            # past the new threshold and the line is never spoken at all.
            # fired_key then stops a re-fire — punctuation jitter normalizes
            # to the same string, while a genuine extension differs.
            # At 12 Hz a four-read pause would otherwise shrink by half.
            # Keep the original typing window for unverified story text.
            if (item and dialogue and required > STABLE_READS and not verified
                    and item.sampled - candidate_sample < (required - 1) / SAMPLE_FPS - .015):
                continue
            if candidate_count < required or refire_blocked(
                    key, fired_key, fired_text_left):
                continue
            if item:
                scan.prioritize_voice()
            timed = (screens.name == "genshin" and dialogue
                     and (dragon is not None or screen_kind == "comms" or plate_ink
                          or (not screens.trusts_dialogue(blocks)
                              and (screens.combat_hud(blocks)
                                   or screens.world_plate_slot(blocks, state) is not None))))
            confirmed_at = time.monotonic()
            fired_key = key
            fired_text_left = False
            held_dialogue = (HeldDialogue(key[1], dialogue_gray,
                                          tuple(state.get("boxes") or ()))
                             if dialogue else None)
            candidate_growing = False
            # Speak the BEST read of this line, not whichever frame happened
            # to trip the threshold. Includes 0.95-similar jitter variants so
            # a clean earlier sighting beats a single-char jitter on the
            # firing frame.
            # Neither OCR voting nor fuzzy repair can validate a guess.
            raw = state["dialogue"]
            conflict = prediction and prediction.conflicts(raw)
            best = (raw if verified or conflict or quick_since is not None
                    else best_variant(candidate_variants, key[1]))
            if best and best != state["dialogue"]:
                state["dialogue"] = best

            # Snap to the game's own line. Done HERE, once per stabilized
            # line rather than per frame: the lookup costs ~11ms against a
            # 100k-line map, which is worth paying for a line about to be
            # spoken and not worth paying six times a second. Everything
            # downstream — the log, dedupe, casting, synthesis — then works
            # from the text the game wrote, which is the point: a repaired
            # line is not just pronounced right, it MATCHES the next read
            # of itself, so the jitter that makes a line read twice stops
            # at the source.
            if not verified and not conflict and quick_since is None:
                state["dialogue"] = snap_text(screens.name, state["dialogue"],
                                              log_guard=last_handled_norm)
            if prediction and not verified:
                prediction.reset()
            new_norm = normalize_text(state["dialogue"])

            # Compare against the recent window. Three outcomes:
            #   dup       — jitter variant / repeat → skip
            #   extension — line grew after we spoke a stable prefix
            #               (typewriter race) → speak only the remainder
            #   new       — speak in full
            dup, ext_base = window_verdict(new_norm, state["speaker"], recent_lines,
                                           short_tail=short_tail and new_norm == key[1])
            if dup:
                if prediction:
                    prediction.reset()
                # Log only genuinely INTERESTING repeats — a line we spoke
                # long ago coming round again. A re-read of the line still
                # on screen (or the one we just spoke) is noise: it answers
                # no question and buries the real log.
                # Window persists via spoken_cache.json.
                #
                # The prefix test carries its own weight: the line handled a
                # moment ago is still being typed, so what comes back is not
                # a re-read of it but a LONGER version, and past about 25
                # extra characters the similarity ratio falls under the
                # cutoff (0.89 for one 105-character line that grew by 26 —
                # 2026-08-12 18:20:00). Growth of the line on screen is the
                # same non-answer as a re-read of it.
                if not (same_line(new_norm, last_handled_norm)
                        or (last_handled_norm
                            and new_norm.startswith(last_handled_norm))
                        or same_line(new_norm, last_dup_logged)):
                    add_event("repeat (deduped)" if screen_kind == "spoken"
                              else f"repeat (deduped) · {screen_kind}",
                              "skip", state["speaker"], state["dialogue"])
                last_dup_logged = new_norm
                continue

            # before the window entry below takes the grown text
            state["speaker"] = extension_speaker(state["speaker"], ext_base,
                                                 recent_lines)
            speak_text = state["dialogue"]
            if ext_base:
                # map the normalized prefix length back to a raw split point
                cnt, idx = 0, len(speak_text)
                for i, ch in enumerate(speak_text):
                    if ch.isalnum():
                        cnt += 1
                    if cnt == len(ext_base):
                        idx = i + 1
                        break
                speak_text = speak_text[idx:].lstrip(" .,!?…—-")
                if len(normalize_text(speak_text)) < 3 and not short_tail:
                    continue
                print(f"[extension — speaking remainder] {speak_text[:60]}",
                      flush=True)
            if ext_base:
                # update the window entry in place so later growth diffs
                # against the LONGEST text we've handled, never re-reads
                spk = state["speaker"]
                for e in recent_lines:
                    if e["norm"] == ext_base and (
                            similar_speaker(e["speaker"], spk)
                            or not e["speaker"] or not spk):
                        e["norm"] = new_norm
                        break
            else:
                if recent_lines.maxlen != DEDUP_WINDOW:
                    recent_lines = deque(maxlen=DEDUP_WINDOW)
                remember_line(recent_lines, state["speaker"], new_norm)
            save_spoken_cache(recent_lines)

            # A stopped sentence can still be typing. Advance its dedupe
            # entry above, but keep the remainder silent until a new line.
            if ext_base and ext_base == stopped_norm:
                stopped_norm = new_norm
                continue
            stopped_norm = None
            if skip_muted(state["speaker"], state["dialogue"]):
                if prediction:
                    prediction.reset()
                continue

            # Speculative synthesis: render audio while the VAD gate listens;
            # discarded if the line turns out to be voiced. Not for a
            # speaker the game usually voices — see speculate_synth().
            following_prefix = continues_spoken_line(
                ext_base, yield_state["last_spoken_norm"])
            voice, base_speed = pick_voice(state["speaker"])
            # Plan once, before adding accessibility prefixes or splitting
            # sentences. A render can still be suppressed by the VO gate.
            note = cue = None
            qwen = getattr(speech, "qwen", None)
            name = state["speaker"]
            if dialogue:
                note, cue = dialogue_direction(speech, name, voice, speak_text)
            # this speaker's VO has consistently been detected before, so
            # weak evidence is enough to hold our tongue (the gate below)
            # and the render can wait for the verdict (just here)
            soft = usually_voiced(state["speaker"])

            rendered = dialogue_synthesis_text(
                state["speaker"] if dialogue else None, speak_text, bool(ext_base))
            features = ("speaker_names",) if rendered != speak_text else ()

            # Realtime uses the Qwen preset for the entire take. Ordinary
            # custom packs still finish before playback in case of deletion.
            by_qwen = qwen_actor(speech, voice)
            realtime = bool(getattr(qwen, "realtime", False) and by_qwen)
            # Kokoro narration still arrives whole. Qwen renders a card at
            # about half its length, so it starts on the first sentence the
            # way dialogue does.
            stream = realtime or ((dialogue or by_qwen) and not ext_base and not features
                                  and voice not in VOICES.get("custom_voices", {}))
            render = full_since = None
            if verified:
                take = prediction_take(qwen, voice, rendered, note) if realtime and not ext_base else None
                with speech._play_lock:
                    render, full_since = prediction.claim(name, speak_text, take)
            render = render or DialogueRender()

            synth_thread = threading.Thread(
                target=render.run, args=(speech, rendered, voice, base_speed, stream),
                kwargs={"dialogue": True, "note": note},
                daemon=True)
            if timed:
                if full_since is None:
                    synth_thread.start()
                with speech._play_lock:
                    add_event("queued", "queued", name, speak_text, voice,
                              can_replay=True, shot=True, synth_text=rendered,
                              actor=by_qwen, combine=getattr(speech, "combine_sentences", False),
                              realtime=realtime)
                    line = timed_dialogue.TimedLine(
                        state["dialogue"], candidate_t0, render, features, events[-1],
                        always_read(name), screen_kind, fast=quick_since is not None,
                        observed_at=None if ext_base else observed_at,
                        predicted=full_since is not None, note=note, cue=cue,
                        continuation=bool(following_prefix), confirmed=confirmed_at)
                    if line.predicted:
                        line.retry = (rendered, voice, base_speed)
                    if line.fast:
                        combat.miss()
                    engine = "Qwen-Realtime" if realtime else "Qwen" if by_qwen else "Kokoro"
                    speech.enqueue_timed(line, engine=engine)
                    last_handled_norm = yield_state["last_spoken_norm"] = new_norm
                    yield_state["speaker"] = name
                    yield_state["event_id"] = line.event["id"]
                print(f"[field queue: {name or 'Narrator'} → {voice}] {speak_text}", flush=True)
                continue
            speculative = full_since is not None or speculate_synth(state["speaker"], candidate_t0)
            if speculative and full_since is None:
                synth_thread.start()

            # --- VAD gate ---
            # if the audio stream is dead we can't gate — after a grace
            # period speak anyway rather than deadlocking the whole loop
            # (commands, record stop, pause all run on this thread)
            gate_deadline = time.monotonic() + 5.0
            while not audio_ready(time.monotonic()):
                if time.monotonic() > gate_deadline:
                    print("[VAD gate: no audio stream — speaking ungated]",
                          flush=True)
                    break
                time.sleep(0.1)
            t_stable = time.monotonic()
            gate_since = line_audio_start(t_stable, candidate_t0)
            forced = always_read(state["speaker"])
            voiced = False if forced else is_voiced(gate_since, soft)
            # Listen from the first full observation while verifying it.
            # Keep the late checks and watcher even for precomputed audio.
            early = quick_since if quick_since is not None else full_since
            if item and quick_since is not None:
                # VAD has been listening since capture, including time spent
                # recognizing both matching combat frames. Preserve the full
                # listening interval and all late game-voice checks.
                early = max(quick_since, gate_since)
            gate_start = early if early is not None and audio_ready(early) else t_stable
            deadline = gate_start + (0 if forced else VAD_WAIT)
            while not voiced and time.monotonic() < deadline:
                time.sleep(min(.05, max(0., deadline - time.monotonic())) if item else .05)
                voiced = is_voiced(gate_since, soft)
            if not voiced and not forced:
                quiet_deadline = time.monotonic() + 2.5
                while time.monotonic() < quiet_deadline:
                    if speech_hits(time.monotonic() - 0.4, threshold=0.25) == 0:
                        break
                    if is_voiced(gate_since, soft):
                        voiced = True
                        break
                    time.sleep(0.1)
            # center-energy layer: catches VO the VAD can't recognize as
            # speech (vocoder/robot voices) — mid-channel burst, flat side
            mid_up, side_up, sustain = center_burst(t_stable)
            # center SFX (explosions, magic flashes) are mid-panned like VO —
            # demand at least faint speechiness so booms don't count
            vad_peak = max((p for t, p in list(vad_history)
                            if t >= max(t_stable - 1.2, gate_since)),
                           default=0.0)
            # A decisive burst answers for itself. Both other guards are
            # there to keep center-panned SFX out, and both were refusing
            # real voiceover instead: across thirteen sessions this layer
            # fired ZERO times, while the side-flat cap alone rejected 24 of
            # the 46 lines the VAD had independently called voiced (their
            # side channel runs p50 3.8dB, well over the 2.5 cap), and the
            # speechiness floor rejected nearly every line we spoke. A
            # Paimon line went out over her own voiceover at mid+17.3
            # side+5.2 — 12.1dB of centre burst — because her processed
            # squeak scores 0.00 to a speech model built on human speech,
            # which is the exact case this layer exists for.
            cut = decisive_cut(state["speaker"])
            decisive = mid_up - side_up >= cut
            if (not voiced and not forced
                    and not continues_spoken_line(
                        ext_base, yield_state["last_spoken_norm"])
                    and center_energy_voiced(mid_up, side_up, vad_peak, cut)):
                deaf = model_deaf(state["speaker"])
                if center_burst_corroborated(state["speaker"], vad_peak):
                    voiced = True
                    print(f"[voiced — center energy] mid+{mid_up:.1f}dB "
                          f"side+{side_up:.1f}dB peak={vad_peak:.2f} "
                          f"sustain={sustain:.2f}s"
                          f"{' decisive' if decisive else ''}"
                          f"{f' model-deaf cut {cut:.1f}dB' if deaf else ''}",
                          flush=True)
                else:
                    print(f"[center burst without speech or voiced record "
                          f"— speaking] mid+{mid_up:.1f}dB "
                          f"side+{side_up:.1f}dB peak={vad_peak:.2f} "
                          f"sustain={sustain:.2f}s", flush=True)
            if voiced:
                if not speculative:
                    stats["synth_saved"] += 1
                elif stream:
                    render.cancelled.set()
                else:
                    synth_thread.join()
            else:
                if not speculative:
                    synth_thread.start()
                render.ready.wait()
                if full_since is not None and not render.pcm:
                    # Failed before releasing audio. Use normal fallback,
                    # keeping the final VO check after synthesis.
                    prediction.discarded += 1
                    full_since = None
                    render = DialogueRender()
                    render.run(speech, rendered, voice, base_speed, False,
                               dialogue=True, note=note)
            if ext_base and not voiced:
                # the remainder continues a line we're still speaking —
                # let the prefix finish instead of cutting it off
                wait_until = time.monotonic() + (90 if realtime else 15)
                while speech.playing and time.monotonic() < wait_until:
                    if not commands.empty() and (realtime or accessibility_on("enabled")):
                        if handle_commands(speech, recent_lines):
                            stopped_norm = new_norm
                            pending_choice = None
                            break
                        if not observing["on"] or screen_read.active:
                            break
                    time.sleep(0.05)
                if stopped_norm == new_norm or not observing["on"] or screen_read.active:
                    render.cancelled.set()
                    continue
                # The watcher can cut the prefix after the extension has
                # passed its gate. That cut belongs to this whole line.
                # Don't count it twice or resume at the next typed word.
                with speech._play_lock:
                    if (following_prefix and not forced
                            and yield_state["last_spoken_norm"] is None):
                        stopped_norm = new_norm
                        render.cancelled.set()
                        continue
            listen_since = None
            if (dialogue or by_qwen) and not ext_base and not voiced and not forced:
                # Synthesis can outlast the gate. Check available audio once
                # more, then let the watcher cover the handoff and opening.
                # A queued extension may have waited seconds for its prefix,
                # past the start of someone else's line.
                listen_since = time.monotonic()
                voiced = is_voiced(gate_since, soft)
                if voiced:
                    render.cancelled.set()
            if not forced:
                # a forced read says nothing about whether the game voiced
                # the line, so it must not move the speaker's record
                record_voiced(state["speaker"], voiced)
                # The first save protected the line during synthesis. A
                # stop before the next line must also keep this verdict.
                save_spoken_cache(recent_lines)
            if voiced:
                if quick_since is not None:
                    combat.result(True)
                if full_since is not None:
                    prediction.discarded += 1
                stats["skipped_voiced"] += 1
                skip_label = ("skipped (voiced — soft gate)" if soft
                              else "skipped (voiced)")
                if screen_kind != "spoken":
                    skip_label += f" · {screen_kind}"
                add_event(skip_label, "skip", state["speaker"],
                          state["dialogue"], shot=True, extend=True)
                # the line has been HANDLED, silently but deliberately, so
                # the next read of it is not an interesting repeat — before
                # this, every voiced skip was followed by a "repeat
                # (deduped)" row for its own line
                last_handled_norm = new_norm
                print(f"[voiced — skipping mid+{mid_up:.1f} side+{side_up:.1f}] "
                      f"{state['dialogue'][:60]}", flush=True)
                continue

            clips, done = render.take()
            if not clips:
                err = render.error or "synthesizer returned no audio"
                last_handled_norm = new_norm
                add_event(f"synth failed — {err[:80]}", "yield",
                          state["speaker"], speak_text, voice, shot=True)
                print(f"[synth failed — {err}] {speak_text[:60]}",
                      flush=True)
                continue
            audio = speech.join(clips)
            with speech._play_lock:
                speech.play(audio, features=features,
                            listen_since=listen_since, stream=None if done else render)
                if quick_since is not None:
                    combat.result(False)
                if observed_at is not None and render.pcm and not ext_base:
                    prediction.played(observed_at, speech.t_play, full_since is not None)
                if not done or render.pcm:
                    start_ms = (speech.t_play - confirmed_at) * 1000
                story = remember_story(state["speaker"], state["dialogue"],
                                       dialogue=dialogue, acted=True)
                if note is not None and not qwen.failed:
                    story.note = note
                    # A typewriter continuation is part of the same turn.
                    if not following_prefix:
                        qwen.continuity.played(name, cue, speech.t_play)
                speed = render.speed
                stats["spoken"] += 1
                last_handled_norm = new_norm
                yield_state["last_spoken_norm"] = new_norm
                yield_state["speaker"] = state["speaker"]
                yield_state["event_id"] = add_event(
                    screen_kind, "spoken", state["speaker"], speak_text,
                    voice, speed, can_replay=True, shot=True, synth_text=rendered,
                    actor=render.actor or qwen_actor(speech, voice),
                    combine=getattr(speech, "combine_sentences", False),
                    mixed=render.mixed, realtime=render.pcm)
                if not done:
                    render.event = events[-1]
            if not done or render.pcm:
                print(f"[dialogue stream] {start_ms:.0f} ms after confirmation,"
                      f" {len(audio) / 24000:.2f}s buffered", flush=True)
            gate_max = max((p for t, p in list(vad_history)
                            if t >= gate_since), default=-1.0)
            tag = "" if screen_kind == "spoken" else f"{screen_kind}: "
            said = tts_text(rendered)
            print(f"[{tag}{state['speaker'] or 'Narrator'} → {voice} ×{speed} "
                  f"{'always-read ' if forced else ''}"
                  f"gate={gate_max:.2f} mid+{mid_up:.1f} side+{side_up:.1f}] "
                  f"{speak_text}"
                  + (f"\n  ↳ synth heard: {said}" if said != speak_text else ""),
                  flush=True)
    finally:
        scan.stop()
        hud.cancel()
        yield_state["stop"].set()
        screen_read.cancel(speech)
        speech.stop()
        if getattr(speech, "qwen", None):
            speech.qwen.close()
        # let an in-flight swap finish first: killing mid-swap leaves the
        # worker to respawn ffmpeg AFTER we quit, and an orphaned capture
        # keeps overwriting the frame file for the next run
        t = video_swap["thread"]
        if t is not None:
            t.join(timeout=10)
        with video_lock:
            video.kill()
        audio_cap.kill()
        ocr.kill()
    if replay:
        print("[replay complete]", flush=True)


if __name__ == "__main__":
    main()
