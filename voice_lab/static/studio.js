"use strict";
const $ = id => document.getElementById(id);
const keys = ["kokoro", "qwen", "vox"];
const labels = ["Kokoro · 82M", "Qwen3-TTS · 1.7B", "VoxCPM2 · 2B"];
const colors = ["#83d9ce", "#bca7ff", "#ffb68e"];
const rows = {}, player = new Audio();
let config, current, historyList = [], playing = "", queue = [], profile, timer, busy = false;

async function api(url, options) {
  const res = await fetch(url, options);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Could not load the studio.");
  return data;
}
function report(err) {
  $("error").hidden = !err;
  $("error").textContent = err ? err.message : "";
}
function icon(button, id) { button.querySelector("use").setAttribute("href", "#" + id); }
function voice(scene, key) {
  return key === "vox" ? config.cast[scene.actor].name.split(" · ")[0] + " · synthetic" :
    scene[key].replace(/^[ab][fm]_/, "").replace(/_/g, " ").replace(/^./, s => s.toUpperCase());
}
function saved(actor) {
  const base = config.cast[actor];
  let data;
  try { data = JSON.parse(localStorage.getItem("voiceLab." + actor)); } catch {}
  const {kokoro, qwen, personality} = data || base;
  return {kokoro, qwen, personality};
}
function scene() {
  return {...profile, line: $("line").value.trim(), context: $("context").value.trim(),
    mode: $("scene").elements.mode.value, cue: $("cue").value.trim(),
    strength: $("strength").value, actor: $("actor").value};
}
function updateForm() {
  const s = scene();
  $("manual").hidden = s.mode !== "manual";
  $("cue").required = s.mode === "manual";
  $("intensity").hidden = s.mode === "neutral";
  $("length").textContent = $("line").value.length + " / 240";
  $("dirty").hidden = !current || Object.keys(s).every(k => current.scene[k] === s[k]);
  $("preset").value = String(config.scenes.findIndex(x => x.line === s.line && x.context === s.context));
  $("render").disabled = busy || !s.line || (s.mode === "manual" && !s.cue);
  $("render").querySelector("span").textContent = busy ? "Rendering…" : "Render all three";
}
function fill(s) {
  for (const k of ["line", "context", "actor", "cue", "strength"]) $(k).value = s[k];
  $("scene").elements.mode.value = s.mode;
  profile = {personality:s.personality, kokoro:s.kokoro, qwen:s.qwen};
  updateForm();
}
function setProfile(values) {
  for (const key of ["kokoro","qwen","personality"]) $(key).value = values[key];
}
$("edit").onclick = () => {
  const c = config.cast[$("actor").value];
  $("profileTitle").textContent = c.name;
  $("timbre").textContent = c.timbre;
  setProfile(profile);
  $("editor").showModal();
};
$("reset").onclick = () => setProfile(config.cast[$("actor").value]);
$("profile").onsubmit = e => {
  e.preventDefault();
  profile = {kokoro:$("kokoro").value, qwen:$("qwen").value, personality:$("personality").value};
  try { localStorage.setItem("voiceLab." + $("actor").value, JSON.stringify(profile)); }
  catch { report(new Error("Profile applied for this session only. Browser storage is unavailable.")); }
  $("editor").close(); updateForm();
};
for (const btn of document.querySelectorAll(".close")) btn.onclick = () => btn.closest("dialog").close();
$("actor").onchange = () => { profile = saved($("actor").value); updateForm(); };
$("preset").onchange = () => {
  const sample = config.scenes[$("preset").value];
  if (sample) { $("line").value = sample.line; $("context").value = sample.context; }
  updateForm();
};
$("scene").oninput = e => {
  if (e.target !== $("preset") && config) updateForm();
};

function available() {
  return keys.filter(k => current?.results[k]?.seconds);
}
function controls() {
  for (const k of keys) {
    const r = rows[k], active = k === playing && !player.paused;
    r.node.classList.toggle("is-playing", active);
    icon(r.btn, active ? "pause" : "play");
    r.btn.setAttribute("aria-label", (active ? "Pause " : "Play ") + labels[keys.indexOf(k)]);
  }
  const sequential = queue.length > 0 || player.dataset.sequence === "yes";
  $("all").disabled = !available().length;
  $("all").querySelector("span").textContent = sequential ? "Stop" : "Play all";
  icon($("all"), sequential ? "stop" : "play");
}
function progress(k, fraction) {
  if (!k) return;
  const r = rows[k];
  r.seek.value = String(Math.round(fraction * 1000));
  const bars = r.bars.children;
  for (let i=0; i<bars.length; i++) bars[i].classList.toggle("heard", i < bars.length * fraction);
}
function stop() {
  player.pause(); progress(playing, 0); playing = "";
  queue = []; player.dataset.sequence = "no"; controls();
}
function play(k, from, sequencing=false) {
  if (!available().includes(k)) return;
  if (!sequencing) { queue = []; player.dataset.sequence = "no"; }
  if (playing === k && from === undefined && !player.paused) {
    player.pause(); controls(); return;
  }
  if (playing !== k) {
    progress(playing, 0); playing = k;
    player.src = rows[k].download.href;
  }
  if (from !== undefined) player.currentTime = from * current.results[k].seconds;
  player.play().catch(err => { if (err.name !== "AbortError") { stop(); report(err); } });
  controls();
}
player.onplay = controls;
player.onpause = controls;
player.ontimeupdate = () => { if (playing && player.duration) progress(playing,player.currentTime/player.duration); };
player.onended = () => { if (queue.length) play(queue.shift(),0,true); else stop(); };
$("all").onclick = () => {
  if (player.dataset.sequence === "yes") { stop(); return; }
  stop(); queue = available(); player.dataset.sequence = "yes"; play(queue.shift(),0,true);
};
function buildTrack(k, i) {
  const node = $("track").content.firstElementChild.cloneNode(true);
  const r = rows[k] = {node, btn:node.querySelector("button"), seek:node.querySelector("input"),
    bars:node.querySelector(".bars"), download:node.querySelector("a")};
  node.style.setProperty("--accent",colors[i]);
  node.querySelector("h3").textContent = labels[i];
  r.btn.onclick = () => play(k);
  r.download.setAttribute("aria-label","Download " + labels[i] + " WAV");
  r.download.title = "Download WAV";
  r.seek.setAttribute("aria-label","Seek " + labels[i]);
  r.seek.oninput = () => play(k,Number(r.seek.value)/1000);
  $("tracks").append(node);
}
function show(take, restore=false) {
  if (current?.id !== take.id) stop();
  current = take;
  if (restore) fill(take.scene);
  const d = take.direction;
  $("intent").textContent = d ? d.label : "Directing…";
  $("source").textContent = d ? d.source + (d.elapsed ? " · " + d.elapsed + "s" : "") : "Local model";
  $("note").textContent = d ? d.note || "Using each engine’s natural delivery." : "Reading the scene and character profile…";
  for (const k of keys) {
    const r = rows[k], result = take.results[k], ready = !!result?.seconds;
    const state = r.node.querySelector(".timing");
    r.node.querySelector(".voice").textContent = voice(take.scene,k);
    r.btn.disabled = r.seek.disabled = r.download.hidden = !ready;
    r.node.querySelector("time").textContent = ready ? result.seconds.toFixed(1)+"s" : "–";
    state.classList.toggle("failure",!!result?.error);
    if (ready) {
      const path = "/audio/" + take.id + "/" + k;
      if (r.download.getAttribute("href") !== path || !r.bars.childElementCount) {
        r.download.href = path;
        r.download.download = k + "-" + take.id.slice(0,8) + ".wav";
        r.bars.replaceChildren(...result.peaks.map(height => {
          const bar = document.createElement("b");
          bar.style.height = Math.sqrt(height)*100 + "%"; return bar;
        }));
        progress(k,0);
      }
      state.textContent = (k === "kokoro" ? "Baseline" : d.label) + " · " +
        result.render.toFixed(2)+"s render · "+ result.rate/1000 + " kHz" +
        (result.setup > .1 ? " · "+result.setup.toFixed(1)+"s setup" : "");
    } else {
      r.bars.replaceChildren();
      state.textContent = result?.error || (take.status === k ? "Rendering locally…" : "Waiting…");
    }
  }
  controls(); updateForm();
}
$("historyBtn").onclick = () => {
  $("recent").replaceChildren(...historyList.map(t => {
    const btn = document.createElement("button"), meta = document.createElement("small");
    meta.textContent = [config.cast[t.scene.actor].name, t.direction?.label || "Directing", Object.values(t.results).some(r => r.error) ? "Partial take" : t.id.slice(0,6)].join(" · ");
    btn.append(meta,t.scene.line);
    btn.onclick = () => { show(t,true); $("history").close(); };
    return btn;
  }));
  $("history").showModal();
};
async function refresh(target, restore=false) {
  clearTimeout(timer);
  try {
    historyList = await api("/api/takes");
    const first = historyList[0];
    busy = Boolean(first && !first.done);
    $("count").textContent = historyList.length;
    $("historyBtn").disabled = !first || busy;
    const active = historyList.find(t => t.id === target) || first;
    if (active) show(active,restore || active.id !== target);
    else {
      $("intent").textContent = "Ready";
      $("source").textContent = "Local models";
      $("note").textContent = "Choose a scene and render to hear the three voices.";
    }
    updateForm();
    if (busy) timer = setTimeout(() => refresh(active.id),650);
  } catch(err) {
    report(err); busy = false; updateForm();
  }
}
$("scene").onsubmit = async e => {
  e.preventDefault();
  if (busy) return;
  stop(); report(null); busy = true; updateForm();
  try {
    const job = await api("/api/takes",{method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify(scene())});
    await refresh(job.id);
  } catch(err) { report(err); busy = false; updateForm(); }
};
async function init() {
  keys.forEach(buildTrack);
  config = await api("/api/studio");
  $("preset").add(new Option("Custom scene","-1"));
  config.scenes.forEach((s,i) => $("preset").add(new Option(s.title,i)));
  Object.entries(config.cast).forEach(([id,c]) => $("actor").add(new Option(c.name,id)));
  for (const k of ["kokoro","qwen"]) config[k].forEach(name => $(k).add(new Option(name,name)));
  fill({...config.scenes[0],actor:"scout",mode:"auto",strength:"natural",cue:"",...saved("scout")});
  await refresh(null,true);
}
init().catch(report);
