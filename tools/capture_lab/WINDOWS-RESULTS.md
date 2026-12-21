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
