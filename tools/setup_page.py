"""Keyboard-first setup. Device discovery never selects the first camera or microphone."""

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Setup guide · HoyoVoice</title>
<style>
:root{color-scheme:dark;background:#14151a;color:#e8e8ec;font:1rem/1.5 system-ui,sans-serif}
*{box-sizing:border-box}
body{margin:auto;max-width:44rem;padding:1rem;overflow-wrap:anywhere}
h1{font-size:1.7rem;margin:.5rem 0}
h2{font-size:1.2rem;margin:0}
section{background:#1e2027;padding:1rem;border-radius:.7rem;margin:1rem 0}
label{display:block;margin:.5rem 0 .25rem;font-weight:600}
select,button{max-width:100%;min-height:2.8rem;padding:.5rem .8rem;background:#252833;color:inherit;
  font:inherit;border:1px solid #9199ae;border-radius:.45rem;cursor:pointer}
select{width:100%}
button{margin:.75rem .5rem 0 0}
button.primary{background:#afceff;color:#112447;font-weight:650}
[aria-disabled=true],:disabled{opacity:.72;cursor:default}
:focus-visible{outline:3px solid #ffd479;outline-offset:3px}
p{margin:.4rem 0;color:#c8ccda}
p:empty{margin:0}
a{color:#afceff;text-underline-offset:.2em}
[role=status],#scan,#signal{color:#a1e2bc}
[role=alert]{color:#ffaaa3}
summary{padding:.7rem 0;cursor:pointer}
</style>
</head>
<body>
<main>
<h1>HoyoVoice setup guide</h1>
<p>Use Tab to move and Enter to press a button. The live reader opens its configured inputs even when paused. These settings affect the computer running HoyoVoice.</p>
<p>No capture card? <a href="/preview/">Try the offline story</a>. You can also test your speakers below and skip the inputs.</p>
<p id="reader" role="status" aria-atomic="true">Checking the reader…</p>
<p id="connection" role="alert"></p>
<button id="refresh" type="button" aria-describedby="scan">Refresh device list</button>
<p id="scan" aria-atomic="true"></p>
<p id="deviceError" role="alert"></p>
<section aria-labelledby="sound">
  <h2 id="sound">1. Check your speakers</h2>
  <label for="output">Speech output</label>
  <select id="output" disabled aria-describedby="outputHint"></select>
  <p id="outputHint">System default follows your computer. Windows also lists individual outputs. The narrator will say “Voice check, one two three.”</p>
  <button class="primary" id="test" type="button" aria-disabled="true">Test and save output</button>
  <p id="soundResult" role="status" aria-atomic="true"></p>
  <p id="soundError" role="alert"></p>
  <details><summary>Didn’t hear the voice?</summary>
    <p>Choose System default and try again. Check the speaker volume on the reader computer. If you plugged in headphones after startup, refresh the device list or restart HoyoVoice.</p>
  </details>
</section>
<section aria-labelledby="card">
  <h2 id="card">2. Choose HDMI inputs</h2>
  <p id="inputHint">Select video and audio from the same card. Leave this step alone if you only see a webcam or microphone. Saving starts capture on the selected devices.</p>
  <label for="video">Capture card video</label>
  <select id="video" disabled aria-describedby="inputHint"></select>
  <label for="audio">Capture card audio</label>
  <select id="audio" disabled aria-describedby="inputHint"></select>
  <p id="missing"></p>
  <button class="primary" id="apply" type="button" aria-disabled="true">Save and connect inputs</button>
  <p id="captureResult" role="status" aria-atomic="true"></p>
  <p id="captureError" role="alert"></p>
  <p id="signal" aria-atomic="true"></p>
  <details><summary>Missing a device or signal?</summary>
    <p>Connect the card, turn on the source and <a href="#refresh">refresh the device list</a>. Reselect both inputs and save. If a device is still missing, close other capture apps and restart the reader. A signal check detects incoming frames and audio samples, including silence.</p>
  </details>
</section>
<section aria-labelledby="finish">
  <h2 id="finish">3. Choose what to hear</h2>
  <p><a href="/accessibility?from=setup">Open Accessibility</a>. Enable the features you want, then save. Try speaker names, numbered choices, Repeat and Stop. Announce reader status lets your screen reader report changes.</p>
  <p>When your HDMI inputs are ready, <a href="/">open the dashboard</a> and choose Resume. Close this page whenever you like. To stop capture on Windows, open HoyoVoice.cmd and press 5.</p>
</section>
</main>
<script>
const el=id=>document.getElementById(id);
const previous={}, fields=['output','video','audio'];
let busy=false, connected=false, paused=false, loaded=false, recording=false;

function update(id,text){
  if(el(id).textContent!==text) el(id).textContent=text;
}
function controls(){
  const blocked=busy||!loaded||!connected||!paused||recording;
  for(const id of fields) el(id).disabled=busy||!loaded;
  el('refresh').setAttribute('aria-disabled',String(busy));
  el('test').setAttribute('aria-disabled',String(blocked||el('output').selectedOptions[0]?.disabled));
  el('apply').setAttribute('aria-disabled',String(blocked||!el('video').value||!el('audio').value));
}
async function request(url,data){
  const controller=new AbortController();
  const timer=setTimeout(()=>controller.abort(),25000);
  let response,result;
  try{
    const options=data?{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(data)}:{cache:'no-store'};
    response=await fetch(url,{...options,signal:controller.signal});
    result=await response.json().catch(()=>null);
  }catch{
    throw Error(data?'Could not confirm the change. Refresh the device list before retrying.':
      'Cannot reach the reader. Start HoyoVoice and try again.');
  }finally{clearTimeout(timer);}
  if(!response.ok||!result) throw Error(result?.error||'Reader unavailable. Refresh the device list or restart HoyoVoice.');
  return result;
}

async function refresh(){
  if(busy) return;
  busy=true;
  controls();
  update('scan','Checking devices…');
  for(const id of ['deviceError','soundResult','soundError','captureResult','captureError']) update(id,'');
  try{
    const devices=await request('/api/devices');
    const missing=[];
    for(const key of fields){
      const output=key==='output', select=el(key), current=devices['current_'+key]||'';
      previous[key]=current;
      select.replaceChildren(new Option(output?'System default':'Choose '+key,''));
      for(const name of devices[key]) select.add(new Option(name,name));
      if(current && !devices[key].includes(current)){
        if(output){
          const option=new Option(current+' (unavailable)',current);
          option.disabled=true;
          select.add(option);
        }
        missing.push(key);
      }
      select.value=output||devices[key].includes(current)?current:'';
    }
    loaded=true;
    const inputs=devices.video.length&&devices.audio.length;
    update('missing',inputs?'':'One or both input lists are empty. You can skip this step.');
    update('scan',missing.length?'Saved devices missing from the list ('+missing.join(', ')+'). Choose replacements or reconnect and refresh.':'Device list ready.');
  }catch(error){
    loaded=false;
    update('scan','');
    update('deviceError',error.message);
  }finally{
    busy=false;
    controls();
  }
}

async function save(output){
  if(busy) return;
  const result=output?'soundResult':'captureResult', error=output?'soundError':'captureError';
  update(error,'');
  update(result,'');
  if(!loaded||!connected) return update(error,'Check the reader and refresh the device list.');
  if(!paused||recording) return update(error,'Pause the reader and finish any recording on the dashboard first.');
  if(output&&el('output').selectedOptions[0]?.disabled) return update(error,'Choose an available output first.');
  if(!output&&(!el('audio').value||!el('video').value)) return update(error,'Choose both HDMI inputs or skip this step.');
  const keys=output?['output']:['video','audio'];
  const changes=Object.fromEntries(keys.map(k=>[k,el(k).value]));
  const baseline=Object.fromEntries(keys.map(k=>[k,previous[k]]));
  busy=true;
  controls();
  update(result,output?'Preparing sound check…':'Saving inputs…');
  try{
    const saved=await request('/api/setup/devices',{changes,previous:baseline});
    Object.assign(previous,changes);
    update('scan','');
    // Let the narrator finish before the screen reader announces the save.
    if(output && saved.duration) await new Promise(done=>setTimeout(done,saved.duration*1000));
    update(result,output?'Output saved.':'Inputs saved. Check the signal below.');
  }catch(e){
    update(result,'');
    update(error,e.message);
  }finally{
    busy=false;
    controls();
  }
}

async function poll(){
  try{
    const state=await request('/api/setup/status');
    paused=!state.observing;
    recording=state.recording;
    update('connection','');
    const reader=recording?'Finish recording on the dashboard before setup.':
      paused?'Reader paused. Ready for setup.':'Reader running. Pause it on the dashboard before setup.';
    // NVDA spoke three startup messages at once. Let the reader state
    // take priority on load, reconnect and changes to the pause state.
    const signalLive=connected && el('reader').textContent===reader?'polite':'off';
    if(el('signal').getAttribute('aria-live')!==signalLive) el('signal').setAttribute('aria-live',signalLive);
    connected=true;
    update('reader',reader);
    update('signal',(state.video?'Receiving video.':'Waiting for video.')+' '+
      (state.audio?'Receiving audio samples.':'Waiting for audio samples.'));
  }catch(error){
    connected=false;
    update('signal','');
    update('reader','');
    update('connection',error.message);
  }finally{controls();setTimeout(poll,2000);}
}
for(const key of fields) el(key).onchange=()=>{
  update(key==='output'?'soundResult':'captureResult','');
  update(key==='output'?'soundError':'captureError','');
  controls();
};
el('refresh').onclick=()=>{
  el('scan').setAttribute('aria-live','polite');
  refresh();
};
el('test').onclick=()=>save(true);
el('apply').onclick=()=>save(false);
poll();
refresh();
</script>
</body>
</html>"""
