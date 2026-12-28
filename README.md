# HoyoVoice

**Hear the silent lines in Genshin Impact and Honkai: Star Rail.** HoyoVoice watches an HDMI capture feed, listens for game voiceover and reads unvoiced English dialogue aloud in each character's assigned synthetic voice. You can design those voices, compare them on the same line and keep a cast across sessions.

Capture, text recognition and speech run locally on Apple Silicon Macs and Windows 10/11. No cloud service or API key is needed during play. HoyoVoice never modifies the game, touches its files or sends it input.

> Fan-made accessibility tool. HoyoVoice is independent of HoYoverse/miHoYo. The games and their text, art and marks belong to their respective owners. See the [disclaimer](#disclaimer) and [NOTICE](NOTICE).

[Try without a capture card](#accessibility-preview) · [Quick start](#quick-start) · [Update an installation](#updating-an-existing-installation) · [Design a voice](#designing-and-auditioning-voices) · [Move a cast](#moving-a-cast-between-machines) · [Supported screens](#what-it-recognizes) · [Troubleshooting](#troubleshooting)

## Accessibility preview

**You can try the reader without a game, capture card or installation.**
From the repository’s **Code** menu, choose **Download ZIP** and extract the whole folder. In the extracted
`preview` folder open **index.html** in your browser. On Windows you can
also open **HoyoVoice.cmd** and press **1**. If HoyoVoice is
already running, follow **Accessibility → Try the accessibility preview**.
A running reader keeps capturing separately.

1. Press Tab to **Test sound**, then Enter. The narrator asks if you can hear clearly. Sound plays on the browser’s output.
2. Choose **Start story**. Press Enter on **Next scene** when you're ready. The eight fictional scenes include dialogue, choices, two quest updates, nearby actions and an inventory card. The story follows one path. You don't need to select a reply.
3. Try **Pause**, **Resume** and **Stop speaking**. **Repeat last line** recalls dialogue or choices, even after **Read screen** reads the whole fictional screen. **Replay scene** also works for prompts and inventory.
4. Under **Preview settings**, change the speed, volume or announcements, then replay a scene. Enable automatic playback to hear the timing between scenes. Shortcuts are optional. Find the **Transcript** heading to read along with a screen reader.
5. To keep feedback, find **What worked for you?** and choose **Save notes as text** before reloading or closing the page. The file stays on your computer.

The preview plays local Kokoro clips rendered from synthetic OCR examples.
It never captures your desktop, uses a microphone, sends feedback or changes
the live settings. It can help you judge speech and controls. It cannot test
live recognition, capture latency or playing on one PC. The requirements
below are for the live reader.

## Try Qwen3-TTS on Windows RTX

Run `.\Qwen.cmd setup` once in PowerShell to install the optional GPU worker and generate five pairs of Kokoro and Qwen WAVs. Then start HoyoVoice normally. On Windows this branch detects Qwen in the current checkout and starts it for dialogue and **Test TTS**. If the reader was already running, finish any recording and restart it once after updating.

Open the [dashboard](http://127.0.0.1:8470/#enginePanel) and find **Dialogue engine** above **Analytics**. Wait for **Qwen Realtime ready** (or **Qwen3-TTS ready** with only the regular worker installed) or select **Kokoro** for this session. The log shows which voice spoke each line. For a two-character audition without the game, run `.\Qwen.cmd scene`. See the [Windows guide](voice_lab/Windows.md) for casting, timing and startup overrides.

To try **Qwen Realtime** on an existing RTX installation, stop the reader, run `.\Qwen.cmd realtime` once, then start the reader normally. **Qwen Realtime** is the default on this branch after a successful check. It streams one speaker’s dialogue across sentences and wrapped rows. **Predict dialogue** can prepare a line silently from an optional [local TextMap](docs/README.md#optional-text-matching). Turn it off in **Dialogue engine** to compare timing in game. See [Realtime setup and comparison](voice_lab/Windows.md#try-qwen-realtime).

For fast Genshin subtitles, try [Genshin combat mode](voice_lab/Windows.md#try-genshin-combat-mode) under **Qwen Realtime**. It detects the HP bar and prioritizes bottom-screen text automatically. The switch starts off each session.

The separate [Adaptive OCR](voice_lab/Windows.md#try-adaptive-ocr) switch scans in the background and targets up to 12 scans per second during dialogue. It starts off each session and uses the existing OCR engine.

## Optional voice comparison on Apple Silicon

[Voice Lab](voice_lab/README.md) auditions Kokoro, Qwen3-TTS and VoxCPM2 on the same dialogue with neutral, automatic or manual direction. It runs separately from the game reader. Open **SetupVoiceLab.command** to prepare the local models.

## What's new since v0.13.0

These changes are on `main`. See the [full comparison](https://github.com/ebbyw/HoyoVoice/compare/v0.13.0...main) and [changelog](CHANGELOG.md) for the individual changes.

- **[Voice designer & audition studio](#designing-and-auditioning-voices)** lets you blend up to eight voices, compare four takes on recent dialogue and save a voice for one role or for automatic casting.
- **[Casting](#adding-your-own-voice-actors)** recognizes titles and occupations. Use **always** to keep a character's lines from being skipped, or [transfer a cast](#moving-a-cast-between-machines) and resolve conflicts by character.
- In **[Star Rail](#what-it-recognizes)**, the reader now handles incoming message popups, Furbobocom clue threads, group chats and office scenes. Messages can finish playing under a reward popup.
- **[Screenshots and recordings](#recording-and-screenshots)** give you a full-size still with OCR data or a video with separate game and speech tracks. Windows tries hardware encoding first. [Replay](#debugging-a-session) supports ffmpeg 9.
- **[Windows OCR](docs/README.md#capture-and-ocr)** reads pale panels more clearly and separates joined words. On both platforms, a flickering nameplate no longer repeats a line. [Voice detection](docs/README.md#detecting-game-voiceover) stays responsive in long sessions and can interrupt a read while OCR is busy.

## Requirements

- **Game feed** — a device running either game with English text, a USB HDMI capture card that supplies video and stereo audio, and headphones or speakers. On PS5, disable HDCP under **Settings → System → HDMI** for capture. A Genki ShadowCast 3 was used for development.
- **Mac** — Apple Silicon, macOS 14 or later recommended, Homebrew, Xcode Command Line Tools (`xcode-select --install`) and Python 3.13 (`brew install python@3.13`).
- **Windows** — Windows 10/11 with winget. Setup installs missing Python and ffmpeg. It checks downloaded models again on reruns and repairs incomplete files. A GPU with DirectML support is strongly recommended for accurate, responsive OCR. See the [Windows checklist](plans/WINDOWS-TESTING.md).
- **Both** — Git for cloning and updates, internet access for installation and model downloads, and about 2 GB free for the environment and models. Allow extra space for recordings.

## Quick start

Connect the capture card to the game device over HDMI and to the computer over USB. Follow the directions for your platform. Windows setup and the Mac `--write --offline` step add the bundled pronunciation table to a new `voices.json` without fetching rosters.

### macOS

```sh
git clone https://github.com/ebbyw/HoyoVoice.git
cd HoyoVoice
./setup.sh
.venv/bin/python tools/pronounce_names.py --write --offline
./hoyovoice.sh start
```

Setup builds the Apple Vision reader and installs the audio tools. The first launch downloads the Kokoro speech model (about 360 MB).

### Windows

**Keyboard setup.** Open **HoyoVoice.cmd** in a clone or fully extracted
source ZIP. The menu accepts a single key without Enter. If your screen
reader missed the options as the console opened, press **H** to repeat them.

1. Press **1** for the [offline preview](#accessibility-preview). This is all you need to try the fictional scenes.
2. For the live reader, press **2**, then **Y**. Setup reports seven steps in the terminal. Allow several minutes for downloads. On failure, review the step number and message, correct the problem and retry. Setup reuses verified models and preserves existing settings.
3. Press **3** to start HoyoVoice and open the setup guide. Starting the live reader opens its configured capture inputs even while paused. If the browser doesn't open, use the address printed in the terminal.
4. Press **4** for status and recent log messages. Finish any recording before pressing **5** to stop. **Q** closes the menu only.

**PowerShell alternative.** For a new installation using Git, run

```powershell
git clone https://github.com/ebbyw/HoyoVoice.git
cd HoyoVoice
powershell -ExecutionPolicy Bypass -File .\setup.ps1
.\.venv\Scripts\python.exe hoyovoice.py guide
```

### First session

1. In the [setup guide](http://127.0.0.1:8470/setup), keep the reader paused. Choose **Speech output** and **Test and save output**. Listen for “Voice check, one two three.” The test uses the reader computer’s speakers. If Windows falls back to another output, the guide keeps your previous setting.
2. Pick video and audio for the same HDMI card and choose **Save and connect inputs**. Missing inputs stay unselected. If the signal is missing, reconnect the card, refresh the device list and try again. Receiving audio samples can include silence. Without a card, skip the inputs and try the preview.
3. Open [Accessibility](#optional-accessibility-controls), enable any announcements and controls you want, then **Save settings**. With NVDA, try **Announce reader status**. The guide also opens from **Setup guide** on the [dashboard](http://127.0.0.1:8470/).
4. On the dashboard, use **Test TTS → Speak** for a custom line. To compare voices, try the [studio](http://127.0.0.1:8470/voices) under Test TTS. Both work while paused.
5. When the card is ready, choose **Resume**. To change inputs later use **Capture devices → Apply**. On Windows, **Speaks to** selects the reader’s output. You can skip directly to the inputs or Test TTS using the first two Tab stops.

Use `./hoyovoice.sh stop` on Mac or `.\.venv\Scripts\python.exe hoyovoice.py stop` on Windows when done. Both launchers also accept `start`, `guide`, `status`, `log` and `restart`.

### Updating an existing installation

1. Finish any recording, stop HoyoVoice and run `git pull --ff-only` from the project folder on each computer using `main`.
2. For this update, rerun `./setup.sh` on Mac or `powershell -ExecutionPolicy Bypass -File .\setup.ps1` on Windows to install faster-whisper and cache its small.en English model (about 460 MB). Your existing `voices.json` and `voices_custom/` stay local.
3. For pronunciation and roster updates, run the command below on **each** machine while stopped. It fetches community rosters and merges the bundled corrections. The shipped spellings win on matching keys. Back up `voices.json` first if you have edited those entries. Append `--offline` to skip the roster fetch.
4. Start HoyoVoice again and reload the dashboard.

| Platform | Merge pronunciation and roster updates |
|---|---|
| macOS | `.venv/bin/python tools/pronounce_names.py --write` |
| Windows | `.\.venv\Scripts\python.exe tools\pronounce_names.py --write` |

Setup copies the [starter file](voices.example.json) only when `voices.json` is missing. Pulling new code leaves your existing settings in place. The [pronunciation guide](docs/README.md#pronunciations) covers checking a line and updating offline.

## The dashboard

![Paused dashboard with a sample cast, recording controls, the link to the voice studio and a log of spoken and skipped lines](docs/dashboard.png)

*Example session with fictional speakers and lines. Pause stops reading and hides the preview. The capture devices and any recording keep running. Stop HoyoVoice to turn capture off.*

| To… | Use… |
|---|---|
| Switch inputs or headphones | Pick the devices and click **Apply**. Windows output changes apply to the next line. **System default** follows Windows. macOS uses the system output. |
| See why a line was quiet | Check **Log** for the action, speaker and voice. Hover a camera icon for the captured frame or use **↻** to hear a replayable line. |
| Read a scene again | **Clear log** empties the log and recent-line history. Advance or re-enter the scene to present the line again. **Hide log** just collapses the log. |
| Understand performance | **ocr saved** counts skipped OCR calls, **roi crops** counts regional reads, **snapped** counts text matches and **synth saved** counts voice renders avoided on voiced lines. [Metric details](docs/README.md#reading-the-dashboard) |
| Keep evidence | Use **Screenshot** for one screen, **Record** for timing, or **Download log** for the decisions and environment. [Debugging a session](#debugging-a-session) |

The dashboard listens on the local computer by default. It has **no login**. Only change `settings.dashboard_bind` on a trusted network. Everyone who can reach the dashboard can resume the reader, view the feed, download logs, recordings and shots, import voices and change settings. Keep it off the public internet.

### Optional accessibility controls

Open **Accessibility** on the dashboard. Everything starts off. Check
**Enable accessibility features**, choose the features you want and select
**Save settings**. Turning the master switch off keeps your choices for later.
**Reset accessibility settings** clears just these preferences.

- **Dialogue** can say a speaker’s name once before a line HoyoVoice reads, or
  number choices from top to bottom. A number tells you the order on screen. It cannot tell
  you which option is highlighted or select it for you.
- **Read tracked objectives** announces the active Genshin objective when it
  changes, including the quest title if visible. Walking closer to the marker
  won’t repeat the objective.
- **Read interaction prompts** announces a visible Genshin action or NPC
  name. Move away and back to hear it again. This works with the English
  controller layout when the Chat hint is visible and one or two prompts
  appear to the right of center. Larger stacks and brief prompts can be missed.
- **Read highlighted items** announces the selected item’s name on Genshin’s
  Quest and Gadget inventory tabs. Pause on an item for at least half a second.
- **Read item descriptions** reads the visible description after the selection
  settles, even if names are off. Moving to another item interrupts the old
  reading. Both switches use the detail panel, so a grid without a clear
  selection stays quiet. Use **Read screen** on other tabs.
- **Read screen** adds a button at the top of the Accessibility page. Resume
  the reader and press it on a stationary screen. The narrator reads the
  visible English text once, including menu labels and potentially private
  notifications. Press again for a fresh reading. OCR can miss words or mix
  columns. Automatic dialogue reading waits until narration finishes, so
  enable **Stop speaking** too if you want to interrupt a long page.
- **Repeat last line** repeats the last story reading or choice list, even
  if the log shortened it. During an article, Repeat restarts the current
  passage and keeps newly scrolled text queued. A manual screen reading
  leaves that history intact. **Stop speaking** cancels the current reading
  and queued speech.
- **Keyboard shortcuts** work while the Accessibility page has focus. Enable
  each binding separately, along with its playback button where applicable.
  Use Alt+Shift+D to read the screen, Alt+Shift+P to pause or resume,
  Alt+Shift+R to repeat and Alt+Shift+S to stop. On Mac, use Option for Alt.
- **Announce reader status** lets a screen reader report changes such as
  paused, ready or lost capture on either page. On the dashboard, press Tab
  to reach links that skip directly to capture devices or Test TTS.

The Genshin announcements wait for a gap in dialogue and game speech.
They need two matching OCR reads. If a prompt vanishes while waiting, the
reader drops it. If auto-detection hasn’t switched games yet, select **Genshin
Impact** under **game**.

Read screen does not save a screenshot or add the recognized text to the
log. If you are recording, the video and narration still go into the recording.

## Adding your own voice actors

In **Casting**, search for a speaker (`zhl` finds Zhongli). Change the dropdown to hear their last line in the new voice. Use **Add character** with the exact nameplate spelling to cast someone in advance. **Remove** (✕) removes a mistaken entry.

- **(auto)** marks a voice chosen for a new speaker. The reader checks known names first, then titles and roles such as *Aunt*, *Mr.*, *Old Man* or *Fisherman*, then the name ending. *Fisherman Akira* now gets the role cue before the final *a*. *Captain* alone gives no cue.
- **muted** silences automatic dialogue, chat and choice readings for that character. Manual auditions and replays still work. **always** reads their dialogue even over game speech and prevents the voiceover detector from cutting it short. Use it for silent characters whose music or ambience fools the detector. Each box clears the other. Leave both clear for normal detection.
- **narrator**, **female** and **male** are pinned defaults. The narrator handles text with no speaker. Auto-casting treats the other two as already in use while there are unused voices to choose from. Changing either plays a test line. Existing characters keep their assignments.

## Designing and auditioning voices

Open **Voice designer & audition studio** under **Test TTS**, or visit [the studio](http://127.0.0.1:8470/voices) while HoyoVoice runs. Pausing is a good time to experiment because new previews and live dialogue share the local speech engine.

![General in the designer with the original take and Velvet, Spark and Gravel ready to compare on one line](docs/voice-studio.png)

1. **Start with a voice.** Choose **Natural** for one plain source, or try Matriarch, General, Scholar, Merchant, Imp, Oracle, Veteran or Automaton. **+ Blend voice** mixes up to eight sources. General uses three parts Onyx to one part Lewis, a 75/25 mix.
2. **Listen to one change at a time.** Choose a sample, type up to 240 characters or pick from the last 12 replayable lines. **Play original** plays the raw blend. **Preview design** plays it with your controls. **Reset controls** keeps the blend.
3. **Compare takes.** **Keep current** stores a snapshot in one of four slots. **Generate 3 variations** replaces the comparison with your current design in A and Velvet, Spark and Gravel in B–D. Click **Play all**, then switch from **Dialogue** to **Quiet** and play the same takes again. Replays use recent renders cached in this tab.
4. **Load the winner** into the designer. Give it a name, leave **Manual only** selected for a single role and click **Save voice**. HoyoVoice tests it with a real synthesis before adding it to the menus. Reusing a name creates a numbered copy. Unsaved takes disappear on reload.
5. **Cast it** from the dashboard. To let new speakers use the voice automatically, choose **Female pool** or **Male pool** when saving or later in **Library**. Unused opt-in voices go first, then unused built-ins. Once the pool is full, the least-used voice gets the next role.

| Control | What to listen for |
|---|---|
| Pitch and Formants | Pitch moves the note. Formants change the apparent size of the speaker. Both use semitones. Try raising only Formants for a smaller voice that keeps the same pitch. |
| Speed | Multiplies the character's pace and the delivery adjustment for the line. Try a long sentence as well as a greeting. |
| Tone, Resonance and Grit | Tone moves from warm to bright, Resonance adjusts the midrange and Grit adds roughness. |
| Effect and Effect mix | Ethereal adds a double, Mechanical a metallic ring and Phantom a pulsing reflection. Raise the mix gradually and check whether consonants stay clear. |

**Playback.** Studio previews play in the browser you are using, even on another computer. They stay out of the recording, decision log and live timing statistics. To check the output the game reader uses, choose **Library → Test on HoyoVoice** or **Test TTS** on the dashboard.

**Editing a saved voice.** **Load** uses the saved blend, so you can keep working after a source is removed. **Remix** reopens the original weights while the sources are available. Each source supplies its raw voice. One set of controls shapes the blend, so effects do not stack. Recorded stage directions and sentence gaps pass through unchanged.

## Moving a cast between machines

Move the voices first and the cast last. If you only use the 53 built-in voices, export the cast and start at step 2.

| What you need | What to take with you |
|---|---|
| An imported voice | The original [Kokoro pack](#importing-voice-packs). Install the same voice under the same ID on the destination. |
| A design | **Library → Recipe ↓** saves a JSON file with the design name, controls, source IDs and weights. It contains no voice files. |
| A cast | **Casting → Export cast** downloads `hoyovoice-cast.json` with every assignment, speed, auto label, muted and always choices, and all three defaults, even when search filters the table. |

1. On the destination, install any custom sources, then use **Library → Open recipe…**, preview and **Save voice** for each design. If a design depends on another design, save the source first. Match the IDs on both computers. For example, *General* becomes `cu_general`, while a second copy becomes `cu_general2`.
2. Export the destination's current cast as a backup. Select **Merge** to keep local-only characters and checkbox choices, or **Replace all** to remove them. Click **Import cast…**, select the source cast file and confirm.
3. If **Resolve cast conflicts** opens, pick **Keep local** or **Use file** for each differing default or character. A character's voice, speed, auto label and checkboxes move together. **Apply import** saves the result. **Cancel** leaves the whole cast alone, including new names. With no conflicts, confirming the import applies it immediately.

![The import review keeps the local narrator and Captain Arden while taking Aunt Mira's voice and speed from the file](docs/cast-conflicts.png)

Only the voices you choose to import need to be installed. A missing ID or invalid file leaves the cast unchanged. Cast files can be up to 2 MiB, with speeds from 0.5 to 2. If the conflicts change while you review them, the dashboard asks you to review again.

Devices, pronunciations, recording paths and auto-casting pool preferences stay local. Opt designs into a pool separately on each machine.

### Importing voice packs

The **Add voice file** form in **Library** accepts Kokoro-82M packs in `.pt`, `.pth`, `.safetensors`, `.npy`, `.npz` and `.bin`. The designer works with synthetic voices and cannot clone a speaker from a recording.

1. Use only a file you trust and have permission to use. Pick the file, optionally give it a name and set **Key** for a multi-voice pack. You can upload from any connected dashboard browser. Only a browser on the HoyoVoice computer can leave the picker empty and supply a local path.
2. Click **Add & verify**. HoyoVoice checks the voice data, synthesizes a test line and checks for audible output. A successful import plays the line on the HoyoVoice computer. A failed verification rolls back the install.
3. Use the new voice in **Casting** or the designer. The installed copy lives in `voices_custom/`. A matching name gets a numeric suffix even if you restored an older cast that omits the file. Removing it with **×** resets defaults that used it and returns affected characters to automatic casting on their next line.

The catalog includes American and British English voices, plus voices from Spanish, French, Hindi, Italian, Japanese, Portuguese and Mandarin. All use English pronunciation rules. Audition a few lines for clarity before assigning a role. The catalog omits `af_nicole` because it fails in the packaged model.

## Games

**Auto-detect** starts on Honkai: Star Rail and switches after repeated visual cues unique to the other game. The dashboard shows the active profile beside **game**. Select **Genshin Impact** or **Honkai: Star Rail** there to lock it. In Genshin, casting Paimon and your Traveler early helps on screens where an unknown name needs a visible story prompt to be trusted.

## What it recognizes

| Screen | What you hear |
|---|---|
| Dialogue | The speaker's cast voice when the game leaves the line silent. |
| Story choices with one or two options | The player's voice after the preceding line, when there is a gap in speech. Two options have a pause between them. The defaults are `Traveler` and `Trailblazer`. |
| Three or more options | The player's voice, with a pause between options. The list has to be on screen when it is read, and leaving it stops the read. The reader rejects a list without a speaker, such as map destinations. |
| Full-screen narration, lore cards and loading tips | The narrator reads the text. System screens and the startup health warning stay silent. |
| Genshin articles and archive books | The narrator reads the title and new rows as you scroll. Return stops playback. A 60-page play from the archive was read end to end through the article reader. |
| Genshin Quest and Gadget inventory | Optional [item names and descriptions](#optional-accessibility-controls) from the selected card. Both start off. |
| Genshin field tutorials | The narrator reads the centered instructions below the illustration once while the Confirm prompt is visible. |
| Genshin note cards | The narrator reads the centered line under a clue card pinned over the notebook, once, while the Continue prompt is visible. The notebook behind the card stays silent. |
| Genshin character trials | The guide title and text on each page, including new rows revealed by scrolling. |
| Genshin dialogue over open play | A companion while you walk or a boss mid-fight, in the speaker's cast voice. Someone new is cast on their first line. A speaker the game shows as `???` is read by the narrator. |
| Genshin comms over the HUD | The sender's cast voice from the left-hand nameplate. |
| Star Rail Quick Read and info panels | New text in reading order. Back stops the book reader. |
| Star Rail story chats and group messages | Each message in its sender's voice, with system notices read by the narrator. |
| Star Rail phone Messages and incoming popups | Messages as they arrive, including your reply once it appears as a sent bubble. Contact lists, delivery notices and unsent reply buttons stay quiet. A reward overlay lets queued messages finish. |
| Star Rail Furbobocom | Clue Investigation threads, group-chat popups and results, narrator-read clue clippings, player choices and office dialogue with corner nameplates. Press Affairs and Furbo List cards stay quiet. |
| Floating host bubbles | The character selected by `settings.overlay_speaker`. |
| Ordinary menus, boards and HUD labels | Ignored by default. [Accessibility](#optional-accessibility-controls) offers on-demand reading and optional Genshin objectives and interaction prompts. |

## How it stays out of the way

HoyoVoice samples the feed at six frames per second. It reuses a stable screen read, waits for text to settle and can start a complete sentence while the rest types out. While a line stays on screen, the reader checks for small OCR changes so a flickering nameplate or a misread letter won't restart the line.

Kokoro warms up silently during the initial pause. For a confirmed line with several sentences, the reader can play the first sentence while Kokoro prepares the rest. It needs at least a second of opening audio ready and can start as soon as the voiceover checks clear.

**Genshin combat, field and comms subtitles** play in order, even if the next line appears mid-sentence. This works with Kokoro and Qwen. Combat mode speeds up recognition and is optional. Stop or Pause clears the backlog.

For these timed lines, HoyoVoice checks the words in the game audio against the subtitle visible at the time. Short calls require an exact match after ignoring case and punctuation. For longer lines, four or more matching opening words can be enough. A [short preview](docs/README.md#timed-genshin-subtitles) lets clearly unrelated idle speech pass sooner. Ambiguous openings wait for the full check. If recognition misses the words, the game uses a different spoken language, or the model is unavailable, you may hear both voices. Audio stays local.

For player-advanced dialogue, the voice activity detector (VAD) listens to stereo game audio before the reader speaks. It learns which speakers the game usually voices, holds back synthesis for them and stops playback if voiceover starts late. Once the reader starts a line, a sound effect in the center of the stereo mix can no longer silence the remaining sentences on its own.

The [technical guide](docs/README.md) explains how the reader makes these decisions, what the dashboard counts and which measurements led to the current thresholds.

## Casting — `voices.json`

Use the dashboard for live casting, devices, game selection and the recording folder. For other settings, **stop HoyoVoice before editing** `voices.json`. The running app holds a copy and writes it back on cast changes.

This example shows the structure. Merge the entries you want into your existing file so you keep your cast, saved designs and pronunciation table.

```json
{
  "characters": {
    "Aunt Mira": {"voice": "af_bella", "speed": 1.05},
    "Captain Arden": {"voice": "am_fenrir", "speed": 0.95}
  },
  "defaults": {"female": "af_nova", "male": "am_michael", "narrator": "bm_george"},
  "always_voiced": ["Clockwork Herald"],
  "always_read": ["Captain Arden"],
  "settings": {
    "game": "auto",
    "recordings_dir": "~/Videos",
    "choice_speaker": "Traveler",
    "overlay_speaker": "Aunt Mira",
    "text_fixes": {"lason": "Iason"},
    "pronunciations": {"Wishpower": "Wish power"},
    "sound_effects": {"cough": "sounds/cough.wav", "sigh": "Ahem."}
  }
}
```

`speed` is a multiplier with `1.0` as normal. `always_voiced` stores the **muted** names, and `always_read` stores the **always** names. Leave `choice_speaker` at `null` for the game-specific player name. `text_fixes` corrects an OCR mistake. `pronunciations` changes only what gets spoken. A sound file path is relative to the project folder.

See [all shipped defaults](voices.example.json) and the [settings reference](docs/README.md#settings-reference) for device names, OCR, text matching, stage directions and voiceover detection.

## Recording and screenshots

On the HoyoVoice computer, choose a dedicated folder under the preview and click **Set folder**. The starter configuration uses `~/Videos`. The dashboard lists and serves files matching HoyoVoice’s screenshot and recording names. Keep other media in a different folder.

- **Screenshot** copies the current full-size frame to `shot_<time>.jpg`. If OCR data is available, a matching `.json` file in the folder holds the active game and latest text blocks. Use this pair for a missed panel or a misread name.
- **Record** starts a video. Click **Stop recording** and wait for **Finishing recording…** to clear before quitting or starting another take. On failure, keep all raw MKV segments and the matching folder under `captures/rec_clips/` for recovery. The session log gives both locations. Use video for repeats, interruptions and missed voiceover.

When HoyoVoice speaks, the MP4 has three synchronized audio tracks. Choose one in a player such as VLC.

| Track | What it contains |
|---|---|
| `mix` (default) | Game audio with reads boosted by 8 dB and trimmed where playback was interrupted. |
| `game` | Just the capture. Listen here to tell whether the game voiced a line. |
| `tts` | Just HoyoVoice, with silence between reads so the timing matches the video. |

A recording with no reads has **only the game track**. macOS records H.264 through VideoToolbox. Windows probes NVIDIA, Intel and AMD H.264 encoders on the first recording and falls back to `libx264` if none works or the selected encoder fails to start. Look for `[recording] encoder:` in the log.

## Debugging a session

1. **Download log** before clearing the log or restarting. It includes the build, environment, analytics, cast, decisions and console output. For timed Genshin dialogue, [VOICE MATCHING](docs/README.md#measuring-a-gameplay-session) separates the wait for game speech from synthesis, queued lines and output startup. Look for `↳ synth heard:` to see how a name or stammer was pronounced.
2. For a screen problem, save a [screenshot](#recording-and-screenshots). For events with a camera icon, the log's shot number also points to `captures/shots/<id>.jpg` and, when available, `captures/shots/<id>.json`. Copy these while the session is fresh. The app rotates old shots and reuses IDs.
3. For a timing problem, note the timestamp and replay a short section of the recording. Replace `recording.mp4` with your own path. The examples start 68 seconds in and run for 30 seconds.

**macOS**

```sh
.venv/bin/python tools/replay.py "recording.mp4" --start 68 --duration 30 --game genshin
```

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe tools\replay.py "recording.mp4" --start 68 --duration 30 --game hsr
```

Both commands accept `--game hsr` or `--game genshin`. Omit the flag to use the configured profile, which defaults to automatic detection. Replay uses the real OCR, screen detection, stabilization, repeat checks and audio decisions. It simulates capture, synthesis and playback in temporary state. Add `--voices voices.json` to seed it with a copy of your settings and cast.

Replay runs in real time and waits another 12 seconds for the last lines to finish. A `capture stalled` message just before `[replay complete]` can appear during that wait. The clip runs once.

Replay selects `game` when available and reports which track it used. On older, mixed-only recordings, the original HoyoVoice reads can sound like game speech to the detector.

**Issues are public.** Start with the build, timestamp, expected behavior and a short redacted log excerpt. Check paths, device names, cast names, private chats and player IDs in both the image and its OCR file. Crop or replace identifying details before posting. Share only material you have permission to share. Keep raw recordings, casts, text indexes and voice files private.

## Troubleshooting

| Symptom | First check |
|---|---|
| Blank preview | Click **Resume**. If the screen stays black, check the video picker, PS5 HDCP and whether another capture app has the card open. Reconnect the card if missing. |
| Speech in the studio but none in the game | Try **Test TTS → Speak**. Check the Windows **speaks to** output and `[audio] output` in the console, or the Mac system output. A missing Windows device falls back to the system default. |
| Game speech is audible but **vad** stays near zero | Select the capture card's audio input. Check for stereo output from the console. A surround setup can put dialogue in a center channel missing from the card's stereo feed. On PS5 try Linear PCM and 2.0 channels. |
| One character talks over the game or goes silent | Check **muted** and **always** in [Casting](#adding-your-own-voice-actors). A log entry with `always-read` indicates the voiceover check was bypassed. |
| Windows OCR is slow or drops spaces | Look for `rec model: rec_en.onnx` and `engine: rapid (directml, …)`. Auto mode may choose the native Windows reader if RapidOCR fails or runs too slowly. Rerun setup and check the [Windows OCR tests](plans/WINDOWS-TESTING.md#4-ocr-bake-off). |
| A line gets stuck, repeats or starts half-typed | Save a short recording and check **ocr saved**. Compare with the [change gate](docs/README.md#capture-and-ocr) disabled to narrow down the cause. |
| A pronunciation fix did not arrive after pulling | [Merge the updated spellings](#updating-an-existing-installation) on the computer doing the reading. Check `↳ synth heard:` in its log. |
| The dashboard will not load | Check `status` and `log` with your platform's launcher. Stop any other HoyoVoice checkout using port 8470 before restarting. |

## Project layout

[`live.py`](live.py) runs the reader. [`hv_platform/`](hv_platform/) handles platform devices and synthesis. [`tools/profiles/`](tools/profiles/) holds the game layouts. [`tools/webui.py`](tools/webui.py) serves the dashboard and [`tools/studio/`](tools/studio/) contains the designer. See the [full source map](docs/README.md#project-layout) for the OCR, speech and replay tools.

## Contributing / releases

Follow the [redaction guide](#debugging-a-session) before attaching evidence to an issue. For code changes, run the [hardware-free tests](docs/README.md#testing-a-change) and record the behavior and evidence under **Unreleased** in the [changelog](CHANGELOG.md). See the [pre-merge checklist](plans/PRE-MERGE.md) and [release process](plans/RELEASING.md).

## Disclaimer

HoyoVoice is a fan-made accessibility tool, unaffiliated with and unendorsed by HoYoverse/miHoYo. It observes an HDMI feed and plays audio on your computer. The current source tree includes character names, interface labels and short examples for recognition and testing. It contains no game recordings, voice packs or bundled dialogue database. The voices are synthetic and are not intended to imitate the games' official voice actors.

Imported packs stay on your machine in the Git-ignored `voices_custom/` directory. This project neither ships nor endorses them. Check that you have permission to use any voice you import.

## License

[MIT](LICENSE) © Wizard Bodega
