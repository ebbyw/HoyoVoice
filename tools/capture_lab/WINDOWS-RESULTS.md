# Phase 5B.1 Windows 11 Lab Results (commit `1f37b53` + repeated-`Alt+E` NVDA fix)

Runs completed on `2026-12-20T20:55:41-08:00` through `2026-12-20T21:14:58-08:00`
(`2026-12-21T04:55Z`–`05:14Z`). Games remained closed. The
[Phase 5A hold](../../plans/SINGLE-PC-ASSESSMENT.md) remains in effect; no result
here establishes publisher approval, anti-cheat compatibility, HDMI regression
status, or a general static-scene solution for arbitrary applications (the lab's
cooperative fixture heartbeat is synthetic-fixture-only).

## Environment

- **OS:** Microsoft Windows 11 Pro `26H2` (`10.0.26300.10251`)
- **GPU:** NVIDIA GeForce RTX 4070 Ti (driver `32.0.16.2147`, NVIDIA App overlay active)
- **.NET SDK:** `10.0.405`
- **NVDA:** `2026.3` (`2026.3.0.58174`, AMD64, OneCore `Microsoft David`)
- **Automated vs human scope:** Keyboard shortcuts (`Alt+E`, `Ctrl+C`, `Alt+1/2/3`,
  `Alt+F`, `Alt+H`, `Alt+L`, `Tab`, `Esc`, `NVDA+B`) were injected via Windows
  `SendInput` (traversing the OS keyboard hook pipeline that previously caught
  `Alt+R`), UI state was verified via UI Automation + Windows clipboard, and NVDA
  speech was verified via `nvda.exe --minimal --debug-logging`. Physical keyboard
  feel, visual verification that no NVIDIA overlay rendered, and human ear
  confirmation of speaker audio remain manual spot-checks.

**Later listening note.** The tester heard several lines during the Windows
runs, including the line about being outside the capture window. That is
consistent with the intentionally audible HoyoVoice playback probe. The
observation was not tied to a particular 20-second interval or an individual
NVDA utterance. The isolation measurements below concern audio entering
the capture stream, independently of what was audible on the speakers.

## Automated checks & build (`1f37b53`)

- `test_marker.py`: `12 JPEG cases and 4 malformed requests passed`
- `test_lab_vad.py`: `VAD conversion, truncation and 260 real inference blocks passed`
- `Checks.csproj`:
  - `Audio checks passed`
  - `Source loss checks passed`
  - `Speech isolation checks passed`
  - `Speech mode checks passed`
  - `OCR statistics passed`
  - `Fixture heartbeat and marker checks passed`
  - `Static intervals, generation safety and recovery deadlines passed`
- `CaptureLab.csproj` (`Release`, `win-x64` → `bin/windows-lab`): `0 Warning(s)`, `0 Error(s)`

## `Alt+E` keyboard input & NVDA keyboard navigation

- **Real keyboard `Alt+E` + `Ctrl+C`:** Kept foreground focus on
  `HoyoVoice capture controller` (`foregroundKept=True`, no NVIDIA overlay
  interception), moved focus to `Results snapshot`, selected the full text, and
  `Ctrl+C` copied an exact match to the Windows clipboard (`clipboardMatch=True`).
  NVDA spoke `'Results snapshot', 'edit', 'read only', 'multi line', 'selected ...'`.
- **Idle Controller `Tab` order (NVDA verified):**
  `Start separate fixture and capture` → `Voice fixture (SAPI)` →
  `Run voice detection alongside OCR` → `Read results` → `Results snapshot` →
  wraps cleanly back to `Start separate fixture and capture`.
- **NVDA live-region behavior during static scenes:** Because `Alt+1`/`Alt+2`/`Alt+3`
  are pressed while the separate `HoyoVoice capture lab` fixture window has focus,
  Windows/NVDA does not voice a polite live-region change in the unfocused
  `Controller` window; when returning to `Controller`, `Alt+E` reads
  `Static fixture. OCR idle.`, NVDA stays completely silent during the static
  interval (`0` spurious marker repeats, `0` watchdog freezes), and on resume with
  `Controller` focused NVDA voices `Waiting for the new marker.` followed by
  `Capture resumed. <MARKER> confirmed.`.

### Bug found & fixed — repeated `Alt+E` NVDA speech silence

- **Before fix (`1f37b53`):** Pressing `Alt+E` a second time while `Results snapshot`
  already had focus updated the TextBox text and selection cleanly, but NVDA stayed
  silent whenever the refreshed snapshot happened to have the same character length
  as the previous snapshot (observed during the 120 s trial at `20:57:54.152`, where
  `len1 == len2 == 249` left the Win32 `(0, 249)` selection unchanged).
- **Intermediate attempt (`results.Clear()` alone):** Calling `results.Clear()`
  synchronously before `results.Text = Report(); results.SelectAll();` still left
  NVDA silent on repeated `Alt+E` (`firstSpoke=True`, `secondSpoke=False`) because
  all three calls completed within one UI tick on an already-focused control.
- **Fix ([Program.cs](Program.cs)):** When `results.Focused` is already `true` on
  `snapshot.Click`, emit
  `results.AccessibilityObject.RaiseAutomationNotification(AutomationNotificationKind.ActionCompleted, AutomationNotificationProcessing.ImportantMostRecent, report)`
  after updating and selecting `results.Text`.
- **After fix (verified with NVDA `2026.3`, identical 249-char length snapshots):**
  - `Alt+E #1` speech count: `1` (`'Results snapshot', 'edit', ..., 'selected Static fixture. OCR idle. ... Static 11.9 s, 3 frames drained ... VAD 435 blocks ...'`)
  - `Alt+E #2` speech count: `1` (`'Static fixture. OCR idle. ... Static 16.4 s, 8 frames drained ... VAD 576 blocks ...'`)
  - `Ctrl+C` after `Alt+E #2` copied the refreshed `16.4 s / 576 blocks` snapshot.

## Single-session static scene trials (30 s → 120 s → 300 s)

All three durations ran back-to-back inside one continuous capture session (`ORCHID`
idle, Silero VAD enabled, Fixture `PID 34412`, first `LANTERN` confirmed in `4637 ms`).
In every trial, two mid-interval `Alt+E` snapshots confirmed the OCR total held
completely steady while VAD blocks advanced at `31.2–31.3 blocks/s`, stale in-flight
OCR replies were cleanly suppressed (`Discarded OCR replies`: `0 → 1 → 2`), each
transition produced the expected heading and exactly one recovery (`1 → 2 → 3`), and
`Esc` at the end returned focus to `Start separate fixture and capture` with `0`
remaining `--fixture` processes.

| Trial | Fixture Key | Mid-1 → Mid-2 OCR Total | Mid-1 → Mid-2 VAD Blocks | Measured Static | Frames Drained | Discarded OCR | Heading After Resume | Cumulative Recoveries | Recovery Latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 30 s | `Alt+1` | `4 → 4` (steady) | `468 → 852` | `30.4 s` | `9` | `0` | `BEACON` | `1` | `1750 ms` |
| 120 s | `Alt+2` | `9 → 9` (steady) | `2031 → 3919` | `120.0 s` | `8` | `1` | `LANTERN` | `2` | `859 ms` |
| 300 s | `Alt+3` | `14 → 14` (steady) | `6759 → 11613` | `300.1 s` | `8` | `2` | `BEACON` | `3` | `750 ms` |

### Verbatim post-resume snapshots (single session)

After 30 s (`Alt+1` → `BEACON`):

```text
Capture resumed. BEACON confirmed.
Marker found. BEACON. OCR 1515 ms. Tone present.
OCR 4 timed after warmup. Mean 1210, p95 1515, max 1515 ms. Marker misses 0 of 5.
Static 30.4 s, 9 frames drained. Recoveries 1. Last recovery 1750 ms. Discarded OCR replies 0.
VAD 1213 blocks, 31.3/s, mean 1.16 ms, max 6.44 ms, peak 0.003.
Isolation idle.
```

After 120 s (`Alt+2` → `LANTERN`):

```text
Capture resumed. LANTERN confirmed.
Marker found. LANTERN. OCR 766 ms. Tone present.
OCR 9 timed after warmup. Mean 1043, p95 1515, max 1515 ms. Marker misses 0 of 10.
Static 120.0 s, 8 frames drained. Recoveries 2. Last recovery 859 ms. Discarded OCR replies 1.
VAD 5156 blocks, 31.2/s, mean 1.18 ms, max 22.09 ms, peak 0.003.
Isolation idle.
```

After 300 s (`Alt+3` → `BEACON`):

```text
Capture resumed. BEACON confirmed.
Marker found. BEACON. OCR 656 ms. Tone present.
OCR 14 timed after warmup. Mean 984, p95 1515, max 1515 ms. Marker misses 0 of 15.
Static 300.1 s, 8 frames drained. Recoveries 3. Last recovery 750 ms. Discarded OCR replies 2.
VAD 14727 blocks, 31.3/s, mean 1.20 ms, max 22.09 ms, peak 0.003.
Isolation idle.
```

## Failure handling, early resume, cancellation & restart reset

Each case used a fresh `Alt+S` Start and waited for the initial `LANTERN` marker
before triggering the fault. Restarting after the 3-recovery session confirmed fresh
counters (`Recoveries 0`, `OCR 1 timed after warmup`). Every failure stopped capture,
returned focus cleanly to `Start separate fixture and capture`, and left `0`
`--fixture` child processes running.

| Test Case | Observed Stop Latency | Observed Status | Remaining `--fixture` Procs | Notes |
| --- | --- | --- | --- | --- |
| Moving fixture closed (`WM_CLOSE`) | `200 ms` | `Stopped. Fixture or capture session unavailable.` | `0` | Restart counters verified reset (`Recoveries 0`) |
| Moving fixture minimized | `231 ms` | `Stopped. Fixture or capture session unavailable.` | `0` | Clean stop |
| Frozen (`Alt+F`) then closed | `467 ms` | `Stopped. Fixture or capture session unavailable.` | `0` | Stopped while idle (`Discarded OCR replies 1`) |
| Frozen (`Alt+F`) then minimized | `172 ms` | `Stopped. Fixture or capture session unavailable.` | `0` | Stopped while idle |
| Frozen (`Alt+F`) then heartbeat dropped (`Alt+H`) | `3184 ms` | `Stopped. Fixture or capture session unavailable.` | `0` | ~3 s heartbeat watchdog fired as expected |
| Moving then frame loss (`Alt+L`) | `3166 ms` | `Stopped. Active fixture stopped delivering frames.` | `0` | NVDA spoke `Simulating frame loss.` then stop |
| Frozen (`Alt+F`) → `Alt+L` → wait 3.5 s → `Alt+F` resume | `3136 ms` (after resume) | `Stopped. Active fixture stopped delivering frames.` | `0` | Stayed idle while frozen; `Recoveries 0` (no stale recovery) |
| Timed freeze (`Alt+1`) ended early (`Alt+F` at 3 s) | `1875 ms` recovery | `Capture resumed. BEACON confirmed.` | `0` (after `Esc`) | `Recoveries 1`, `Discarded OCR replies 1` |
| Startup cancellation (`Esc` during `Loading local OCR.`) | Immediate | `Stopped.` | `0` | Focus returned to `Start separate fixture and capture` |
| Controller minimized mid-capture | Immediate | `Window minimized.` | `0` | Stayed stopped after restore |

Verbatim snapshot for `Frozen + Alt+L + resume` (proving no stale recovery):

```text
Stopped. Active fixture stopped delivering frames.
Waiting for the new marker. Tone present.
OCR warming up (1 sample).
Static 4.7 s, 7 frames drained. Recoveries 0. Discarded OCR replies 1.
VAD 317 blocks, 31.3/s, mean 1.81 ms, max 45.89 ms, peak 0.003.
Isolation idle.
```

## Phase 5B regression checks (on `1f37b53`, using real `Alt+E`)

- **Occlusion & resize (`ORCHID` 880 Hz covering `BEACON` fixture):** Stayed running,
  `Tone present.`, `VAD 1023 blocks, 31.3/s, mean 2.68 ms, max 24.81 ms, peak 0.003`.
  Recorded `Marker misses 1 of 9` on the initial post-unfreeze frame while `BEACON`
  repainted, confirming stale-marker rejection before confirming `BEACON` in `3781 ms`
  (within the 5 s deadline) and zero decoy leaks.
- **20 s NVDA isolation (`11` spoken utterances logged, pre/post tone verified):**
  `No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.`
  (`OCR 18 timed, Mean 878, p95 1265 ms, Marker misses 0 of 19`, `VAD peak 0.013`).
- **20 s HoyoVoice `speech_probe.py` isolation (Kokoro played `9983 ms` on system
  default output, pre/post tone verified):**
  `No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.`
  (`OCR 18 timed, Mean 871, p95 1359 ms, Marker misses 0 of 19`, `VAD peak 0.050`).
- **Baseline OCR-only vs OCR+VAD (SAPI Voice fixture, ≥30 timed samples, `0` NVDA
  watchdog freezes):**
  - OCR only: `OCR 33 timed after warmup. Mean 840, p95 1203, max 1297 ms. Marker misses 0 of 34.`
  - OCR + VAD: `OCR 32 timed after warmup. Mean 848, p95 1203, max 1578 ms. Marker misses 0 of 33.` |
    `VAD 1163 blocks, 30.7/s, mean 1.14 ms, max 15.57 ms, peak 1.000.`

---

# Phase 5B Windows 11 Lab Results (commit `7c13b6d`)

Run completed on `2026-12-20T20:03:32-08:00` (`2026-12-21T04:03:32Z`). Games remained
closed. The [Phase 5A hold](../../plans/SINGLE-PC-ASSESSMENT.md) remains in effect;
no result here establishes publisher approval, anti-cheat compatibility, or HDMI
regression status.

## Environment

- **OS:** Microsoft Windows 11 Pro `26H2` (`10.0.26300.10251`)
- **GPU:** NVIDIA GeForce RTX 4070 Ti (driver `32.0.16.2147`)
- **.NET SDK:** `10.0.405`
- **NVDA:** `2026.3` (`2026.3.0.58174`, AMD64, OneCore `Microsoft David`)
- **Harness:** Driven via Windows UI Automation + `SendInput` against unmodified
  `CaptureLab.exe`, `speech_probe.py`, and `nvda.exe --minimal --debug-logging`
  (0 failures across all sections).

## Automated checks (`tools/capture_lab/run.py`)

- `test_marker.py`: `6 JPEG cases and 4 malformed requests passed`
- `test_lab_vad.py`: `VAD conversion, truncation and 260 real inference blocks passed`
- `Checks.csproj`: `Audio checks passed`, `Source loss checks passed`,
  `Speech isolation checks passed`, `Speech mode checks passed`,
  `OCR statistics passed`
- `CaptureLab.csproj` (`Release`, `win-x64`): `0 Warning(s)`, `0 Error(s)`

## Section 1 — Window ownership, freeze, and shutdown

- **Process separation:** `Controller` (`PID 22680`) spawned separate `--fixture`
  `LANTERN` child (`PID 34336`, fresh `PID 30708` on restart) alongside independent
  `ORCHID` (`PID 18916`). Both `LANTERN` and `ORCHID` shared title
  `"HoyoVoice capture lab"`.
- **NVDA behavior:** Announced polite live-region state transitions
  (`Loading local OCR.` → `Loading Silero voice detection.` → `Opening separate fixture.`
  → `Starting window capture.` → `Capturing separate fixture only.`) with `0`
  steady-state metric interruptions.
- **Occlusion, focus switch & resize (`ORCHID` playing 880 Hz covering `LANTERN`):**
  Stayed capturing with zero foreign-text or comparison-tone detections.
- **Static-window freeze (`Alt+F` in `LANTERN` for 10 s):** **Frame delivery stalled.**
  Windows Graphics Capture stopped delivering new frames when `LANTERN` stopped
  repainting, and Controller stopped at `+7895 ms` (`+7149 ms` in an earlier run)
  with `Stopped. Window closed or frames stalled.`.
- **Shutdown & lifecycle (`0` leftover `--fixture` processes in every case):**
  - Close `LANTERN` mid-capture → `Stopped. Window closed or frames stalled.`
  - Fresh restart (`PID 30708`) → `OCR warming up (1 sample).` (fresh counters)
  - Minimize `LANTERN` mid-capture → `Stopped. Window closed or frames stalled.`
  - Startup cancel (`Esc` during `Loading local OCR.`) → `Stopped.`, focus returned
    to `Start separate fixture and capture`
  - Minimize `Controller` mid-capture → `Window minimized.`

### Section 1 verbatim snapshots

Baseline:

```text
Capturing separate fixture only.
Marker found. OCR 1203 ms. Tone present.
OCR 1 timed after warmup. Mean 1203, p95 1203, max 1203 ms. Marker misses 0 of 2.
VAD 112 blocks, 31.3/s, mean 1.06 ms, max 3.56 ms, peak 0.003.
Isolation idle.
```

After full occlusion by `ORCHID` (880 Hz), focus switches, and `LANTERN` resize:

```text
Capturing separate fixture only.
Marker found. OCR 1281 ms. Tone present.
OCR 8 timed after warmup. Mean 1055, p95 1765, max 1765 ms. Marker misses 0 of 9.
VAD 413 blocks, 31.3/s, mean 3.71 ms, max 25.52 ms, peak 0.003.
Isolation idle.
```

After `Alt+F` freeze stall (`+7895 ms`):

```text
Stopped. Window closed or frames stalled.
Marker found. OCR 734 ms. Tone present.
OCR 13 timed after warmup. Mean 1118, p95 1765, max 1765 ms. Marker misses 0 of 14.
VAD 655 blocks, 31.3/s, mean 3.86 ms, max 27.88 ms, peak 0.003.
Isolation idle.
```

## Section 2 — NVDA and HoyoVoice speech isolation (20 s silent meter)

Both trials kept `ORCHID` silent and `Voice fixture` off, verified `Tone present.`
before `Alt+X`, ran external speech on the default output during the 20 s silent
window, and verified `Tone present.` returned after `Alt+X` restored the tone.

### Trial 2a — NVDA (`2026.3`, OneCore)

- Triggered `NVDA+B` twice during the 20 s window (`10` spoken utterances logged
  in NVDA debug log).
- Pre-mute tone present: `true`; post-unmute tone restored: `true`.

```text
Capturing separate fixture only.
Marker found. OCR 969 ms. Tone absent.
OCR 19 timed after warmup. Mean 924, p95 1187, max 1187 ms. Marker misses 0 of 20.
VAD 761 blocks, 31.2/s, mean 1.48 ms, max 12.19 ms, peak 0.064.
No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.
```

### Trial 2b — HoyoVoice (`speech_probe.py`, Kokoro `af_heart`)

- Preloaded in `2836 ms`; triggered Enter at `+3.0 s` into the measurement window;
  played to `[audio] output → system default` and exited `0` in `9937 ms`
  (`Playback ended. Only count this trial if the phrase was audible during measurement.`).
- Pre-mute tone present: `true`; post-unmute tone restored: `true`.

```text
Capturing separate fixture only.
Marker found. OCR 985 ms. Tone absent.
OCR 19 timed after warmup. Mean 913, p95 1297, max 1297 ms. Marker misses 0 of 20.
VAD 755 blocks, 31.2/s, mean 0.89 ms, max 3.61 ms, peak 0.021.
No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.
```

*(Automated verification confirmed NVDA OneCore and Kokoro `sounddevice` playback
completed on the system default output inside the 20 s windows; human speaker
audibility confirmation remains a manual check per Section 2.3.)*

## Section 3 — OCR alone vs OCR + Silero VAD (SAPI voice fixture)

All four runs used `Voice fixture (SAPI)` on with the counter moving, collected
≥30 timed OCR samples after warmup, and logged `0` NVDA watchdog freeze warnings.
Ordinary graphics load was a 60 fps hardware-accelerated WPF animation window
(24 rotating semi-transparent rectangles) running alongside capture.

| Condition | Timed OCR | Mean / p95 / Max | Marker Misses | Silero VAD | NVDA Watchdog Freezes |
| --- | --- | --- | --- | --- | --- |
| Baseline — OCR only | 32 (of 33) | 886 / 1203 / 1375 ms | 0 of 33 | Disabled | 0 |
| Baseline — OCR + VAD | 32 (of 33) | 905 / 1328 / 1453 ms | 0 of 33 | 1214 blocks, 31.0/s, mean 0.97 ms, max 6.23 ms, peak 1.000 | 0 |
| GPU load — OCR only | 32 (of 33) | 900 / 1140 / 1156 ms | 0 of 33 | Disabled | 0 |
| GPU load — OCR + VAD | 33 (of 34) | 877 / 1203 / 1359 ms | 0 of 34 | 1214 blocks, 30.7/s, mean 1.14 ms, max 9.70 ms, peak 1.000 | 0 |

### Section 3 verbatim snapshots

Baseline — OCR only:

```text
Capturing separate fixture only.
Marker found. OCR 1375 ms. Voice selected.
OCR 32 timed after warmup. Mean 886, p95 1203, max 1375 ms. Marker misses 0 of 33.
Voice detection disabled.
Isolation idle.
```

Baseline — OCR + VAD:

```text
Capturing separate fixture only.
Marker found. OCR 984 ms. Voice selected.
OCR 32 timed after warmup. Mean 905, p95 1328, max 1453 ms. Marker misses 0 of 33.
VAD 1214 blocks, 31.0/s, mean 0.97 ms, max 6.23 ms, peak 1.000.
Isolation idle.
```

GPU load — OCR only:

```text
Capturing separate fixture only.
Marker found. OCR 953 ms. Voice selected.
OCR 32 timed after warmup. Mean 900, p95 1140, max 1156 ms. Marker misses 0 of 33.
Voice detection disabled.
Isolation idle.
```

GPU load — OCR + VAD:

```text
Capturing separate fixture only.
Marker found. OCR 984 ms. Voice selected.
OCR 33 timed after warmup. Mean 877, p95 1203, max 1359 ms. Marker misses 0 of 34.
VAD 1214 blocks, 30.7/s, mean 1.14 ms, max 9.70 ms, peak 1.000.
Isolation idle.
```

## Platform findings

1. **Static-scene frame stall (`Alt+F`):** Freezing `LANTERN`'s counter confirmed
   WGC does not emit frames for an unchanging window, tripping the lab's 3 s
   stall watchdog at ~7–8 s. A future production reader must distinguish healthy
   static dialogue screens from true capture stalls (e.g., relying on
   `GraphicsCaptureItem.Closed` / window validity rather than requiring continuous
   frame churn).
2. **`Alt+R` shortcut collision with NVIDIA App Overlay:** On this RTX 4070 Ti
   PC, `Alt+R` is globally intercepted by the NVIDIA App performance-stats
   overlay and never reached `Controller`'s `&Read results` button. Snapshots
   in this run were triggered via UI Automation `InvokePattern` on the button,
   and the mnemonic has been changed to `Alt+E` (`R&ead results`) to avoid the
   collision.
