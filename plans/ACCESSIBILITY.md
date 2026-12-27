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
| Dialogue | Read longer choice lists | Include recognized prompts with three or more options. Keep the existing speaker and screen checks. |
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
