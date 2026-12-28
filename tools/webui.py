"""HoyoVoice dashboard — local web UI served from live.py.

Log (with voice used + screenshot hover-previews), casting with instant
re-read and per-character mute, pause/resume, test speech, analytics.
"""
import functools
import json
import logging
import math
import os
import platform
import re
import socket
import stat
import sys
import threading
import time
import traceback
import uuid
from collections import Counter
from concurrent.futures import Future, TimeoutError
from datetime import datetime
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from flask import Flask, Response, jsonify, request, send_from_directory

import accessibility
from cast_list import Conflicts, export_cast, parse_request
from profiles import PROFILES, profile_choices

VERSION = "0.17.0"  # x-release-please-version


@functools.lru_cache(maxsize=1)
def _build_id():
    """VERSION plus the git commit it is actually running from —
    "0.11.0 (<sha>)", with "-dirty" when tracked files differ from it.

    LAZY and memoized, never at import: hoyovoice.py imports this module
    for two constants on every status/stop/log call, and the two git
    subprocesses measured ~180ms per CLI invocation — only a process
    that actually renders the dashboard or the log pays for the sha.

    VERSION only changes at release time, so a mid-cycle session
    otherwise reports the PREVIOUS release's number: the 2026-08-13
    Windows log said 0.10.4 while running ~45 commits past it, and the
    log couldn't say which fixes were actually in play. Git is how both
    machines deploy (fix in repo, push, pull), so it's present; anything
    going wrong falls back to the bare version. -uno on the dirty check:
    tracked modifications only — untracked local files (voices.json is
    gitignored anyway, but notes and scratch aren't) don't mean the CODE
    differs from the sha."""
    import shutil
    import subprocess
    # (imports local: this runs at most once, and CLI invocations that
    # never render skip it entirely)
    # absolute path, not bare "git": Windows CreateProcess searches the
    # application directory before PATH, so a git.exe dropped beside the
    # app would otherwise win
    git = shutil.which("git")
    if not git:
        return VERSION
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    kw = {"cwd": root, "capture_output": True, "text": True, "timeout": 5}
    if sys.platform == "win32":
        kw["creationflags"] = 0x08000000            # CREATE_NO_WINDOW
    try:
        # if this checkout is vendored inside some LARGER repo, rev-parse
        # walks up and reports that repo's sha and dirt — ours or nothing
        top = subprocess.run([git, "rev-parse", "--show-toplevel"],
                             **kw).stdout.strip()
        if not top or os.path.realpath(top) != os.path.realpath(root):
            return VERSION
        sha = subprocess.run([git, "rev-parse", "--short", "HEAD"],
                             **kw).stdout.strip()
        if not sha:
            return VERSION
        dirty = subprocess.run([git, "status", "--porcelain", "-uno"],
                               **kw).stdout.strip()
        return f"{VERSION} ({sha}{'-dirty' if dirty else ''})"
    except Exception:
        return VERSION


# single source of truth (hoyovoice.py reads it); env override lets
# tools/replay.py run beside a live instance without a port collision
DASHBOARD_PORT = int(os.environ.get("HOYOVOICE_PORT", "8470"))
# ffmpeg/format chatter that buries the interesting lines (hoyovoice.py
# imports this so the CLI and the download filter identically)
LOG_NOISE = re.compile(
    "pixel format|Supported|uyvy|yuyv|nv12|0rgb|bgr0|in#0|Fetching|vad: chunks")
LOG_TAIL_LINES = 4000
# ...and read at most this many bytes off the END of it. A session that
# runs all evening writes a console log of unbounded size, and the
# download read the whole thing into memory before filtering it down to
# the last 4000 lines — on the serving thread, with the dashboard polling
# it every second.
LOG_TAIL_BYTES = 8 << 20

VOICE_CATALOG = [
    "af_heart", "af_alloy", "af_aoede", "af_bella", "af_jessica", "af_kore",
    "af_nova", "af_river", "af_sarah", "af_sky",
    "am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam", "am_michael",
    "am_onyx", "am_puck", "am_santa",
    "bf_alice", "bf_emma", "bf_isabella", "bf_lily",
    "bm_daniel", "bm_fable", "bm_george", "bm_lewis",
    # The model's non-English voices. Both runtimes pin the phonemizer to
    # American English (lang_code="a" / lang="en-us"), so these speak English
    # text as differently-accented speakers — a timbre choice, not a language
    # switch. Prefixes: e Spanish, f French, h Hindi, i Italian, j Japanese,
    # p Portuguese, z Mandarin.
    "ef_dora", "em_alex", "em_santa",
    "ff_siwis",
    "hf_alpha", "hf_beta", "hm_omega", "hm_psi",
    "if_sara", "im_nicola",
    "jf_alpha", "jf_gongitsune", "jf_nezumi", "jf_tebukuro", "jm_kumo",
    "pf_dora", "pm_alex", "pm_santa",
    "zf_xiaobei", "zf_xiaoni", "zf_xiaoxiao", "zf_xiaoyi",
    "zm_yunjian", "zm_yunxi", "zm_yunxia", "zm_yunyang",
]  # af_nicole omitted: broken in the packaged model

STYLE = """
*{box-sizing:border-box}
body{font:14px/1.45 system-ui,sans-serif;background:#14151a;color:#e8e8ec;margin:0;padding:16px}
:focus-visible{outline:3px solid #ffd479;outline-offset:2px}
label.muted{color:#b5b8c4}
.skip{position:absolute;left:-9999px}
.skip:focus{left:12px;top:8px;background:#14151a;color:white;padding:12px;z-index:20}
h1{font-size:18px;margin:0 0 12px}h2{font-size:14px;color:#9aa;margin:18px 0 6px}
.toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.toolbar h1{margin:0 6px 0 0}
a{color:#9ec6ff}
select,input,textarea,button,.btn{max-width:100%;min-height:34px;vertical-align:middle}
input[type=checkbox]{min-height:0;width:18px;height:18px;accent-color:#afceff}
button,.btn{min-width:34px}
select:focus-visible,button:focus-visible,input:focus-visible,a:focus-visible{outline-offset:1px}
[hidden]{display:none!important}
table select{max-width:16rem}
.tableScroll{overflow:auto}
.tableScroll:focus-within{scroll-padding:6px}
#recordings a{overflow-wrap:anywhere;max-width:100%}
#recordings:empty{display:none}
#casting,#log{min-width:32rem}
#log td{overflow-wrap:anywhere}
#log .shot{display:inline-block;padding:5px}
#log button{margin:2px}
#casting td:first-child{overflow-wrap:anywhere}
#engineButtons{flex-wrap:wrap;max-width:100%}
@media (max-width:640px){
  body{padding:10px}
  button,a.btn,select{min-height:44px;margin-block:3px}
  .toolbar a.btn{display:inline-flex;align-items:center}
  #castDialog footer{flex-wrap:wrap}
  #engineButtons button{padding:5px 8px}
}
@media (forced-colors:active){:focus-visible{outline-color:Highlight}}
table{border-collapse:collapse;width:100%}td,th{padding:4px 8px;text-align:left;border-bottom:1px solid #26272e;vertical-align:top}
.act-spoken{color:#7ec97e}.act-skip{color:#a2a8b4}.act-yield{color:#d9a441}.act-always{color:#a2a8b4}
.act-choice{color:#8ab4f8}
select,input,textarea,button{background:#1e2027;color:#e8e8ec;border:1px solid #7d8494;border-radius:6px;padding:4px 8px}
button{cursor:pointer}button:hover{border-color:#7ec97e}
a.btn{display:inline-block;background:#1e2027;color:#e8e8ec;border:1px solid #7d8494;border-radius:6px;padding:4px 8px;font-size:13px;text-decoration:none}
a.btn:hover{border-color:#7ec97e}
.pill{display:inline-block;background:#1e2027;border-radius:10px;padding:2px 10px;margin:2px 6px 2px 0;font-size:12px}
.muted{color:#b5b8c4}.voice{color:#8ab4f8}
.live{color:#7ec97e}.paused{color:#ff9d97}
#enginePanel{background:#1b1e26;border:1px solid #383e4c;border-radius:10px;padding:12px 14px;margin:0 0 15px}
#sayText{font:inherit;vertical-align:middle;resize:vertical;width:min(29em,92%)}
#enginePanel h2{margin:0;color:#f1f3f9;font-size:15px}
#engineRow{display:flex;align-items:center;gap:10px 16px;flex-wrap:wrap;justify-content:space-between}
#engineButtons{display:flex;gap:3px;background:#12141a;padding:3px;border-radius:8px}
#engineButtons button{padding:7px 13px;background:transparent;color:#c8cdd9;border:1px solid transparent;font-weight:600}
#engineButtons button[aria-pressed=true]{background:#afceff;color:#112447}
#engineButtons button:enabled:hover{border-color:#afceff}
#engineButtons button:disabled{cursor:default}
#engineInfo,#engineError,#engineHelp{margin:7px 0 0;line-height:1.45;overflow-wrap:anywhere}
#engineHelp{color:#bac1d0;font-size:13px}
#engineInfo{color:#a1e2bc;font-weight:600}
#engineInfo[data-state=loading]{color:#afceff}
#engineInfo[data-state=fallback],#engineError{color:#ffd479}
#enginePanel a{color:#afceff}
#sentenceRow{border-top:1px solid #383e4c;margin-top:10px;padding-top:10px}
#enginePanel label{display:flex;align-items:center;gap:8px;font-weight:600;cursor:pointer}
#combineSentences,#qwenRealtime,#qwenPredict,#qwenCombat,#adaptiveOCR{width:17px;height:17px;accent-color:#afceff;margin:0}
#sentenceHelp,#realtimeHelp,#predictHelp,#combatHelp,#scanHelp{margin:5px 0 0 25px;color:#bac1d0;font-size:13px;line-height:1.45}
.cols{display:flex;flex-wrap:wrap;gap:20px;align-items:flex-start;margin-top:8px}
.cols>div:first-child{flex:1;min-width:min(100%,340px);max-width:100%}
.cols>div:last-child{flex:0 1 480px;min-width:0;max-width:100%}
.castwrap{max-height:280px;overflow:auto;border:1px solid #26272e;border-radius:8px}
.castwrap table{margin:0}
#castDialog{background:#14151a;color:inherit;border:1px solid #454854;border-radius:12px;width:min(720px,85vw)}
#castDialog::backdrop{background:#000a}
#castDialog label{display:block;padding:7px;border:1px solid #454854;border-radius:6px;cursor:pointer}
#castDialog label:has(:checked){background:#20384f;border-color:#8ab4f8}
#castDialog th,#castDialog td{vertical-align:middle;overflow-wrap:anywhere}
#castDialog thead th{position:sticky;top:0;background:#14151a}
#castDialog footer{display:flex;gap:8px;align-items:center;margin-top:12px}
#castDialog button:disabled{opacity:.45;cursor:default}
#recordings{max-height:110px;overflow-y:auto;border:1px solid #26272e;border-radius:8px;padding:6px}
#recordings .pill{display:block;margin:2px 0;width:fit-content}
.shot{position:relative;text-decoration:none}
.shot img{display:none;position:absolute;right:0;bottom:22px;width:340px;border:1px solid #444;border-radius:6px;z-index:10}
.shot:not(.dismissed):is(:hover,:focus-visible) img{display:block;max-width:70vw;pointer-events:none}
@media(min-width:560px){.tableScroll:has(#log){overflow:visible}}
"""

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>HoyoVoice</title><style>__STYLE__</style></head><body>
<main>
<a class="skip" href="#vidDev">Skip to capture devices</a>
<a class="skip" href="#sayText">Skip to Test TTS</a>
<div class="toolbar">
<h1>HoyoVoice <span class="muted" style="font-size:12px;font-weight:normal">v__VERSION__</span></h1>
<button id="observeBtn" disabled onclick="toggleObserve()">Checking reader…</button>
<button id="recordBtn" disabled onclick="toggleRecord()">Record</button>
<button onclick="requestControl('/api/screenshot',{})" title="Save the current frame (full size, with its OCR blocks as .json) to the recordings folder"><span aria-hidden="true">📷</span> Screenshot</button>
<a class="btn" href="/setup">Setup guide</a>
<a class="btn" href="/accessibility">Accessibility</a>
<a class="btn" href="/preview/">Try accessibility preview</a>
</div>
<div id="commandError" role="alert" class="paused"></div>
<div id="readerAnnouncement" aria-live="polite" aria-atomic="true" style="position:absolute;clip-path:inset(50%)"></div>

<div class="cols">
  <div>
    <div id="status" class="muted" style="font-size:16px;margin-bottom:10px"></div>
    <section id="enginePanel" aria-labelledby="engineTitle">
      <div id="engineRow">
        <h2 id="engineTitle">Dialogue engine</h2>
        <div id="engineButtons" role="group" aria-labelledby="engineTitle">
          <button id="useQwen" type="button" aria-pressed="false" disabled onclick="switchEngine('qwen')">Qwen3-TTS</button>
          <button id="useKokoro" type="button" aria-pressed="false" disabled onclick="switchEngine('kokoro')">Kokoro</button>
        </div>
      </div>
      <p id="engineInfo" role="status">Checking the reader…</p>
      <p id="engineError" role="alert" hidden></p>
      <p id="engineHelp">Switch for this session. <a href="#sayText">Test TTS</a> uses the dialogue engine.
        Menus, screen reading and voice design use Kokoro. <b>(qw)</b> Qwen · <b>(ko)</b> Kokoro</p>
      <div id="sentenceRow" hidden>
        <label><input type="checkbox" id="qwenRealtime" aria-describedby="realtimeHelp"
          onchange="updateEngine('/api/qwen-realtime',{enabled:this.checked})">Qwen Realtime</label>
        <p id="realtimeHelp"></p>
        <div id="predictRow" hidden>
          <label><input type="checkbox" id="qwenPredict" aria-describedby="predictHelp"
            onchange="updateEngine('/api/qwen-predict',{enabled:this.checked})">Predict dialogue</label>
          <p id="predictHelp"></p>
          <label><input type="checkbox" id="qwenCombat" aria-describedby="combatHelp"
            onchange="updateEngine('/api/qwen-combat',{enabled:this.checked})">Genshin combat mode</label>
          <p id="combatHelp"></p>
        </div>
        <label><input type="checkbox" id="combineSentences" aria-describedby="sentenceHelp"
          onchange="updateEngine('/api/qwen-combine',{enabled:this.checked})">Combine sentences</label>
        <p id="sentenceHelp">Qwen reads up to 200 characters in one take. Speech may start later.
          Uncheck to hear each sentence separately.</p>
      </div>
      <div style="margin-top:12px">
        <label><input type="checkbox" id="adaptiveOCR" disabled aria-describedby="scanHelp"
          onchange="updateEngine('/api/adaptive-ocr',{enabled:this.checked})">Adaptive OCR</label>
        <p id="scanHelp"></p>
      </div>
    </section>
    <h2 style="margin-top:0">Analytics</h2><div id="metrics"></div>
    <h2 id="castHeading">Casting</h2>
    <p class="muted">Muted skips this character. Always reads every line, even during game speech.</p>
    <a class="skip" href="#sayText">Skip casting</a>
    <div style="margin-bottom:6px">
      <input id="castSearch" aria-label="Search cast" placeholder="search cast… (fuzzy: 'zhl' finds Zhongli)" size="28" autocomplete="off" oninput="filterCast()">
      <span id="castCount" class="muted" role="status"></span>
    </div>
    <div class="castwrap tableScroll" role="region" tabindex="0" aria-labelledby="castHeading">
    <table id="casting" aria-labelledby="castHeading"><thead><tr><th>character</th><th>voice</th><th id="qwenCol" hidden title="The Qwen voice for dialogue. It belongs to the Kokoro voice, so it applies to every character cast to that voice. Kokoro keeps the voice on Kokoro.">Qwen voice</th><th>muted</th><th>always</th><th>remove</th></tr></thead><tbody></tbody></table>
    </div>
    <div style="margin-top:8px">
      <label class="muted" for="newChar">Add cast</label>
      <input id="newChar" placeholder="exact nameplate name…" size="16" autocomplete="off">
      <select id="newVoice" aria-label="Voice for new character"></select>
      <button onclick="addChar()">Add character</button>
    </div>
    <div style="margin-top:8px">
      <a class="pill" href="/api/cast/export" download>⤓ Export cast</a>
      <select id="castMode" aria-label="Cast import mode">
        <option value="merge">Merge</option><option value="replace">Replace all</option>
      </select>
      <input hidden type="file" id="castFile" accept=".json,application/json" onchange="importCast(this)">
      <button id="castImport" onclick="document.getElementById('castFile').click()">Import cast…</button>
      <dialog id="castDialog" aria-labelledby="castTitle">
        <form method="dialog">
          <h2 id="castTitle">Resolve cast conflicts</h2>
          <p id="castPrompt"></p>
          <div style="max-height:55vh;overflow:auto">
            <table style="table-layout:fixed"><thead><tr><th>Entry</th><th>Keep local</th><th>Use file</th></tr></thead>
              <tbody id="castChoices"></tbody>
            </table>
          </div>
          <footer><span id="castProgress" style="flex:1" aria-live="polite"></span>
            <button value="cancel" formnovalidate>Cancel</button>
            <button value="apply" disabled>Apply import</button>
          </footer>
        </form>
      </dialog>
      <div id="castResult" class="muted" role="status"></div>
    </div>
    <div style="margin-top:8px">
      <h2><label for="sayText">Test TTS</label></h2>
      <textarea id="sayText" rows="2" placeholder="Paste one speaker’s dialogue, including line breaks…" autocomplete="off"></textarea>
      <select id="sayVoice" aria-label="Test voice"></select>
      <button onclick="say()">Speak</button>
      <div role="status" id="sayResult"></div>
      <div id="qwenStatus" class="voice" hidden></div>
    </div>
    <div style="margin-top:8px">
      <a href="/voices" style="color:#8ab4f8" title="Design, audition, blend and import voices">Kokoro voice designer &amp; audition studio →</a>
    </div>
  </div>
  <div>
    <div style="margin-bottom:6px">
      <h2 style="margin-top:0">Capture devices</h2>
      <label class="muted" for="vidDev">Video</label> <select id="vidDev"></select>
      <label class="muted" for="audDev">Audio input</label> <select id="audDev"></select>
      <label class="muted" for="outDev" title="Where HoyoVoice speaks. Leave on System default to follow Windows.">Speaks to</label>
      <select id="outDev"></select>
      <button onclick="applyDev()">Apply</button>
      <div id="deviceResult" role="status" class="muted"></div>
    </div>
    <div style="margin-bottom:6px">
      <label class="muted" for="gameSel">Game</label> <select id="gameSel" onchange="setGame()"></select>
      <span class="muted" id="gameActive"></span>
    </div>
    <a id="previewLink" hidden href="/live.jpg" target="_blank"><img id="preview" alt="Open live capture in a new tab" style="width:100%;border-radius:8px;border:1px solid #26272e"></a>
    <div id="previewOff" style="display:none;width:100%;aspect-ratio:16/9;border-radius:8px;border:1px solid #26272e;background:#0c0d10;color:#ff9d97;align-items:center;justify-content:center;font-size:15px">reader paused · capture active</div>
    <h2 id="recordingHeading">Recordings and screenshots</h2>
    <div style="margin-top:6px"><label class="muted" for="recDir">Save to</label>
      <input id="recDir" size="24" autocomplete="off"><button id="recSet" onclick="setRecDir()">Set folder</button></div>
    <div id="recordings" role="region" tabindex="0" aria-labelledby="recordingHeading" class="muted" style="margin-top:6px">none yet</div>
  </div>
</div>

<div class="toolbar"><h2 id="logHeading">Log</h2>
<button id="toggleLog" aria-expanded="true" aria-controls="logRegion" onclick="toggleLog()">Hide log</button>
<button onclick="requestControl('/api/clearlog',{})" title="Empty the log and forget the recent-lines window, so replayed content is read again instead of being skipped as a repeat">Clear log</button>
<a class="btn" href="/log.txt" download title="Download this session's decisions + console log as a text file">⤓ Download log</a></div>
<div id="logRegion" class="tableScroll" tabindex="0" role="region" aria-labelledby="logHeading">
<table id="log" aria-labelledby="logHeading"><thead><tr><th>time</th><th>speaker</th><th>line</th><th>voice</th><th>action</th><th>controls</th></tr></thead><tbody></tbody></table>
</div></main>

<script>
let hidden=false, observing=false, recOn=false, lastCastFp='', lastFiles=null;
let lastVoicesFp='', lastLogFp='';
async function requestControl(url,body){
  const error=document.getElementById('commandError');
  error.textContent='';
  try{
    if(!(await post(url,body)).ok) throw Error();
  }catch{error.textContent='Could not send the command. Check the reader and try again.';}
}
function toggleRecord(){requestControl('/api/record',{on:!recOn});}
async function setRecDir(){
  const r=await post('/api/recdir',{dir:document.getElementById('recDir').value});
  if(!r.ok) alert((await r.json()).error||'Could not change folder.');
}
function setGame(){post('/api/game',{game:document.getElementById('gameSel').value});}
const deviceFields={video:'vidDev',audio:'audDev',output:'outDev'};
async function applyDev(){
  const changes={}, result=document.getElementById('deviceResult');
  for(const [key,id] of Object.entries(deviceFields)){
    const el=document.getElementById(id);
    if(el.options.length && el.value!==el.dataset.current) changes[key]=el.value;
  }
  if(!Object.keys(changes).length){result.textContent='No device changes.';return;}
  result.textContent='Sending device changes…';
  try{
    const response=await post('/api/device',changes);
    if(!response.ok) throw Error();
    for(const [key,id] of Object.entries(deviceFields)){
      if(key in changes) document.getElementById(id).dataset.current=changes[key];
    }
    result.textContent='Changes requested. Capture changes wait for recording to finish.';
  }catch{result.textContent='Could not change devices. Check the reader and try again.';}
}
async function loadDevices(){
  try{
    const d=await (await fetch('/api/devices')).json();
    const fill=(id,list,cur,output=false)=>{
      const el=document.getElementById(id);
      el.replaceChildren();
      if(output) el.add(new Option('System default',''));
      // Applying a headphone change must never switch an unplugged capture
      // card to the first camera or microphone in the OS device list.
      if(cur&&!list.includes(cur)) el.add(new Option(cur+' (not found)',cur));
      for(const name of list) el.add(new Option(name,name));
      el.value=cur;
      el.dataset.current=cur;
    };
    fill('vidDev',d.video,d.current_video);
    fill('audDev',d.audio,d.current_audio);
    fill('outDev',d.output||[],d.current_output||'',true);
    if(!d.video.length||!d.audio.length) document.getElementById('deviceResult').textContent=
      'Missing capture inputs. Use the setup guide to refresh devices or try the accessibility preview.';
  }catch(e){
    document.getElementById('deviceResult').textContent='Cannot list devices. Check the reader and open the setup guide.';
  }
}
loadDevices();
setInterval(()=>{if(observing)document.getElementById('preview').src='/live.jpg?'+Date.now();},600);
// A poll must not remove a focused button, link or picker from under Tab.
function interacting(id){return document.getElementById(id).contains(document.activeElement);}
function post(url,body){return fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});}
let switching=false, engineVersion=0;
function showEngine(s){
  const info=document.getElementById('engineInfo'), qw=document.getElementById('useQwen'),
        ko=document.getElementById('useKokoro');
  const state=s.dialogue_engine, isQwen=state==='qwen'||state==='loading';
  const mode=s.qwen_realtime?'Qwen Realtime':'Qwen3-TTS';
  const text=state==='fallback'?s.qwen_status:
    state==='loading'?'Loading '+mode+'…':
    isQwen?mode+' ready':s.setup_hint?'Kokoro active. '+s.setup_hint:'Kokoro active';
  info.dataset.state=state;
  if(info.textContent!==text) info.textContent=text;
  qw.setAttribute('aria-pressed',String(isQwen));
  ko.setAttribute('aria-pressed',String(!isQwen));
  const label=state==='fallback'?'Retry Qwen3-TTS':'Qwen3-TTS';
  if(qw.textContent!==label) qw.textContent=label;
  qw.disabled=switching||!s.can_switch_engine||isQwen||!!s.setup_hint;
  ko.disabled=switching||!s.can_switch_engine||state==='kokoro';
  const combine=document.getElementById('combineSentences');
  document.getElementById('sentenceRow').hidden=!isQwen;
  const rt=document.getElementById('qwenRealtime');
  rt.checked=!!s.qwen_realtime;
  rt.disabled=switching||!s.can_switch_engine||!isQwen||(!rt.checked&&!!s.realtime_hint);
  document.getElementById('realtimeHelp').textContent=(!rt.checked&&s.realtime_hint)||
    'Streams audio as it is generated. Reads wrapped rows and sentences together. Switching reloads Qwen.';
  const prediction=s.prediction||{};
  const predict=document.getElementById('qwenPredict');
  document.getElementById('predictRow').hidden=!rt.checked;
  predict.checked=!!prediction.enabled;
  predict.disabled=switching||!s.can_switch_engine||!rt.checked;
  document.getElementById('predictHelp').textContent=prediction.enabled?
    'Prepares a unique TextMap match or a visible combat line silently and verifies it before playback. '+
    prediction.map+' · '+prediction.prepared+' prepared · '+prediction.used+' played · '+
    prediction.discarded+' discarded':
    'Off for this session. Enable to prepare live dialogue using a local TextMap.';
  if(prediction.last_ms!=null){
    document.getElementById('predictHelp').textContent+=' · Last line ('+prediction.last_mode+
      ') '+prediction.last_ms+' ms from full text to playback';
  }
  const scan=s.adaptive_ocr||{};
  const check=document.getElementById('adaptiveOCR');
  check.checked=!!scan.enabled;
  check.disabled=switching||!s.can_switch_engine||!!s.recording||!!s.finalizing;
  const status=scan.enabled?
    [(scan.target?'Target '+scan.target+' scans/s':'Background OCR paused'),
      scan.target?scan.fps+' scans/s measured':'',
      scan.region_ms==null?'':'Region '+scan.region_ms+' ms',
      scan.full_ms==null?'':'Full '+scan.full_ms+' ms',
      scan.age_ms==null?'':'Scan to reader '+scan.age_ms+' ms',
      scan.replaced+' superseded',scan.expired+' expired'].filter(Boolean).join(' · '):
    (scan.failed?'Background OCR stopped. Using standard OCR.':
      'Scans in the background and speeds up during dialogue. Switching briefly restarts video capture.');
  document.getElementById('scanHelp').textContent=status+
    (s.recording||s.finalizing?' Finish recording to change this setting.':'');
  const c=s.combat||{};
  const combat=document.getElementById('qwenCombat');
  combat.checked=!!c.enabled;
  combat.disabled=predict.disabled;
  const help=document.getElementById('combatHelp');
  help.textContent='Prioritize bottom subtitles while the HP bar is visible. Short calls can start after two matching reads.';
  if(c.enabled){
    help.textContent=(c.scanning?'HP bar detected':'Waiting for Genshin HP bar')+
      ' · '+c.accelerated+' fast starts · '+c.voiced+' voiced skips · '+c.fleeting+' single reads'+
      (scan.enabled||c.bottom_ms==null?'':' · Bottom OCR '+c.bottom_ms+' ms')+
      (scan.enabled||c.full_ms==null?'':' · Full OCR '+c.full_ms+' ms');
  }
  combine.checked=rt.checked||!!s.combine_sentences;
  combine.disabled=rt.checked||switching||!s.can_switch_engine||!isQwen;
  document.getElementById('sentenceHelp').hidden=rt.checked;
}
function switchEngine(engine){return updateEngine('/api/dialogue-engine',{engine});}
async function updateEngine(url,body){
  if(switching) return;
  switching=true;
  engineVersion++;
  const err=document.getElementById('engineError');
  err.hidden=true;
  document.getElementById('useQwen').disabled=document.getElementById('useKokoro').disabled=true;
  document.getElementById('combineSentences').disabled=document.getElementById('qwenRealtime').disabled=document.getElementById('qwenPredict').disabled=document.getElementById('qwenCombat').disabled=document.getElementById('adaptiveOCR').disabled=true;
  try{
    const res=await post(url,body);
    if(!res.ok) throw new Error((await res.json()).error);
  }catch(e){
    err.textContent=e.message||'Could not change dialogue settings. Check the reader.';
    err.hidden=false;
  }finally{
    switching=false;
    engineVersion++;
    refreshDashboard();
  }
}
function toggleObserve(){requestControl('/api/observe',{on:!observing});}
function toggleLog(){hidden=!hidden;document.getElementById('logRegion').hidden=hidden;
  const button=document.getElementById('toggleLog');
  button.textContent=hidden?'Show log':'Hide log';
  button.setAttribute('aria-expanded',String(!hidden));}
async function say(){
  const field=document.getElementById('sayText'), status=document.getElementById('sayResult');
  if(!field.value.trim()){status.textContent='Enter some text to speak.';field.focus();return;}
  const voice=document.getElementById('sayVoice').value;
  if(!voice){status.textContent='Waiting for voices. Try again in a moment.';return;}
  status.textContent='Sending test…';
  try{
    const response=await post('/api/say',{text:field.value,voice});
    status.textContent=response.ok?'Test requested.':'Could not request speech. Check the reader.';
  }catch{status.textContent='Reader disconnected. Start HoyoVoice and try again.';}
}
function resolveCast(rows,changed){
  const dialog=document.getElementById('castDialog'), body=document.getElementById('castChoices');
  const apply=dialog.querySelector('[value=apply]'), choices=Array(rows.length).fill(null);
  document.getElementById('castPrompt').textContent=(changed?'The cast changed. Review again. ':'')+
    (rows.length?'Choose one version for each entry.':'No conflicts remain. Apply this import?');
  body.replaceChildren();
  function update(){
    const left=choices.filter(x=>!x).length;
    apply.disabled=left>0;
    document.getElementById('castProgress').textContent=left?left+' left to resolve':'Ready to import';
  }
  rows.forEach(([kind,name,local,file],i)=>{
    const tr=body.insertRow(), title=document.createElement('th');
    title.scope='row';
    title.textContent=kind==='default'?name+' (default)':name;
    tr.append(title);
    [local,file].forEach((entry,j)=>{
      const label=document.createElement('label'), radio=document.createElement('input');
      radio.type='radio'; radio.name='entry'+i;
      const text=[entry.voice||'Unassigned'];
      if(kind==='character'){
        if(entry.voice)text.push(entry.speed+'×',entry.auto?'auto':'manual');
        text.push(entry.flag==='always_read'?'always':entry.flag==='always_voiced'?'muted':'normal');
      }
      radio.setAttribute('aria-label',(j?'Use file for ':'Keep local for ')+title.textContent+', '+text.join(', '));
      radio.onchange=()=>{choices[i]=j?'file':'local';update();};
      label.append(radio,' '+text.join(' · '));
      tr.insertCell().append(label);
    });
  });
  update();
  dialog.returnValue='';
  return new Promise(resolve=>{
    dialog.onclose=()=>resolve(dialog.returnValue==='apply'?choices:null);
    dialog.showModal();
  });
}
async function importCast(input){
  const file=input.files[0], mode=document.getElementById('castMode').value;
  input.value='';
  if(!file)return;
  document.getElementById('castMode').value='merge';
  const status=document.getElementById('castResult'), button=document.getElementById('castImport');
  const action=mode==='replace'?'Replace this cast? Local-only entries will be removed. You can review conflicts first.':
    'Merge into this cast? Local-only entries stay. You can review conflicts first.';
  if(!confirm(file.name+' — '+action))return;
  button.disabled=true;
  status.textContent='Importing…';
  try{
    let body=file;
    while(true){
      const response=await fetch('/api/cast/import?mode='+mode,{
        method:'POST',headers:{'Content-Type':'application/json'},body});
      const result=await response.json();
      if(response.status!==409){
        status.textContent=result.ok?'Cast saved · '+result.count+' assigned characters':result.error;
        break;
      }
      const choices=await resolveCast(result.conflicts,body!==file);
      if(!choices){status.textContent='Import cancelled.';break;}
      body=JSON.stringify({cast:JSON.parse(await file.text()),review:{token:result.token,choices}});
    }
  }catch(e){status.textContent='Could not confirm import. Check the dashboard connection and cast.';}
  finally{button.disabled=false;if(document.activeElement===document.body)button.focus();}
}
function addChar(){const n=document.getElementById('newChar').value.trim();
  if(!n) return;
  post('/api/assign',{character:n,voice:document.getElementById('newVoice').value});
  document.getElementById('newChar').value='';
  lastCastFp='';}
function replay(id){requestControl('/api/replay',{id:id});}
// fuzzy match: substring anywhere, or query chars appearing in order
// ("zhl" finds Zhongli). Case-insensitive.
function fuzzy(q,s){
  if(s.includes(q)) return true;
  let i=0;
  for(const c of s){if(c===q[i])i++;}
  return i===q.length;}
function filterCast(){
  const q=document.getElementById('castSearch').value.trim().toLowerCase();
  let shown=0,total=0;
  for(const tr of document.querySelectorAll('#casting tbody tr')){
    total++;
    const hit=!q||fuzzy(q,decodeURIComponent(tr.dataset.ch||'').toLowerCase());
    tr.style.display=hit?'':'none';
    if(hit)shown++;}
  document.getElementById('castCount').textContent=
    q?(shown+' of '+total+(shown?'':' — no match')):'';}
function esc(s){const d=document.createElement('div');d.textContent=s??'';return d.innerHTML.replace(/"/g,'&quot;');}
document.addEventListener('keydown',e=>{
  if(e.key==='Escape') document.querySelectorAll('.shot:hover,.shot:focus').forEach(a=>a.classList.add('dismissed'));
});
for(const event of ['focusin','mouseover']) document.addEventListener(event,e=>{
  e.target.closest('.shot')?.classList.remove('dismissed');
});
document.addEventListener('change',e=>{
  const t=e.target;
  if(t.dataset.role==='cast'&&t.value)
    post('/api/assign',{character:decodeURIComponent(t.dataset.ch),voice:t.value});
  if(t.dataset.role==='default'&&t.value)
    post('/api/default',{slot:t.dataset.slot,voice:t.value});
  if(t.dataset.role==='qwen'){
    // The choice belongs to the Kokoro voice. Show it on the other rows that
    // share the voice now, since the focused picker holds off the re-render.
    for(const el of document.querySelectorAll('#casting select[data-role="qwen"]'))
      if(el.dataset.voice===t.dataset.voice) el.value=t.value;
    post('/api/qwen-voice',{voice:t.dataset.voice,actor:t.value});
  }
  if(t.dataset.role==='mute'||t.dataset.role==='always'){
    // the two are opposites: ticking one clears the other in the row now,
    // since the focused checkbox holds off the re-render (live.py clears
    // it in voices.json too)
    const other=t.dataset.role==='mute'?'always':'mute';
    const sib=t.closest('tr').querySelector('[data-role="'+other+'"]');
    if(t.checked&&sib) sib.checked=false;
    post('/api/'+t.dataset.role,{character:decodeURIComponent(t.dataset.ch),
      [t.dataset.role==='mute'?'muted':'on']:t.checked});
  }
});
document.addEventListener('click',e=>{
  if(e.target.dataset.role==='del'){
    document.getElementById('castSearch').focus();
    lastCastFp='';   // force re-render on next poll
    post('/api/delete',{character:decodeURIComponent(e.target.dataset.ch)});
  }
});
let nextPoll;
function refreshDashboard(){
  clearTimeout(nextPoll);
  tick();
}
async function tick(){
  const version=engineVersion;
  try{
    const s=await (await fetch('/api/state')).json();
    if(switching||version!==engineVersion) return;
    showEngine(s);
    observing=s.observing;
    const qwenStatus=document.getElementById('qwenStatus');
    qwenStatus.hidden=!s.qwen_status;
    qwenStatus.textContent=s.dialogue_engine==='qwen'?'Last render: '+s.qwen_status:s.qwen_status||'';
    const announcement=document.getElementById('readerAnnouncement');
    const statusText=s.accessibility?.enabled && s.accessibility.status?s.reader_status:'';
    if(announcement.textContent!==statusText) announcement.textContent=statusText;
    const link=document.getElementById('previewLink');
    if(!observing&&interacting('previewLink')) document.getElementById('observeBtn').focus();
    link.hidden=!observing;
    document.getElementById('previewOff').style.display=observing?'none':'flex';
    const observeButton=document.getElementById('observeBtn');
    observeButton.disabled=false;
    const label=observing?'Pause':'Resume';
    if(observeButton.textContent!==label) observeButton.textContent=label;
    const st=document.getElementById('status');
    st.textContent=(observing?'· live · ':'· PAUSED · ')+s.metrics.uptime;
    st.className=observing?'live':'paused';
    const gs=document.getElementById('gameSel');
    if(!gs.options.length)
      gs.innerHTML=s.game.choices.map(g=>'<option value="'+g[0]+'">'+esc(g[1])+'</option>').join('');
    if(document.activeElement!==gs) gs.value=s.game.setting;
    // in auto mode the detected game is what actually matters — show it
    document.getElementById('gameActive').textContent=
      s.game.setting==='auto'?'· reading as '+s.game.active:'';
    recOn=s.recording;
    const rb=document.getElementById('recordBtn');
    rb.disabled=s.finalizing;
    const recLabel=s.finalizing?'Finishing recording…':recOn?'Stop recording':'Record';
    if(rb.textContent!==recLabel) rb.textContent=recLabel;
    rb.style.borderColor=recOn?'#e0605e':'';
    const rd=document.getElementById('recDir');
    if(document.activeElement!==rd) rd.value=s.rec_dir;
    rd.readOnly=!s.can_set_rec_dir;
    const setDir=document.getElementById('recSet');
    setDir.disabled=rd.readOnly;
    setDir.title=rd.readOnly?'Change folders on the HoyoVoice computer':'';
    const files=JSON.stringify(s.recordings);
    if(files!==lastFiles&&!interacting('recordings')){
      lastFiles=files;
      document.getElementById('recordings').innerHTML=
        s.recordings.length?s.recordings.map(r=>'<a class="pill" href="/recordings/'+
        encodeURIComponent(r.name)+'" download>'+esc(r.name)+' ('+r.mb+' MB)</a>').join(''):'none yet';
    }
    const m=s.metrics;
    document.getElementById('metrics').innerHTML=
      ['vad '+m.vad,'spoken '+m.spoken,'skipped(voiced) '+m.skipped_voiced,'yielded '+m.yielded,
       'synth avg '+m.synth_avg_ms+'ms','synth saved '+m.synth_saved,'ocr avg '+m.ocr_avg_ms+'ms',
       'ocr saved '+m.ocr_skipped,'lost frames '+m.lost_frames,
       'fused reads '+m.fused_reads,'snapped '+m.snapped,
       'anchor avg '+m.anchor_avg_ms+'ms','roi crops '+m.roi_crops,
       'lines/min '+m.lines_per_min].map(x=>'<span class="pill">'+x+'</span>').join('');
    const vname=x=>{const i=x.indexOf('_');
      const actor=s.qwen_voices?.[x];
      const name=x.charAt(i+1).toUpperCase()+x.slice(i+2)+' ('+x.slice(0,i).toUpperCase()+')';
      // A voice with its own Qwen voice print speaks dialogue as itself.
      if(actor===x) return name+' (qw)';
      // Otherwise Qwen speaks its dialogue with a borrowed preset. Either
      // way the saved Kokoro voice still handles screen reading.
      if(actor) return actor+' (qw) · '+x+' (ko)';
      return name+' (ko)';};
    const opts=v=>s.voices.map(x=>'<option value="'+esc(x)+'"'+(x===v?' selected':'')+'>'+esc(vname(x))+'</option>').join('');
    const qwenOn=s.dialogue_engine==='qwen'||s.dialogue_engine==='loading';
    document.getElementById('qwenCol').hidden=!qwenOn;
    const qwenPick=(voice,name)=>{
      if(!qwenOn) return '';
      if(!voice) return '<td></td>';
      const cur=s.qwen_overrides[voice]||'';
      const o=(v,label)=>'<option value="'+esc(v)+'"'+(v===cur?' selected':'')+'>'+esc(label)+'</option>';
      return '<td><select data-role="qwen" data-voice="'+esc(voice)+'" aria-label="Qwen voice for '+esc(name)+', shared by '+esc(voice)+'">'+
        o('','Auto: '+(s.qwen_auto[voice]===voice?'its own voice':s.qwen_auto[voice]||'Kokoro'))+
        s.qwen_presets.map(x=>o(x,x)).join('')+
        (cur&&cur!=='kokoro'&&!s.qwen_presets.includes(cur)?o(cur,cur):'')+
        o('kokoro','Kokoro')+'</select></td>';};
    const row=(ch,voice,assigned,auto)=>{
      const enc=encodeURIComponent(ch), muted=s.always_voiced.includes(ch),
        always=s.always_read.includes(ch);
      return '<tr data-ch="'+enc+'"><td>'+esc(ch)+(assigned?(auto?' <span class="muted">(auto)</span>':''):' <span class="muted">(unassigned)</span>')+'</td>'+
        '<td><select aria-label="Voice for '+esc(ch)+'" data-role="cast" data-ch="'+enc+'">'+(assigned?'':'<option></option>')+opts(voice)+'</select></td>'+qwenPick(voice,ch)+
        '<td><input type="checkbox" aria-label="Muted for '+esc(ch)+'" data-role="mute" data-ch="'+enc+'"'+(muted?' checked':'')+'></td>'+
        '<td><input type="checkbox" aria-label="Always read '+esc(ch)+'" data-role="always" data-ch="'+enc+'"'+(always?' checked':'')+'></td>'+
        '<td><button aria-label="Remove '+esc(ch)+' from cast" data-role="del" data-ch="'+enc+'" title="delete">✕</button></td></tr>';};
    // Defaults count as used during the first pass through each pool.
    const slotTitle={narrator:'narration, lore cards, loading tips and any line with no speaker',
      female:'reserved until the pool runs out of unused voices',
      male:'reserved until the pool runs out of unused voices'};
    const defRow=(slot,voice)=>
      '<tr data-ch="'+encodeURIComponent(slot)+'"><td title="'+slotTitle[slot]+'"><i>'+slot+'</i> <span class="muted">(default)</span></td>'+
      '<td><select aria-label="Default '+slot+' voice" data-role="default" data-slot="'+slot+'">'+opts(voice)+'</select></td>'+qwenPick(voice,slot)+
      '<td></td><td></td><td></td></tr>';
    const castFp=JSON.stringify([s.characters,s.unknown,s.always_voiced,s.always_read,s.defaults,s.qwen_voices,s.qwen_overrides,qwenOn]);
    if(castFp!==lastCastFp&&!interacting('casting')){
      lastCastFp=castFp;
      let rows='';
      for(const slot of ['narrator','female','male'])
        if(s.defaults&&s.defaults[slot]) rows+=defRow(slot,s.defaults[slot]);
      for(const [ch,c] of Object.entries(s.characters)) rows+=row(ch,c.voice,true,c.auto);
      for(const ch of s.unknown) if(!(ch in s.characters)) rows+=row(ch,'',false,false);
      for(const ch of new Set([...s.always_voiced,...s.always_read]))
        if(!(ch in s.characters)&&!s.unknown.includes(ch)) rows+=row(ch,'',false,false);
      document.querySelector('#casting tbody').innerHTML=rows;
      filterCast();   // rebuild wipes row visibility — re-apply the search
    }
    const voicesFp=JSON.stringify([s.voices,s.qwen_voices]);
    for(const id of ['sayVoice','newVoice']){
      const el=document.getElementById(id);
      // rebuilt when a voice is installed or removed; the current pick survives
      if(!el.options.length||(voicesFp!==el.dataset.voices&&el!==document.activeElement)){
        el.innerHTML=opts(el.value||'af_heart');
        el.dataset.voices=voicesFp;
      }
    }
    if(voicesFp!==lastVoicesFp){lastVoicesFp=voicesFp; lastCastFp='';}
    // Rebuilt only when the log actually changed, and held while a
    // screenshot preview is open or the user is selecting text to copy.
    // The table was rebuilt on every poll, and each row that has a shot
    // carries a full-size hover-preview <img>: a session at the 200-event
    // cap threw away and re-created ~200 image elements a second, which
    // Firefox-based browsers turn into a page that scrolls in lurches and
    // a preview that reloads mid-gesture. The fingerprint is a string
    // compare of a payload already parsed this tick.
    const sel=window.getSelection();
    const selInLog=sel&&!sel.isCollapsed&&document.getElementById('log').contains(sel.anchorNode);
    const logFp=JSON.stringify(s.events);
    if(logFp!==lastLogFp&&!interacting('log')&&!document.querySelector('#log .shot:hover')&&!selInLog){
      lastLogFp=logFp;
      document.querySelector('#log tbody').innerHTML=s.events.slice().reverse().map(e=>
      '<tr><td class="muted">'+e.t+'</td><td>'+esc(e.speaker||'—')+'</td><td>'+esc(e.text)+'</td>'+
      '<td class="voice">'+esc(e.actor?e.actor+' (qw)'+(e.mixed?' → '+e.voice+' (ko)':''):e.voice?e.voice+' (ko)':'')+(e.speed&&e.speed!==1?' ×'+e.speed:'')+'</td>'+
      '<td class="act-'+e.cls+'">'+esc(e.action)+(e.sentence_mode?' · '+esc(e.sentence_mode):'')+'</td>'+
      '<td>'+(e.shot?'<a class="shot" aria-label="Open screenshot at '+esc(e.t)+' in a new tab" href="/shots/'+e.id+'.jpg" target="_blank">📷<img alt="" loading="lazy" src="/shots/'+e.id+'.jpg"></a> ':'')+
      (e.can_replay?'<button aria-label="Replay '+esc(e.speaker||'line')+' at '+esc(e.t)+'" onclick="replay('+e.id+')">↻</button>':'')+'</td></tr>').join('');
    }
  }catch(err){
    if(switching||version!==engineVersion) return;
    document.getElementById('status').textContent='· disconnected';
    const info=document.getElementById('engineInfo');
    if(info.textContent!=='Waiting for the reader…') info.textContent='Waiting for the reader…';
    document.getElementById('combineSentences').disabled=document.getElementById('qwenRealtime').disabled=document.getElementById('qwenPredict').disabled=document.getElementById('qwenCombat').disabled=document.getElementById('adaptiveOCR').disabled=true;
    document.getElementById('useQwen').disabled=document.getElementById('useKokoro').disabled=true;
  }
  nextPoll=setTimeout(tick,1000);
}
document.getElementById('sayText').value='';
tick();
</script></body></html>""".replace("__STYLE__", STYLE)

# /api/state polls at 1 Hz per open tab, and the recordings list only
# changes when a file lands in or leaves the directory — keyed on the
# dir's own mtime (adding/removing a file bumps it; a finished file's
# size never changes) so the glob + per-file stat() walk runs on change,
# not on every poll. One (key, list) tuple rebound atomically: Flask
# serves threaded, and a two-field update could interleave as
# old-list/new-key, latching stale until the NEXT dir change.
_REC_CACHE = (None, [])


def _upload_destination(dest_dir, filename):
    """A private staging path for one browser upload.

    Import work runs later on the orchestrator thread. Reusing the browser's
    filename here lets a second upload overwrite or remove the first one's
    staged file before its command is handled.
    """
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)[-64:]
    return Path(dest_dir) / f"{uuid.uuid4().hex}_{safe or 'upload'}"


# Recordings often share a directory with the user's own videos. Apply
# the same rule to downloads as to the index, even on a cache hit.
_MEDIA = re.compile(
    r"(?:rec_[0-9]{8}_[0-9]{6}(?:_[0-9]+)?(?:\.mp4|_raw(?:\.p[0-9]+)?\.mkv)"
    r"|shot_[0-9]{8}_[0-9]{6}(?:_[0-9]+)?\.jpg)")
_SHOT = re.compile(r"[0-9]+\.(?:jpg|json)")
DEFAULT_BIND = "127.0.0.1"
_LOOPBACK = (DEFAULT_BIND, "::1", "localhost")


def _file_size(path):
    try:
        info = path.lstat()
        if stat.S_ISREG(info.st_mode):
            return info.st_size
    except OSError:
        pass  # rotated away between the directory scan and the stat
    return None


def _active_files(recording):
    if not (recording["on"] or recording.get("finalizing")):
        return frozenset()
    paths = [p["file"] for p in list(recording.get("parts", []))]
    if recording.get("raw"):
        paths.append(recording["raw"])
    return frozenset(Path(p).name for p in paths)


def _recordings(shared):
    global _REC_CACHE
    rd = shared["rec_dir"]["path"]
    active = _active_files(shared["recording"])
    try:
        rkey = (str(rd), rd.stat().st_mtime_ns, active)
        cached_key, cached_list = _REC_CACHE
        if cached_key != rkey:
            cached_list = sorted(
                ({"name": p.name, "mb": round(size / 1e6, 1)}
                 for p in rd.iterdir()
                 if _MEDIA.fullmatch(p.name) and p.name not in active
                 and (size := _file_size(p)) is not None),
                # Sort by timestamp so screenshots and takes interleave.
                key=lambda r: r["name"].split("_", 1)[1], reverse=True)
            _REC_CACHE = (rkey, cached_list)
        return cached_list
    except OSError:
        return []


def _matching_log(history):
    # The decoder may finish a late check during download. Summaries and
    # individual entries must describe the same snapshot.
    rows = [row.copy() for row in list(history)]
    out = [f"VOICE MATCHING (ms, latest {len(rows)} timed subtitles)"]
    if not rows:
        return out
    out += [
        "  wait_ms = ready and first in queue to playback approval, including polling",
        "  queue_ms = time ready behind earlier lines, play_ms = first sight to player start",
        "  preview_ms and full_ms = first decode durations, concurrent with synthesis",
    ]

    def distribution(group, field):
        values = sorted(r[field] for r in group if field in r)
        if not values:
            return ""
        p95 = values[math.ceil(.95 * len(values)) - 1]
        return f" {field}[n={len(values)} median={median(values):g} p95={p95} max={values[-1]}]"

    for engine in sorted({r["engine"] for r in rows}):
        group = [r for r in rows if r["engine"] == engine]
        counts = Counter(r["outcome"] for r in group)
        outcomes = " ".join(f"{key}={counts[key]}" for key in sorted(counts))
        out.append(f"  {engine} n={len(group)} {outcomes}")
        for fields in (("preview_ms", "full_ms", "ready_ms"),
                       ("queue_ms", "wait_ms", "output_ms", "play_ms")):
            summary = "".join(distribution(group, field) for field in fields)
            if summary:
                out.append("   " + summary)
        gated = [r for r in group if r.get("path") in ("preview", "full", "timeout")]
        if gated:
            out.append("    speech detected" + distribution(gated, "wait_ms"))
        for path in sorted({r["path"] for r in group if "path" in r}):
            subset = [r for r in group if r.get("path") == path]
            out.append(f"    path={path}" + distribution(subset, "wait_ms"))
    out.append("  Per line (oldest first)")
    for row in rows:
        out.append("    " + " ".join(f"{key}={value}" for key, value in row.items()))
    return out


def start_webui(shared, port=DASHBOARD_PORT):
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    app = Flask("hoyovoice")
    # a Kokoro voice pack is ~0.5 MB; this only has to stop a misdropped
    # model file from being buffered into memory before anyone looks at it
    app.config["MAX_CONTENT_LENGTH"] = 64 << 20

    bind = shared["voices"].get("settings", {}).get(
        "dashboard_bind", DEFAULT_BIND)

    @app.before_request
    def dashboard_origin():
        if bind in _LOOPBACK and urlsplit(request.host_url).hostname not in _LOOPBACK:
            return jsonify(error="Use the local dashboard address"), 400
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if (request.headers.get("Sec-Fetch-Site") == "cross-site"
                    or (origin is not None and origin != request.host_url.rstrip("/"))):
                return jsonify(error="Use the dashboard to make changes"), 403

    @app.after_request
    def private_response(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def catalog():
        """Voices that may be cast: the packaged ones plus installed packs."""
        return VOICE_CATALOG + sorted(shared["voices"].get("custom_voices", {}))

    @app.get("/")
    def index():
        return PAGE.replace("__VERSION__", _build_id())

    from voice_studio import register
    register(app, shared, catalog)

    @app.get("/shots/<name>")
    def shot(name):
        rd = Path(shared["shots_dir"])
        if not _SHOT.fullmatch(name) or _file_size(rd / name) is None:
            return "", 404
        return send_from_directory(rd, name)

    @app.get("/live.jpg")
    def live():
        if not shared["observing"]["on"]:
            return "", 404
        # ffmpeg rewrites this file continuously and replaces it by rename;
        # on Windows, opening it in the instant between the two raises
        # PermissionError rather than returning stale bytes, which turned a
        # dashboard preview refresh into a 500 and a Flask traceback in the
        # log. One retry covers the rename window.
        for attempt in range(2):
            try:
                resp = send_from_directory(shared["frame_dir"],
                                           "live_frame.jpg")
                return resp
            except PermissionError:
                if attempt:
                    return ("", 503)          # caller just refreshes
                time.sleep(0.05)

    @app.get("/recordings/<name>")
    def rec(name):
        rd = shared["rec_dir"]["path"]
        if (not _MEDIA.fullmatch(name) or name in _active_files(shared["recording"])
                or _file_size(rd / name) is None):
            return "", 404
        return send_from_directory(rd.absolute(), name, as_attachment=True)

    @app.get("/log.txt")
    def log_txt():
        """One downloadable file with everything needed to debug a session:
        environment, live analytics, casting, the decision log that the
        dashboard shows, and the filtered console log. Beats a screenshot —
        the text is searchable and complete.

        Nothing in here may raise. A 500 is a dead end on this route: the
        browser is left on an error page, the file never arrives, and the
        traceback explaining why went to the console log the user was
        trying to download. Anything that goes wrong is written INTO the
        file instead and the partial log is still served.
        """
        out = []
        try:
            # Snapshot first. Everything below is a Python-level loop over
            # structures the capture thread mutates — the decision log
            # grows a line at a time, casting gains a character the moment
            # one is auto-cast — and iterating them live raises RuntimeError
            # ("deque mutated during iteration") in the middle of the
            # download. Each of these is one C-level call, so it cannot be
            # interrupted the way the loops can.
            events = list(shared["events"])
            characters = dict(shared["voices"]["characters"])
            always = list(shared["voices"].get("always_voiced", []))
            always_read = list(shared["voices"].get("always_read", []))
            unknown = sorted(set(shared["unknown"]))
            m = shared["metrics_fn"]()
            out += [
                f"HoyoVoice {_build_id()} session log",
                f"generated   {datetime.now().isoformat(timespec='seconds')}",
                f"platform    {platform.platform()}  "
                f"python {platform.python_version()}",
                f"observing   {shared['observing']['on']}   recording "
                f"{shared['recording']['on']}",
                f"devices     video={shared['devices']['video']!r} "
                f"audio={shared['devices']['audio']!r} "
                f"output={shared['devices'].get('output') or 'system default'!r}",
                f"game        {'auto' if shared['game'].auto else 'fixed'} — "
                f"reading as {shared['game'].profile.label}",
                "",
                "ANALYTICS",
                "  " + "   ".join(f"{k}={v}" for k, v in m.items()),
                "",
            ]
            out += _matching_log(shared.get("match_timings", ()))
            out += ["", "CASTING"]
            for ch, c in characters.items():
                out.append(f"  {ch:28s} {c.get('voice',''):12s}"
                           f"{'  [muted]' if ch in always else ''}"
                           f"{'  [always read]' if ch in always_read else ''}"
                           f"{'  (auto)' if c.get('auto') else ''}")
            unassigned = [u for u in unknown if u not in characters]
            if unassigned:
                out.append("  unassigned: " + ", ".join(unassigned))

            out += ["", "DECISION LOG (oldest first)", ""]
            for e in events:
                speed = f" x{e['speed']}" if e.get("speed") else ""
                # the event id, shown only when a shot was actually saved:
                # it names the files under captures/shots/ (<id>.jpg,
                # <id>.json), which is what a bug report needs relayed —
                # "which shot ids?" was previously unanswerable from the
                # log alone
                shot = f"  shot #{e['id']}" if e.get("shot") else ""
                voice = f"{e['voice']} (ko)" if e.get("voice") else ""
                if e.get("actor"):
                    voice = f"{e['actor']} (qw)" + (f" → {voice}" if e.get("mixed") else "")
                mode = f" [{e['sentence_mode']}]" if e.get("sentence_mode") else ""
                out.append(f"  {e['t']}  {(e['speaker'] or '—'):20.20s} "
                           f"{e['action']:34.34s} {voice:10s}"
                           f"{mode}{speed}{shot}")
                out.append(f"            {e['text']}")
                if e.get("spoken"):   # the line as the synthesizer heard it
                    out.append(f"            ↳ synth heard: {e['spoken']}")

            out += ["", "CONSOLE LOG (noise filtered)", ""]
            path = Path(shared.get("log_path", ""))
            try:
                # Tail, never the whole file: this is the launcher's
                # capture of live.py's stdout and it grows for as long as
                # the session runs. Reading it whole to keep the last 4000
                # lines put the entire thing in memory on the serving
                # thread, which is also the thread answering the
                # dashboard's once-a-second poll.
                with open(path, "rb") as fh:
                    fh.seek(0, os.SEEK_END)
                    size = fh.tell()
                    fh.seek(max(0, size - LOG_TAIL_BYTES))
                    raw = fh.read()
                if size > LOG_TAIL_BYTES:
                    raw = raw.split(b"\n", 1)[-1]     # drop the cut line
                    out.append(f"  … first {size - LOG_TAIL_BYTES} bytes "
                               "omitted …")
                lines = [ln for ln in raw.decode("utf-8", "replace").splitlines()
                         if not LOG_NOISE.search(ln)]
                if len(lines) > LOG_TAIL_LINES:
                    out.append(f"  … {len(lines) - LOG_TAIL_LINES} earlier "
                               "lines omitted …")
                    lines = lines[-LOG_TAIL_LINES:]
                out += ["  " + ln for ln in lines]
            except OSError as exc:
                out.append(f"  (console log unavailable: {exc})")
        except Exception:
            # Straight into the file, and into the console log too: a
            # download that half-works is still a bug report, and this is
            # the one failure the user cannot read any other way.
            note = ("!!! this log is INCOMPLETE — assembling it raised, "
                    "traceback below")
            out = [note, ""] + out + ["", note, "", traceback.format_exc()]
            print("dashboard: /log.txt failed\n" + traceback.format_exc(),
                  flush=True)

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        resp = Response("\n".join(out) + "\n", mimetype="text/plain")
        resp.headers["Content-Disposition"] = (
            f'attachment; filename="hoyovoice-{stamp}.log"')
        # so "I clicked download and nothing happened" is answerable from
        # the next log: this line says the server built and served one
        print(f"dashboard: served log.txt ({len(out)} lines)", flush=True)
        return resp

    @app.get("/preview/")
    @app.get("/preview/<path:asset>")
    def preview(asset="index.html"):
        from build_preview import PREVIEW, clip_names
        # Serve only the offline story, even if a browser is pointed at a
        # checkout with extra files. The preview never needs session state.
        if asset not in ("index.html", "story.js", "preview.js", "style.css"):
            clip = re.fullmatch(r"speech/([a-z-]+)\.mp3", asset)
            if not clip or clip[1] not in clip_names():
                return "", 404
        if _file_size(PREVIEW / asset) is None:
            return "", 404
        # Windows file associations can map .js to text/plain, which
        # browsers correctly refuse to execute under nosniff.
        types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".mp3": "audio/mpeg"}
        return send_from_directory(PREVIEW, asset, mimetype=types[Path(asset).suffix])

    @app.get("/setup")
    def first_session():
        from setup_page import PAGE as page
        return Response(page, headers={"X-HoyoVoice-Setup": "1"}, mimetype="text/html")

    @app.get("/api/setup/status")
    def setup_status():
        now = time.time()
        since = shared.get("capture_status", {}).get("since", 0)
        try:
            frame = shared["frame"].stat()
            video = frame.st_size > 0 and frame.st_mtime >= since and now - frame.st_mtime <= 10
        except (KeyError, OSError):
            video = False
        # The VAD reports a three-second history. Do not credit an input
        # just selected with audio from the previous device.
        audio = now - since > 3 and shared["metrics_fn"]()["vad"] != "NO AUDIO"
        return jsonify(observing=shared["observing"]["on"], video=video, audio=audio,
                       recording=shared["recording"]["on"] or shared["recording"].get("finalizing", False))

    @app.post("/api/setup/devices")
    def guided_change():
        if shared.get("speech") is None or os.environ.get("HOYOVOICE_BACKEND") == "replay":
            return jsonify(error="Start the live reader to set up devices."), 409
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Choose your devices first."), 400
        changes, previous = data.get("changes"), data.get("previous")
        if (not isinstance(changes, dict) or changes.keys() not in ({"video", "audio"}, {"output"})
                or not isinstance(previous, dict) or changes.keys() != previous.keys()
                or not all(isinstance(v, str) for v in [*changes.values(), *previous.values()])):
            return jsonify(error="Choose the output or both capture inputs."), 400
        if changes != {"output": ""}:
            try:
                inputs = dict(zip(("video", "audio", "output"), shared["list_devices_fn"]()))
            except Exception:
                return jsonify(error="Device list unavailable. Reconnect the devices and refresh."), 503
            if any(not v or v not in inputs[k] for k, v in changes.items()):
                return jsonify(error="Device no longer listed. Refresh the list and choose again."), 409
        return reader_command("setup_devices", changes, previous)

    @app.get("/accessibility")
    def accessibility_page():
        from accessibility_page import PAGE as page
        return page

    def preferences():
        return accessibility.normalize(shared["voices"].get("settings", {}).get("accessibility"))

    def reader_status():
        if not shared["observing"]["on"]:
            return "Reader paused"
        if not accessibility.active(preferences(), "status"):
            return ""
        # A long synthesis can hold the reader loop while capture stays healthy.
        try:
            age = time.time() - shared["frame"].stat().st_mtime
        except (KeyError, OSError):
            return "Waiting for capture"
        return "Capture lost" if age > 10 else "Reader ready"

    def reader_command(*args):
        result = Future()
        shared["commands"].put((*args, result))
        try:
            return jsonify(result.result(timeout=15))
        except TimeoutError:
            if result.cancel():
                return jsonify(error="Reader busy. Command cancelled."), 503
            return jsonify(error="Reader still busy. Check the current state."), 503
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except OSError:
            return jsonify(error="Could not save preferences. Settings unchanged."), 500
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 409

    @app.route("/api/accessibility", methods=["GET", "POST"])
    def reader_preferences():
        if request.method == "GET":
            return jsonify(preferences())
        try:
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                raise ValueError("Invalid accessibility settings.")
            prefs = accessibility.validate(data.get("values"))
            baseline = accessibility.validate(data.get("baseline"))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        return reader_command("accessibility", prefs, baseline)

    @app.post("/api/accessibility/action")
    def reader_action():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not accessibility.action_allowed(
                preferences(), data.get("action"), data.get("shortcut", False)):
            return jsonify(error="This control is disabled. Check your settings."), 403
        return reader_command("reader_action", data["action"], data.get("shortcut", False))

    @app.post("/api/dialogue-engine")
    def dialogue_engine():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get("engine") not in ("qwen", "kokoro"):
            return jsonify(error="Choose Qwen3-TTS or Kokoro."), 400
        if shared.get("speech") is None:
            return jsonify(error="No live reader is available."), 409
        return reader_command("dialogue_engine", data["engine"])

    @app.post("/api/qwen-voice")
    def qwen_voice():
        """Pick the Qwen voice for one Kokoro voice: a preset, "kokoro" to
        keep the voice on Kokoro, or "" for the built-in mapping."""
        from voice_lab.direction import QWEN
        d = request.get_json(silent=True)
        if (not isinstance(d, dict) or d.get("voice") not in catalog()
                or d.get("actor") not in ("", "kokoro", *QWEN)):
            return jsonify(error="Choose a listed voice."), 400
        shared["commands"].put(("qwen_voice", d["voice"], d["actor"]))
        return jsonify(ok=True)

    @app.post("/api/qwen-realtime")
    def qwen_realtime():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
            return jsonify(error="Choose whether to use Qwen Realtime."), 400
        if shared.get("speech") is None:
            return jsonify(error="No live reader is available."), 409
        return reader_command("qwen_realtime", data["enabled"])

    @app.post("/api/qwen-predict")
    def qwen_predict():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
            return jsonify(error="Choose whether to predict dialogue."), 400
        if shared.get("speech") is None:
            return jsonify(error="No live reader is available."), 409
        return reader_command("qwen_predict", data["enabled"])

    @app.post("/api/adaptive-ocr")
    def adaptive_ocr():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
            return jsonify(error="Choose whether to use adaptive OCR."), 400
        if getattr(shared.get("speech"), "adaptive", None) is None:
            return jsonify(error="No live reader is available."), 409
        return reader_command("adaptive_ocr", data["enabled"])

    @app.post("/api/qwen-combat")
    def qwen_combat():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
            return jsonify(error="Choose whether to use Genshin combat mode."), 400
        if shared.get("speech") is None:
            return jsonify(error="No live reader is available."), 409
        return reader_command("qwen_combat", data["enabled"])

    @app.post("/api/qwen-combine")
    def qwen_combine():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
            return jsonify(error="Choose whether to combine sentences."), 400
        if shared.get("speech") is None:
            return jsonify(error="No live reader is available."), 409
        return reader_command("qwen_combine", data["enabled"])

    @app.get("/api/state")
    def state():
        speech = shared.get("speech")
        qwen = getattr(speech, "qwen", None)
        engine = "kokoro"
        hint = ""
        actors = {}
        presets, picked, auto = [], {}, {}
        if qwen and qwen.failed:
            engine = "fallback"
        elif qwen:
            from voice_lab.qwen import (actor_for, label, override_for, realtime_hint,
                                        shade_for)
            engine = "qwen" if qwen.ready else "loading"
            from voice_lab.direction import QWEN
            overrides = shared["voices"].get("settings", {}).get("qwen_voices")
            voices = catalog()

            def cast(voice, choices):
                # Realtime plays a preset plain: see live.qwen_cast.
                return label(actor_for(voice, choices, qwen.voices),
                             "" if getattr(qwen, "realtime", False) else
                             shade_for(voice, choices, VOICE_CATALOG, qwen.voices))
            actors = {v: cast(v, overrides) for v in voices}
            # What the Casting picker offers, what was picked and what "Auto" means.
            presets = list(QWEN)
            auto = {v: cast(v, None) for v in voices}
            for v in (overrides if isinstance(overrides, dict) else ()):
                choice = override_for(v, overrides)
                if choice:
                    # A preset with a shade is typed into voices.json: keep its spelling.
                    picked[v] = overrides[v] if choice[0] else "kokoro"
        elif speech is not None:
            from voice_lab.qwen import setup_hint
            hint = setup_hint()
        return jsonify({
            "events": list(shared["events"]),
            "characters": shared["voices"]["characters"],
            "defaults": shared["voices"].get("defaults", {}),
            "always_voiced": shared["voices"].get("always_voiced", []),
            "always_read": shared["voices"].get("always_read", []),
            "unknown": sorted(shared["unknown"]),
            "voices": catalog(),
            "dialogue_engine": engine,
            "combine_sentences": getattr(speech, "combine_sentences", False),
            "adaptive_ocr": speech.adaptive.status() if getattr(speech, "adaptive", None) else {},
            "combat": speech.combat.status() if getattr(speech, "combat", None) else {},
            "prediction": speech.prediction.status() if getattr(speech, "prediction", None) else {},
            "qwen_realtime": bool(qwen and not qwen.failed and getattr(qwen, "realtime", False)),
            "realtime_hint": realtime_hint() if qwen and not qwen.failed else "",
            "can_switch_engine": speech is not None and os.environ.get("HOYOVOICE_BACKEND") != "replay",
            "setup_hint": hint,
            "qwen_status": getattr(qwen, "status", ""),
            "qwen_voices": actors,
            "qwen_presets": presets, "qwen_overrides": picked, "qwen_auto": auto,
            "custom_voices": sorted(shared["voices"].get("custom_voices", {})),
            "custom_sources": {
                k: v.get("source", "") for k, v in
                shared["voices"].get("custom_voices", {}).items()},
            "voice_import": dict(shared["voice_import"]),
            "metrics": shared["metrics_fn"](),
            "observing": shared["observing"]["on"],
            "accessibility": preferences(),
            "reader_status": reader_status(),
            "screen_read": getattr(shared.get("screen_read"), "status", ""),
            "recording": shared["recording"]["on"],
            "finalizing": shared["recording"].get("finalizing", False),
            "game": {
                "setting": "auto" if shared["game"].auto
                           else shared["game"].profile.name,
                "active": shared["game"].profile.label,
                "choices": profile_choices(),
            },
            "rec_dir": str(shared["rec_dir"]["path"]),
            "can_set_rec_dir": request.remote_addr in _LOOPBACK,
            "recordings": _recordings(shared),
        })

    @app.post("/api/game")
    def game():
        g = (request.get_json().get("game") or "").lower()
        if g == "auto" or g in PROFILES:
            shared["commands"].put(("game", g))
        return jsonify(ok=True)

    @app.post("/api/record")
    def record():
        shared["commands"].put(("record", bool(request.get_json().get("on"))))
        return jsonify(ok=True)

    @app.post("/api/screenshot")
    def screenshot():
        shared["commands"].put(("screenshot",))
        return jsonify(ok=True)

    @app.get("/api/devices")
    def devices():
        vid, aud, out = shared["list_devices_fn"]()
        return jsonify(video=vid, audio=aud, output=out,
                       current_video=shared["devices"]["video"],
                       current_audio=shared["devices"]["audio"],
                       current_output=shared["devices"].get("output", ""))

    @app.post("/api/device")
    def device():
        d = request.get_json()
        # output: "" is the system default, a real choice — pass it through,
        # unlike a blank video/audio name, which live.py ignores
        want = {"video": d.get("video"), "audio": d.get("audio")}
        if d.get("output") is not None:
            want["output"] = d["output"]
        shared["commands"].put(("setdevice", want))
        return jsonify(ok=True)

    @app.post("/api/recdir")
    def recdir():
        if request.remote_addr not in _LOOPBACK:
            return jsonify(error="Change folders on the HoyoVoice computer"), 403
        data = request.get_json()
        d = data.get("dir") if isinstance(data, dict) else None
        if not isinstance(d, str) or not d.strip() or "\0" in d:
            return jsonify(error="Choose a recordings folder"), 400
        shared["commands"].put(("recdir", d.strip()))
        return jsonify(ok=True)

    @app.post("/api/assign")
    def assign():
        d = request.get_json()
        if d.get("character") and d.get("voice") in catalog():
            shared["commands"].put(("assign", d["character"], d["voice"]))
        return jsonify(ok=True)

    @app.post("/api/addvoice")
    def addvoice():
        """Take a voice-pack file and hand it to the orchestrator to verify.

        Two ways in, because a dashboard reached from another machine and
        one open on the machine running the game want different things: a
        browser upload (multipart), or a path typed into the box, which
        skips the copy when the file is already sitting on this disk.

        Only queues the work. Verification needs the TTS engine, which
        lives on the orchestrator thread — the result comes back through
        /api/state.
        """
        name = (request.form.get("name") or "").strip() or None
        key = (request.form.get("key") or "").strip() or None
        upload = request.files.get("file")
        if upload and upload.filename:
            dest_dir = Path(shared["uploads_dir"])
            dest_dir.mkdir(parents=True, exist_ok=True)
            # the browser supplies this name; keep only a leaf filename, and
            # only the suffix is load-bearing (it picks the reader)
            src = _upload_destination(dest_dir, upload.filename)
            upload.save(src)
            name = name or Path(upload.filename).stem
        else:
            typed = (request.form.get("path") or "").strip()
            if not typed:
                return jsonify(ok=False, error="no file"), 400
            # the typed path exists for the browser on the machine running
            # the game. The dashboard has no login, so with dashboard_bind
            # opened up this box would let anyone on the network point the
            # app at any file on this disk and read the verifier's verdict
            # on it. A remote browser uploads instead.
            if request.remote_addr not in _LOOPBACK:
                return jsonify(ok=False, error="a path on this machine can "
                               "only be typed from a browser on this "
                               "machine — upload the file instead"), 403
            src = Path(typed).expanduser()
        shared["voice_import"].update(
            state="busy", voice=None,
            msg=f"verifying {Path(src).name}…")
        shared["commands"].put(("addvoice", str(src), name, key))
        return jsonify(ok=True)

    @app.post("/api/blendvoice")
    def blendvoice():
        """Mix voices already in the menu into a new one.

        Only validates and queues: the style tensors and the engine that
        proves the result synthesizes both live on the orchestrator
        thread. The result comes back through /api/state, same as an
        imported pack.
        """
        d = request.get_json() or {}
        try:
            parts = [(str(p["voice"]), float(p["weight"]))
                     for p in (d.get("parts") or [])]
        except (TypeError, KeyError, ValueError):
            return jsonify(ok=False, error="malformed blend request"), 400
        if not 2 <= len(parts) <= 8:
            return jsonify(ok=False, error="a blend needs 2–8 voices"), 400
        known = catalog()
        for v, w in parts:
            if v not in known:
                return jsonify(ok=False, error=f"unknown voice {v!r}"), 400
            if not math.isfinite(w) or w <= 0:
                return jsonify(ok=False,
                               error="weights must be positive numbers"), 400
        name = (d.get("name") or "").strip() or None
        shared["voice_import"].update(
            state="busy", voice=None, msg="blending…")
        shared["commands"].put(("blendvoice", name, parts))
        return jsonify(ok=True)

    @app.post("/api/delvoice")
    def delvoice():
        v = (request.get_json() or {}).get("voice")
        if v in shared["voices"].get("custom_voices", {}):
            shared["commands"].put(("delvoice", v))
        return jsonify(ok=True)

    @app.get("/api/cast/export")
    def download_cast():
        body = json.dumps(export_cast(shared["voices"].copy()), indent=2, ensure_ascii=False)
        return Response(body, mimetype="application/json", headers={
            "Content-Disposition": 'attachment; filename="hoyovoice-cast.json"',
            "Cache-Control": "no-store"})

    @app.post("/api/cast/import")
    def upload_cast():
        mode = request.args.get("mode", "merge")
        if mode not in ("merge", "replace") or not request.is_json:
            return jsonify(ok=False, error="Invalid cast import request."), 400
        limit = 2 << 20
        raw = request.stream.read(limit + 1)
        if len(raw) > limit:
            return jsonify(ok=False, error="Cast file exceeds 2 MiB."), 413
        try:
            incoming, review = parse_request(raw)
            result = Future()
            shared["commands"].put(("importcast", incoming, mode, review, result))
            count = result.result(timeout=15)
        except Conflicts as exc:
            rows, token = exc.args
            return jsonify(ok=False, conflicts=rows, token=token), 409
        except ValueError as exc:
            return jsonify(ok=False, error=str(exc)), 400
        except TimeoutError:
            if result.cancel():
                return jsonify(ok=False, error="App busy. Import cancelled, try again."), 503
            return jsonify(ok=False, error="Still saving. Check the cast before retrying."), 503
        except OSError:
            return jsonify(ok=False, error="Could not save voices.json. Cast unchanged."), 500
        return jsonify(ok=True, count=count)

    @app.post("/api/default")
    def set_default():
        """Re-cast one of the default voice slots (narrator / female /
        male). Validated here the way /api/say validates, because a bad
        voice id in `defaults` doesn't fail loudly — it silences every
        line that falls back to that slot."""
        d = request.get_json() or {}
        slot, v = d.get("slot"), d.get("voice")
        if slot in shared["voices"].get("defaults", {}) and v in catalog():
            shared["commands"].put(("setdefault", slot, v))
        return jsonify(ok=True)

    @app.post("/api/mute")
    def mute():
        d = request.get_json()
        if d.get("character"):
            shared["commands"].put(("mute", d["character"], bool(d.get("muted"))))
        return jsonify(ok=True)

    @app.post("/api/always")
    def always():
        d = request.get_json()
        if d.get("character"):
            shared["commands"].put(("always", d["character"], bool(d.get("on"))))
        return jsonify(ok=True)

    @app.post("/api/delete")
    def delete():
        d = request.get_json()
        if d.get("character"):
            shared["commands"].put(("delete", d["character"]))
        return jsonify(ok=True)

    @app.post("/api/replay")
    def replay():
        shared["commands"].put(("replay", request.get_json().get("id")))
        return jsonify(ok=True)

    @app.post("/api/say")
    def say():
        d = request.get_json()
        if isinstance(d.get("text"), str) and d["text"].strip() and d.get("voice") in catalog():
            shared["commands"].put(("say", d["text"], d["voice"]))
        return jsonify(ok=True)

    @app.post("/api/clearlog")
    def clearlog():
        shared["commands"].put(("clearlog",))
        return jsonify(ok=True)

    @app.post("/api/observe")
    def observe():
        shared["commands"].put(("observe", bool(request.get_json().get("on"))))
        return jsonify(ok=True)

    # fail LOUDLY if the port is taken (usually an orphaned instance) —
    # otherwise the serving thread dies silently and the app runs headless.
    #
    # SO_REUSEADDR because that is what the real server does (werkzeug sets
    # it), and without it the probe answers a DIFFERENT question than the
    # one that matters. A dashboard tab left open holds established
    # connections; when the app exits, those sockets sit in TIME_WAIT for a
    # minute or two, and a plain bind() to the listening address fails with
    # EADDRINUSE even though nothing is listening. Restarting promptly with
    # the dashboard open — the normal way to restart after a fix — killed
    # the new instance at startup with "another HoyoVoice instance is still
    # running" while no such instance existed (2026-08-12, twice).
    # SO_REUSEADDR steps over the TIME_WAIT remains and still refuses a port
    # some other process is really LISTENing on, which is the case this
    # check was written for.
    probe = socket.socket()
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind((bind if bind != "0.0.0.0" else "", port))
        probe.close()
    except OSError:
        print(f"FATAL: dashboard port {port} is already in use — another "
              "HoyoVoice instance is still running (check Task Manager / "
              "Activity Monitor for stray python or ffmpeg, or run the "
              "launcher's stop command), then start again", flush=True)
        sys.exit(1)

    def serve():
        try:
            app.run(host=bind, port=port, debug=False, use_reloader=False)
        except Exception as e:
            print(f"FATAL: dashboard server died: {e}", flush=True)

    threading.Thread(target=serve, daemon=True).start()
    if bind != "127.0.0.1":
        print(f"dashboard reachable on all interfaces (bind {bind})",
              flush=True)
    return port
