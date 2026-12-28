# HoyoVoice Lab

Compare English dialogue on an Apple Silicon Mac. This optional studio has its own Python environment and works without a capture card, a running game or a paid API. The lab keeps its own cast. Once setup installs Qwen, the live reader defaults to Qwen Realtime on its next launch. Use `HOYOVOICE_DIALOGUE=kokoro` to keep Kokoro at startup.

## Start

1. Install [uv](https://docs.astral.sh/uv/) if needed. Leave at least 12 GB free for setup. The first run downloads Python 3.12, the audio packages and four models. Give downloads time to finish.
2. Open **SetupVoiceLab.command** in the project root. With Xcode Command Line Tools installed, this builds **HoyoVoice Lab.app** locally. Open the app to launch the studio in your browser. The waveform in the menu bar reopens or quits it.
3. Alternatively open **VoiceLab.command** for combined setup and launch. Leave its window open and press Control+C to quit. Run only one launcher at a time.

The studio uses [127.0.0.1:8471](http://127.0.0.1:8471/). The first run renders an original example. Warmup can take several seconds. Subsequent comparisons reuse the loaded models. If the port is busy, stop the previous instance. If a download failed, run setup again. Locally cached files are reused.

## Compare a performance

Choose a scene, change the words and select an actor. **Edit cast** saves the character's personality and Kokoro and Qwen voices in this browser. VoxCPM2 generates a synthetic reference once per character and reuses it on this installation. The three engines use different voices. Judge how they act the line as well as how they sound.

- **Neutral** sends no performance instructions.
- **Auto** uses the personality, current line and the context you type. Short rules handle explicit warnings and some clear scene cues. Otherwise a small local Qwen3 model selects one of twelve delivery notes. The selected source is shown in the studio. Invalid predictions fall back to neutral. The director can misinterpret subtext.
- **Manual** lets you write your own direction. For example, try “Quietly furious, trying hard to stay polite.” Compare against Neutral on the same voice.

Select **Render all three** and then **Play all**, or play and seek each track separately. Try Trust and Betrayal with the same character to compare two readings of one sentence. Reopen a saved scene with **Recent takes**. The most recent 12 comparisons stay on disk, including text, directions and audio. Download individual WAVs before older takes expire. A failed engine leaves the successful tracks playable.

The app passes the same dialogue to every model. Kokoro uses HoyoVoice's Mac synthesizer at normal speed without the live reader's text substitutions, speed adjustments or voice effects. The two expressive models receive the acting note separately. Generative speech can mispronounce, skip or add words. Timing is wall time for a complete local render. Initial setup and reference creation are shown separately. The tracks are level matched, mono PCM16 at each model's native rate.

## Local data and portability

All models, packages, generated references, takes and logs live in the ignored `.voice-lab/` folder. Browser profiles use local storage. Keep this folder private. Move a WAV separately if you need the same reference on another machine. The loopback server has no user accounts. Setup contacts the package registries and Hugging Face. Both launchers put the model hub in offline mode during auditions.

The browser interface, director and take manager are independent of MLX. Inference uses [Kokoro](https://huggingface.co/prince-canuma/Kokoro-82M), [Qwen3-TTS CustomVoice](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit), [VoxCPM2](https://huggingface.co/mlx-community/VoxCPM2-8bit) and [Qwen3](https://huggingface.co/mlx-community/Qwen3-1.7B-4bit). Weights and third-party packages retain their respective licenses and are downloaded separately. The one exception is `kokoro_voices.npz`, a 215 KB file of voice prints in this folder. It holds one speaker vector per stock Kokoro voice, made with the speaker encoder of [Qwen3-TTS Base](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit), so that Qwen can speak in those voices. Rebuild it with `.voice-lab/venv/bin/python -m voice_lab.voiceprints`, which downloads that model (about 2.9 GB) on first use.

The three-engine studio is for Apple Silicon. Run **BenchmarkVoices.command** after setup for a separate, repeatable comparison of Kokoro and Qwen on five short lines. Paired WAVs and timings go to `.voice-lab/benchmark`. The [Windows RTX prototype](Windows.md) runs the same benchmark and offers Qwen in the live reader. It uses PyTorch in its own environment.

With both the Mac reader and Voice Lab installed, open **Dialogue engine** above **Analytics** in the [reader dashboard](http://127.0.0.1:8470/#enginePanel). A normal start uses **Qwen Realtime** when the local Qwen model and lab environment are installed. To request Qwen explicitly, launch with `HOYOVOICE_DIALOGUE=qwen .venv/bin/python hoyovoice.py start`. Use `HOYOVOICE_DIALOGUE=kokoro` for a Kokoro launch. Wait for **Qwen Realtime ready**. [Predict dialogue](Windows.md#compare-live-prediction) uses an optional local TextMap during live reading. Paste several sentences into **Test TTS** and choose a mapped voice. The reader plays audio blocks from the Mac lab’s installed MLX model. For a direct offline check, run `.voice-lab/venv/bin/python -m voice_lab.check_realtime` with the reader stopped. The separate Voice Lab on port 8471 runs its own auditions.

Run offline tests from the project root with `.voice-lab/venv/bin/python -m unittest voice_lab.test_lab`. The tests use synthetic signals and do not exercise the MLX hardware. To verify model behavior, audition the output in the studio.
