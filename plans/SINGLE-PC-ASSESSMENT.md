# Phase 5A — Genshin Impact on one Windows PC

**Decision on 2026-12-21 (UTC) — hold game integration, live testing and release.**
Anti-cheat compatibility is P0/S0. A policy inquiry and a lab test using
a sample window with generated text and sound can proceed independently.
Neither needs a game installation, account or volunteer running an unverified
build. This assessment covers English Genshin on Windows only.

The [tester on issue #6](https://github.com/ebbyw/HoyoVoice/issues/6#issuecomment-7896544237)
uses NVDA and has one PC and no capture card. [PR #8](https://github.com/ebbyw/HoyoVoice/pull/8)
reads a frame already supplied by the capture device. It cannot read the
local game window. Tell the tester the supported setup still requires a
capture card and advise against buying hardware on speculation. An NVDA
dashboard walkthrough without launching the game could assess setup and
focus, but would leave gameplay untested.

## What would change the decision

The [Genshin Terms of Service](https://genshin.hoyoverse.com/en/company/terms)
§3(b)(iv) restrict development, use and distribution of software that may
give an unfair competitive advantage or interfere with the service. §4 covers
hardware and software, requires cheat detection to remain enabled and allows
reporting of potentially unauthorized processes. The [enforcement notice](https://genshin.hoyoverse.com/en/news/detail/103714)
discusses exploitation and artificial progression. Neither source resolves
whether passive capture with automatic spoken prompts is permitted.

Written clarification is our proposed safeguard. A generic answer about
streaming, a successful session or a lack of warnings would leave this
question open. Even permission cannot guarantee zero risk.

1. Before game integration, record dated official guidance covering development
   and testing of the specific design below. Keep unclear or excluded
   capabilities blocked. If permission is refused or remains unclear, keep
   HDMI as the supported path. Never ask someone to try a spare account.
2. Before a maintainer runs a permitted live test, pass the synthetic checks
   below and review the exact build against the permitted scope. Stop on any
   warning, denial or restriction. Do not probe anti-cheat behavior.
3. Before volunteer testing or release, separately confirm permission for
   distribution and end-user use, document remaining risks and verify the
   supported Windows configuration. Reopen the decision if policy, capture
   method or announced information changes. Keep HDMI the independent default.

## Draft inquiry to Genshin support (unsent)

Contact listed in the terms — [genshin_cs@hoyoverse.com](mailto:genshin_cs@hoyoverse.com).

> Can you clarify whether your Genshin Impact PC policies permit developing
> and testing a local Windows accessibility reader for blind players, and
> whether we may distribute it as open source for players to use?
>
> With the player's explicit consent, the reader would use Windows Graphics
> Capture for one game window and Windows audio loopback for its owning
> process and child processes. It would use Windows window and process IDs
> solely to select these sources. Audio helps avoid speaking over dialogue.
> Local OCR and text-to-speech would read visible dialogue, speaker names,
> numbered choices and user-requested screen text. Would automatic spoken
> announcements of visible quest changes, interaction prompts and selected
> inventory details also be permitted?
>
> The reader would run outside the game without hooks, injection, access to
> game memory, files or network traffic, overlays, simulated input, gameplay
> automation or changes to anti-cheat. Are any of these capture methods or
> reading features restricted, or is there a specific approval process?

## Windows feasibility

- **Consent.** [Windows Graphics Capture](https://learn.microsoft.com/en-us/windows/apps/develop/media-authoring-processing/screen-capture)
  offers a system picker and visible capture indicator. The picker can
  select a display. The [capture item](https://learn.microsoft.com/en-us/uwp/api/windows.graphics.capture.graphicscaptureitem)
  alone does not document a process ID. Reject ambiguous selections. Never
  infer ownership from a title, size or foreground window.
- **Pairing.** A candidate for the lab is an accessible window selection
  that supplies one window handle to both
  [CreateForWindow](https://learn.microsoft.com/en-us/windows/win32/api/windows.graphics.capture.interop/nf-windows-graphics-capture-interop-igraphicscaptureiteminterop-createforwindow)
  and [GetWindowThreadProcessId](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getwindowthreadprocessid).
  This requires its own explicit consent UI. Keep Windows indicators and
  restrictions intact. A closed window, reused ID or uncertain ownership
  requires a new selection.
- **Audio.** [Application loopback](https://learn.microsoft.com/en-us/samples/microsoft/windows-classic-samples/applicationloopbackaudio-sample/)
  can isolate a process tree from other apps. Its documented minimum build
  is 20348. Start with supported Windows 11 builds. Check capability at
  runtime. The owner may have no audio streams and still return silence.
  Verify stream health separately. Actual game audio ownership remains
  unconfirmed until permitted testing. Never broaden capture to find sound.

## Phase 5B lab checks

The [Phase 5B lab](../tools/capture_lab/README.md) records the original Windows
self-capture results. [Separate-process testing](../tools/capture_lab/WINDOWS-RESULTS.md)
found no above-floor samples during the two external speech trials. The
tester heard the outside-window line during testing. Exact trial timing
remains unconfirmed. Phase 5B.1 recovered once per change across all three
cooperative Windows trials. Phase 5B.2 tests a synthetic window without scene
signals, using fresh pixels and a bounded second session on the same window
to check long gaps. Windows returned fresh timestamps on all 144 probes
and recovered all three headings. Phase 5B.3 validated rapid heading bursts, pending-OCR failure handling and a
full 30-minute independent stability trial on Windows (six transitions ending on
LANTERN, zero rejected timestamps across 815 primary frames and 461 probes, zero
marker misses and zero orphan processes after accounting for DWM VBlank lead).
Phase 5B.4 extended the synthetic lab with a 60 fps D3D11 DXGI flip-model GPU
target (passing windowed and 4K borderless fullscreen bursts and 30 s / 120 s
static probing with 53/53 fresh probes and zero rejected timestamps), a
multi-process `--child-audio` tree mode (proving WASAPI process-tree loopback
for child-process tone and SAPI speech with zero NVDA/HoyoVoice leakage and
zero orphans on hung-UI teardown), and a keyboard-only NVDA-accessible lab
consent prototype rejecting same-title decoys, whole displays, closed handles
and mismatched PIDs.
Both sessions share the compositor, so matching images cannot rule out a shared
freeze.
Use a sample window only. No fallback
to desktop capture, system audio, microphone, elevated rights, alternate
hooks or automatic source switching.

| Exercise | Required evidence |
| --- | --- |
| NVDA and keyboard only | Select and confirm the intended window, cancel, start and stop capture and hear failures without sighted help. Keep the feature opt-in under Accessibility. |
| Two same-title windows, one with a unique private phrase | Only the chosen window reaches OCR. Overlap, resize, Alt+Tab and minimize. The other phrase never appears in preview, speech, logs or files. Reject display selection. |
| Independent sounds in target, child, NVDA and HoyoVoice | Only target and intended child audio reach voice detection. Compare target silence, target speech and overlapping narration. Verify restart resets the stream and preserves sync. |
| Cancel, deny, close, freeze delivery, restart with same title, lose audio | Stop both sources, invalidate frames and pending reads, report the reason accessibly and wait for explicit reselection. Distinguish a healthy static scene from stalled delivery. |
| Pause, stop, restart and dashboard exposure | Provide a separate capture stop. Keep lab access local, disable recording and persistent screenshots, and verify cleanup. Refuse a nonlocal dashboard for the lab without changing HDMI settings. |
| Competing graphics load | Measure dropped frames, OCR latency, speech delay and NVDA responsiveness against the same fixture without load. Recheck HDMI with the option off. |

## Why a device-picker change alone is insufficient

Reviewed main at `b12df4e` and PR #8 at `7388b7f`.

- [Windows backend](../hv_platform/win32.py) uses DirectShow video and
  WASAPI input devices. Preserve the [backend contract](../hv_platform/base.py)
  of atomic JPEG frames and 48 kHz stereo signed 16-bit little-endian PCM.
- [The live loop](../live.py) starts capture before the reader resumes,
  restarts devices and can speak ungated on missing audio. Give the new
  source a separate consent and failure state before any of those paths.
  Pause leaves capture active. The dashboard can expose captured material
  beyond the computer when configured for network access.
- [PR #8 controls](https://github.com/ebbyw/HoyoVoice/blob/7388b7f444c5b2c246d52ae69da7019240f35134/tools/accessibility_page.py)
  require browser focus. Verify the chosen window still supplies a fresh
  frame after switching to the browser. Never promise in-game shortcuts
  or add keyboard hooks to compensate for focus loss.
