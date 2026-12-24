# Phase 5B.4 Windows 11 Lab Results (D3D11 GPU swapchain, child-audio tree, NVDA consent UI & fixture memory audit)

Runs completed on `2026-12-23T20:43-08:00` through `2026-12-23T21:03-08:00`
(`2026-12-24T04:43Z`–`2026-12-24T05:03Z`). All games and the production HoyoVoice
reader remained closed throughout. The
[Phase 5A hold](../../plans/SINGLE-PC-ASSESSMENT.md) remains in effect; no result
here establishes publisher approval, anti-cheat compatibility, or HDMI regression
status.

## Assessment — Phase 5B.4

**All four remaining safe synthetic capture-lab objectives passed on Windows 11 x64 + RTX 4070 Ti + NVDA 2026.3**
with `0` build warnings/errors, `0` rejected timestamps across every run, `0`
marker misses, `0` NVDA watchdog freezes, and `0` orphan processes (including
`--audio-child` subprocesses on hung-UI termination).

1. **Fixture memory growth root cause & hygiene fix:** Isolated diagnostics
   proved the linear `17.5 → 59.0 MiB` fixture growth observed in the Phase 5B.3
   30-minute soak was caused by the PowerShell validation harness calling
   WinForms UIA `FindAll('Descendants', Button)` once per second (`+7.01 MiB` per
   `300` calls), not by a leak in `CaptureLab.exe`, WGC, WASAPI, or NVDA. Without
   harness UIA polling, the fixture stayed flat even with NVDA and 3 s WGC probes
   active (`19.50 → 19.45 MiB`). Also removed `AutoSize` relayout churn on the
   independent fixture's `counter` label and disposed heading `Font` instances in
   [LabTarget.cs](LabTarget.cs) and [Program.cs](Program.cs).
2. **Synthetic D3D11 / DXGI flip-model (`FLIP_DISCARD`) 60 fps GPU target**
   ([GpuTargetWindow.cs](GpuTargetWindow.cs)): Verified WGC + `PixelGate` +
   secondary probes + `ReadingQueue` + WASAPI on a real hardware D3D11/DXGI
   60 fps swapchain in both **windowed (`1100×700`)** and **4K borderless
   fullscreen (`3840×2160`, `Alt+W`)** modes. All `53 / 53` secondary probes
   returned fresh compositor timestamps (`Rejected timestamps: primary 0, probes 0`)
   across 30 s 4K borderless and 120 s windowed stillness; OCR stayed idle while
   VAD held `31.3/s`; both windowed (`1908 ms`) and 4K borderless (`2336 ms`)
   rapid `Alt+B` bursts and stillness recoveries (`3078 ms` / `2091 ms`) passed
   with `0 / 12` misses and exact-once NVDA speech; `Alt+M`, `Alt+H` (`2101 ms`)
   and window close (`547 ms`) stopped cleanly with `0` orphans.
3. **Multi-process child-audio tree (`--child-audio` / `--audio-child`)**
   ([AudioChild.cs](AudioChild.cs)): With the target window itself emitting zero
   audio and a separate child process (`PID 34592` under fixture `PID 27216`)
   playing audio, WASAPI `IncludeTargetProcessTree` captured the child's 440 Hz
   tone while rejecting `ORCHID` 880 Hz, recorded **`No audio above floor. 960000
   frames, peak 1, 0 samples at or above 8.`** during both 20 s NVDA and 20 s
   HoyoVoice `speech_probe.py` isolation trials, drove Silero VAD to `peak 1.000`
   (`30.7/s`) on child-process SAPI speech, and left `0 / 0 / 0` orphans even
   when a combined D3D11 GPU + child-audio fixture was hung via `Alt+H` (`1945 ms`).
4. **NVDA-accessible target selection & consent prototype (`Alt+K`)**
   ([TargetConsent.cs](TargetConsent.cs), [ConsentDialog.cs](ConsentDialog.cs),
   [ConsentTests.cs](checks/ConsentTests.cs)): Strictly scoped to synthetic lab
   targets (zero desktop/game enumeration). Verified keyboard-only navigation and
   NVDA speech: all four negative entries (same-title `ORCHID` decoy, whole-display
   monitor, closed handle, and reused/mismatched PID) were rejected with immediate
   NVDA speech while keeping the modal open; `Esc` cancelled cleanly returning
   focus to `Pick lab target...` (`Target selection cancelled. No capture.`, `0`
   fixtures); confirming `LANTERN — Synthetic D3D11 GPU swapchain` verified live
   HWND/PID ownership via `TargetConsent.VerifyLiveOwnership` and started capture
   cleanly (`0` orphans on `Esc`).

## Environment & Verification Scope (Phase 5B.4)

- **OS / Display / GPU / Tooling:** Windows 11 Pro `26H2` (`10.0.26300.10251`),
  `3840×2160` at `DPI 240` (`250%`), NVIDIA GeForce RTX 4070 Ti (`32.0.16.2147`),
  .NET SDK `10.0.405`, NVDA `2026.3` (`2026.3.0.58174`, OneCore `Microsoft David`).
- **Automated vs human scope:**
  - *Automated:* All keyboard shortcuts (`Alt+S`, `Alt+K`, `Alt+G`, `Alt+C`,
    `Alt+I`, `Alt+V`, `Alt+X`, `Alt+E`, `Alt+B`, `Alt+W`, `Alt+H`, `Alt+M`,
    `Alt+1/2`, `Down`, `Enter`, `Esc`) via OS `SendInput`, process-tree PID
    parentage via `Win32_Process`, NVDA speech & watchdog verification via
    `nvda.exe --minimal --debug-logging`, and GPU telemetry via `nvidia-smi`.
  - *Human / manual observations:* Visual yellow capture-border flicker check and
    per-trial physical speaker confirmation remain manual checks (retaining the
    user's earlier human confirmation of hearing the outside-window HoyoVoice
    playback probe).

## Phase 5B.4 Pass / Fail / Inconclusive Matrix

| Test | Status | Measured Result |
| --- | --- | --- |
| Automated checks & Release x64 build | **Pass** | `12` JPEG + `4` malformed, `260` VAD blocks, all `13` C# suites (including `ConsentTests`), `0` build warnings/errors |
| Fixture memory hygiene (WinForms + NVDA, no harness UIA `FindAll` spam) | **Pass** | Moving (`t=20→40 s`): `21.18 → 21.22 → 21.17 MiB`, handles `434`, GDI `26`, USER `37`; frozen (`10→25 s`): `24.3 → 24.3 MiB` (`delta 0 MiB`); recovered `BEACON`, `0` orphans |
| D3D11 GPU swapchain — windowed 60 fps + `Alt+B` burst | **Pass** | `LANTERN` → `BEACON` (`1908 ms` external, `1047 ms` OCR), `0` rejected timestamps, `0/7` misses, GPU `21%` moving, exact `1` NVDA speech |
| D3D11 GPU swapchain — 4K borderless fullscreen (`Alt+W`, `3840×2160`) + `Alt+B` + 30 s static | **Pass** | Burst → `LANTERN` (`2336 ms` external); 30 s static held OCR idle (`7→7`), probes `9→14` (`probes 0` rejected), GPU `3%`, recovered `BEACON` (`3078 ms`), exact `1` NVDA speech each |
| D3D11 GPU swapchain — restored windowed (`1100×700`) 120 s static | **Pass** | OCR idle (`10→10`), probes `29→47` (cumulative `53/53`, `0` rejected), VAD `31.3/s`, recovered `LANTERN` (`2091 ms`, `Heading changes 4`, `0/12` misses) |
| D3D11 GPU swapchain failures (`Alt+M` / `Alt+H` / close) | **Pass** | Stopped in `5168 ms` / `2101 ms` / `547 ms`, `0` orphans across all three |
| Child-audio tree (`--child-audio`) — 440 Hz tone vs `ORCHID` 880 Hz | **Pass** | Active tree `fixture=27216 → audioChild=34592`; `Tone present.` with `ORCHID` playing 880 Hz, `0` rejected timestamps |
| Child-audio tree — 20 s NVDA & HoyoVoice `speech_probe.py` isolation | **Pass** (capture meter) | Both `No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.`; tone restored cleanly after both trials, `0/0/0` orphans |
| Child-audio tree — SAPI speech + concurrent OCR + Silero VAD | **Pass** | Active tree `fixture=25312 → audioChild=39648`; `VAD 566 blocks, 30.7/s, mean 1.38 ms, peak 1.000`, `0/16` OCR misses, `0/0/0` orphans |
| Combined D3D11 GPU + child-audio tree + `Alt+H` hang | **Pass** | Active tree `fixture=36888 → audioChild=38824`; `Stopped. Fixture unavailable.` in `1945 ms`, **`0/0/0` orphans** (both GPU fixture and `--audio-child` terminated) |
| NVDA consent picker (`Alt+K`) — 4 rejections, `Esc` cancel, GPU confirm | **Pass** | Initial focus on WinForms entry; decoy/display/closed/mismatched-PID all rejected + spoken by NVDA while dialog stayed open; `Esc` cancelled (`focused='Pick lab target...'`, NVDA spoke cancel, `0` fixtures); confirming D3D11 GPU launched and confirmed `LANTERN`, `0` orphans, `0` NVDA watchdog freezes |
| Phase 5B.1 cooperative regression (`Alt+1` 30 s) | **Pass** | `Capture resumed. BEACON confirmed.` (`Static 30.2 s`, `Recoveries 1`, `Last recovery 610 ms`, `VAD 31.3/s`), `0/0/0` orphans |
| Visual yellow border flicker & physical speaker audibility | **Inconclusive (manual)** | Requires human visual/auditory inspection; `0` focus steals and `0` NVDA watchdog freezes observed |

## Verbatim Diagnostic Snapshots (Phase 5B.4)

### D3D11 GPU Swapchain — After Windowed + 4K Borderless Bursts & 30 s / 120 s Static Trials

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Tone present.
Primary frames 286, identical 2, last frame 0 ms ago. Probes 53, differences 0.
Last recognized LANTERN. Heading changes 4. Last change OCR 954 ms.
Rejected timestamps: primary 0, probes 0. Primary outside age window 0, non-increasing 0.
Replaced queued frames 266. Stale replies 5. Age checks 0.
OCR 11 timed after warmup. Mean 1375, p95 2047, max 2047 ms. Marker misses 0 of 12.
VAD 6104 blocks, 31.3/s, mean 1.41 ms, max 36.14 ms, peak 0.003.
Controller 194 s, 39 samples, 0 missed. CPU (one core) mean 14.6%, peak 70.0%.
Start/peak/latest: private MiB 72.2/557.5/142.7, handles 685/821/803, GDI 29/29/29, USER 56/68/64.
Target: D3D11 GPU swapchain. Audio: fixture process.
Isolation idle.
```

### Multi-Process Child-Audio Tree — 20 s HoyoVoice Isolation & Child SAPI VAD

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Tone absent.
Primary frames 193, identical 5, last frame 0 ms ago. Probes 0, differences 0.
Last recognized LANTERN. Heading changes 0.
Rejected timestamps: primary 0, probes 0. Primary outside age window 0, non-increasing 0.
Replaced queued frames 103. Stale replies 0. Age checks 0.
OCR 83 timed after warmup. Mean 1041, p95 1297, max 1516 ms. Marker misses 0 of 84.
VAD 2916 blocks, 31.2/s, mean 1.41 ms, max 17.58 ms, peak 0.195.
Controller 90 s, 19 samples, 0 missed. CPU (one core) mean 6.1%, peak 38.2%.
Start/peak/latest: private MiB 71.8/90.8/84.9, handles 688/807/806, GDI 29/29/29, USER 57/68/66.
Target: WinForms fixture. Audio: child process tree.
No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.
```

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Voice selected.
Primary frames 38, identical 1, last frame 437 ms ago. Probes 0, differences 0.
Last recognized LANTERN. Heading changes 0.
Rejected timestamps: primary 0, probes 0. Primary outside age window 0, non-increasing 0.
Replaced queued frames 20. Stale replies 0. Age checks 0.
OCR 15 timed after warmup. Mean 1010, p95 1297, max 1297 ms. Marker misses 0 of 16.
VAD 566 blocks, 30.7/s, mean 1.38 ms, max 9.72 ms, peak 1.000.
Controller 15 s, 4 samples, 0 missed. CPU (one core) mean 9.7%, peak 25.0%.
Start/peak/latest: private MiB 104.6/104.6/85.9, handles 892/892/831, GDI 29/29/29, USER 67/68/68.
Target: WinForms fixture. Audio: child process tree.
Isolation idle.
```

### Accessible NVDA Consent Picker (`Alt+K`) — Confirmed D3D11 GPU Launch

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Tone present.
Primary frames 76, identical 0, last frame 0 ms ago. Probes 0, differences 0.
Last recognized LANTERN. Heading changes 0.
Rejected timestamps: primary 0, probes 0. Primary outside age window 0, non-increasing 0.
Replaced queued frames 72. Stale replies 0. Age checks 0.
OCR 2 timed after warmup. Mean 1086, p95 1234, max 1234 ms. Marker misses 0 of 3.
VAD 165 blocks, 31.3/s, mean 1.02 ms, max 3.46 ms, peak 0.003.
Controller 5 s, 2 samples, 0 missed. CPU (one core) mean 55.6%, peak 55.6%.
Start/peak/latest: private MiB 81.3/109.6/109.6, handles 691/811/811, GDI 30/30/30, USER 57/66/66.
Target: D3D11 GPU swapchain. Audio: fixture process.
Isolation idle.
```

## Remaining Limitations (Unchanged)

1. **P0 / S0 — Phase 5A publisher & anti-cheat policy hold:** No game integration,
   live game testing, or anti-cheat experimentation may occur until written
   guidance from HoYoverse clarifies permitted scope.
2. **Shared Windows compositor:** Secondary WGC probes share Windows DWM with the
   primary session and cannot rule out a compositor-wide freeze.
3. **Production backend & HDMI regression:** All Phase 5B work stays strictly
   isolated in `tools/capture_lab/`; production capture, live loop consent/pause
   gating, localhost-only dashboard enforcement, and HDMI regression remain gated
   on Phase 5A.

---

# Phase 5B.3 Windows 11 Lab Results (commit `88c2bfb` + `PixelGate` DWM VSync lead fix)

Runs completed on `2026-12-20T22:10-08:00` through `2026-12-23T20:00-08:00`
(`2026-12-21T06:10Z`–`2026-12-24T04:00Z`). All games and the production HoyoVoice
reader remained closed throughout. The
[Phase 5A hold](../../plans/SINGLE-PC-ASSESSMENT.md) remains in effect; no result
here establishes publisher approval, anti-cheat compatibility, or HDMI regression
status.

## Assessment — Phase 5B.3

**Ready to close Phase 5B.3 within the synthetic capture lab scope** (with one
bug found, root-caused to Windows DWM VBlank timestamp lead, fixed in
[PixelGate.cs](PixelGate.cs) + [PixelGateTests.cs](checks/PixelGateTests.cs), and
re-verified across the full 30-minute soak, rapid bursts, failures, and all
Phase 5B.2 / 5B.1 / speech-isolation regressions; visual border-flicker and
subjective speaker confirmation remain manual checks).

- **Bug discovered & fixed:** On unmodified `88c2bfb`, the 30-minute `Alt+N` soak
  aborted at `t = 1.12 m` with `Stopped. Window changed without a matching primary
  update.` after `29` primary frames were rejected (`Primary outside age window 29`).
  An isolated WGC timestamp probe proved `0 / 30` frames were >1 s old while
  `5 / 30` (`16.7%`) arrived stamped `-1.1` to `-11.053 ms` ahead of
  `Stopwatch.GetElapsedTime(0)` on DWM's 60 Hz (`16.667 ms`) VBlank grid. Adding
  `PixelGate.MaxFutureLead = 50 ms` (keeping the strict `1.0 s` staleness limit
  intact and rejecting timestamps >50 ms ahead) reduced `Primary outside age window`
  to **`0`** across the entire 30-minute soak (`815` primary frames, `461` probes),
  all 6 rapid bursts, the 8-minute Phase 5B.2 static suite, and all isolation/VAD runs.
- **Full 30-minute soak (`Alt+N`, `1813 s`, `356` samples, `0` missed):** Passed
  with exact `6` heading changes ending on `LANTERN`, `0 / 342` marker misses,
  `56,685` VAD blocks at `31.3/s` (`mean 1.20 ms`, `max 17.56 ms`), `461` probes
  with `0` rejected timestamps, `0` focus steals, `0` NVDA watchdog freezes, `0`
  orphan processes, and clean restart reset.
- **Resource note:** Controller (`handles 795→805`, `GDI 29→29`, `USER 62→62`,
  `private 87.4→99.0 MiB` plateauing at 25–30 min, `CPU 9.4%` of one core),
  `marker.py` (`830.3↔959.7→830.7 MiB`), `lab_vad.py` (`791.1→791.1 MiB`), and
  GPU VRAM (`3532–3604 MiB`) showed no leak. The synthetic `--independent-fixture`
  process grew linearly (`17.5→59.0 MiB`, `~+5.5 MiB` per 5-min cycle, flat handles
  `500–504`); this is inside the synthetic WinForms test target only, not the
  capture controller or workers.

## Environment & Verification Scope

- **OS:** Microsoft Windows 11 Pro `26H2` (`10.0.26300.10251`)
- **Display DPI:** `240` (`250%` Windows scaling)
- **GPU:** NVIDIA GeForce RTX 4070 Ti (driver `32.0.16.2147`, NVIDIA App overlay active)
- **.NET SDK:** `10.0.405`
- **NVDA:** `2026.3` (`2026.3.0.58174`, AMD64, OneCore `Microsoft David`)
- **Zen Browser:** Running (`zen.exe` active during `Alt+M` verification)
- **Automated vs human scope:**
  - *Automated:* Keyboard inputs (`Alt+S`, `Alt+B`, `Alt+N`, `Alt+E`, `Ctrl+C`,
    `Alt+F`, `Alt+H`, `Alt+M`, `Alt+X`, `Alt+1/2/3`, `Tab`, `Esc`, `NVDA+B`) via
    OS `SendInput`, external post-burst and post-stillness recovery timing via
    30–50 ms UIA polling, NVDA speech verification via `nvda.exe --minimal
    --debug-logging`, and per-process CPU/memory/handle/GDI/USER/GPU telemetry via
    `Get-Process`, `GetGuiResources`, and `nvidia-smi`.
  - *Human / manual observations:* Visual confirmation of whether secondary WGC
    probes produce yellow capture-border flicker and per-trial audible speaker
    confirmation remain manual checks. Earlier testing already recorded human
    confirmation of hearing the outside-capture-window HoyoVoice playback line on
    the speakers; the isolation numbers below measure capture-stream leakage only
    (independently of speaker audibility).

## Pass / Fail / Inconclusive Matrix

| Test | Status | Measured Result |
| --- | --- | --- |
| Automated checks & Release build (`run.py --independent`) | **Pass** | `12` JPEG + `4` malformed, `260` VAD blocks, all `12` C# suites (including `HardeningTests`, `SoakTests`, and updated `PixelGateTests` at `240` DPI), `0` build warnings/errors |
| Rapid bursts (`Alt+B` ×6, incl. during active OCR & after `Alt+F` ×2) | **Pass** (re-verified post-fix) | Before fix: `rej=(14,0,aged=14)`; after fix: **`rej=(0,0,aged=0)`** across all 6 bursts, `extMs` `1359–2112 ms`, `111` replaced, `4` stale replies discarded, exact `1` NVDA announcement per burst, `0` duplicates/misses |
| Full 30-minute soak (`Alt+N`, `1813 s`) | **Pass** (fixed & re-run) | Before fix: aborted at `t=1.12 m` (`Primary outside age window 29`); after fix: completed full `30.04 m`, **`0` rejected timestamps** (`815` primary, `461` probes), `6` heading changes ending on `LANTERN`, `0/342` misses, `56,685` VAD blocks (`31.3/s`), `0` focus steals, `0` orphans, clean restart reset |
| Resize during `Alt+B` burst | **Pass** | Final heading `BEACON` confirmed in `2309 ms`, `1` NVDA announcement, `0` orphans |
| `Esc` / close / minimize / `Alt+H` during pending OCR | **Pass** | Stopped in `246 / 346 / 169 / 1900 ms`, `0` late marker announcements, `0` orphans |
| Real keyboard `Alt+M` with Zen Browser running (`ZenRunning=True`) | **Pass** | Foreground kept on Controller (`fgKept=True`), NVDA spoke `Simulating frame loss.`, stopped in `4595 ms` (motion) and `2945 ms` (stillness→resume, `changes=0`), `0` orphans |
| Restart counter reset & NVDA Tab navigation | **Pass** | `restartReset=True`, clean 6-stop Tab cycle, `ae1Spoke=1 / ae2Spoke=1`, `0` watchdog freezes |
| Phase 5B.2 static regression (`30 s → 120 s → 300 s`) | **Pass** | **`Rejected timestamps: primary 0, probes 0`**, `144/144` probes, external recoveries `1377 / 1415 / 1581 ms`, `0/24` misses, `0` focus steals |
| Phase 5B.1 cooperative regression (`Alt+1` 30 s + `Alt+H`) | **Pass** | Recovered `BEACON` in `2437 ms` (`Recoveries 1`, `Discarded 1`); `Alt+H` stopped in `2979 ms`, `0` orphans |
| 20 s NVDA & HoyoVoice speech isolation (Independent) | **Pass** (capture meter) | Both `No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.` (`Rejected: 0, 0`), pre/post tone verified |
| Concurrent SAPI OCR + VAD (Independent) | **Pass** | `OCR 32 timed, Mean 987, p95 1281, max 1437 ms`, `0/33` misses, `VAD 1094 blocks, 30.6/s, mean 0.86 ms, peak 1.000`, `0` watchdog freezes |
| Yellow capture border flicker visual check | **Inconclusive (manual)** | Requires human visual inspection; `0` focus steals and `0` unexpected overlays observed |

## Root Cause & Before / After Evidence — DWM VSync Timestamp Lead

### Before fix (unmodified `88c2bfb`)

1. **Rapid bursts (`lab_5b3_bf_before_fix.json`):** All 6 bursts succeeded, but
   `Primary outside age window` climbed `7 → 8 → 11 → 12 → 14` in ~2 minutes.
2. **30-minute soak (`lab_5b3_soak_before_fix.json`):** Aborted at **`t = 1.12 m`**
   right after the first 1-minute burst settled into stillness:

```text
Stopped. Window changed without a matching primary update.
Independent mode.
Waiting for primary update. Tone present.
Primary frames 128, identical 2, last frame 4578 ms ago. Probes 3, differences 3.
Last recognized LANTERN. Heading changes 0.
Rejected timestamps: primary 29, probes 0. Primary outside age window 29, non-increasing 0.
Replaced queued frames 63. Stale replies 4. Age checks 2.
OCR 56 timed after warmup. Mean 1024, p95 1453, max 1906 ms. Marker misses 0 of 57.
VAD 2317 blocks, 31.2/s, mean 0.90 ms, max 4.77 ms, peak 0.003.
Controller 74 s, 16 samples, 0 missed. CPU (one core) mean 12.3%, peak 39.4%.
Start/peak/latest: private MiB 73.5/88.7/82.5, handles 683/808/808, GDI 29/29/29, USER 53/65/63.
Isolation idle.
```

3. **Isolated WGC timestamp probe (`WgcClock`, 30 live frames at 50 ms poll):**
   `seen=30, neg(future)=5 (16.7%), over1s=0, min=-11.053 ms, max=88.255 ms`.
   Timestamps fell on DWM's 60 Hz VBlank grid (`16.667 ms` intervals), arriving up
   to `11.053 ms` ahead of `Stopwatch.GetElapsedTime(0)`. Because `PixelGate.Recent`
   and `Sample.IsCurrent` required `captured <= now` (`0 ms` lead tolerance),
   ~17–19% of valid primary frames were discarded; when that discarded the final
   repaint of a burst before stillness, `PixelGate` remained stuck on the previous
   heading and the next probe falsely diverged.

### Fix & Regression Tests

- **[PixelGate.cs](PixelGate.cs):** Added `PixelGate.MaxFutureLead = TimeSpan.FromMilliseconds(50)`
  to `PixelGate.Recent` and `Sample.IsCurrent`, allowing up to one display VSync
  of forward compositor lead while keeping the strict `1.0 s` staleness limit and
  rejecting future timestamps beyond `50 ms`.
- **[PixelGateTests.cs](checks/PixelGateTests.cs):** Added boundary tests for
  `+50 ms` (accepted) and `+50 ms + 1 tick` (rejected) on both `PixelGate.Recent`
  and `Sample.IsCurrent`, and added `240` DPI to the DPI-scaled heading-band loop.

### After fix

- **Rapid bursts (`Alt+B` ×6):** `Primary outside age window` dropped from `14` → **`0`**!
- **30-minute soak (`Alt+N`):** Completed full `30.04 m` (`1813 s`) with `Primary outside age window` = **`0`** across `815` primary frames and `461` probes!
- **Phase 5B.2 (`30 s → 120 s → 300 s`), NVDA/HoyoVoice isolation, SAPI OCR+VAD:** `Rejected timestamps: primary 0, probes 0` on every single run!

## Rapid Heading Bursts (After Fix, `Alt+B` ×6, `DPI=240`)

| Burst | Context | Expected | External From Final Flip | Last Change OCR | Cumulative Changes | Replaced Queued | Stale Replies | Rejected (Pri/Prb/Aged) | NVDA Live Announces |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| #1 | During motion | `BEACON` | `2112 ms` | `1188 ms` | `1` | `27` | `2` | `0 / 0 / 0` | `1` |
| #2 | From stillness | `LANTERN` | `2020 ms` | `1203 ms` | `2` | `41` | `2` | `0 / 0 / 0` | `1` |
| #3 | From stillness | `BEACON` | `1359 ms` | `593 ms` | `3` | `56` | `2` | `0 / 0 / 0` | `1` |
| #4 | From stillness | `LANTERN` | `1692 ms` | `969 ms` | `4` | `70` | `2` | `0 / 0 / 0` | `1` |
| #5 | From stillness | `BEACON` | `1461 ms` | `781 ms` | `5` | `83` | `2` | `0 / 0 / 0` | `1` |
| #6 | Active OCR (after `Alt+F` ×2 → `LANTERN`) | `BEACON` | `1613 ms` | `828 ms` | `7` | `111` | `4` | `0 / 0 / 0` | `1` |

## Full 30-Minute Extended Stability Test (`Alt+N`, After Fix)

### 5-Minute Checkpoint Telemetry

| Checkpoint | Heading / Changes | OCR Timed (Mean/p95/Max, Misses) | VAD Blocks / Rate | Probes / Diff / Rej | Ctrl Priv MiB / Handles / GDI / USER | Ctrl CPU (1-core) | Fix Priv MiB / Handles | `marker.py` Priv MiB | `lab_vad.py` Priv MiB | GPU % / VRAM MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `0m` baseline | `LANTERN` (`0`) | warming up (`1`) | `135` (`31.3/s`) | `0 / 0 / 0` | `87.4` / `795` / `29` / `62` | warming up | `17.5` / `450` | `830.3` | `791.1` | `3%` / `3604` |
| `5m` | `BEACON` (`1`) | `58` (`1068/1375/1531`, `0/59`) | `9687` (`31.3/s`) | `76 / 0 / 0` | `91.0` / `798` / `29` / `62` | `10.2%` (pk `33.6%`) | `31.7` / `500` | `851.6` | `791.1` | `4%` / `3565` |
| `10m` | `LANTERN` (`2`) | `117` (`1027/1344/1531`, `0/118`) | `19104` (`31.3/s`) | `153 / 0 / 0` | `91.2` / `812` / `29` / `63` | `9.7%` (pk `33.6%`) | `37.1` / `504` | `959.7` | `791.1` | `4%` / `3580` |
| `15m` | `BEACON` (`3`) | `174` (`1025/1328/1531`, `0/175`) | `28499` (`31.3/s`) | `229 / 0 / 0` | `93.9` / `805` / `29` / `62` | `9.5%` (pk `33.6%`) | `42.6` / `504` | `851.6` | `791.1` | `3%` / `3579` |
| `20m` | `LANTERN` (`4`) | `229` (`1025/1328/1531`, `0/230`) | `37849` (`31.3/s`) | `306 / 0 / 0` | `95.7` / `809` / `29` / `63` | `9.4%` (pk `33.6%`) | `48.5` / `504` | `959.6` | `791.1` | `1%` / `3549` |
| `25m` | `BEACON` (`5`) | `284` (`1030/1328/1531`, `0/285`) | `47227` (`31.3/s`) | `383 / 0 / 0` | `99.4` / `810` / `29` / `63` | `9.5%` (pk `33.6%`) | `54.5` / `500` | `959.6` | `791.1` | `26%` / `3532` |
| `30m` complete | `LANTERN` (`6`) | `341` (`1027/1328/1531`, `0/342`) | `56649` (`31.3/s`) | `460 / 1 / 0` | `99.0` / `805` / `29` / `62` | `9.4%` (pk `33.6%`) | `59.0` / `503` | `830.7` | `791.1` | `17%` / `3539` |

*Notes on 30-minute resource trends:*
- `Controller` handles (`795→805`), GDI (`29`), USER (`62`), CPU (`9.4%`), and
  private memory (`87.4→99.0 MiB`, flat between `25m` and `30m`), `marker.py`
  (`830.3↔959.7→830.7 MiB`), `lab_vad.py` (`791.1 MiB` flat, `60.12 s` CPU / `3.3%`
  of one core), and GPU VRAM (`3532–3604 MiB`) showed no sustained leak.
- The synthetic `--independent-fixture` process grew linearly (`17.5→59.0 MiB`,
  `~+5.5 MiB` per 5-min cycle, flat handles `500–504`); worth inspecting if
  longer synthetic fixture runs are added, though outside the capture controller.
- `focusSteals = 0`, NVDA live marker announcements = exact `6` during soak
  (`BEACON, LANTERN, BEACON, LANTERN, BEACON, LANTERN`, plus `1` on post-soak
  restart check), `0` NVDA watchdog freezes, `0` orphan fixture/worker processes.

### Verbatim 30-Minute Soak Snapshots

Baseline (`0m`):

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Tone present.
Primary frames 10, identical 0, last frame 0 ms ago. Probes 0, differences 0.
Last recognized LANTERN. Heading changes 0.
Rejected timestamps: primary 0, probes 0. Primary outside age window 0, non-increasing 0.
Replaced queued frames 7. Stale replies 1. Age checks 0.
OCR warming up (1 sample).
VAD 135 blocks, 31.3/s, mean 0.93 ms, max 3.78 ms, peak 0.003.
Controller 0 s, 1 samples, 0 missed. CPU (one core) warming up.
Start/peak/latest: private MiB 75.2/75.2/75.2, handles 683/683/683, GDI 29/29/29, USER 53/53/53.
Isolation idle.
```

Midpoint (`15m`):

```text
Independent capture. Marker found. BEACON.
Independent mode.
Monitoring. Tone present.
Primary frames 427, identical 5, last frame 62 ms ago. Probes 229, differences 0.
Last recognized BEACON. Heading changes 3. Last change OCR 921 ms.
Rejected timestamps: primary 0, probes 0. Primary outside age window 0, non-increasing 0.
Replaced queued frames 241. Stale replies 5. Age checks 0.
OCR 174 timed after warmup. Mean 1025, p95 1328, max 1531 ms. Marker misses 0 of 175.
VAD 28499 blocks, 31.3/s, mean 1.20 ms, max 17.56 ms, peak 0.003.
Controller 910 s, 179 samples, 0 missed. CPU (one core) mean 9.5%, peak 33.6%.
Start/peak/latest: private MiB 75.2/93.7/92.8, handles 683/818/798, GDI 29/29/29, USER 53/64/60.
Isolation idle.
```

Completion (`30m`, post-`Esc` final snapshot):

```text
Stopped.
Independent mode.
Unchanged pixels verified. Tone present.
Primary frames 815, identical 10, last frame 3641 ms ago. Probes 461, differences 1.
Last recognized LANTERN. Heading changes 6. Last change OCR 812 ms.
Rejected timestamps: primary 0, probes 0. Primary outside age window 0, non-increasing 0.
Replaced queued frames 455. Stale replies 8. Age checks 0.
OCR 341 timed after warmup. Mean 1027, p95 1328, max 1531 ms. Marker misses 0 of 342.
VAD 56685 blocks, 31.3/s, mean 1.20 ms, max 17.56 ms, peak 0.003.
Controller 1813 s, 356 samples, 0 missed. CPU (one core) mean 9.4%, peak 33.6%.
Start/peak/latest: private MiB 75.2/101.0/99.7, handles 683/818/808, GDI 29/29/29, USER 53/64/62.
Isolation idle.
```

## Post-Fix Phase 5B.2, Phase 5B.1 & Speech Isolation Regressions

- **Phase 5B.2 independent static (`30 s → 120 s → 300 s`, `8m17s`):**
  `Rejected timestamps: primary 0, probes 0` across `92` primary frames and `144`
  probes (`0` diffs, `0/24` misses, `0` focus steals); external recoveries
  `1377 ms` (`BEACON`), `1415 ms` (`LANTERN`), `1581 ms` (`BEACON`);
  `ae1Spoke=1, ae2Spoke=1`, `0` orphans.
- **Phase 5B.1 cooperative (`Alt+1` 30 s + `Alt+H`):** Recovered `BEACON` in
  `2437 ms` (`Recoveries 1`, `Discarded OCR replies 1`, `0/2` misses, `VAD 31.3/s`);
  `Alt+H` stopped in `2979 ms`, `0` orphans.
- **20 s NVDA isolation (Independent, `11` utterances, pre/post tone verified):**
  `No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.`
  (`Rejected: 0, 0`, `OCR 20 timed, Mean 980, p95 1281 ms, 0/21 misses`, `VAD 31.2/s, peak 0.004`).
- **20 s HoyoVoice `speech_probe.py` isolation (Independent, Kokoro played `9933 ms`, pre/post tone verified):**
  `No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.`
  (`Rejected: 0, 0`, `OCR 19 timed, Mean 1012, p95 1359 ms, 0/20 misses`, `VAD 31.2/s, peak 0.002`).
- **Concurrent SAPI OCR + VAD (Independent):**
  `OCR 32 timed after warmup. Mean 987, p95 1281, max 1437 ms. Marker misses 0 of 33.` |
  `VAD 1094 blocks, 30.6/s, mean 0.86 ms, max 6.32 ms, peak 1.000.`
  (`Rejected: 0, 0`, `0` NVDA watchdog freezes, `0` orphans).

## Remaining Limitations & Recommended Next Priorities

1. **P0/S0 — Phase 5A publisher policy hold:** Written clarification from
   HoYoverse (`genshin_cs@hoyoverse.com`) remains the gating blocker before any
   game integration, live game testing, or single-PC release.
2. **P1 — Shared DWM compositor limitation & non-WinForms GPU swapchain targets:**
   Both WGC sessions share DWM (so a compositor-level freeze cannot be detected
   by matching probe images), and testing so far covers a WinForms synthetic
   window rather than a synthetic D3D11/DXGI hardware swapchain target.
3. **P2 — Manual spot-checks & prototype acceptance items:** Visually check yellow
   WGC border flicker during 3 s probes; test multi-process child audio trees,
   accessible window-selection consent UI (rejecting display capture), local-only
   dashboard isolation, and HDMI regression checks if/when policy permits.

---

# Phase 5B.2 Windows 11 Lab Results (commit `07a635f` + primary-pool & `Alt+E` fixes)

Runs completed on `2026-12-20T21:30Z`–`21:56-08:00` (`2026-12-21T05:30Z`–`05:56Z`).
Games remained closed throughout. The [Phase 5A hold](../../plans/SINGLE-PC-ASSESSMENT.md)
remains in effect; no result here establishes publisher approval, anti-cheat
compatibility, or HDMI regression status.

## Technical Verdict — Phase 5B.2

**Technically successful on this Windows 11 Pro 26H2 / RTX 4070 Ti lab machine**
(after fixing primary-pool frame aging during slow OCR in [Program.cs](Program.cs),
without weakening any timeout, `PixelGate.Recent` window, or safeguard, and with
zero target scene-state cooperation).

- **Main experimental question answered (Pass):** A brief secondary Windows
  Graphics Capture session on the same `GraphicsCaptureItem` reliably returns
  fresh compositor timestamps (`SystemRelativeTime >= started` and within `1 s`)
  on a completely static window. Across the full 8-minute continuous session
  (`30 s → 120 s → 300 s`), **144 / 144** secondary probes succeeded with
  **`Rejected timestamps: probes 0`** and **`differences 0`**.
- **Recovery & isolation:** External visible-heading-change to recognition latency
  was `1044 ms` (30 s → `BEACON`), `1493 ms` (120 s → `LANTERN`), and `1245 ms`
  (300 s → `BEACON`) — all well under the 5 s target, with `0` duplicate
  announcements, `0` focus steals, `0` handle/GDI/USER leaks, and `0–2%` GPU load
  during quiet probing.
- **Remaining limitations:** Both primary and probe sessions share the Windows DWM
  compositor (so a compositor-level freeze returning stale identical pixels with
  fresh timestamps would not be distinguished), visual inspection for yellow WGC
  border flicker during 3 s probe intervals requires human eyes, and all real-game
  integration remains blocked by the Phase 5A policy hold.

## Environment & Verification Scope

- **OS:** Microsoft Windows 11 Pro `26H2` (`10.0.26300.10251`)
- **GPU:** NVIDIA GeForce RTX 4070 Ti (driver `32.0.16.2147`, NVIDIA App overlay active)
- **.NET SDK:** `10.0.405`
- **NVDA:** `2026.3` (`2026.3.0.58174`, AMD64, OneCore `Microsoft David`)
- **Independent mode confirmed:** Launched via `run.py --independent`; verified
  `Independent window (no scene signals)` checkbox preselected, child launched
  with `--independent-fixture` (`TargetWindow(independent: true)` suppresses all
  heartbeats and sends only the one-time nonce + HWND handshake), and `Independent
  mode.` reported in every snapshot.
- **Automated vs human scope:**
  - *Automated:* Keyboard shortcuts (`Alt+S`, `Alt+E`, `Ctrl+C`, `Alt+1/2/3`,
    `Alt+F`, `Alt+H`, `Alt+X`, `Alt+P`, `Alt+T`, `Tab`, `Esc`, `NVDA+B`) via OS
    `SendInput`, `Simulate frame loss` button via UIA `InvokePattern` (after Zen
    Browser intercepted global `Alt+L`), external heading-flip recovery timing via
    50 ms UIA polling of the target heading label, NVDA speech via
    `nvda.exe --minimal --debug-logging`, and CPU/GPU/memory/handle telemetry via
    `Get-Process`, `GetGuiResources`, and `nvidia-smi`.
  - *Human / manual spot-checks still separate:* Physical keyboard feel, visual
    observation of whether repeated secondary WGC sessions cause yellow capture
    border flicker, and per-trial speaker audibility confirmation (retaining the
    earlier human listening confirmation that the external HoyoVoice playback
    probe was heard on the speakers during earlier testing).

## Pass / Fail / Inconclusive Matrix

| Test | Status | Key Observation |
| --- | --- | --- |
| Automated checks & Release x64 build (`run.py --independent`) | **Pass** | `12` JPEG + `4` malformed, `260` VAD blocks, all `9` C# check suites, `0` warnings/errors |
| Independent mode verified (no scene signals) | **Pass** | `--independent-fixture` child, `Independent mode.` in snapshot, `WM_NULL` UI check |
| `Alt+E` ×2 + `Ctrl+C` (initial & after fix) | **Pass** (fixed) | Before fix: `ae2Spoke=2` (double NVDA speech on length change); after fix: `ae1Spoke=1`, `ae2Spoke=1`, `clip1=True`, `clip2=True`, no NVIDIA overlay |
| Single-session 30 s → 120 s → 300 s static trials | **Pass** (fixed) | Before fix: 30 s & 120 s passed, 300 s failed at `+5.17 s` (primary frame aging); after fix: all 3 passed (`144/144` probes, `probes 0` rejected, `1044 / 1493 / 1245 ms` external recovery) |
| Independent occlusion, resize & focus switch (`ORCHID` 880 Hz) | **Pass** | Stayed `LANTERN`, `Tone present`, `0/8` misses, `0` decoy leaks, `0` orphans |
| Close / minimize moving target + counter reset | **Pass** | Stopped in `370 ms` / `171 ms`, `countersReset=True`, `0` orphans |
| Close / minimize manually frozen target (`Alt+F`) | **Pass** | Stopped in `401 ms` / `391 ms`, `0` orphans |
| Unresponsive target UI (`Alt+F`, then `Alt+H` 8 s hang) | **Pass** | Controller stayed responsive and stopped hung child in `1980 ms`, `0` orphans |
| Primary frame loss while moving (`Simulate frame loss`) | **Pass** (UIA) | Stopped in `5096 ms` (`Window changed without a matching primary update.`, `Probes 1, differences 1`, `Heading changes 0`, `0` orphans); note `Alt+L` hotkey collided with Zen Browser |
| Primary frame loss while static → `Alt+F` resume | **Pass** (UIA) | Stayed alive `4.5 s` while still; stopped `2458 ms` after resume (`Probes 3, differences 1`, `Heading changes 0`, no invented recovery, `0` orphans) |
| Cancel (`Esc`) during stillness / reference probe | **Pass** | Stopped in `183 ms`, focus returned to `Start separate fixture and capture`, `0` orphans |
| Restart after cancel & Controller minimize | **Pass** | `countersReset=True`, `Window minimized.`, `0` orphans |
| NVDA Tab order & announcement hygiene | **Pass** | Clean 6-stop Tab cycle including `Independent window (Alt+i)`, `1` heading announcement per change, `0` steady-state spam, `0` watchdog freezes |
| Phase 5B.1 cooperative regression (`Alt+1` 30 s + `Alt+H`) | **Pass** | Recovered to `BEACON` in `2344 ms` (`Recoveries 1`); `Alt+H` stopped in `2954 ms`, `0` orphans |
| Phase 5B 20 s NVDA & HoyoVoice speech isolation (Independent) | **Pass** | Both `No audio above floor.` (`960480` & `960000` frames, `peak 1`, `0 >= 8`, pre/post tone verified) |
| Phase 5B concurrent SAPI OCR + VAD (Independent) | **Pass** | `OCR 33 timed, Mean 862, p95 1297, max 1313 ms`, `0/34` misses, `VAD 1191 blocks, 30.6/s, mean 0.94 ms, peak 1.000`, `0` watchdog freezes |
| Capture border flicker visual check | **Inconclusive (manual)** | Cannot observe DWM yellow border visually from automation; `0` focus steals & `0` unexpected overlays detected |

## Original Failures Found, Root Causes, and Before / After Fixes

### Bug 1 — Primary-pool frame aging during slow OCR caused false divergence on freeze

- **Before fix (unmodified `07a635f`, `lab_5b2_static_before_fix.json`):**
  - 30 s trial passed (`externalRecoveryMs=817 ms`, `lastChangeOcrMs=547 ms`, `Probes 8`, `Rejected: primary 3, probes 0`).
  - 120 s trial passed (`externalRecoveryMs=620 ms`, `lastChangeOcrMs=484 ms`, `Probes 46`, `Rejected: primary 4, probes 0`).
  - 300 s trial **failed at `+5172 ms`**:

```text
Stopped. Window changed without a matching primary update.
Independent mode.
Waiting for primary update. Tone present.
Primary frames 27, identical 0, last frame 4391 ms ago. Probes 47, differences 1.
Last recognized LANTERN. Heading changes 2. Last change OCR 484 ms.
Rejected timestamps: primary 6, probes 0.
OCR 26 timed after warmup. Mean 935, p95 1547, max 1640 ms. Marker misses 0 of 27.
VAD 5702 blocks, 31.3/s, mean 1.13 ms, max 15.56 ms, peak 0.003.
Isolation idle.
```

- **Root cause:** RapidOCR routinely takes `0.9–1.6 s` (plus `250 ms` loop delay).
  When a target window's final repaint before stillness arrived in the primary
  frame pool while OCR was running, `MeasureIndependent` left it unread until OCR
  completed (`>1.0 s` later). `WindowFeed.ReadFrame` then rejected that valid
  frame under `PixelGate.Recent` (`1.0 s` age limit), leaving `PixelGate.digest`
  stuck on the stale pre-freeze pixels. Three seconds later, `ProbeAsync` saw the
  actual static window (`differences 1`), waited 1.5 s on a window that had
  already finished repainting, and stopped.
- **Fix ([Program.cs](Program.cs)):** Added `PollPrimary(allowForce)` inside
  `MeasureIndependent` and called it during the existing 50 ms `while (!result.IsCompleted)`
  OCR wait loop (retaining at most one newest JPEG in memory and respecting
  `dropFrames`). `PixelGate.Recent` (`1.0 s`), `ProbeAsync` (`2 s` / `>= started`),
  and all deadlines remain completely unchanged.
- **After fix:** Full `30 s → 120 s → 300 s` continuous session passed with
  `144 / 144` probes, `differences 0`, `probes 0` rejected, and `0 / 32` marker
  misses. (Remaining `Rejected timestamps: primary 9` are harmless duplicate-timestamp
  frames where `previous >= frame.SystemRelativeTime`.)

### Bug 2 — Double NVDA speech on length-changing repeated `Alt+E`

- **Before fix (`07a635f`):** Pressing `Alt+E` again when `Results snapshot` already
  had focus AND the text length changed triggered both `RaiseAutomationNotification`
  and Win32 `SelectAll()` (`ae2Spoke=2`).
- **Fix ([Program.cs](Program.cs)):** Guard `RaiseAutomationNotification` with
  `alreadyFocused && report.Length == prevLength` so NVDA speaks **exactly once**
  for first `Alt+E`, repeated length-changing `Alt+E`, and repeated same-length
  `Alt+E`.
- **After fix:** Verified `ae1Spoke=1`, `ae2Spoke=1`, `clip1=True`, `clip2=True`.

### Environment Note — Global `Alt+L` hotkey collision with Zen Browser

- On this machine, running Zen Browser globally hijacks `Alt+L` ("Little Zen"
  address-bar popup), stealing focus from `Controller` before `Simulate frame &loss`
  can receive it. Invoking the button via UIA `InvokePattern` tested both frame-loss
  scenarios cleanly.

## Single-Session Independent Static Trials (After Fix, `30 s → 120 s → 300 s`)

| Trial | Mid-1 → Mid-2 OCR | Mid-1 → Mid-2 VAD | Mid-1 → Mid-2 Probes | End Probes / Diff / Rej Probes | Identical Primary | External Recovery | Last Change OCR | Heading / Changes | NVDA Announces | Focus Steals |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **30 s (`Alt+1`)** | `13 → 13` | `746 → 1131` (`31.3/s`) | `3 → 7` | `9 / 0 / 0` | `1` | `1044 ms` | `906 ms` | `BEACON` (`1`) | `1` | `0` |
| **120 s (`Alt+2`)** | `22 → 22` | `2425 → 4292` (`31.2/s`) | `17 → 36` | `47 / 0 / 0` | `2` | `1493 ms` | `1016 ms` | `LANTERN` (`2`) | `1` | `0` |
| **300 s (`Alt+3`)** | `30 → 30` | `7051 → 11904` (`31.3/s`) | `61 → 112` | `144 / 0 / 0` | `2` | `1245 ms` | `906 ms` | `BEACON` (`3`) | `1` | `0` |

### Resource & Leak Telemetry (8m12s, 144 Secondary WGC Probe Sessions)

| Checkpoint | Controller CPU (cum.) | Working Set | Private Mem | Handles | GDI | USER | GPU Util | VRAM |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline start | `3.47 s` | `131.5 MB` | `87.8 MB` | `802` | `29` | `63` | `36%` | `3550 MB` |
| 30 s mid-2 | `7.97 s` | `128.3 MB` | `84.6 MB` | `797` | `29` | `62` | `0%` | `3514 MB` |
| 120 s mid-2 | `25.25 s` | `130.2 MB` | `84.6 MB` | `784` | `29` | `61` | `0%` | `3448 MB` |
| 300 s mid-2 | `67.06 s` | `136.9 MB` | `90.8 MB` | `795` | `29` | `62` | `1%` | `3480 MB` |
| Session end | `84.86 s` | `142.4 MB` | `96.3 MB` | `810` | `29` | `63` | `2%` | `3513 MB` |

Average Controller CPU across the 8-minute session was `~17%` of one logical core
(including WASAPI loopback, 31.3/s VAD piping, and 144 secondary probe sessions),
with `0–2%` GPU utilization during quiet probing and no handle, GDI, USER, or VRAM leaks.

### Verbatim Snapshots — Independent Static Session

Initial snapshot (`Alt+E`):

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Tone present.
Primary frames 5, identical 0, last frame 78 ms ago. Probes 0, differences 0.
Last recognized LANTERN. Heading changes 0. 
Rejected timestamps: primary 4, probes 0.
OCR 1 timed after warmup. Mean 1375, p95 1375, max 1375 ms. Marker misses 0 of 2.
VAD 106 blocks, 31.2/s, mean 1.00 ms, max 2.97 ms, peak 0.003.
Isolation idle.
```

After 30 s (`Alt+1` → `BEACON`, external recovery `1044 ms`):

```text
Independent capture. Marker found. BEACON.
Independent mode.
Monitoring. Tone present.
Primary frames 36, identical 1, last frame 328 ms ago. Probes 9, differences 0.
Last recognized BEACON. Heading changes 1. Last change OCR 906 ms.
Rejected timestamps: primary 5, probes 0.
OCR 15 timed after warmup. Mean 923, p95 1469, max 1469 ms. Marker misses 0 of 16.
VAD 1443 blocks, 31.3/s, mean 1.17 ms, max 14.60 ms, peak 0.003.
Isolation idle.
```

After 120 s (`Alt+2` → `LANTERN`, external recovery `1493 ms`):

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Tone present.
Primary frames 62, identical 2, last frame 391 ms ago. Probes 47, differences 0.
Last recognized LANTERN. Heading changes 2. Last change OCR 1016 ms.
Rejected timestamps: primary 6, probes 0.
OCR 24 timed after warmup. Mean 928, p95 1468, max 1469 ms. Marker misses 0 of 25.
VAD 5481 blocks, 31.2/s, mean 1.14 ms, max 22.26 ms, peak 0.003.
Isolation idle.
```

After 300 s (`Alt+3` → `BEACON`, external recovery `1245 ms`):

```text
Independent capture. Marker found. BEACON.
Independent mode.
Monitoring. Tone present.
Primary frames 82, identical 2, last frame 0 ms ago. Probes 144, differences 0.
Last recognized BEACON. Heading changes 3. Last change OCR 906 ms.
Rejected timestamps: primary 9, probes 0.
OCR 31 timed after warmup. Mean 921, p95 1468, max 1469 ms. Marker misses 0 of 32.
VAD 15059 blocks, 31.3/s, mean 1.14 ms, max 22.26 ms, peak 0.003.
Isolation idle.
```

### Verbatim Snapshots — Independent Failure & Regression Key Cases

Primary frame loss while moving (`5096 ms`):

```text
Stopped. Window changed without a matching primary update.
Independent mode.
Waiting for primary update. Tone present.
Primary frames 5, identical 0, last frame 4641 ms ago. Probes 1, differences 1.
Last recognized LANTERN. Heading changes 0. 
Rejected timestamps: primary 3, probes 0.
OCR 1 timed after warmup. Mean 1391, p95 1391, max 1391 ms. Marker misses 0 of 2.
VAD 250 blocks, 31.3/s, mean 0.89 ms, max 7.33 ms, peak 0.003.
Isolation idle.
```

Primary frame loss while static → `Alt+F` resume (`2458 ms` after resume, no invented recovery):

```text
Stopped. Window changed without a matching primary update.
Independent mode.
Waiting for primary update. Tone present.
Primary frames 13, identical 1, last frame 10546 ms ago. Probes 3, differences 1.
Last recognized LANTERN. Heading changes 0. 
Rejected timestamps: primary 2, probes 0.
OCR 2 timed after warmup. Mean 1539, p95 1687, max 1687 ms. Marker misses 0 of 3.
VAD 432 blocks, 31.3/s, mean 1.25 ms, max 31.49 ms, peak 0.003.
Isolation idle.
```

Independent 20 s NVDA isolation (`11` utterances):

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Tone absent.
Primary frames 40, identical 1, last frame 125 ms ago. Probes 0, differences 0.
Last recognized LANTERN. Heading changes 0. 
Rejected timestamps: primary 8, probes 0.
OCR 19 timed after warmup. Mean 873, p95 1219, max 1219 ms. Marker misses 0 of 20.
VAD 720 blocks, 31.1/s, mean 1.02 ms, max 9.65 ms, peak 0.003.
No audio above floor. 960480 frames, peak 1, 0 samples at or above 8.
```

Independent 20 s HoyoVoice `speech_probe.py` isolation (Kokoro played `9911 ms`):

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Tone absent.
Primary frames 45, identical 2, last frame 0 ms ago. Probes 0, differences 0.
Last recognized LANTERN. Heading changes 0. 
Rejected timestamps: primary 4, probes 0.
OCR 18 timed after warmup. Mean 885, p95 1313, max 1313 ms. Marker misses 0 of 19.
VAD 703 blocks, 31.1/s, mean 1.03 ms, max 6.77 ms, peak 0.003.
No audio above floor. 960000 frames, peak 1, 0 samples at or above 8.
```

Independent concurrent SAPI OCR + VAD (`0` NVDA watchdog freezes):

```text
Independent capture. Marker found. LANTERN.
Independent mode.
Monitoring. Voice selected.
Primary frames 74, identical 1, last frame 359 ms ago. Probes 0, differences 0.
Last recognized LANTERN. Heading changes 0. 
Rejected timestamps: primary 6, probes 0.
OCR 33 timed after warmup. Mean 862, p95 1297, max 1313 ms. Marker misses 0 of 34.
VAD 1191 blocks, 30.6/s, mean 0.94 ms, max 7.77 ms, peak 1.000.
Isolation idle.
```

---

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
