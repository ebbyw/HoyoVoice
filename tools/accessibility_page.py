"""Optional reader controls, kept separate from the main dashboard."""

PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Accessibility · HoyoVoice</title>
<style>
:root{color-scheme:dark}
body{overflow-wrap:anywhere;margin:auto;max-width:42rem;padding:1rem;background:#14151a;color:#e8e8ec;font:1rem/1.5 system-ui,sans-serif}
h1{font-size:1.6rem;margin:.5rem 0}h2{font-size:1.15rem;margin:0 0 .4rem}
a{color:#9ec6ff}
section{background:#1e2027;padding:1rem;border-radius:.7rem;margin:.8rem 0}
label{display:block;padding:.65rem 0;font-weight:600;cursor:pointer}
input{margin:0 .6rem 0 0;vertical-align:middle;width:1.2rem;height:1.2rem;accent-color:#9ec6ff}
p{margin:.3rem 0;color:#c0c4d0}
label+p{margin:0 0 .35rem 1.8rem;font-size:.95rem}
button{font:inherit;min-height:2.8rem;max-width:100%;background:#252833;color:inherit;border:1px solid #828799;
  border-radius:.4rem;cursor:pointer;padding:.45rem .85rem;margin:.25rem .3rem .25rem 0}
button[type=submit]{background:#9ec6ff;color:#14151a;font-weight:600}
:focus-visible{outline:3px solid #ffd479;outline-offset:3px}
#message{color:#9ae6af}#error{color:#ffaaa3}
</style></head>
<body><main>
<a id="back" href="/">Back to dashboard</a>
<h1>Accessibility</h1>
<p><a href="/preview/">Try the accessibility preview</a> with fictional scenes.
The live reader keeps running separately.</p>
<p id="loading" role="status">Loading preferences…</p>
<p id="error" role="alert"></p>
<div id="actions" role="group" aria-label="Playback controls" hidden>
  <button id="read_screen" type="button">Read screen</button>
  <button id="repeat" type="button">Repeat last line</button>
  <button id="stop" type="button">Stop speaking</button>
</div>
<p id="actionResult" role="status"></p>
<p id="screenResult" role="status" aria-atomic="true"></p>
<p id="reader" aria-live="polite" aria-atomic="true"></p>
<p id="connection" role="status"></p>
<form id="preferences" hidden autocomplete="off">
  <label><input type="checkbox" name="enabled" aria-describedby="mode">Enable accessibility features</label>
  <p id="mode"></p>
  <section>
    <h2>Dialogue</h2>
    <label><input type="checkbox" name="speaker_names" aria-describedby="speaker_namesHelp">Say speaker names</label>
    <p id="speaker_namesHelp">Say the name once before each dialogue line HoyoVoice reads.</p>
    <label><input type="checkbox" name="number_choices" aria-describedby="number_choicesHelp">Number choices</label>
    <p id="number_choicesHelp">Say the count and number each option from top to bottom. Numbers describe order only.</p>
  </section>
  <section>
    <h2>Genshin Impact</h2>
    <label><input type="checkbox" name="tracked_objectives" aria-describedby="objectiveHelp">Read tracked objectives</label>
    <p id="objectiveHelp">Read the tracked quest objective when it changes. Changes in distance alone stay silent.</p>
    <label><input type="checkbox" name="interaction_prompts" aria-describedby="interactionHelp">Read interaction prompts</label>
    <p id="interactionHelp">Read a visible interaction prompt once when it appears or changes.</p>
    <label><input type="checkbox" name="highlighted_items" aria-describedby="itemHelp">Read highlighted items</label>
    <p id="itemHelp">Say the selected item’s name on the Quest and Gadget inventory tabs.</p>
    <label><input type="checkbox" name="item_descriptions" aria-describedby="descriptionHelp">Read item descriptions</label>
    <p id="descriptionHelp">Read the inventory description when the selection settles. This works even with item names off.</p>
  </section>
  <section>
    <h2>Playback controls</h2>
    <p>Show these buttons at the top of this page.</p>
    <label><input type="checkbox" name="read_screen" aria-describedby="readHelp">Read screen</label>
    <p id="readHelp">Ask the narrator to read visible text once. Press again to replace the reading with a fresh one. Menu text and notifications may be read aloud.</p>
    <label><input type="checkbox" name="repeat" aria-describedby="repeatHelp">Repeat last line</label>
    <p id="repeatHelp">Hear the last available story line or choice list again.</p>
    <label><input type="checkbox" name="stop" aria-describedby="stopHelp">Stop speaking</label>
    <p id="stopHelp">Cancel the current read. The next new line can still play.</p>
  </section>
  <section>
    <h2>Keyboard shortcuts</h2>
    <label><input type="checkbox" name="shortcuts" aria-describedby="shortcutsHelp">Enable keyboard shortcuts</label>
    <p id="shortcutsHelp">Choose individual shortcuts below. They work only on this page. Read screen, Repeat and Stop also require their playback buttons. On Mac use Option for Alt.</p>
    <label><input type="checkbox" name="shortcut_pause">Alt + Shift + P — Pause or resume</label>
    <label><input type="checkbox" name="shortcut_read_screen">Alt + Shift + D — Read screen</label>
    <label><input type="checkbox" name="shortcut_repeat">Alt + Shift + R — Repeat last line</label>
    <label><input type="checkbox" name="shortcut_stop">Alt + Shift + S — Stop speaking</label>
  </section>
  <section>
    <h2>Dashboard</h2>
    <label><input type="checkbox" name="status" aria-describedby="statusHelp">Announce reader status</label>
    <p id="statusHelp">Let your screen reader announce changes on this page and the dashboard.</p>
  </section>
  <button type="submit">Save settings</button>
  <button type="button" id="reset">Reset accessibility settings</button>
  <p id="pending"></p>
</form>
<p id="message" role="status"></p>
<a id="jump" href="#actions" hidden>Go to playback controls</a>
</main>
<script>
const byId=id=>document.getElementById(id);
if(new URLSearchParams(location.search).get('from')==='setup'){
  byId('back').href='/setup';
  byId('back').textContent='Back to setup guide';
}
const form=byId('preferences');
const boxes=Array.from(form.querySelectorAll('input'));
const buttons=['read_screen','repeat','stop'];
const bindings={KeyD:'read_screen',KeyP:'pause',KeyR:'repeat',KeyS:'stop'};
let saved={}, baseline={}, dirty=false, saving=false, revision=0;
let disconnected=false, clearConnection;

function canUse(action){
  return saved.enabled && (action==='pause'||saved[action]);
}
function shortcut(event){
  const action=bindings[event.code];
  if(!action || !saved['shortcut_'+action] || !canUse(action) ||
      !event.altKey || !event.shiftKey || event.ctrlKey || event.metaKey ||
      event.defaultPrevented || event.repeat || event.isComposing ||
      event.target.isContentEditable || event.target.matches('textarea,select,input:not([type=checkbox])')) return;
  event.preventDefault();
  run(action,true);
}
async function post(path,data){
  const response=await fetch('/api/accessibility'+path,{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  const result=await response.json();
  if(!response.ok) throw Error(result.error||'Request failed.');
  return result;
}
async function run(action,shortcut=false){
  const request=++revision;
  byId('error').textContent='';
  byId('actionResult').textContent='';
  if(action==='read_screen') byId('screenResult').textContent='';
  try{
    await post('/action',{action,shortcut});
    if(revision===request && canUse(action) && action==='stop')
      byId('actionResult').textContent='Speech stopped.';
  }
  catch(error){
    if(revision===request && canUse(action)) byId('error').textContent=error.message;
  }
}
for(const action of buttons) byId(action).onclick=()=>run(action);

function describe(){
  const mode=form.elements.enabled.checked
    ? 'Choose the features to use, then save settings.'
    : 'Features are inactive when disabled. Your selections are remembered.';
  if(byId('mode').textContent!==mode) byId('mode').textContent=mode;
  const pending=dirty?'Unsaved changes':'';
  if(byId('pending').textContent!==pending) byId('pending').textContent=pending;
}
function apply(settings){
  saved=settings;
  if(!dirty){
    baseline=settings;
    for(const box of boxes) box.checked=saved[box.name];
    describe();
  }
  const focus=document.activeElement;
  if(buttons.includes(focus.id) && !canUse(focus.id)) form.elements.enabled.focus();
  for(const action of buttons) byId(action).hidden=!canUse(action);
  const first=buttons.find(canUse);
  byId('actions').hidden=byId('jump').hidden=!first;
  if(first){
    if(byId('jump').hash!=='#'+first) byId('jump').href='#'+first;
  }else if(focus===byId('jump')) form.elements.enabled.focus();
  if(!first) byId('actionResult').textContent='';
  if(!canUse('read_screen')) byId('screenResult').textContent='';
  if(saved.enabled && saved.shortcuts) document.addEventListener('keydown',shortcut);
  else document.removeEventListener('keydown',shortcut);
  if(!saved.enabled || !saved.status) byId('reader').textContent='';
  if(form.hidden){
    form.hidden=false;
    byId('loading').hidden=true;
    byId('message').textContent='';
  }
}
form.onchange=()=>{
  dirty=true;
  byId('message').textContent='';
  describe();
};
async function save(reset){
  if(saving) return;
  saving=true;
  form.setAttribute('aria-busy','true');
  revision++;
  for(const box of boxes) box.disabled=true;
  byId('error').textContent='';
  byId('message').textContent='Saving…';
  const values=Object.fromEntries(boxes.map(box=>[box.name,!reset&&box.checked]));
  try{
    const result=await post('',{values,baseline});
    dirty=false;
    apply(result);
    byId('message').textContent=reset?'Accessibility settings reset.':'Settings saved.';
  }catch(error){
    byId('message').textContent='';
    byId('error').textContent='Could not save settings. '+error.message;
  }finally{
    revision++;
    for(const box of boxes) box.disabled=false;
    form.removeAttribute('aria-busy');
    saving=false;
  }
}
form.onsubmit=event=>{event.preventDefault();save(false);};
byId('reset').onclick=()=>save(true);

async function refresh(){
  const before=revision;
  try{
    const response=await fetch('/api/state',{cache:'no-store'});
    if(!response.ok) throw Error();
    const state=await response.json();
    // A poll begun before the save must not restore a disabled shortcut.
    if(before!==revision || saving) return;
    apply(state.accessibility);
    const result=canUse('read_screen') ? state.screen_read || '' : '';
    if(byId('screenResult').textContent!==result) byId('screenResult').textContent=result;
    const status=saved.enabled && saved.status?state.reader_status || '':'';
    // With status enabled, the returning reader already announces its state.
    if(disconnected){
      byId('connection').textContent=status?'':'Reconnected.';
      if(!status) clearConnection=setTimeout(()=>{byId('connection').textContent='';},5000);
      disconnected=false;
    }
    if(byId('reader').textContent!==status) byId('reader').textContent=status;
  }catch{
    if(before!==revision || saving) return;
    byId('screenResult').textContent='';
    byId('reader').textContent='';
    if(form.hidden){
      const prompt='Waiting for HoyoVoice. Start the reader or try the preview.';
      if(byId('loading').textContent!==prompt) byId('loading').textContent=prompt;
    }else if(!disconnected){
      clearTimeout(clearConnection);
      disconnected=true;
      byId('connection').textContent='Disconnected. Check the reader. Retrying automatically.';
    }
  }finally{
    setTimeout(refresh,1000);
  }
}
refresh();
</script></body></html>"""
