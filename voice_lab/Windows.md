# Qwen3-TTS on Windows RTX

This branch has an optional English dialogue prototype. It uses the [Qwen3-TTS 1.7B CustomVoice model](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) with PyTorch CUDA. The Mac lab uses the 8-bit MLX conversion. Expect different timings and takes. This Windows path still needs testing on real RTX hardware.

## First listen

Use a current NVIDIA driver, 64-bit Windows and 64-bit Python 3.11–3.13. Allow roughly 15–20 GB free for package downloads, installation and the 4.5 GB model. Start with the game closed so you can check available GPU memory. The first listen needs no capture device.

For a clean checkout, open PowerShell and run

```powershell
git clone -b feature/voice-comparison-studio https://github.com/ebbyw/HoyoVoice.git HoyoVoice-Qwen
cd HoyoVoice-Qwen
.\Qwen.cmd setup
```

If you're already on the feature branch, run only the last command. If there is no reader environment, it first runs the usual [Windows setup](../setup.ps1), which can install Python and FFmpeg through winget. If Python was just installed, reopen PowerShell in this folder and rerun setup. Existing readers keep their own Python packages, Kokoro models and cast. Repair a partial reader installation with the normal setup before continuing.

Qwen has a separate environment under `.voice-lab\rtx`. The installer checks CUDA, downloads a pinned model revision and runs a five-line benchmark. No paid API, FlashAttention build or separate language model is needed. A successful benchmark saves `HOYOVOICE_DIALOGUE=qwen` for your Windows user. The reader also detects the worker and model files in this checkout, so earlier installs work without repeating setup or opening a new terminal. A checkout missing these files starts on Kokoro and shows the setup command.

Open **.voice-lab → benchmark** in Explorer. Play the same numbered WAVs from Kokoro and Qwen. Files are level matched. Rerun with `.\Qwen.cmd benchmark` while the reader is stopped. Each run replaces the previous benchmark WAVs and `timings.json`.

- **Playable** measures the first generated sentence if it contains at least a second of audio. Otherwise it measures the full line. The reader also trims padding, checks for game speech and handles interruptions. These times exclude those steps, OCR, playback and warmup.
- **Full** measures the entire line with the cache cleared. **RTF** is time to generate divided by audio duration. Less than 1 means faster than real time. Pauses can still occur when a long second sentence takes longer to generate than the first takes to play.
- Repeat the benchmark with the game running to see how GPU contention changes both numbers.

## Try a conversation without the game

With the live reader stopped, run `.\Qwen.cmd scene` and open `.voice-lab\benchmark\scene.wav`. The five lines use Ono_Anna and Vivian. Listen for Vivian to stay impressed on line four after the other speaker interrupts, then shift to concern on line five. The console shows each acting note. This uses a scripted clock and original lines, so no capture card or private recording is needed. Run it again for a different take.

## Voices

Qwen ships nine presets. The reader has 53 stock voices, so a preset alone cannot tell a cast apart. The reader therefore gives Qwen a copy of every stock voice. Each copy is a small voice print, made once from the Kokoro voice and stored in `voice_lab/kokoro_voices.npz`. The worker loads the prints next to the presets at startup. A character then keeps the voice you cast, spoken by Qwen with acting notes. No extra model or download is needed.

A voice that uses a preset instead gets a fixed shade, a small pitch and vocal-size change applied to the finished clip. This happens when you map a voice to a preset yourself, or when the worker could not load the prints. `live.log` then has a line starting `Voice prints not loaded`. A shade is a variation of its preset and does not sound like a new person. **Qwen Realtime** loads the same voice prints. It plays a preset plain, because its audio plays as it arrives and a shade needs the finished clip. To hear the shades, stop the live reader, run `.\Qwen.cmd shades` and open `.voice-lab\shades`. On a Mac, run `./BenchmarkVoices.command --shades`. There is one WAV per preset. Each plays the same take plain, low, light, dark, bright, deep, high and husky.

## Live test

Connect the usual game feed. Start HoyoVoice normally with `.\.venv\Scripts\python.exe hoyovoice.py start`. If you're updating a running copy, finish any recording and use `restart` once instead. The optional `.\Qwen.cmd start` shortcut still works.

1. Open the [reader dashboard](http://127.0.0.1:8470/#enginePanel) on the PC and look just below **Pause/Resume**, above **Analytics**. Refresh the page after an update.
2. Under **Dialogue engine**, wait for **Qwen Realtime ready** or **Qwen3-TTS ready** with only the regular worker installed. The reader silently generates a short sample before reporting success. Choose the speaker output and a voice marked `(qw)` under **Test TTS**, then press **Speak**. Check the newest log entry for the preset that spoke.
3. Select **Kokoro** or **Qwen3-TTS** between lines to compare the same text. The buttons affect this session and leave the saved cast intact. Choose video and audio inputs and press **Resume** when ready.

- Qwen handles mapped dialogue, comms, full-screen narration, lore cards, loading tips, floating host bubbles, reply prompts and choice lists, chat messages, automatic page reads, Test TTS and spoken replays. Narration, lore cards and loading tips use the Qwen voice of the narrator's saved voice. A host bubble uses that of `settings.overlay_speaker`, and a reply uses that of the player character's. A chat message uses that of its sender, and a page that of the narrator. With **Qwen Realtime** off, a card starts on its title while the rest renders. A title under one second long, such as a single word, is too short for that, and the whole card is rendered before its first word. Repeat plays a chat or page whole, so with **Qwen Realtime** off one over 200 characters repeats on Kokoro. Qwen reads a prompt with three or more options one option at a time, each rendered while the ones before it play, so the first word waits for one option. Menus, screen reading and designer previews use Kokoro. A worker failure activates Kokoro. Check the dashboard message and `live.log`, then select **Retry Qwen3-TTS**. A buffered line restarts in Kokoro. If the opening already streamed, the log shows both voices in order.
- Each voice name is tagged with its engine. A **Casting** entry such as `Bella (AF) (qw)` means Qwen speaks that character's dialogue in its copy of the saved voice, and Kokoro's `af_bella` reads everything else. An entry such as `Serena · low (qw) · af_bella (ko)` means Qwen uses a preset and a shade for that voice. A voice with only a `(ko)` name stays on Kokoro. The line log shows the voice that spoke each line, such as `af_bella (qw)`, `Serena · low (qw)` or `af_heart (ko)`. Saved Kokoro speed, pitch and effects only apply to Kokoro. Custom packs keep Kokoro unless explicitly mapped.
- To change the mapping, use the **Qwen voice** picker beside each voice in **Casting**. It appears while Qwen is the dialogue engine. **Auto** uses the voice's own Qwen copy, or a preset and shade when no voice print is loaded. A preset name picks that Qwen voice, plain. **Kokoro** keeps the voice on Kokoro for dialogue too. The choice belongs to the Kokoro voice, so it applies to every character cast to that voice, and it is saved in `voices.json`.
- To edit the same mapping by hand while stopped, add e.g. `"qwen_voices": {"af_bella": "Serena", "cu_my_pack": "Vivian"}` **inside** the existing `settings` object in your local `voices.json`. Substitute your own IDs. Available presets are Serena, Ryan, Aiden, Vivian, Dylan, Eric, Ono_Anna, Sohee and Uncle_Fu. A preset alone is plain. Add a shade after a space to choose one, e.g. `"af_bella": "Ryan deep"`. The picker does not offer shades. It shows one that is already saved. An entry with a misspelled preset or shade is ignored. Use `"kokoro"` as the value to keep a voice on Kokoro for dialogue too, e.g. `"bm_george": "kokoro"`. Its label then shows only the `(ko)` name.
- To try the scene's pairing in game, pick **Ono_Anna** for `af_sky` and **Vivian** for `af_sarah` in the **Qwen voice** picker, then choose those two voices for the characters in **Casting**. Changing a character's selection also changes its saved Kokoro voice.
- Named dialogue gets a stable pace instruction. The last three named Qwen turns that started playback contribute only a character name, a cue and a timestamp. A clear sign of surprise or concern can color that character's next quiet line for up to 30 seconds. Questions and warnings take priority. An ellipsis alone no longer asks for a hesitant read.
- Pausing, clearing the log, switching games or detecting a loading screen clears the cue window. Skips, Test TTS and repeats never advance it. This is an English heuristic and can misread subtext. The Mac lab director and manual scene notes are separate. Generated speech may mispronounce or omit words.
- The regular worker stays loaded and caches up to 32 sentence, voice and direction combinations in memory. It uses local pipes and runs offline. The reader's normal log and recording settings still apply.

Run `.\Qwen.cmd stop` to stop. A second start command leaves an already-running reader alone.

## Try Qwen Realtime

Already passed the Realtime check in this folder? Pull this branch and restart HoyoVoice normally. You can skip the installation commands below. A verified Realtime worker takes priority on startup. With only regular Qwen installed, the reader uses regular Qwen. With neither installed, it uses Kokoro.

For a first Realtime setup, start here if regular Qwen already works. Finish any recording and close the game for the first test. In the existing HoyoVoice folder, run these commands in PowerShell.

```powershell
git switch feature/voice-comparison-studio
git pull --ff-only
.\Qwen.cmd stop
.\Qwen.cmd realtime
.\Qwen.cmd start
```

Wait for **Qwen Realtime passed** before starting the reader. This one-time setup installs [faster-qwen3-tts](https://pypi.org/project/faster-qwen3-tts/0.5.4/) and its own CUDA PyTorch environment under `.voice-lab\rtx\realtime`. Allow several GB for packages. It reuses the existing CustomVoice weights and leaves regular Qwen intact. The check runs local inference after warmup, reports first block time, full generation time and audio duration, and writes `.voice-lab\benchmark\realtime.wav`. If setup fails, keep using regular Qwen and save the first error in PowerShell.

1. Open the [reader dashboard](http://127.0.0.1:8470/#enginePanel). In **Dialogue engine** above **Analytics**, check that **Qwen Realtime** is selected. Wait for **Qwen Realtime ready**. Refresh the page after updating if the checkbox is missing.
2. Under **Test TTS**, pick a voice marked **(qw)** and paste both rows below. Press **Speak** and look for **realtime** in the log. Compare again with the toggle off. Switching reloads the worker and restores your previous **Combine sentences** choice. A normal restart restores Realtime.
3. Try the scene with the game running. The first block time on the dashboard excludes OCR and the game voice check. In `live.log`, look for `[dialogue stream]` to see time from text confirmation to playback and `[Qwen Realtime]` to see whether the audio buffer ran dry. A long gap with zero buffer starvation can be a pause in the generated performance or a separate OCR extension. A positive number indicates playback caught up to generation.

> The harbor is quiet.
>
> Where did everyone go? Wait, I see them!

Realtime feeds one speaker’s dialogue to the model and plays the audio in order as it arrives. It gives the text two extra reads to settle at punctuation. Wrapped lines share the same voice and acting note. Dialogues over 480 characters after pronunciation adjustments are grouped into multiple takes on the same stream. Text that appears later can still trigger a separate continuation. Embedded sound effects keep their own boundaries. If synthesis fails before speech starts, the reader can use Kokoro. A failure after playback begins ends the take without repeating it in a different voice. Choose **Retry Qwen3-TTS** to return to the regular worker.

## Compare live prediction

**Predict dialogue** starts on under **Qwen Realtime**. It uses the existing optional [local TextMap](../docs/README.md#optional-text-matching) for the current game. The first load after this update rebuilds the local index in the background. Look for **TextMap ready** while observing a scene. With no map, dialogue continues through regular Realtime.

For a known character, a unique opening of at least four words and 18 normalized characters can start one silent take. The reader checks two matching observations of the complete text, including numbers and punctuation, then checks the speaker, voice, pronunciation and direction again. It listens for game voiceover during confirmation. Conflicting audio is discarded before playback. Only a played line contributes acting context. A stale map, ambiguous text or a different ending can cost the usual wait. If more text appears after playback has already started, the usual continuation rules still apply.

Compare similar live scenes with **Predict dialogue** on and off. **Test TTS** skips screen recognition and cannot test prediction. The dashboard shows prepared, played and discarded counts. Its last-line timing and the corresponding log entry measure from the first observation of the final text to the playback call. This excludes earlier capture, OCR and speaker hardware latency. A discarded take can also mean the game supplied its own voice.

## Try adaptive OCR

Start HoyoVoice normally, refresh [Dialogue engine](http://127.0.0.1:8470/#enginePanel) and turn on **Adaptive OCR** just above **Analytics**. This experiment starts off each session. It works with either voice engine and uses the existing OCR installation. Switching briefly restarts video capture. Finish recording and wait for finalization before switching.

The live frame feed runs at 12 fps while enabled. A background reader targets six scans per second, briefly doubling that rate when Genshin or Star Rail dialogue appears or changes. It takes the latest frame and keeps only one pending result while speech is busy. It can focus on the subtitle area between full-screen reads, with a full-screen retry if that layout disappears. Calibrated regions take priority. The reader still checks for game voices and waits for ordinary multi-sentence dialogue to finish typing.

For a boss fight, keep **Qwen Realtime**, **Predict dialogue** and **Genshin combat mode** on. Compare the same live scene with only **Adaptive OCR** changed. Count calls that start before the next subtitle, missed lines and any speech over the game. **Test TTS** bypasses OCR.

- **Target** shows the requested rate. The measured rate includes checks that reused unchanged text. Extra capture and recognition work can slow speech on a busy PC.
- **Region** and **Full** show median recognition time for each kind of scan. **Scan to reader** includes recognition and waiting for the reader, before speech synthesis.
- **Superseded** and **expired** count discarded observations, including repeats of the same subtitle. Neither is a count of missed lines.

If three consecutive OCR passes each take longer than 1.5 seconds, the reader switches back to standard OCR automatically. A single slow startup can still recover.

Turn off **Adaptive OCR** to return to standard capture and scanning. The separate combat switch still works.

## Try Genshin combat mode

Start HoyoVoice normally and open [Dialogue engine](http://127.0.0.1:8470/#enginePanel). With **Qwen Realtime** ready, turn on **Genshin combat mode** for this session. Leave **Predict dialogue** on to let Qwen prepare a short call silently on first sight. This works without a TextMap. A local map helps protect the first sentence of a longer line.

While the centered HP readout is visible, the reader can scan the bottom 32% between full reads. It returns to full reads if the HP bar disappears or a menu or choice is detected. An OCR worker without region support keeps scanning the full frame. No manual crop or extra install is needed.

Short, complete lines can start after two matching observations. The speaker must be in Casting, or the nameplate's gold must be visible above the line. The second case covers a boss met mid-fight and `???`, which the narrator reads. New calls wait for earlier calls to finish, even with combat mode off. Rerun the main setup script after updating to cache the English speech recognizer. Only matching game speech can silence a timed line. Stop or Pause clears the queue. If you hear premature starts during longer conversations, switch combat mode off.

Compare **Bottom OCR** and **Full OCR** for the median time of up to 30 recent reads per region. **Fast starts** counts accelerated playback starts, **single reads** counts eligible lines seen just once before changing or disappearing, and **voiced skips** counts calls withheld for game speech. A line missed by OCR entirely won't appear in these counts.

## Compare sentence delivery

With **Qwen3-TTS** selected and **Qwen Realtime** off, leave **Combine sentences** unchecked for the first take. Under **Test TTS**, choose a voice marked `(qw)` and try “The harbor is quiet. Where did everyone go?” Press **Speak**, then check **Combine sentences** and play the same line again. The **Log** action shows **split** or **combined** for eligible lines. In these two modes Test TTS plays fully rendered audio. Compare the same scene in game to check the timing of live playback.

The checkbox starts off each time the reader launches. When checked, Qwen reads a single character's short dialogue box as one take, including the punctuation. This can improve phrasing and avoid a wait between sentences, at the cost of a later first word. When the text is still appearing, the reader briefly waits for more of the line. A late extension can still arrive separately. Lines over 200 characters after pronunciation adjustments, sound effects and Kokoro voices keep their usual handling. The toggle leaves the cast and acting cues intact.

## Switching back to Kokoro

For a quick comparison, choose **Kokoro** in **Dialogue engine**. A normal restart selects Qwen again when installed. To start with Kokoro from the current PowerShell window, set `$env:HOYOVOICE_DIALOGUE = "kokoro"` before starting the reader.

To default to Kokoro for your Windows user across checkouts of this branch, run the following command and start the reader from a new PowerShell window.

```powershell
[Environment]::SetEnvironmentVariable("HOYOVOICE_DIALOGUE", "kokoro", "User")
```

To restore automatic detection, replace `"kokoro"` with `$null` in that command and open a new window. Running `.\Qwen.cmd setup` again also turns Qwen back on.

For CUDA errors, check `nvidia-smi`, update the driver and free GPU memory before repeating setup. If setup reports a missing reader package or Kokoro model, run `powershell -ExecutionPolicy Bypass -File .\setup.ps1` and retry. Keep recordings, logs and personal casting files out of Git.
