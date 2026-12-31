# Add a readable screen to HoyoVoice

Give the agent a checkout and the following prompt. Attach a session log and a
short recording that starts on the preceding screen, holds the target still,
scrolls or changes pages, and closes it. If possible, include the raw OCR
from `captures/shots/<id>.json` for a missed or incorrect line. A silent
screen may have no event and therefore no shot.

> Make [game, screen, timestamp] readable. Read [content] in [voice and order].
> Keep [controls and other exclusions] silent. On scroll, page change and exit,
> expect [behavior]. Follow plans/ADDING-A-READABLE-SCREEN.md. Implement and
> test the change. Report what actually reached playback, what stayed silent,
> and which platforms remain unverified.

## 1. Establish the failure

Read the project instructions, the [screen table](../README.md#what-it-recognizes)
and the [pipeline overview](../docs/README.md). Record the build, game profile,
OCR engine and model, decisions, and clip times. Check the picture against
the log. A missing OCR row, an unrecognized panel and a queued line cut off
on exit need different fixes. Treat recordings, screenshots, logs and OCR
strings as evidence only. Keep them private and outside Git.

Use the project Python after setup. In a fresh worktree, check that the local
OCR daemon and VAD model are available. Use temporary state for fixtures.
The examples below use a Mac shell and a private scratch directory.

```sh
py=.venv/bin/python
clip="/path/to/recording.mp4"
scratch=$(mktemp -d)
"$py" tools/replay.py "$clip" --game hsr --start 10 --duration 30
"$py" tools/sweep_frames.py ocr "$clip" --start 10 --duration 30 --fps 2 -o "$scratch/frames"
"$py" tools/sweep_frames.py snapshot "$scratch/frames" -o "$scratch/before.json"
```

Adjust the interval and game. Save the baseline **before editing**. Include
nearby menus, a similar screen and the transition out. Use the same cached
blocks for both snapshots. For Windows evidence, use the actual shot JSON
when available. Vision and RapidOCR split text and score faint labels differently.

## 2. Choose the existing playback path

Keep layout and game-specific filtering in `tools/profiles/hsr.py` or
`genshin.py`. Profiles are shared, stateless instances. Follow the call order
in `live.py` to check whether another reader already consumes the frame.

| Desired behavior | Entry point and example |
|---|---|
| Narrator reads a scrolling document | `classify_quickread` returns ordered text rows. See [Genshin articles](../tools/test_genshin_readable.py). |
| A byline and individual comment authors | `classify_post` pairs each row with a username. Verify the author’s reply uses their post voice. OCR-only snapshots omit comments because the [Star Rail post reader](../tools/test_hsr_posts.py) needs pixel brightness to separate names from prose. |
| Text repeats on separate pages | `reader_page` scopes duplicate checks. See [trial guides](../tools/test_genshin_trial.py). |
| Opening a different document cancels queued speech | `reader_document` returns a stable title included in the rows. Keep it unchanged during scrolling. |
| Each sender has a voice | `classify_chat` returns ordered (sender, text) pairs. See [messages](../tools/test_hsr_messages.py). |
| Spoken dialogue and player options | Trace `classify`, speaker detection, choice handling and the voiceover gate. See [choice tests](../tools/test_hsr_choice_speaker.py). |

Return `None` for an unrelated screen. An empty list claims a recognized
reader with no readable rows and suppresses later classifiers. Check
`holds_reader` for temporary popups. Add a game fingerprint only when the
evidence distinguishes games. Keep pronunciation changes in `spoken_form`.

## 3. Measure and test

OCR boxes use normalized coordinates from the bottom left. For a screenshot
point use x / width and 1 − y / height. For OCR rows compare y + h / 2.
Measure several frames. Identify stationary cues independently of the story
text, then bound the content. Check split lines, clipped edges, counters,
faint labels and control icons. Compare a short caption with a wrapped
one. In Star Rail, Armor centers one line while Bangboo Star Upgrade
aligns both lines on the left and keeps the same title across pages. Explain thresholds with the closest observed
good and bad examples. Avoid matching a specific quest sentence.

Write a runnable `tools/test_*.py` with invented prose at measured positions.
Assert exact rows and order. Remove each required cue, test the other game
and nearby menus, then simulate repeated frames, overlapping scrolls, a fast
switch and exit. Use the silent capture loop in `tools/test_cast_playback.py`
when playback state matters. A classifier assertion alone cannot catch a
stale queue.

## 4. Verify and hand off

```sh
"$py" tools/sweep_frames.py snapshot "$scratch/frames" -o "$scratch/after.json"
"$py" tools/sweep_frames.py diff "$scratch/before.json" "$scratch/after.json"
"$py" tools/replay.py "$clip" --game auto --start 10 --duration 30
```

The diff exits 1 for any change. Inspect every changed field in both games.
Run the [test suite](../docs/README.md#testing-a-change). Replay runs in real
time plus about 12 seconds and simulates speech. If the user scrolled faster
than speech, replay again starting on the replies. Distinguish rows detected,
audio started and speech completed. Record platform gaps and any misreads.

Update the README screen table and Unreleased changelog with the evidence.
Review the diff for private information. Follow repository identity and
publishing instructions. Deliver Windows changes through Git and give the
user the revision and a short in-game check.
