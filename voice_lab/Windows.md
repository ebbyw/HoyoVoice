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

Qwen has a separate environment under `.voice-lab\rtx`. The installer checks CUDA, downloads a pinned model revision and runs a five-line benchmark. No paid API, FlashAttention build or separate language model is needed. The benchmark fails visibly if Qwen can't generate speech.

Open **.voice-lab → benchmark** in Explorer. Play the same numbered WAVs from Kokoro and Qwen. Files are level matched. Rerun with `.\Qwen.cmd benchmark` while the reader is stopped. Each run replaces the previous benchmark WAVs and `timings.json`.

- **Playable** measures the first generated sentence if it contains at least a second of audio. Otherwise it measures the full line. The reader also trims padding, checks for game speech and handles interruptions. These times exclude those steps, OCR, playback and warmup.
- **Full** measures the entire line with the cache cleared. **RTF** is time to generate divided by audio duration. Less than 1 means faster than real time. Pauses can still occur when a long second sentence takes longer to generate than the first takes to play.
- Repeat the benchmark with the game running to see how GPU contention changes both numbers.

## Live test

Finish any recording and stop the existing reader before switching. Connect the usual game feed and run `.\Qwen.cmd start`. Open the [dashboard](http://127.0.0.1:8470/), wait for the Qwen status under **Test TTS**, select a voice and press **Speak**. Choose video, audio and speaker output, then **Resume**. The latest Qwen status shows the preset and the last sentence's render time. A cache hit can be nearly instant. Watch for late starts and pauses, especially after short opening sentences.

- Qwen handles normal dialogue, comms, Test TTS and spoken replays. Menus, choices, automatic page reads, screen reading and the voice designer stay on Kokoro. A worker failure switches the session back to Kokoro. Check `live.log` and restart to retry.
- The dashboard shows the Qwen preset alongside the saved voice ID. Several IDs can share a preset. For example, Heart maps to Serena, Sarah to Vivian, Michael to Aiden and Onyx to Ryan. Saved Kokoro speed, pitch and effects only apply to Kokoro. Custom packs keep Kokoro unless explicitly mapped.
- To override the mapping while stopped, add e.g. `"qwen_voices": {"af_bella": "Serena", "cu_my_pack": "Vivian"}` **inside** the existing `settings` object in your local `voices.json`. Substitute your own IDs. Available presets are Serena, Ryan, Aiden, Vivian, Dylan, Eric, Ono_Anna, Sohee and Uncle_Fu.
- A lightweight rule uses punctuation, warnings and sentiment for direction. It can misread subtext. The more detailed Mac lab director and manual scene notes are separate. Generated speech may mispronounce or omit words.
- The worker stays loaded and caches up to 32 sentence, voice and direction combinations in memory. It uses local pipes and runs offline. The reader's normal log and recording settings still apply.

Run `.\Qwen.cmd stop` to stop. Start the normal reader again with `.\.venv\Scripts\python.exe hoyovoice.py start` to use only Kokoro. There is no persistent engine switch. A second start command leaves an already-running reader alone.

For CUDA errors, check `nvidia-smi`, update the driver and free GPU memory before repeating setup. If setup reports a missing reader package or Kokoro model, run `powershell -ExecutionPolicy Bypass -File .\setup.ps1` and retry. Keep recordings, logs and personal casting files out of Git.
