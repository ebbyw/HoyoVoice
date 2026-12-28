# Windows first-run testing checklist

## Status

For ordinary installation, start with the [Windows quick start](../README.md#windows).
Use this checklist to isolate a device, recognition or playback problem.

On real hardware, sessions since July 2026 have exercised DirectShow video,
48 kHz stereo WASAPI capture, OCR, both game profiles, casting, Kokoro
playback, output switching and recording. Synthesis took roughly 0.9–1.1
seconds in those runs.

**Use RapidOCR on DirectML** when available. The startup probe took
115–194 ms on the test machine. A busy dialogue frame averaged 554 ms,
or 321 ms with regional reads enabled. [Step 4](#4-ocr-bake-off) explains
how to compare the two readers. The built-in Windows engine is the fallback.
It struggled with the game font and supplies no confidence scores.

For an existing checkout, [pull the update and refresh setup](../README.md#updating-an-existing-installation)
on the Windows machine. Keep code fixes in Git. The cast, designs and device
choices stay local to that machine.

## Common symptoms

| Symptom | Cause |
|---|---|
| `setup.ps1` parse errors | PowerShell 5.1 read a BOM-less script as ANSI. A UTF-8 dash became a quote that ended a string. Keep the script ASCII-only. |
| ffmpeg "not found" after winget installed it | A terminal opened before installation can pass a stale PATH to subprocesses. The backend refreshes PATH from the registry. |
| Process dies on the first spoken line | cp1252 stdout can't encode `→`. UTF-8 is forced now. |
| PortAudio -9984 | WASAPI settings passed to a non-WASAPI device entry. |
| Flood of "The image is unrecognized" | Reading `live_frame.jpg` while ffmpeg rewrites it — **99/120 naive reads are torn**. Frames are read as validated bytes and decoded from memory. |
| VAD says 0.00 during real VO | The tail-reader fell behind under load and judged "now" using stale audio. The dashboard shows `LAG` and drops backlogs over one second. |
| Loading screens read as dialogue | The build/UID strip is one block in Vision, split (and underscore-less) in Windows OCR. Matched on the joined strip now. |
| Extra console windows | `DETACHED_PROCESS` + `CREATE_NO_WINDOW` are mutually exclusive. |
| A line takes tens of seconds to speak | The original detector found light subtitles on bright backgrounds in 12 of 37 frames. Background flattening raised that to 30 of 37. `MISS_TOLERANCE` also prevents a single miss from resetting the reader. Encoder load was ruled out because the recording captured 177 of 180 seconds. |
| Words fused together ("RinTohsaka", "fora") | RapidOCR's bundled model can omit English word boundaries. Setup downloads `models\rec_en.onnx`. Check for `[ocrd_win] rec model: rec_en.onnx` in the log. |
| The dashboard preview 500s | Opening `live_frame.jpg` during a rename can raise `PermissionError`. The server retries once and can return 503 until the next refresh. |
| A pronunciation fix "didn't land" after a pull | `voices.json` is gitignored and per-machine. Stop the app and run `.\.venv\Scripts\python.exe tools\pronounce_names.py --write`. |
| Speech comes out of the wrong speakers | Check `settings.output_device` and the device resolved in `[audio] output → …`. When a saved name no longer matches, the log lists available devices. |
| Dashboard won't load / app won't start | Another instance can hold port 8470. Check `python hoyovoice.py status`, the console log and Task Manager for the previous session before starting a second one. |

After setup, run the remaining checks from the project root in PowerShell. Stop
HoyoVoice and close other capture apps before steps 1–5. The capture tests
use their own files in `captures/` and need the device to be free.

## 0. Setup

```powershell
git clone https://github.com/ebbyw/HoyoVoice.git
cd HoyoVoice
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

Setup looks for a newly installed interpreter in the refreshed PATH and
standard Python 3.13 locations. Reopen the terminal and retry only if
step 1 still cannot find Python. Expect Silero VAD, Kokoro and its voices,
and the English recognition model and dictionary (`models\rec_en.onnx`
and `models\rec_en_dict.txt`). Look for `DirectML active: True` on a
GPU setup. The installer removes the CPU ONNX Runtime wheel before
installing DirectML because the packages share import paths. On a second
setup, confirm that the provider still loads. A missing native Windows OCR
wheel is optional. If the native engine cannot initialize, automatic selection
keeps a working RapidOCR engine even when the timing probe is slow.
Step 7 should seed bundled pronunciations on the first install and leave
existing casting, preferences and pronunciations untouched on a second run.

### Keyboard setup with NVDA (no game needed)

1. Before installing anything, open `HoyoVoice.cmd` in a clean extracted
   folder such as `HoyoVoice [1]`. Even if NVDA missed the opening lines,
   the prompt should say how to repeat them. Press H to hear the options
   again. Press 1. Run the
   [preview checks](ACCESSIBILITY.md#keyboard-and-screen-reader-checks)
   and verify no reader process starts. Q closes the menu.
2. In the menu, press 2, then N. Confirm cancellation. Press 2 again, then
   Y. Verify that NVDA can follow all seven step announcements and hear
   an error without the console disappearing. Press 3 when complete.
   Check for the browser opening and a spoken address if the browser fails.
3. With the card unplugged, test the default output, then headphones.
   The guide should never select the webcam or microphone for a missing
   card. Expect only the reader state on opening the guide or reconnecting
   to it. Tab to Refresh device list to hear the device summary. Refresh
   and confirm that the result is announced. Reconnect the card and refresh.
   Choose both inputs deliberately. Reapply the same pair to test recovery.
4. Follow the link to Accessibility, save preferences, return to the guide
   and check the [dashboard walkthrough](ACCESSIBILITY.md#keyboard-and-screen-reader-checks).
   Finish recordings before stopping with 5. Use 4 to verify the reader
   stopped. Keep logs local unless redacted.

For a hardware-free regression check, run `python tools/test_setup_windows.py`.
The Windows run of `c5c9a8d` found that PowerShell 5.1 failed at step 5 in
a bracketed folder. It also replaced the test's mock checksum function
when loading the utility module. The test now uses the real `Get-FileHash`
on small local files. Only the temporary copy of setup uses their digests.
It covers both spaced and bracketed folders, retries after interrupted and
corrupt downloads, and verifies that a second install preserves the cast.
The revised checks passed on PowerShell 7 on macOS. Confirm on Windows
PowerShell 5.1 before release. Live winget installation and physical speaker
switching are separate from these tests.

## 1. Device enumeration

```powershell
@'
from hv_platform import get_backend
video, audio, output = get_backend().list_devices()
print('video:', video)
print('audio:', audio)
print('output:', output)
'@ | .\.venv\Scripts\python.exe -
```

- Find your capture card in the DirectShow video list and its input in the WASAPI audio list. The names can differ. Check the output list for your headset or speakers.
- If the video list is empty, check Windows camera privacy settings and close any other app using the card.
- If parsing misses devices, run `ffmpeg -f dshow -list_devices true -i dummy` and compare against `_list_dshow_video()` — ffmpeg's stderr format varies by version and the parser handles two known layouts.

## 2. Video capture alone

Leave a dialogue line on screen. When prompted, enter the DirectShow video name from step 1.

```powershell
$video = Read-Host 'Video input name'
@'
from pathlib import Path
import sys, time
from hv_platform import get_backend

capture = get_backend().create_video_capture(
    {'video': sys.argv[1]}, Path('captures/check_frame.jpg'), 6
)
try:
    capture.restart()
    time.sleep(5)
    print('alive:', capture.alive)
finally:
    capture.kill()
'@ | .\.venv\Scripts\python.exe - "$video"
```

- Expect `alive: True` and a new `captures/check_frame.jpg` showing the console feed. The capture samples at six frames per second. Keep that frame for step 4.
- If ffmpeg exits, check the card's modes with `ffmpeg -f dshow -list_options true -i video="$video"`. The backend requests 1920×1080 at 30 fps.

## 3. Audio capture alone

When prompted, enter the card's audio input name from step 1.

```powershell
$audio = Read-Host 'Audio input name'
@'
from pathlib import Path
import sys, time
from hv_platform import get_backend

capture = get_backend().create_audio_capture(
    {'audio': sys.argv[1]}, Path('captures/check_audio.pcm')
)
try:
    capture.restart()
    time.sleep(5)
    print('alive:', capture.alive)
finally:
    capture.kill()
'@ | .\.venv\Scripts\python.exe - "$audio"
ffplay -f s16le -ar 48000 -ch_layout stereo captures\check_audio.pcm
```

The audio stream should grow at 192,000 bytes per second once capture
starts (48 kHz stereo, signed 16-bit). Listen for missing dialogue,
crackles or gaps. The backend can convert a mono or non-48 kHz input.
A stereo feed with the dialogue already missing cannot be repaired by
resampling.

## 4. OCR bake-off

Compare both readers on the same frame from step 2. A fresh checkout has no
game screenshots. You can also substitute a full-size JPG from the dashboard's
[Screenshot button](../README.md#recording-and-screenshots).

```powershell
$frame = 'captures/check_frame.jpg'
$previous = $env:HOYOVOICE_OCR_ENGINE
try {
    foreach ($engine in 'rapid', 'windows') {
        $env:HOYOVOICE_OCR_ENGINE = $engine
        $frame | .\.venv\Scripts\python.exe tools\ocrd_win.py
    }
} finally {
    $env:HOYOVOICE_OCR_ENGINE = $previous
}
```

- Compare the speaker, spaces and line endings against the frame. `null` means the image could not be read. `[]` means it was readable but no text was detected.
- For a replayable OCR test, use `.\.venv\Scripts\python.exe tools\ocr_bench.py --help`. The benchmark uses the Windows backend and reports per-frame timing.
- RapidOCR detects light subtitles on a flattened image and recognizes crops from the clean frame. Try a pale message panel too. Full-frame pale panels use the original for detection. The default detector long-edge limit is 1280 pixels. Older engine versions can fall back to a combined call.
- **RapidOCR** should report `[ocrd_win] rec model: rec_en.onnx`. The English model reduced joined words from 333 to 144 over 81 shots. `HOYOVOICE_REC_MODEL` and `HOYOVOICE_REC_KEYS` override the model and dictionary. Without the pair, the bundled model can merge words.
- **Windows.Media.Ocr** returns no confidence. The adapter supplies 1.0, so `MIN_CONF` in `tools/profiles/base.py` cannot filter weak HUD text.
- For sustained performance, watch **ocr avg** (`ocr_avg_ms` in a downloaded log). The startup probe uses simpler frames. A session averaging over 600 ms per actual OCR call can lag noticeably. **ocr saved** should increase on static dialogue.
- The gray-input trial applies on the combined recognition path. A session using separate detection and recognition can skip that message.
- `auto` uses the startup probe to choose an engine. A failed RapidOCR load or a probe slower than 1,200 ms can select `windows`. Check the startup log for `engine: rapid (directml, …)` under normal use. Forcing `rapid` bypasses the speed check.

## 5. TTS + playback

```powershell
@'
import time
import soundfile as sf
from hv_platform import get_backend

backend = get_backend()
tts = backend.create_tts()
player = backend.create_player()
start = time.monotonic()
audio = tts.synth('Wait for the second bell before we cross the river.',
                  'af_nova', 1.0)
print('synthesis seconds:', round(time.monotonic() - start, 3))
path = 'tts_out/win_test.wav'
sf.write(path, audio, 24000)
player.play(path, audio)
time.sleep(1)
print('playing:', player.playing)
print('interrupted:', player.stop())
'@ | .\.venv\Scripts\python.exe -
```

- The test prints the synthesis time for ten words. The expected CPU range is 0.5–1.5 seconds.
- `p.stop()` must cut audio near-instantly (this is the late-VO yield path).

## 6. Full app

```powershell
python hoyovoice.py start
python hoyovoice.py log
```

1. Open the [dashboard](http://127.0.0.1:8470/) while paused. Pick the capture inputs and an output, then **Apply**. **Test TTS → Speak** should use that output.
2. Open the [voice designer](../README.md#designing-and-auditioning-voices). Try **General**, compare **Play original** with **Preview design**, then **Generate 3 variations → Play all**. Change the sample and replay the set. Previews play in the browser. The **Library → Test on HoyoVoice** check uses the configured output.
3. For a [cast transfer](../README.md#moving-a-cast-between-machines), install the custom sources, open each recipe and save the design before importing the cast. Export a local backup first. On a conflicting import, **Cancel** should leave the whole list unchanged.
4. Click **Resume**. Confirm the preview updates and the VAD meter shows audio activity. On an unvoiced quest, expect speech about one to two seconds after the line settles. Verify voiced skips and late interruptions. A **muted** character should stay quiet and **always** should keep reading through game voiceover. Check that the two choices clear each other.
5. Switch output devices. The next line should use the new output. Reconnecting the capture card should recover the feed within about ten seconds.
6. Try the recording checks below, then run `python hoyovoice.py stop` and verify that the session's capture processes exit.

## 7. Recording

- Use **Screenshot** while reading a stable panel. Check the configured folder for `shot_<time>.jpg` and, if OCR blocks are available, the matching JSON with `game` and `blocks`.
- Record about 30 seconds with a few reads. Stop the recording and wait for the MP4. Check **mix** (default, reads boosted 8 dB), **game** (capture alone) and **tts** (reads alone, aligned to the video). A clip without reads should have only **game**. [Replay](../README.md#debugging-a-session) should report the game track.
- If the raw MKV is truncated, check `finalize()`. On Windows it asks ffmpeg to close the recording by writing `q` to its input.
- Check the log for `[recording] encoder:`. The first recording tries `h264_nvenc`, `h264_qsv` and `h264_amf` in that order. Each probe encodes eight 1080p frames in `yuv420p`. A thumbnail probe once passed on a GPU that rejected the actual recording.
- If no probe succeeds, or the selected encoder exits in the first 1.5 seconds, expect a CPU fallback to `libx264`. The preview and spoken dialogue should continue. An encoder failure on 2026-10-30 stopped both, because the recording and live JPEGs shared an ffmpeg process. Hardware encoding freed about one CPU core on the test box.

## Known open items

- Automatic DirectML selection for TTS remains out of scope. CPU synthesis
  met the timing target in the measured sessions.
- Same-PC window capture (no capture card) — future idea, separate backend.
- Windows OCR remains noisier than Apple Vision even with the English
  model. For the optional TextMap mitigation, see [PRE-MERGE.md](PRE-MERGE.md) §6 ("Known, and deliberately
  not fixed").
- **Open bug: book-page rows misread as `hum`/`Ium` on Windows.** Best
  lead (2026-08-13): RapidOCR's per-row angle classifier on DirectML was
  caught reading a static row upside-down (`golden glow of "friendship."`
  → `ajuspuerd. do Mons uapios`, conf 0.6) — the same one-row-garbage
  class. cls is now disabled on every engine call the installed rapidocr
  supports (an engine too old for the `use_cls` keyword keeps it, and
  the daemon logs so — `rapidocr-onnxruntime` is unpinned, so a stale
  venv can be that engine); confirm the bug stays gone across the next
  few book sessions before closing this item.
- `Player.playing` still reads sounddevice's module-level stream
  (`sd.get_stream().active`), and `play()` still goes through `sd.play` — now
  with an explicit `device=` for the output picker, and with a
  sample-count deadline that only consults the module-level stream past
  the clip's expected end, which is why this has stayed a suspect rather
  than a bug. If playback ever overlaps or stutters, this is still the
  first suspect; the fix is an explicit `OutputStream` the player owns.

## Resolved on this box — kept for the numbers

- **`anchor_roi` Windows `ocr_ms` gate — passed 2026-08-13** (09:56
  session): `ocr_avg_ms` 321 with 530 crops against the ~554 dialogue
  baseline — ~42% off, in the predicted band — anchors self-calibrated at
  `auto=1.00`, zero lost frames. `anchor_roi` defaults ON since;
  `false` in settings restores full frames.
- **2-D gray trial — verified 2026-08-13** (same session,
  hoyovoice-20260813-095613.log): `gray input verified identical on 3
  frames — dropping the RGB stack copy`, on DirectML with `rec_en.onnx`.
  The combined path reruns the comparison each session. If an upgrade
  changes the result, the reader keeps the RGB copy and logs that choice.
