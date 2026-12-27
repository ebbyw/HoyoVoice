# Phase 5B — single-PC capture lab

Leave games closed. This lab uses synthetic text and sound. The
[Phase 5A hold](../../plans/SINGLE-PC-ASSESSMENT.md) remains in effect.

## Start on Windows 11 x64

Use the .NET 10 x64 SDK and desktop runtime from the first lab. The project
environment now needs the Silero model and, for the speech test, Kokoro and
sounddevice. If missing, run [Windows setup](../../README.md#windows) first.
Keep the live reader closed. From the repository root in PowerShell run

```powershell
.\.venv\Scripts\python.exe tools\capture_lab\run.py
```

This runs the OCR, Silero and C# checks, builds the lab and opens **Controller**
and **ORCHID** idle. No capture card or administrator rights are needed. Use a
comfortable volume. The shortcuts below work in the indicated window only.

**Alt+E** in Controller takes a results snapshot, focuses it and selects it
for copying with Ctrl+C. Repeat to refresh. **Alt+T** or Escape stops that
window's test. The last results stay available until the next Start.
Stop on any denial or unexpected audio. Do not try alternate capture methods.

## Phase 5B.4 — D3D11 GPU swapchain, child-audio tree and NVDA consent prototype

Keep games and the live reader closed. Optional flags on `run.py`:

```powershell
.\.venv\Scripts\python.exe tools\capture_lab\run.py --gpu
.\.venv\Scripts\python.exe tools\capture_lab\run.py --independent --child-audio
```

- **D3D11 GPU swapchain (`Alt+G` or `--gpu`):** Launches a synthetic hardware
  Direct3D 11 / DXGI flip-model (`DXGI_SWAP_EFFECT_FLIP_DISCARD`) 60 fps target
  with a steady top heading band and a continuously animated lower region.
  Supports `Alt+W` to toggle windowed and borderless fullscreen, `Alt+F` and
  `Alt+1/2/3` to pause swapchain presentation for static probing, `Alt+B` for
  rapid 9-flip bursts, `Alt+H` for an 8-second UI hang, and `Esc` / `Alt+T` to
  stop. Implies independent mode. A rendering failure closes the fixture
  so the controller stops both streams. Start a new run after resolving
  the failure. The C# checks simulate failed resizes, texture allocation
  and presentation without requiring a GPU.
- **Child-audio process tree (`Alt+C` or `--child-audio`):** Keeps the target
  window itself silent and spawns a hidden `--audio-child` subprocess for tone
  and SAPI playback, proving WASAPI `IncludeTargetProcessTree` captures
  child-process audio while still excluding NVDA, HoyoVoice `speech_probe.py`,
  and `ORCHID` 880 Hz with zero orphan cleanup on stop or hang.
- **Accessible lab consent picker (`Alt+K`, `Pick lab target...`):** Opens a
  keyboard-only NVDA-accessible modal listing only verified synthetic lab
  candidates plus explicit negative-test entries (same-title `ORCHID` decoy,
  whole-display monitor, closed handle, and mismatched PID). Rejects unsafe
  entries with spoken feedback, cancels cleanly with `Esc`, and verifies live
  HWND/PID ownership before starting capture. Never enumerates arbitrary desktop
  windows or games.

## Phase 5B.3 — rapid changes and sustained capture (about 40 minutes)

Keep games closed. Launch from PowerShell with

```powershell
.\.venv\Scripts\python.exe tools\capture_lab\run.py --independent
```

1. **Rapid changes (3 minutes).** Press Alt+S in Controller and wait for
   LANTERN. In the synthetic target press Alt+B. Nine flips at alternating
   150 and 350 ms intervals end on BEACON with the counter stopped.
   Expect one recognized change, with no intermediate announcements.
   Copy Alt+E results in Controller with Ctrl+C. Repeat Alt+B for LANTERN
   and two cumulative changes. Alt+F twice resumes motion with another flip.
   Check with NVDA and record the time from the final repaint to recognition.
   The OCR timer alone leaves out the wait for the heading to settle.
2. **Failure checks (5–7 minutes).** Resize during a burst and verify the
   final heading. In separate runs during pending OCR, try Escape in Controller,
   closing the target, Alt+H in the target and Alt+M in Controller during
   motion. Use the stop criteria below. Check that no late reply announces
   a superseded heading and no fixture remains. Try Alt+M with Zen Browser
   open. It replaces Alt+L, which Zen intercepted in the previous trial.
3. **Sustained capture (30 minutes).** Start a fresh independent session,
   wait for LANTERN, then press Alt+N in the target. Leave it visible and
   avoid pointer movement over it. Each five-minute cycle starts with one
   minute of motion, then a burst and a still interval. Expect six recognized
   changes ending on LANTERN, continuing VAD and idle OCR during stillness.
   Copy results at baseline and every five minutes. Watch for border flicker,
   focus changes or repeated announcements. When the target says Complete,
   stop Controller with Escape and copy the final results. Check for leftover
   processes and confirm a restart resets the totals.

Compare start, peak and latest private memory, handles, GDI and USER counts
at equivalent points in successive cycles. Flag sustained growth and missing
samples. CPU is relative to one core. These five-second samples cover only
Controller. Check worker processes and GPU separately in Task Manager.
Record Windows build, DPI, commit and snapshots in the Windows report.
Repeat the cooperative freeze and recovery check below as a regression test.

Independent capture tracks the synthetic heading area separately from the
counter. It waits 450 ms after an observed heading change, keeps only the
newest queued frame and discards replies superseded by a heading change or
resize. Replacement counts include counter updates. A stale reply count of
zero is possible if no read overlapped a change. A queued image older than
one second needs a fresh matching probe. Neither stream can detect a freeze
shared by the compositor. This test establishes no game or anti-cheat compatibility.

## Phase 5B.2 — independent window (about 10–15 minutes)

Run this instead of the default command above to preselect **Independent
window**. You can also toggle it with Alt+I in Controller before starting.
The original cooperative mode remains available for comparison.

```powershell
.\.venv\Scripts\python.exe tools\capture_lab\run.py --independent
```

Leave games and the live reader closed. This mode still accepts only the
synthetic child launched by Controller. The child returns its window handle
during setup. It sends no heartbeat, freeze state, expected marker or timing
information. The controller checks the window owner, minimized state and UI
responsiveness independently. Its bounded Windows WM_NULL check only addresses
that verified child. The previous Alt+H heartbeat test now hangs the lab UI
for up to eight seconds when independent mode is selected.

### Windows checklist

1. Keep ORCHID idle. Start with Alt+S in Controller. Confirm **Independent
   mode** in Alt+E results, LANTERN recognized, advancing VAD blocks and
   a steady tone. Record the initial snapshot. Check Alt+E twice with NVDA.
2. In the target, use Alt+1, Alt+2 and Alt+3 in the same session for 30,
   120 and 300 seconds. Let each timer finish before starting the next.
   Expect BEACON, LANTERN and BEACON with exactly 1, 2 and 3 cumulative
   heading changes. Wait for each recognition. Keep the pointer off the
   target and avoid changing its focus during each measurement.
3. Copy two Alt+E snapshots during each quiet interval, after the initial
   repaint settles, and one after resume. Check that OCR samples stop
   increasing on identical pixels, voice detection continues, and either
   identical frames or successful probes accumulate. A changing border,
   focus or hover can trigger an extra read. A repeated heading must not
   trigger a second announcement. Record any border flicker or focus change.
4. Time each visible heading change to the new recognition **externally**.
   Report delays over five seconds. The controller's last-change OCR time
   excludes capture delay. Only an independent observer can establish the
   full interval without telling the controller when the fixture changed.
5. Repeat occlusion, resize and the following failure tests. Restart with
   a fresh Alt+S for each. Check the stop reason, no orphan fixture, counters
   reset and no stale change announcement. Leave the cooperative mode's
   checks intact. Record OS, GPU, NVDA, commit and verbatim snapshots in
   WINDOWS-RESULTS.md, including failures.

| Test | Expected observation |
| --- | --- |
| Close or minimize the moving or manually frozen target | Capture stops |
| Alt+F to freeze, then Alt+H in target | Controller stays responsive and stops the hung target |
| Alt+M in Controller with moving counter | Primary frames are discarded. A different reference image must lead to a stop, never a successful read |
| Alt+F, wait for verified stillness, Alt+M in Controller, Alt+F in target | Matching evidence may continue during stillness. After resume expect a stop within about seven seconds, no invented recovery |
| Escape in Controller during stillness or while checking | Stop and clean up both sessions and workers |

### Interpreting quiet capture

New, recent frames are compared before JPEG encoding. Only a digest and
dimensions persist for comparison. The latest recognized heading remains
historical in the report. A responsive window alone cannot prove delivery.

After three seconds without a primary frame or reference confirmation,
the lab starts a brief second [Windows Graphics Capture session on the same item](https://learn.microsoft.com/en-us/windows/apps/develop/media-authoring-processing/screen-capture).
It checks for a recent compositor timestamp from after the session started.
An identical image supports stillness. A different image gives the primary
stream 1.5 seconds to show a change. The reference never supplies OCR input.
Missing evidence, stale frames alone, capture denial, closure or loss of
window ownership stop the run. No desktop fallback or automatic retargeting.

This is an experiment. Windows may not deliver a fresh timestamp for a
second session on a static window. Save the stop reason and rejected
timestamp counts if that happens. Two sessions share Windows' compositor,
so matching images cannot rule out every shared failure. This test does
not establish compatibility with any game.

## Phase 5B.1 — static scenes and recovery (about 10 minutes)

Keep ORCHID idle. Use the physical keyboard for **Alt+E** at least once.
The earlier run invoked the button directly because NVIDIA intercepted Alt+R.

1. Press **Alt+S** in Controller. Wait for **Marker found. LANTERN.**
   Press **Alt+E** and verify that focus moves to the selected results,
   Ctrl+C copies them and no overlay opens. Keep voice detection enabled.
2. In the separate fixture window press **Alt+1** for 30 seconds of stillness.
   Use Alt+E back in Controller twice during the interval. The OCR count
   should hold steady while VAD blocks increase. A pending OCR reply may
   be discarded. NVDA should report idle once without repeating the marker.
3. Let the fixture resume automatically. Expect **BEACON** and exactly one
   recovery. Copy the report. Wait until the new marker is confirmed before
   starting the next trial. Repeat in the same run using this sequence.

| Fixture key | Static duration | Heading after resume | Cumulative recoveries |
| --- | --- | --- | --- |
| Alt+1 | 30 seconds | BEACON | 1 |
| Alt+2 | 2 minutes | LANTERN | 2 |
| Alt+3 | 5 minutes | BEACON | 3 |

4. For each trial save the static duration, frames drained, discarded OCR
   replies, OCR count and recovery time. Recovery is measured from the
   fixture changing its heading to OCR confirming that new heading. It
   includes polling and recognition. A frame must arrive within three
   seconds of resume and the new heading must match within five.
5. Check failure handling separately. Use a fresh Start and wait for the
   first marker before each test. Each failure should stop capture and
   leave no fixture running. Confirm that a restart resets the counters.

| Action | Expected result |
| --- | --- |
| In the moving fixture, close or minimize the window | Capture stops |
| Press Alt+F in the fixture to freeze manually, then close or minimize it | Capture stops even while idle |
| While frozen, press Alt+H in the fixture to stop its health signal | Capture stops after about three seconds |
| While moving, press Alt+M in Controller to discard incoming frames | Active frame timeout within about three seconds |
| While frozen, press Alt+M in Controller, then Alt+F in the fixture to resume | Frame timeout after resume, no stale recovery |

Alt+F also ends a timed freeze early. Starting a freeze before the first
verified marker or skipping a transition stops the test.

**What this proves.** The lab's UI thread sends a heartbeat every 500 ms over
its existing pipe, including whether the fixture is deliberately still.
During that interval the controller drains any incidental repaints without
sending them to OCR. Window ownership, capture closure, fixture heartbeat,
audio and worker checks continue. A silent failure of frame delivery during
stillness is detectable on resume. Alt+M simulates that failure by discarding
frames. The fixture explicitly reports its state. An arbitrary game window
does not supply this signal, so a general static-scene solution remains open.

## 1. Check window ownership and shutdown (2 minutes)

1. In Controller press Alt+S. It starts a new **LANTERN** process. Confirm
   the marker is found, samples advance and the 440 Hz tone is present.
   Use NVDA to check state changes and focus without constant announcements.
2. In ORCHID press Alt+P to play 880 Hz. Cover LANTERN with ORCHID. Switch
   focus and resize. Both windows have the same title. Only LANTERN should
   reach OCR and only its tone should reach the meter. Stop ORCHID.
3. Use the static tests above for idle checks. Close or minimize LANTERN during
   capture. The controller must stop and require a new Start. Repeat with
   startup cancellation and controller minimize. Check that the old child
   and tone disappear and the next run starts with fresh counters.

The controller launches its own executable with redirected pipes. It checks
a one-time handshake and verifies window ownership against that exact child
before and during capture. No desktop picker, arbitrary PID, title matching,
global hooks, recording, dashboard or system audio fallback is provided.

## 2. Check NVDA and HoyoVoice separately (about 1 minute each)

Keep ORCHID silent. Use the same output device for all sounds. Leave **Voice
fixture** off. Start capture and confirm the tone is audible and detected.
For the HoyoVoice trial, first run this in another PowerShell window and
wait for the Enter prompt. It preloads a fixed line using HoyoVoice's Windows
Kokoro and player on the default output, without starting capture.

```powershell
.\.venv\Scripts\python.exe tools\capture_lab\speech_probe.py
```

1. Press Alt+X in Controller to silence LANTERN. Allow two seconds to settle.
   During the next **20 seconds**, trigger the chosen external speech.
   For NVDA, use NVDA+B to read the controller several times. For HoyoVoice,
   switch to the prepared terminal and press Enter. Confirm you actually
   heard the intended speech within the interval.
2. After 23 seconds press Alt+E and copy the report. Alt+X restores the
   tone. Confirm it is heard and detected again. Save each trial separately.
3. Count a clean trial only with both tone controls, audible outside speech,
   and **No audio above floor**. **Unexpected audio** indicates a possible
   leak. Missing controls, interrupted measurements, packet discontinuities,
   gaps over 250 ms or coverage outside 1% of 960,000 frames are inconclusive.

The meter checks each channel independently before downmixing and counts
samples with absolute magnitude at least 8 in signed 16-bit PCM. It cannot
identify a speaker or prove inaudible signals absent. Only aggregate results
are displayed. Audio and images stay in memory.

## 3. Compare OCR alone with OCR plus voice detection (3–5 minutes)

1. With capture stopped, enable **Voice
   fixture** with Alt+V. Disable voice detection with Alt+D. Start. LANTERN
   should repeat a Windows SAPI phrase. Leave the counter moving. After
   at least 30 timed OCR samples, copy Alt+E results and stop.
2. Turn voice detection back on with Alt+D. Repeat under identical conditions.
   Expect about 31.25 blocks per second and a clear voice probability peak.
   Missing audible target speech or a near-zero peak needs investigation.
   A tone alone cannot validate speech detection. Tone checks are suspended
   during SAPI playback because speech can contain the same frequencies.
3. Repeat the pair under ordinary graphics load. Record OS build, GPU, NVDA
   version, sample counts, results and any failures. Compare mean and p95
   OCR latency and marker misses. Use separate runs because the voice peak
   covers the run. A higher latency with an unresponsive screen reader is
   worth reporting even if all markers matched.

OCR time includes the JPEG pipe, RapidOCR and controller polling, starting
after encoding. The first sample is excluded from latency only. The loop
waits 250 ms between requests. While moving, the fixture must deliver fresh
frames within three seconds and the expected marker within five. A three-second
audio or pending OCR timeout stops the run even during a freeze. Sample count
measures processed requests.

The VAD worker uses HoyoVoice's BoundedVAD and stereo 48 kHz to mono 16 kHz
conversion. It consumes 32 ms blocks concurrently with OCR. Timing includes
queueing, transport and inference. A full 16-block queue stops the run.
The peak excludes the first 32 blocks. Counts cover completed replies as of
the last OCR sample. This tests detection throughput. It does not exercise
live dialogue decisions, HDMI regression, game compatibility or ban risk.

## Windows results

- **Phase 5B.4 D3D11 GPU swapchain, child-audio tree, NVDA consent picker and fixture memory audit:**
  See [WINDOWS-RESULTS.md](WINDOWS-RESULTS.md) for the full Windows 11 Pro 26H2
  (`3840×2160`, `DPI 240`) + RTX 4070 Ti + NVDA `2026.3` report and verbatim
  snapshots. Summary: all automated checks (`12` JPEG + `4` malformed, `260` VAD
  blocks, all `13` C# suites including `ConsentTests`) and Release x64 build
  passed (`0` warnings/errors). Traced the Phase 5B.3 30-minute fixture memory
  growth (`17.5→59.0 MiB`) to the validation harness polling WinForms UIA
  `FindAll('Descendants', Button)` every second (`+7.01 MiB` per `300` calls),
  and removed `counter` `AutoSize` relayout churn and font leaks (re-verified
  flat: `21.18→21.17 MiB` moving, `24.3→24.3 MiB` frozen with NVDA active). The
  synthetic 60 fps D3D11 DXGI `FLIP_DISCARD` target passed windowed (`1100×700`)
  and 4K borderless fullscreen (`3840×2160`) bursts (`1908 / 2336 ms`), 30 s
  borderless and 120 s windowed stillness (`53/53` probes, `0` rejected
  timestamps, `0/12` misses, GPU `21%→3%`), and `Alt+M`/`Alt+H`/close stops.
  Multi-process `--child-audio` (`--audio-child`) captured 440 Hz tone while
  rejecting `ORCHID` 880 Hz, recorded `No audio above floor. 960000 frames, peak
  1, 0 samples at or above 8.` during 20 s NVDA and HoyoVoice isolation, drove
  Silero VAD to `peak 1.000` (`30.7/s`) on child SAPI speech, and left `0`
  orphans even on GPU+child-audio `Alt+H` hangs. The keyboard-only `Alt+K` NVDA
  consent picker rejected decoy, display, closed-handle, and mismatched-PID
  entries with spoken feedback, cancelled cleanly on `Esc`, and launched the
  D3D11 GPU target on confirm with `0` NVDA watchdog freezes. Phase 5B.1
  cooperative regression passed (`610 ms` recovery). Phase 5A hold remains in
  effect.

- **Phase 5B.3 rapid changes and 30-minute stability (at `88c2bfb` + `PixelGate` fix):**
  See [WINDOWS-RESULTS.md](WINDOWS-RESULTS.md) for the full Windows 11 Pro 26H2
  (`DPI 240`) + RTX 4070 Ti + NVDA `2026.3` report and verbatim snapshots. Summary:
  automated checks (`12` JPEG + `4` malformed, `260` VAD blocks, all `12` C#
  suites) and Release x64 build passed (`0` warnings/errors). An initial 30-minute
  soak aborted at `t = 1.12 m` after `29` primary frames were rejected because
  Windows DWM timestamps `SystemRelativeTime` on its upcoming 60 Hz VBlank grid
  (measured up to `11.053 ms` ahead of `Stopwatch.GetElapsedTime(0)`). Adding a
  bounded `50 ms` `PixelGate.MaxFutureLead` allowance (preserving the `1.0 s`
  staleness limit) reduced rejected timestamps to **`0`** across every run:
  the full **30-minute `Alt+N` soak (`1813 s`, `356` samples, `0` missed)** passed
  with exact `6` heading changes ending on `LANTERN`, `0 / 342` marker misses,
  `56,685` VAD blocks (`31.3/s`), `461` probes (`0` rejected), `0` focus steals,
  `0` NVDA watchdog freezes, flat Controller handles/GDI/USER (`795→805`, `29`,
  `62`, `private 87.4→99.0 MiB` plateauing at 25–30 m), flat `marker.py`/`lab_vad.py`
  memory and `0` orphan processes; all `6` rapid `Alt+B` bursts (`1359–2112 ms`
  external, `111` replaced, `4` stale replies discarded, `1` NVDA announcement
  each), resize-during-burst, pending-OCR `Esc`/close/minimize/`Alt+H`, real
  keyboard `Alt+M` with Zen Browser running, Phase 5B.2 (`30/120/300 s`, `144`
  probes, `0` rejected), Phase 5B.1 cooperative (`2437 ms` recovery, `Alt+H`
  `2979 ms`), 20 s NVDA/Kokoro isolation (`No audio above floor. 960000 frames`)
  and SAPI OCR+VAD (`987 ms` mean, `30.6/s` VAD, `peak 1.000`) all passed.

- **Phase 5B.2 independent window without scene signals (at `07a635f` + fixes):**
  See [WINDOWS-RESULTS.md](WINDOWS-RESULTS.md) for the full Windows 11 Pro 26H2
  + RTX 4070 Ti + NVDA `2026.3` report and verbatim snapshots. Summary:
  automated checks (`12` JPEG + `4` malformed, `260` VAD blocks, all `9` C#
  suites) and Release x64 build passed; **secondary WGC probe sessions returned
  fresh compositor timestamps on `144 / 144` probes (`probes 0` rejected)**
  without target scene signals. Fixed two lab bugs discovered during testing
  (primary-pool frame aging during `>1 s` OCR reads that caused a false
  divergence at `+5.17 s` on the 300 s trial, and double NVDA speech on
  length-changing `Alt+E` refreshes) without weakening any timeout or safeguard.
  After fixing, the continuous `30 s → 120 s → 300 s` independent session held
  OCR idle while VAD ran at `31.2–31.3 blocks/s`, recovered externally to
  `BEACON` (`1044 ms`), `LANTERN` (`1493 ms`) and `BEACON` (`1245 ms`) with
  `Heading changes 1 → 2 → 3`, `0 / 32` misses, `0` focus steals, `0` handle/GDI/USER
  leaks and `0–2%` GPU load during quiet probing. Occlusion/resize, close/minimize
  (moving & frozen), hung UI (`Alt+H`, `1980 ms`), moving & static-then-resume
  frame loss (`5096 ms` / `2458 ms`, `Heading changes 0`, invoked via UIA due to
  Zen Browser grabbing `Alt+L`), `Esc` during stillness (`183 ms`), restart reset,
  Phase 5B.1 cooperative regression, 20 s NVDA/Kokoro isolation (`No audio above
  floor.`) and SAPI OCR+VAD (`862 ms` mean, `30.6/s` VAD, `peak 1.000`) all passed
  with `0` orphan fixtures. Visual border-flicker observation and per-trial
  speaker audibility remain manual spot-checks; the shared-compositor limitation
  and Phase 5A policy hold remain in effect.

- **Phase 5B.1 static scenes, recovery, failure handling and regression (at `1f37b53`):**
  See [WINDOWS-RESULTS.md](WINDOWS-RESULTS.md) for full Windows 11 Pro 26H2 +
  RTX 4070 Ti + NVDA `2026.3` measurements and verbatim snapshots. Summary:
  automated checks passed (`12` JPEG cases + `4` malformed, `260` VAD blocks,
  all `7` C# suites, `0` build warnings/errors); `Alt+E` + `Ctrl+C` worked via
  Windows `SendInput` with no NVIDIA overlay interference; single-session
  `30 s → 120 s → 300 s` static trials held OCR idle while VAD ran at
  `31.2–31.3 blocks/s`, discarded stale in-flight OCR replies (`0 → 1 → 2`), and
  recovered to `BEACON` (`1750 ms`), `LANTERN` (`859 ms`) and `BEACON`
  (`750 ms`) with `Recoveries 1 → 2 → 3`; all moving/frozen close/minimize,
  heartbeat-drop (`Alt+H`, `3184 ms`), frame-loss (`Alt+L`, `3166 ms` moving,
  `3136 ms` post-resume with `Recoveries 0`), early `Alt+F`, startup cancel,
  controller minimize and restart-reset checks passed with `0` orphan fixtures;
  Phase 5B occlusion, 20 s NVDA/Kokoro isolation (`No audio above floor. 960000
  frames, peak 1, 0 samples at or above 8.`) and SAPI OCR/VAD regressions passed.
  Fixed repeated `Alt+E` NVDA announcement silence on an already-focused
  `Results snapshot` via `RaiseAutomationNotification`. Physical keyboard feel,
  visual overlay check and speaker audibility remain manual spot-checks; general
  static-scene detection for arbitrary game windows remains open.

- **Separate target, speech isolation and concurrent VAD (at `7c13b6d`):**
  See [WINDOWS-RESULTS.md](WINDOWS-RESULTS.md) for the full Windows 11 Pro 26H2
  + RTX 4070 Ti + NVDA `2026.3` report. Summary: portable checks passed;
  separate child ownership, occlusion/resize and shutdown/cancel/minimize left
  zero orphan processes; `Alt+F` 10 s static freeze stalled WGC delivery at
  ~7.9 s (`Window closed or frames stalled.`); both 20 s NVDA and HoyoVoice
  `speech_probe.py` isolation trials recorded `No audio above floor. 960000
  frames, peak 1, 0 samples at or above 8.`; 32–33 timed SAPI OCR samples ran
  at 877–905 ms mean with 0 marker misses and 30.7–31.0 VAD blocks/s (`peak
  1.000`, `0.97–1.14 ms` mean) both at baseline and under a 60 fps WPF GPU load.
  `Alt+R` collided with the NVIDIA App overlay hotkey and was moved to `Alt+E`.

## Earlier Windows results (self-capture at 9776aaf)

These results predate the separate target, speech meter and simultaneous
VAD benchmark.

Verified on Windows 11 Pro 26H2 (`10.0.26300.10251`),
NVIDIA GeForce RTX 4070 Ti (driver `32.0.16.2147`), .NET SDK `10.0.405` and
NVDA `2026.3` (`2026.3.0.58174`). Portable checks passed (6 JPEG cases and
4 malformed requests with real RapidOCR; audio and source-loss checks). In
live two-window lab runs (`LANTERN` + `--decoy` `ORCHID`), Windows Graphics
Capture, process loopback audio isolation and NVDA passed the original five checks with
zero failures or denials: NVDA announced polite live-region state changes
and focus returns without steady-state metric interruptions and read metrics
on demand (`NVDA+B`); `LANTERN` stayed locked to its own marker and 440 Hz
tone under full occlusion by `ORCHID` (880 Hz), focus switches, resizes and
a 60 fps WPF GPU load; `Silent fixture` toggled the target tone absent and
back while packets continued; `Esc`/`Alt+T`, startup cancel, minimize/restore
and close/reopen all stopped cleanly and reopened idle. Observed OCR times
(including transport and polling) were 703–1641 ms (avg 1144 ms) at baseline
and 735–1719 ms (avg 1100 ms) under the WPF graphics load (down to 500 ms
warmed up). Child-process sound, NVDA/HoyoVoice speech isolation, static
frame delivery, live voice detection and HDMI regression remain separate
work. No result here establishes publisher approval or anti-cheat
compatibility.
