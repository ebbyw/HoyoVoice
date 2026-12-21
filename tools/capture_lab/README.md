# Phase 5B — single-PC capture lab

This standalone Windows experiment tests whether two windows with identical
titles can stay separate during OCR and audio capture. Leave games closed.
The [Phase 5A hold](../../plans/SINGLE-PC-ASSESSMENT.md) remains in effect.

**Scope.** The only capture target is the lab form's own window handle and
its own process tree. The comparison form has no capture path. There is no
external target argument, desktop capture, device fallback, global shortcut,
dashboard, recording or connection to the live reader. Closing or minimizing
the target ends the run. Restart requires another explicit Start.

## Run on a Windows 11 x64 lab machine

Use a .NET 10 x64 SDK with the desktop runtime and a repository-root
`.venv` containing `rapidocr-onnxruntime`. These are lab dependencies only.
The first build restores NAudio.Wasapi and Microsoft targeting packages.
Run the following in PowerShell from the repository root. No game, capture
card, admin rights or HoyoVoice server is needed.

```powershell
.\.venv\Scripts\python.exe tools\capture_lab\checks\test_marker.py
dotnet run --project tools\capture_lab\checks\Checks.csproj
dotnet build tools\capture_lab\CaptureLab.csproj -c Release -r win-x64 --self-contained false
$lab = Resolve-Path .\tools\capture_lab\bin\Release\net10.0-windows10.0.22621.0\win-x64\CaptureLab.exe
Start-Process -FilePath $lab.Path -WorkingDirectory $PWD.Path
Start-Process -FilePath $lab.Path -WorkingDirectory $PWD.Path -ArgumentList '--decoy'
```

Start the two copies independently so the comparison audio originates outside
the captured process tree. Both start idle. They play continuous test tones
only after Start. Use a comfortable listening level.

1. With NVDA, find **LANTERN** and **ORCHID** using their first labels.
   On LANTERN press Alt+S to capture this window and lab audio. Confirm
   NVDA reports the state change. Check that samples advance, the marker
   is found and the 440 Hz target tone is present. Read the metrics on
   demand. They should not continuously interrupt NVDA.
2. On ORCHID press Alt+P to play 880 Hz. Cover the first window with the
   second, switch focus and resize. The first window should keep finding
   its own marker. Detection of the comparison word or tone stops the run.
3. Toggle **Silent fixture** on LANTERN with Alt+X. The target tone should
   become absent while the other tone continues. Audio packets should
   continue during silence. Toggle back and verify the tone returns.
4. Press Escape or Alt+T in each window. Confirm the tone stops, the
   metrics clear and focus returns to Start. Repeat during startup. Minimize
   LANTERN mid-run, restore it and check that it stays stopped. Close it
   and reopen a fresh copy with the same title. It must start idle.
5. Record OS build, GPU, NVDA version, observed status, OCR times and
   any failures. Repeat with ordinary graphics load. Stop on any denial.
   Do not enable broader permissions or try alternative capture methods.

## How to interpret the results

Windows Graphics Capture provides BGRA frames. The lab samples at most four
times per second, encodes one JPEG at a time in memory and pipes it to
RapidOCR. Only a fixed marker status returns. A repeated frame timestamp
is ignored. OCR time includes transport and polling. It is not a measurement
of display-to-speech latency. Three seconds without fresh frames or audio
packets, five seconds without the expected marker or a persistent mismatch
with the requested tone state end the test. These are lab cutoffs.

The process loopback requests stereo 48 kHz signed 16-bit PCM. The detector
compares 440 and 880 Hz in 100 ms blocks. A clean result only tests those
signals. It cannot establish exclusion of every sound or detect private text
that OCR missed. Self-capture also avoids the external window ownership
problem. Child-process sound, NVDA and HoyoVoice speech isolation, static
frame delivery, dropped frames, performance under load, the live voice
detector and HDMI regression checks remain separate work.

**Evidence so far.** Cross-built the Windows x64 executable on macOS.
Portable checks exercised real RapidOCR with six generated JPEGs and four
invalid requests, PCM mixing, silence, restart and source loss. Windows
graphics capture, process loopback and NVDA have not been exercised yet.
No result here establishes publisher approval or anti-cheat compatibility.
