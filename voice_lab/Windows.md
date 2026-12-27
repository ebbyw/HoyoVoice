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

Qwen has a separate environment under `.voice-lab\rtx`. The installer checks CUDA, downloads a pinned model revision and runs a five-line benchmark. No paid API, FlashAttention build or separate language model is needed. The benchmark fails visibly if Qwen can't generate speech. When it passes, setup saves `HOYOVOICE_DIALOGUE=qwen` for your Windows user. Later `hoyovoice.py start` commands from a new PowerShell window then use Qwen for dialogue. See [Switching back to Kokoro](#switching-back-to-kokoro) to turn that off.

Open **.voice-lab → benchmark** in Explorer. Play the same numbered WAVs from Kokoro and Qwen. Files are level matched. Rerun with `.\Qwen.cmd benchmark` while the reader is stopped. Each run replaces the previous benchmark WAVs and `timings.json`.

- **Playable** measures the first generated sentence if it contains at least a second of audio. Otherwise it measures the full line. The reader also trims padding, checks for game speech and handles interruptions. These times exclude those steps, OCR, playback and warmup.
- **Full** measures the entire line with the cache cleared. **RTF** is time to generate divided by audio duration. Less than 1 means faster than real time. Pauses can still occur when a long second sentence takes longer to generate than the first takes to play.
- Repeat the benchmark with the game running to see how GPU contention changes both numbers.

## Try a conversation without the game

With the live reader stopped, run `.\Qwen.cmd scene` and open `.voice-lab\benchmark\scene.wav`. The five lines use Ono_Anna and Vivian. Listen for Vivian to stay impressed on line four after the other speaker interrupts, then shift to concern on line five. The console shows each acting note. This uses a scripted clock and original lines, so no capture card or private recording is needed. Run it again for a different take.

## Live test

Finish any recording and stop the existing reader before switching. Connect the usual game feed and run `.\Qwen.cmd start`. It works in any window, including the one that ran setup. Open the [dashboard](http://127.0.0.1:8470/), wait for the Qwen status under **Test TTS**, select a voice and press **Speak**. Choose video, audio and speaker output, then **Resume**. The latest Qwen status shows the preset and the last sentence's render time. A cache hit can be nearly instant. Watch for late starts and pauses, especially after short opening sentences.

- Qwen handles normal dialogue, comms, Test TTS and spoken replays. Menus, choices, automatic page reads, screen reading and the voice designer stay on Kokoro. A worker failure switches the session back to Kokoro. Check `live.log` and restart to retry.
- The dashboard shows the Qwen preset alongside the saved voice ID. Each voice name is tagged with its own engine. A **Casting** entry such as `Serena (qw) · af_heart (ko)` means Qwen's Serena speaks that character's dialogue and Kokoro's `af_heart` reads everything else. A voice with only a `(ko)` name stays on Kokoro. The line log shows the voice that spoke each line, such as `Serena (qw)` or `af_heart (ko)`. Several IDs can share a preset. For example, Heart maps to Serena, Sarah to Vivian, Michael to Aiden and Onyx to Ryan. Saved Kokoro speed, pitch and effects only apply to Kokoro. Custom packs keep Kokoro unless explicitly mapped.
- To override the mapping while stopped, add e.g. `"qwen_voices": {"af_bella": "Serena", "cu_my_pack": "Vivian"}` **inside** the existing `settings` object in your local `voices.json`. Substitute your own IDs. Available presets are Serena, Ryan, Aiden, Vivian, Dylan, Eric, Ono_Anna, Sohee and Uncle_Fu. Use `"kokoro"` as the value to keep a voice on Kokoro for dialogue too, e.g. `"bm_george": "kokoro"` for a British stock voice that would otherwise map to a preset with a different accent. Its label then shows only the `(ko)` name.
- To try the scene's pairing in game, choose **Ono_Anna · af_sky** and **Vivian · af_sarah** for the two characters in **Casting**. Selecting a row also changes its saved Kokoro voice. Use a separate checkout if you want to keep your everyday casting untouched.
- Named dialogue gets a stable pace instruction. The last three named Qwen turns that started playback contribute only a character name, a cue and a timestamp. A clear sign of surprise or concern can color that character's next quiet line for up to 30 seconds. Questions and warnings take priority. An ellipsis alone no longer asks for a hesitant read.
- Pausing, clearing the log, switching games or detecting a loading screen clears the cue window. Skips, Test TTS and repeats never advance it. This is an English heuristic and can misread subtext. The Mac lab director and manual scene notes are separate. Generated speech may mispronounce or omit words.
- The worker stays loaded and caches up to 32 sentence, voice and direction combinations in memory. It uses local pipes and runs offline. The reader's normal log and recording settings still apply.

Run `.\Qwen.cmd stop` to stop. A second start command leaves an already-running reader alone.

## Switching back to Kokoro

After a successful setup, `.\.venv\Scripts\python.exe hoyovoice.py start` from a new PowerShell window also uses Qwen. The saved setting belongs to your Windows user, so it applies to every checkout of this branch. Checkouts of `main` ignore it.

To use only Kokoro again, stop the reader, remove the setting and open a new PowerShell window before the next start.

```powershell
[Environment]::SetEnvironmentVariable("HOYOVOICE_DIALOGUE", $null, "User")
```

For a single Kokoro session that keeps the setting, run `$env:HOYOVOICE_DIALOGUE = ""` in the current window before starting the reader. Running `.\Qwen.cmd setup` again turns Qwen back on.

For CUDA errors, check `nvidia-smi`, update the driver and free GPU memory before repeating setup. If setup reports a missing reader package or Kokoro model, run `powershell -ExecutionPolicy Bypass -File .\setup.ps1` and retry. Keep recordings, logs and personal casting files out of Git.
