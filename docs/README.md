# How HoyoVoice reads a line

[Set up HoyoVoice](../README.md#quick-start) · [Design and audition voices](../README.md#designing-and-auditioning-voices) · [Debug a session](../README.md#debugging-a-session) · [Settings](#settings-reference) · [Source map](#project-layout)

The reader has two questions to answer before speaking. Has the text settled enough to read? Has the game already started saying it? The video and audio paths run independently, so late voiceover can interrupt playback even while the next screen is being processed.

```text
Game device → HDMI capture card → USB
                                  ├─ video → OCR → screen profile → stable text
                                  └─ audio → voice activity and stereo energy
                                                      ↓
                                    repeat and voiceover checks
                                                      ↓
                                    cast → spoken form → Kokoro → playback
```

| Stage | Apple Silicon Mac | Windows |
|---|---|---|
| Video | ffmpeg with AVFoundation | ffmpeg with DirectShow |
| Audio | SoX with CoreAudio | WASAPI through `sounddevice` |
| Optical character recognition (OCR) | Apple Vision | RapidOCR with DirectML when available, or Windows.Media.Ocr |
| Speech | Kokoro-82M on MLX | Kokoro-82M on ONNX Runtime |
| Playback | `afplay` | `sounddevice` |

Both capture paths must deliver **48 kHz stereo signed 16-bit PCM**, 192,000 bytes per second. The recorder uses that rate to place reads on the timeline, and the voice activity detector (VAD) uses it to find the live edge. Capturing audio through ffmpeg's AVFoundation input on the Mac dropped about 12% of the samples in testing. That made the recording fast and crackly. Keep SoX on audio and ffmpeg on video.

## Reading the dashboard

| Metric | How to interpret it |
|---|---|
| `vad` | Recent speech probability and input level. `NO AUDIO` means no recent VAD chunks. `LAG` appears when the reader trails the feed by more than half a second. A backlog over one second is dropped to catch up. |
| `spoken`, `skipped(voiced)`, `yielded` | Reads started, lines left to the game and reads cut short by late voiceover. The log tells you which character and line each decision affected. |
| `synth avg`, `synth saved` | Time spent synthesizing and renders avoided when the speaker is usually voiced or the game is already clearly speaking. |
| `ocr avg`, `ocr saved` | Cost of actual OCR calls and calls avoided by reusing unchanged blocks. The startup probe tests a different workload. |
| `anchor avg`, `roi crops` | Time spent matching screen markers and number of OCR calls limited to a region of interest. |
| `lost frames`, `fused reads` | Unusable reads include torn frames and rows merged into an unreadable block. Fused reads count toward both totals. |
| `snapped` | Replacements accepted by the optional [TextMap matcher](#optional-text-matching). |
| `lines/min` | Spoken count divided by elapsed session minutes. |

## Capture and OCR

**Frame quality.** Both platforms write the rolling JPEG at six frames per second with `-q:v 2`. In a measured dialogue band, the change raised peak signal-to-noise ratio from 36.29 to 42.61 dB. Compression artifacts mattered because Windows background flattening amplified them along with the letters.

**Change gate.** Every frame rewrites the file, so its timestamp tells us little. The gate compares bright pixels under each previous text block and allows room for typing to the right and onto the next row. Averaging changes across the whole screen once made a growing line look static and the reader spoke half a word. Reusing the previous blocks lets the normal stabilization count advance. Uncertain reads request OCR. After 12 skips a forced refresh keeps the comparison baseline, avoiding a second OCR call just to rebuild it.

**Screen markers and regions.** The app learns small templates such as the Star Rail Continue glyph from your feed and stores them under `captures/anchors/`. A confident match can limit OCR to the relevant region. The client probes the daemon once for region support. Current daemons crop in memory and return full-frame coordinates. An older daemon gets the full frame. On current daemons, cropped reads and skipped frames share one limit. After 12 deferrals the next call reads the whole screen to catch new text outside the crop. A torn image or an OCR error counts as a lost frame. The live reader restarts the worker after ten seconds without a reply. Windows allows up to a minute for the first reply while the models load. Treating it as an empty screen could close a reader in the middle of a page.

The Windows run that enabled regional OCR by default measured 321 ms per call across a session with 530 crops and zero lost frames, against about 554 ms for full dialogue frames. Moving cropping into the daemon also removed a roughly 1.3 MB temporary PNG write per fresh 1080p crop. See the [anchor measurements](../plans/ANCHORS.md). Genshin's auto-play marker no longer limits OCR to a region. It stays visible behind a page opened during a conversation and hid the page from the reader. Ordinary Genshin dialogue uses the whole frame. Star Rail's Continue marker still limits the region.

**Cryo Dragon.** The blue quest box can vanish while the HUD underneath stays still. Both OCR modes look across the frame for two narrow bright borders with flared ends before reusing old text or scanning only the bottom. A blue interior and centered lettering identify the speaker even when Continue is missing. The reader crops just inside the borders and retries the whole frame if it cannot confirm the words there. The next scan looks for the box afresh.

**Windows recognition.** RapidOCR normally locates text on a flattened image, then reads each word from the clean source. Flattening a pale panel with dark type cut measured contrast from 222 to 58, so those full-screen panels use the clean image for detection too. The detector caps its long edge at 1280 pixels to avoid enlarging small crops. Older RapidOCR versions can fall back to the combined detection and recognition call. Setup supplies `models\rec_en.onnx` for English spacing. See the [Windows checklist](../plans/WINDOWS-TESTING.md#4-ocr-bake-off) for the engine probe.

**Repair and voting.** OCR cleanup fixes I/l confusion, dropped apostrophes and stray decorative glyphs. Apple Vision gets the cast and custom words as vocabulary. On Windows, `wordfreq` helps separate joined words, including three-way joins such as `thingandbring` and sentence openings such as `Theinformant`. The repair protects known terms such as `Wishpower`. A spelling one edit away from a known proper noun needs a unique match.

When near-identical reads disagree, the vote includes the earlier variants. One noisy final frame used to exclude a clean `I'll` from the vote just because it said `I'u`. The vote now evaluates the similar readings together and scores contractions as words. Confidence helps decide ties. The [OCR benchmark](../tools/ocr_bench.py) measures these decisions on either platform.

## From a screen to a line

1. **Choose the profile.** Auto mode starts with Star Rail and looks for repeated game-specific markers. Nine consecutive observations favoring the other game trigger a switch. The profile owns the locations of nameplates, dialogue, buttons and panels.
2. **Check the screen.** An unknown speaker typically needs story controls in view. Genshin dialogue over open play has none, so there the reader looks for the gold nameplate drawn above the line instead. A name it can read is cast as usual. A nameplate it cannot read, such as `???` over a bright background, goes to the narrator. The startup health warning looks like a lore card, so it is recognized by several phrases specific to the warning and logged as `skipped (legal notice)`. Matching the common words “before playing” would suppress genuine prose.
3. **Wait for stable text.** Repeated reads accumulate confidence. A growing line gets more time, a missing frame gets a short grace period and a confident read can settle sooner. A complete sentence can be spoken as soon as the typewriter moves on. Ellipses and abbreviations such as `Mr.` do not close it. Once the remaining text settles, the reader speaks just the new part.
4. **Resolve the speaker.** A fuzzy match with a cutoff of 0.8 corrects small variations in known names. Quoted names stay separate, so `"Narrator"` can be a character. For partial nameplates of at least four normalized characters, the longest matching known name can recover a dropped title. An implausible speaker label generally falls back to the narrator, avoiding a new cast entry for screen clutter.
5. **Check repeats.** A nameplate that flickers while the text stays put cannot trigger a second read. After the text leaves, two different characters can echo the same words. Ordinary dialogue counts as a repeat only if both speaker and line match the previous entry. A choice keeps each option beside the preceding dialogue so a selected answer repeated by the game can be recognized. The recent history survives a restart for ten minutes. **Clear** forgets it without firing the current screen again.

The first settled dialogue read stays the reference while its text remains on screen. This includes a line the game voiced. On a short reply, a misread `i` or `j` can change the spelling enough to sound new. For a less certain match the reader compares the original and current text pixels in both sets of boxes. A genuine continuation still goes through voice detection, and a corrected accent in an earlier sentence keeps the same starting point for the remainder.

One or two story options wait until the line underneath has been handled and speech has stopped. Two are joined by an ellipsis. A menu of three or more is logged and stays silent. The [screen guide](../README.md#what-it-recognizes) distinguishes these prompts from chat reply buttons and lists the panels supported by each profile.

## Detecting game voiceover

### Timed Genshin subtitles

Combat, field, Cryo Dragon and comms lines queue in reading order. OCR can confirm the next line while the player finishes the previous one. Each line listens to game audio from its first sighting, even if playback starts seconds later. The next confirmed subtitle closes that window. Stop and Pause clear the queue.

**Synthesis and recognition run in parallel.** Starting or switching to Genshin loads the local English Whisper small.en model in the background. The reader can play a ready take immediately if Silero hears no speech. A speech score of at least 0.25 in one 32 ms chunk starts the word check. A speaker's usual voiced status and a loud center channel cannot suppress a timed subtitle.

- **Early playback.** Once 21 audio chunks (672 ms) are available, the reader can check for an unrelated opening. The preview uses the same weights with a three-second encoder window. The normal decoder pads its input to 30 seconds. The preview needs two distinct, confidently recognized words, no shared words, and a word of at least four letters in each opening pair. Shared word starts or low confidence keep the normal wait. The preview can only start playback.
- **Full check.** At one second, or sooner if the next line closed the window, the normal decoder checks the words. It can skip or interrupt a line only on a match. For subtitles of four words or fewer, the entire transcript must match the entire subtitle. For longer lines the transcript must match the beginning of the subtitle for at least four words. The reader ignores case and punctuation. It can retry through the first six seconds, including after early playback starts.
- **Fallback.** A busy decoder, an unsupported preview or disabled late interruption keeps the normal check. The preview window closes at 850 ms to leave time for the full check. The initial hold expires two seconds after the subtitle first appeared. Audio synthesis and earlier queued lines can still delay playback. Missing recognition or an uncertain full transcript favors reading.

#### Measured wait after synthesis

On an M1 Max, the test started Kokoro 350 ms after simulated subtitle onset, supplied 16 kHz audio in 32 ms chunks and polled the gate every 50 ms. Both models were loaded. Kokoro used `af_heart` at normal speed. Whisper used four CPU threads and int8 weights. Each row summarizes seven paired runs with the preview disabled and enabled. The measured interval starts when Kokoro finishes “Break the shield!” and stops when the gate allows playback. It excludes OCR, device startup and any backlog.

| Game audio | Full check only, median (range) | Preview enabled, median (range) |
|---|---:|---:|
| Idle speech, “I wonder when it will stop raining.” | 1,192 ms (1,181–1,230) | 309 ms (306–327) |
| Speech detector held at zero | 5 ms (0–49) | 1 ms (0–47) |

The median wait fell by 883 ms (74%) for the idle remark. An earlier cold run waited about 1.56 s after synthesis. Loading weights in the background moves that cost earlier, though the first line can still arrive before loading finishes. The zero-speech variation fits one polling interval. These synthetic Mac measurements do not predict Windows Qwen timing or the average across a fight.

**Accuracy check.** At 736 ms one synthetic “Do you” sounded like “they use” to the preview. That is why short opening words get the full wait. With that guard, the preview released none of 360 matching samples early. The test covered 15 lines in four Kokoro voices, each cut at 672, 736 and 800 ms, with and without added white noise. In a separate comparison of the idle remark against “Break the shield!”, 9 of the 24 variants qualified for early playback. The rest waited for the full check. A mistaken early release can still cause brief overlap before the full check catches a match. [Timed dialogue tests](../tools/test_timed_dialogue.py) cover that handoff and fallback.

#### Measuring a gameplay session

Use **Download log** before Clear or restart. Under **VOICE MATCHING**, find **Qwen-Realtime** and start with the `speech detected` row. Its `wait_ms` measures how long an eligible line waited for playback approval, including the watcher's polling interval. Compare `path=preview` with `path=full` and check the sample counts. A fast preview on a few lines can coexist with a long wait on most of them. The summary also reports the median, nearest-rank 95th percentile and maximum. With fewer than 20 samples the 95th percentile is the maximum.

The download keeps the latest 1,000 timed subtitles since launch or Clear, grouped by the engine selected for each line. The detail rows run oldest first. Match `id` to a shot number when present, or use the timestamp with the decision log. A pending read can gain more measurements on a later download. Skips have no playback wait. A line that started and later yielded keeps its start measurements.

| Field | What the milliseconds measure |
|---|---|
| `confirmed_ms`, `queued_ms`, `ready_ms` | From first sight to confirmation, queue entry and first playable audio respectively. With `predicted=True`, audio can arrive before confirmation. `pcm=True` identifies streamed Qwen Realtime samples. |
| `queue_ms` | Time the line was both queued and ready while earlier lines held the player. `ahead` counts those lines at entry. |
| `wait_ms` | Additional wait once audio is ready and the line is first in the queue. `held=True` means the reader observed the voice gate actively holding ready audio. A quiet line can still wait one polling interval. |
| `output_ms`, `play_ms` | From approval to player startup, and from first sight to that same startup. Hardware and headphone latency are outside this measurement. |
| `preview_ms`, `full_ms`, `checks` | Duration of the short check and the first full check, plus the number of completed full checks. These can overlap synthesis, queueing and playback. Adding them to `wait_ms` double counts time. |
| `match_ms` | From first sight to the matching transcript, even if an earlier line is still playing. |

For a played line, `play_ms` is approximately `max(queued_ms, ready_ms) + queue_ms + wait_ms + output_ms` after rounding. The speech summary includes preview, full and timeout starts. Quiet, always-read and unavailable-recognizer starts appear separately. The timing section retains no recordings or transcripts.

### Player-advanced dialogue

**Long sessions.** Silero processes 32 ms chunks. In one recorded Star Rail session, a processed voice scored 0.00 after minutes of music. Two staggered instances now reset every eight seconds. Once warm, the one with the longer history answers with four to eight seconds of context. The two failing lines scored 0.90 and 0.99 in the comparison. A 16-second reset period left the first at 0.59. [Bounded VAD tests](../tools/test_bounded_vad.py) cover the history window.

**Does the game usually voice this character?** The normal gate accepts one decisive spike, two strong chunks or about a quarter second of moderate speech. At least three voiced observations and a voiced share of 75% or more across the last eight observations enable a more sensitive check. Each line HoyoVoice reads counts against that share. A new speaker gets the benefit of the doubt when the evidence is ambiguous.

While the reader starts paused, Kokoro renders a short phrase silently to pay the first-use cost before the scene. The phrase never enters playback, recordings or statistics. An immediate resume can still encounter a cold engine.

For most speakers, Kokoro prepares the line while the gate listens. A usually voiced speaker or already decisive game speech lets synthesis wait for the verdict. The preliminary check only schedules work. It ignores audio before the line appeared and keeps the ordinary render if audio is still warming up. The same detector makes the final decision and the dashboard counts avoided renders under `synth saved`.

The normal listening window extends 200 ms past stabilization. When a new dialogue render takes longer, the reader checks for speech again before playback. The late watcher picks up from that check, including the opening of the line. A typed continuation keeps its own decision while it waits for an earlier sentence to finish. A later character's voice could otherwise silence it. If the watcher interrupts that earlier sentence for voiceover, it cancels the waiting continuation too.

**Processed voices.** Dialogue often rises in the stereo center relative to the sides. A burst needs supporting evidence such as faint speech, a voiced track record or a known exception. An unqualified center burst let engine rumble suppress four silent NPC lines in a train scene.

The built-in `model_deaf` entries for Paimon and Sparxie let center energy decide when the speech model misses them. The decisive threshold drops from 8 to 6 dB above the sides when the scene has had voice acting in the past ten minutes. Four readings of one voiced line measured 7.1, 6.4, 6.7 and 9.8 dB. Only the last cleared 8 dB. Using the lower threshold throughout an entirely silent quest would risk skipping the only reading.

**While speaking.** A watcher checks for late voiceover every 50 ms, even during a slow OCR call. Reading-panel chunks synthesize on a background thread. If a sentence has already played and the next segment is a continuation, a center-channel effect alone cannot silence the rest. The speech detector and mid-play interruption still apply.

| Control | Effect on dialogue |
|---|---|
| `settings.gate_prior` entry of `"voiced"` | Accept weaker evidence from the first line. |
| `"unvoiced"` | Require stronger evidence before interrupting playback. The initial check can still skip the line. |
| `"model_deaf"` | Allow stereo evidence to stand in for a speech score for a processed voice. |
| **muted** or **always** in Casting | Skip that character's dialogue, or bypass voiceover checks and late interruption for that character. These switches are mutually exclusive. |
| `settings.late_yield` set to `false` | Disable mid-play interruption globally. The initial check still runs. |

## Optional text matching

`settings.textmap` defaults to empty paths. HoyoVoice includes no dialogue database. Store source text and its index outside the checkout. If you have a permitted local file for the patch you play, the matcher accepts a JSON object of IDs to strings, an array of strings or plain text with one entry per line. Set paths separately for `hsr` and `genshin`. A single string applies to the profile active at startup. Set `settings.player_name` to resolve `{NICKNAME}` placeholders.

**What gets matched.** The reader checks dialogue, choice options, chat messages and reading-panel rows. It normalizes markup, considers both forms of gendered text and omits unresolved substitutions. It indexes each eligible first sentence separately. While a line is still typing, this lets the reader repair just the sentence already visible. In a measured case, the partial scored 0.53–0.65 against its own full line but 0.76–0.82 against an unrelated line of similar length. Widening the length range alone picked the wrong sentence.

**When the original stays.** A normalized read shorter than 12 characters stays as recognized. A candidate needs a score of at least 0.90 and a lead of at least 0.05 over the best different entry. Losing a likely name mid-sentence can veto a match. With `wordfreq` available, common words are protected too. On a 315,000-line map, 23 of 30 examined word-changing replacements were wrong before these checks. One was wrong afterward.

**Index cost.** The first lookup starts a background index for just that game. Reads continue with ordinary OCR until it is ready. In measurements with Star Rail 4.5.0 and Genshin 7.0.0, indexing first sentences brought the totals to 448,000 and 549,000 usable lines. Cold builds took 10.4 and 15.2 seconds, with about 0.76 and 0.71 GB resident respectively. Subsequent runs can load `.<filename>.hvcache` beside the file. A changed modification time, size, nickname or index setting triggers a rebuild. Keep the generated cache private on that machine. It contains the indexed text. The cache uses JSON records. Older caches rebuild automatically on first use. Replay leaves this file alone.

From the repository root, use the project's Python interpreter for these examples. Replace `python` with `.venv/bin/python` on Mac or `.\.venv\Scripts\python.exe` on Windows. Substitute your local path, profile and player name.

```sh
python tools/textmap.py "../private/lines.json" --game hsr --nickname "Pell"
```

The checker scores against the local session's captured OCR blocks. A matching file scored most lines above 0.95 in testing. A stale one scored just one of 200 lines where the matching file scored 132. Parsing successfully tells you little about coverage.

## Pronunciations

The spoken form is separate from the recognized line. `settings.text_fixes` corrects a transcription before the reader uses it. `settings.pronunciations` changes what Kokoro hears while the log, casting and repeat checks keep the original spelling. The downloaded log adds `↳ synth heard:` for changed lines.

Run from the repository root with `.venv/bin/python` on Mac or `.\.venv\Scripts\python.exe` on Windows in place of `python`. Stop HoyoVoice before any command that writes `voices.json`.

| Command | What it does |
|---|---|
| `python tools/pronounce_names.py --check "Paimon met Xiao and Qiqi."` | Show what this machine's current spellings do to the sample. |
| `python tools/pronounce_names.py --offline` | Audit the bundled names and terms without fetching rosters. With the phonemizer installed, compare both readings. |
| `python tools/pronounce_names.py --write` | Fetch rosters and merge the shipped spellings, exact-case list and documented genders. Matching shipped values win. The character's chosen voice stays put. |
| `python tools/pronounce_names.py --write --offline` | Merge the bundled corrections and NPC hints without fetching rosters. |
| `python tools/pronounce_names.py --write --custom-words` | Also add roster names to the OCR vocabulary. This requires the roster fetch. |
| `python tools/textmap_words.py "../private/lines.json" --names-only` | On a machine with Misaki and eSpeak installed, list possible pronunciation problems from a local text file. Use `--class split` to focus on differences between engines. Check candidates by ear. |

Most replacements ignore case. Put names that double as everyday words in `settings.pronunciations_exact`. The entry for `Gaming` then leaves “the gaming table” alone. Matching the game spelling exactly also helps distinguish a pronunciation problem from OCR damage.

### Delivery and voice design

- **Interjections and stammers.** `Shh` once came out as individual letters and `W-what` began with “double-you.” The spoken form uses `shush` and `Wuh-what`. The stammer repair checks the following word, leaving `X-ray` and `T-shirt` intact.
- **Sentences.** A long utterance beginning with `Huh!?` hissed into the next word. Changing punctuation and the name respelling made no audible difference. Synthesizing each sentence separately fixed the opening. The player aims for an 80 ms gap between sentences and waits for the output device to finish each clip.
- **Starting a confirmed line.** With a built-in voice, the reader can play the first complete sentence while the others render. One 817 ms opening ran out of audio during a busy timing run. Requiring at least a second of trimmed opening audio covered all 60 eligible lines in two replays of 263 samples. This checks the length of audio already prepared. Shorter openings, custom voices, announced names, sound effects and typed continuations stay in a single buffer.
- **Checking timing.** In a downloaded log, `[dialogue stream]` gives the time from text confirmation to the player call and the duration already buffered. A second message flags a subsequent clip over 100 ms late. These times exclude speaker output latency. The whole line shares one voice, pace, Repeat entry and voiceover check. Stop or a late interruption cancels pending audio. Recordings keep each clip's actual start and any early stop.
- **Stage directions.** Map the inside of `*cough*` to an audio path in `settings.sound_effects`, a phrase to speak, or `""` for silence. Unmapped directions are read as words. Audio files are converted to the speech format and spliced in place.
- **Pace.** The sentiment adjustment uses the original line before respelling, with a multiplier bounded between 0.90 and 1.12. It multiplies the cast speed and the design's speed. This is why the same voice can deliver a quiet line at a different pace from an exclamation.
- **Blending.** Kokoro represents a voice with a style tensor. Relative weights are normalized to sum to one. A 3:1 blend and a 75:25 blend give the same result. The saved tensor lives in `voices_custom/` and its controls and source references live in `voices.json`. Only the synthesized pieces receive the design's processing. See [auditions](../README.md#designing-and-auditioning-voices) and [moving recipes](../README.md#moving-a-cast-between-machines).
- **Verification.** The pack reader validates the tensor and uses a restricted reader for PyTorch files. The engine must then produce audible speech. Shape checks alone cannot tell whether another model's data will speak. [Pack tests](../tools/test_voicepack.py) cover malformed files and the restricted reader.

### Genshin HUD announcements

With any automatic HUD or inventory announcement enabled in Genshin, at most two cropped
or reused frames can pass before the next full OCR request. Otherwise a
stationary dialogue box could hide an interaction changing elsewhere on
screen. This can increase OCR work. Only new, full reads count toward the
two sightings needed for an announcement. The reader checks the text again
after synthesis and gives dialogue and game voiceover priority. HUD events
use the narrator and leave casting, story deduplication and Repeat alone.

The Quest and Gadget inventory tabs show the selected item in a detail card.
The tab, card type, title, capacity label and Leave hint must agree. An
article can leave the card visible behind it, so Return or a centered article
heading rules the card out. The reader waits 0.5 seconds for names and 0.85
seconds for descriptions, with two matching body reads. It tracks both by
item name because adjacent items can share their description. Only the
visible rows are read, once per selection.

## Settings reference

The [example configuration](../voices.example.json) supplies initial values. Stop the app before editing `voices.json`. The dashboard updates live settings itself. The keys below are under `settings` unless marked as top-level.

| Key | Purpose |
|---|---|
| `characters`, `defaults` (top-level) | Voice IDs and per-character speeds, plus the narrator, female and male defaults. [Casting example](../README.md#casting--voicesjson) |
| `always_voiced`, `always_read` (top-level) | Muted and always-read names. Keep these lists disjoint. |
| `custom_voices` (top-level) | Installed voice metadata, sources, processing and pool choices. Manage these in [Library](../README.md#importing-voice-packs). |
| `accessibility` | [Accessibility controls](../README.md#optional-accessibility-controls). All flags default off. `enabled` gates `speaker_names`, `number_choices`, `tracked_objectives`, `interaction_prompts`, `highlighted_items`, `item_descriptions`, `read_screen`, `repeat`, `stop`, `status` and `shortcuts`. Shortcuts also require `shortcut_read_screen`, `shortcut_pause`, `shortcut_repeat` or `shortcut_stop` for each action. |
| `game` | `auto`, `hsr` or `genshin`. |
| `video_device`, `audio_device`, `output_device` | Device names selected in the dashboard. An empty output follows the system default. |
| `dashboard_bind`, `recordings_dir` | Local dashboard address and the folder for captures. The dashboard defaults to loopback with no authentication. |
| `choice_speaker`, `overlay_speaker` | Override the name used for spoken player options or floating host bubbles. |
| `genders` | Auto-casting hints keyed by character, with `female` or `male` values. Does not recast existing entries. |
| `gate_prior`, `late_yield` | Per-speaker hints and global late voiceover control. See [voiceover detection](#detecting-game-voiceover). |
| `ocr_engine` | Windows only. `auto` benchmarks RapidOCR. `rapid` and `windows` pin a reader. `HOYOVOICE_OCR_ENGINE` takes precedence. |
| `change_gate`, `change_gate_frac` | Reuse unchanged OCR blocks. A smaller fraction than the default `0.01` triggers fresh reads more readily. |
| `anchors`, `anchor_roi` | Learn and match screen markers, then limit OCR to a matching region. Both default on. Disable only `anchor_roi` to compare full frames while keeping marker detection. |
| `custom_words`, `text_fixes` | Vocabulary hints and explicit transcription replacements. |
| `textmap`, `player_name` | Optional local text files and the nickname to substitute. Empty paths disable matching. |
| `pronunciations`, `pronunciations_exact` | Spoken spellings and the subset requiring exact capitalization. |
| `sound_effects` | Map a stage direction to a recording, replacement words or silence. |

## Project layout

All paths are relative to the repository root.

| Path | Responsibility |
|---|---|
| [`live.py`](../live.py) | Capture loop, stabilization, casting, voiceover decisions, synthesis, recordings and playback |
| [`tools/dialogue_render.py`](../tools/dialogue_render.py) | Hands completed sentences from the synthesizer to the player in order |
| [`hv_platform/`](../hv_platform/) | Backend contracts in `base.py` and implementations for Mac, Windows and replay |
| [`tools/ocrd.swift`](../tools/ocrd.swift), [`tools/ocrd_win.py`](../tools/ocrd_win.py) | Apple Vision and Windows OCR daemons using the same line protocol |
| [`tools/classify.py`](../tools/classify.py), [`tools/profiles/`](../tools/profiles/) | Shared classification entry point and game-specific layout rules |
| [`tools/change_gate.py`](../tools/change_gate.py), [`tools/anchors.py`](../tools/anchors.py) | Reuse stable reads and find regions to read |
| [`tools/ocr_bench.py`](../tools/ocr_bench.py), [`tools/sweep_frames.py`](../tools/sweep_frames.py) | Measure stability, accuracy and latency, or extract OCR blocks from recordings |
| [`tools/textmap.py`](../tools/textmap.py), [`tools/textmap_words.py`](../tools/textmap_words.py) | Match text, check local coverage and find pronunciation candidates |
| [`tools/timed_dialogue.py`](../tools/timed_dialogue.py) | Local English word matching for Genshin combat, field, Cryo Dragon and comms lines |
| [`tools/vad.py`](../tools/vad.py) | Silero VAD through ONNX Runtime |
| [`tools/pronounce_names.py`](../tools/pronounce_names.py) | Spoken forms, roster updates and pronunciation audits |
| [`tools/webui.py`](../tools/webui.py) | Flask dashboard, built-in voice catalog and build identifier |
| [`tools/cast_list.py`](../tools/cast_list.py), [`tools/casting_filter.py`](../tools/casting_filter.py) | Cast export, validation and conflict resolution, plus nameplate filtering |
| [`tools/voice_studio.py`](../tools/voice_studio.py), [`tools/studio/`](../tools/studio/) | Studio endpoints, designer, comparison player and library |
| [`tools/voice_design.py`](../tools/voice_design.py), [`tools/voicepack.py`](../tools/voicepack.py) | Shared processing, pack validation, blending and installation |
| [`tools/replay.py`](../tools/replay.py) | Run a recording through the reader with simulated synthesis and playback |
| [`setup.sh`](../setup.sh), [`setup.ps1`](../setup.ps1) | Install platform dependencies and initialize local state |
| [`hoyovoice.sh`](../hoyovoice.sh), [`hoyovoice.py`](../hoyovoice.py) | Launch, inspect and stop HoyoVoice |
| [`plans/`](../plans/) | Platform checks, experiments, release and review guidance |

A different TTS engine needs a platform implementation. `Tts.synth(text, voice, speed)` returns mono float32 audio at 24 kHz. `register_voice` and `forget_voice` manage installed packs. `voice_style` supplies source tensors for blending and previews. See the [backend contract](../hv_platform/base.py) and compare the [Mac](../hv_platform/darwin.py) and [Windows](../hv_platform/win32.py) implementations.

## Testing a change

After setup, run the plain Python tests from the repository root. No capture device or pytest installation is needed.

**macOS**

```sh
(
  for t in tools/test_*.py; do
    .venv/bin/python "$t" || exit 1
  done
)
```

**Windows PowerShell**

Skip the macOS launcher test, which invokes `zsh`. The other scripts run directly with the project interpreter.

```powershell
$tests = Get-ChildItem .\tools\test_*.py -Exclude test_hoyovoice_wrapper.py
foreach ($test in $tests) {
    & .\.venv\Scripts\python.exe $test.FullName
    if ($LASTEXITCODE -ne 0) { throw "Test failed $($test.Name)" }
}
```

For changes to timing, repeat detection or voiceover decisions, [replay the same clip](../README.md#debugging-a-session) before and after. Compare the decisions around the failing line. Use **Test on HoyoVoice** for a listening check because replay simulates synthesis.

For OCR changes, collect the same frames for both runs and compare `stability`, `accuracy` or `policy` using `python tools/ocr_bench.py --help`. Keep local frame collections under the ignored `bench/` directory. Check the [pre-merge guide](../plans/PRE-MERGE.md) for the platform-specific checks.
