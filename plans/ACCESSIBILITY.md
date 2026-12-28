# Optional accessibility features

Draft for [issue #6](https://github.com/ebbyw/HoyoVoice/issues/6). Start with
English Genshin Impact on the existing capture setup. The first goal is for a
blind player to start the reader, hear a whole conversation prompt and repeat
it without finding a row in the log. The player still operates the game.

## What changes for an existing user

One **Accessibility** link appears beside the dashboard controls. It opens a
separate page at `/accessibility`. Leave it alone and the reader sounds and
behaves exactly as it does today. No additional OCR, speech, shortcut listeners
or dashboard announcements run by default. Keep the dashboard uncluttered.

The link, device selectors, Apply, Test TTS, Resume and the new page need
keyboard access, visible focus and screen-reader labels even with everything
off. Otherwise a blind user would need help turning the features on. Keep
automatic status announcements optional.

## Accessibility menu

Put **Enable accessibility features** first. It starts off, as does every
feature below. Turning it on alone does nothing. Turning it off suspends all
extras and remembers the individual choices. **Reset accessibility settings**
clears those choices and disables the master switch without touching the cast,
devices or other settings.

Group the switches under headings. Each row below is independent. Show only
shipped controls, with a short description and any game restrictions. Keep
preferences editable while the master switch is off and label them inactive.

| Group | Switch | What enabling it does |
|---|---|---|
| Dialogue | Say speaker names | Say the name once before a dialogue line HoyoVoice is going to read, including when it streams several sentences. Respect mute and game voiceover. |
| Dialogue | Number choices | Announce the count and number the options from top to bottom for any list being read. Numbers describe order only. |
| Controls | Repeat last line | Show a button to repeat the last replayable story line or choice list, excluding test speech and previous repeats. |
| Controls | Stop speaking | Show a button to cancel current reader speech and its queued continuation. The next new line can still play. |
| Controls | Read screen | Show a button to read visible text from one fresh frame on demand. |
| Controls | Keyboard shortcuts | Offer dashboard shortcuts for Pause/Resume and enabled actions. Show the bindings and let users disable each binding. |
| Dashboard | Announce reader status | Report changes such as paused, ready or capture lost through a polite live region. Never announce every meter update or duplicate spoken dialogue. |
| Genshin | Read tracked objectives | Say the quest and objective when they change. Ignore a changing distance alone. |
| Genshin | Read interaction prompts | Say a stable visible action and target once when they appear or change. |
| Genshin | Read highlighted items | Say the reliably detected selection in supported inventories, character lists or menus. |
| Genshin | Read item descriptions | Read the detail panel after selection settles, even if item-name announcements are off. |

Keep action buttons on the Accessibility page. Use native checkboxes and
buttons, a clear link back, and a save confirmation that preserves focus.
Shortcuts work only when that page has focus. Ignore auto-repeat and typing
in form fields. Test for browser and screen-reader conflicts. No global key
hooks, game inputs or assumptions about which machine runs the game.

## Delivery order

1. **Menu and first conversation** (2–3 engineering days). Ship the settings,
   accessible first-run controls, status, dialogue and control switches except
   Read screen. Use the existing repeat and pause paths. Test two setups
   independently — just numbered choices, then just longer lists. Replay the
   seven-option Katheryne prompt from `rec_20260809_143259`. The top option
   was once cropped off and wrapped rows once merged, so check the actual
   option boundaries and order, including “Claim Daily Commission Reward”.
   Leaving the prompt must stop the remaining options. Never infer which
   option is highlighted from its position in the OCR output.
2. **Read screen** (1–2 days). On request, bypass the change gate and regional
   crop for one full frame. Serialize with the existing OCR daemon. Group
   text by panel and row, then read in order with the narrator. Start with
   a stationary quest detail page and inventory. Report no text, missing
   capture or paused reader explicitly. A second request replaces the first.
   Keep this separate from casting, story history and automatic dedupe. Do
   not save a screenshot or dump arbitrary screen text into the session log.
3. **Objectives and interactions** (2–4 days after sample capture). Collect
   examples of a quest changing, a distance ticking down and a prompt
   disappearing and returning. Define regions in `tools/profiles/genshin.py`.
   Check that the change gate sees HUD changes even when the dialogue area
   is static. Prefer dialogue and game voiceover. Drop a stale prompt instead
   of reading it after the player walks away.
4. **Selected items and descriptions** (2–4 days for the first screen).
   Start with one inventory tab. Compare adjacent selections, rapid scrolling
   and a page with no selection. Require visible evidence of focus or a
   matching detail panel. If focus is ambiguous, stay silent and leave Read
   screen available. Add character selection and other menus one screen at
   a time once each has its own recording and regression cases.

Estimates exclude collecting recordings and tester feedback. After step 1,
ask the volunteer which platform, screen reader and capture arrangement they
use. Have them find the menu, enable just the features they want, hear a
prompt, repeat it, stop it and turn the extras off. Record where they need
sighted help and which announcements compete with the game's audio. Use that
feedback to prioritize the remaining steps.

## Implementation and release checks

- Store preferences under `settings.accessibility` in `voices.json`. Missing
  or malformed values mean off. No migration or manual edit. Validate known
  keys in `tools/webui.py`, send changes through the command queue and save
  from `live.py` using `save_voices`. Confirm only after a successful save.
  On failure show the error and retain the previous working state.
- Check the master switch and the individual setting at execution time,
  including commands from stale tabs. Cancel pending work for a disabled
  feature, discard late OCR or synthesis results and release disabled
  shortcuts. Preserve unrelated speech, recording and the reader's pause state.
- Extend the existing pending-choice path in `live.py`. Keep spoken numbering
  and speaker prefixes out of raw text, casting and per-option echo suppression.
  Test that selecting an option still suppresses its immediate dialogue echo.
- Add hardware-free `tools/test_*.py` cases for missing settings, all off,
  master off with saved preferences, independent toggles, reset, restart,
  failed saves and disabling mid-read. Replay the same scenes with settings
  absent and disabled. Compare spoken lines, skips, choices and OCR counts
  against the baseline. Include a teleport map as a false-positive check.
- Verify keyboard-only setup with VoiceOver on macOS and NVDA on Windows.
  Check that dashboard refreshes leave focus in place. Verify that a screen
  reader can find the controls without automatic announcements enabled.
  Update the README, settings reference and Unreleased changelog as features ship.

## Separate work

Chinese support needs its own OCR, text processing, voice and pronunciation
evaluation with fluent testers. If supported, expose an explicit language
choice in Accessibility and retain English by default. Keep combat tracking,
pathfinding, directional guidance and gameplay automation outside this plan.
Visible text alone cannot establish a safe route or reliably locate enemies.

## Keyboard and screen reader checks

The offline preview and the live dashboard answer different questions.
The first asks whether the words and controls make sense. The second asks
whether a player can find and use those controls while the dashboard polls.
Record the OS, browser, screen reader versions, commit and the first step
that needed help. No game, account or desktop capture is needed.

### Offline preview (about five minutes)

1. Start NVDA before opening `preview/index.html` from an extracted copy.
   The page should be quiet until you press a button. Use Tab to find
   **Test sound**. On macOS with VoiceOver, Safari may require Option+Tab.
2. Press Enter. Check that the narrator is audible and NVDA does not also
   read the transcript. Find **Start story**, then **Next scene**. The
   first voice should introduce Mira. The second should count three options.
3. Stop partway through a choice. Repeat it. Use **Read screen**, then
   **Repeat last line**. The numbered list should return. Find the
   **Transcript** heading and check the order against what you heard.
4. In **Preview settings**, turn off names and numbers. Replay the choices,
   move back to Mira and compare. Enable automatic playback, replay and try
   pausing between scenes. Check that Stop prevents the next scene.
5. Listen for the new quest objective after the key description. Under
   **What worked for you?**, note confusing interruptions, missed prompts
   or words that need more space. Choose **Save notes as text** and check
   the downloaded file. Reload and confirm that preferences and notes reset.
6. In NVDA browse mode, try H and Shift+H to move between headings. Turn
   on the optional shortcuts. In browse mode and again in focus mode,
   press Alt+Shift with P, S, D and R on a physical keyboard from a playback
   button. Record which keys reach the page. Leave shortcuts off if they
   collide with a browser, keyboard layout or screen reader command.

### Live dashboard (about ten minutes, installed reader)

1. With the reader paused, Tab to **Skip to capture devices** and press
   Enter. Repeat with **Skip to Test TTS**. Test speech without typing
   first, then enter a line and listen. Check that the paused preview
   contributes no empty link to NVDA's elements list.
2. Find **Accessibility**. Choose names, numbering, Repeat, Stop and reader
   status. Save. Focus should stay on Save. Tab past Reset to **Go to
   playback controls**. Press Enter. Repeat with no prior story should
   explain why it cannot play. Stop should confirm once.
3. Leave focus on each available recording link, replay button and cast
   checkbox for several refreshes. Check that NVDA still names the same
   control and its character or time. There should be no chatter from
   uptime, the audio meter or an unchanged reader status. Check at 200%
   browser zoom. Use Escape to dismiss a screenshot preview.
4. Disable the master switch, save and re-enable. The individual choices
   should survive. Restore the initial preferences when done. Stop the
   reader and check for one disconnect announcement, then reconnect.
   Expect the current state when status announcements are on and a single
   “Reconnected” when they are off. The next poll should stay quiet.

### Reproducing the automated audit

The plain Python tests need no browser. Optional browser checks use Node
with `playwright` and `axe-core` available to Node, plus a Playwright browser.
Run `node tools/browser_checks/dashboard.cjs` and
`node tools/browser_checks/preview.cjs`. Set `BROWSER` to `webkit` or
`firefox` to repeat with another engine. `BROWSER_PATH` can select a
compatible local browser executable.
The dashboard test uses Flask's test client, a temporary configuration,
fictional devices and intercepted requests. It does not connect to a live
reader. The preview test plays local MP3s and accepts a second HTML file to
check alongside the extracted folder.

Use `python tools/build_preview.py --bundle ../HoyoVoice-Accessibility-Preview.zip`
for a tester download with a plain text introduction and notices. For the
HTML alone, use `python tools/build_preview.py --standalone ../preview-copy.html`.
Both use the standard library and already rendered audio. Use the project Python
with `--check` to compare the included text to the current reader. Only use
`--render` after editing the fictional inputs or intentionally updating
the clips. It needs the local Kokoro model and ffmpeg.

On 2026-12-28, axe found low contrast, missing field and select labels,
empty table headers, an unnamed link and missing landmark coverage on the
populated dashboard. Chromium, Firefox and WebKit passed the revised fixture
at desktop width and reflow checks at 640 and 320 CSS pixels. Both the
extracted preview and single-file version played the story, stopped and
resumed, and saved notes locally in all three engines.

The Windows report for `c5c9a8d` covered Edge 159 and NVDA 2026.3. Both
preview formats played all eight scenes with no HTTP requests. NVDA logged
no duplicate transcript speech during the sampled clips, and focus survived
dashboard updates. Windows blocked simulated keystrokes through NVDA, so
physical shortcuts, heading navigation, NVDA+F7 and listening for overlap
still need a person. Retest the new connection and setup announcements on
Windows. The browser checks count live region updates. Confirm the spoken
result with NVDA.
