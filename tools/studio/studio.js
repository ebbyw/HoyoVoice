"use strict";
const $ = id => document.getElementById(id);
const examples = {
  dialogue: "Wait. You heard the bell too? I thought I was the only one.",
  excited: "We made it! Come on, you have to see the view from up here!",
  quiet: "I kept the lantern burning… just in case you came home.",
  lore: "At the edge of the northern sea, a single tower watches over the ice."
};
const starters = [
  ["Natural", "Unprocessed voice", [["af_heart", 1]], {}],
  ["Matriarch", "Warm and measured", [["bf_isabella", 2], ["af_kore", 1]],
    {pitch:-1.5, formant:-.75, speed:.9, tone:-2, grit:21}],
  ["General", "Low and deliberate", [["am_onyx", 3], ["bm_lewis", 1]],
    {pitch:-2.5, formant:-1.5, speed:.92, resonance:1.5, grit:15}],
  ["Scholar", "Clear and precise", [["bf_alice", 3], ["bm_fable", 1]],
    {pitch:.5, formant:1.25, speed:1.03, resonance:3, tone:1.5}],
  ["Merchant", "Brisk and bright", [["bm_fable", 3], ["am_santa", 2]],
    {pitch:1.25, formant:1, speed:1.12, tone:2.5, resonance:1.5}],
  ["Imp", "Small and quick", [["jf_tebukuro", 1], ["af_sky", 2]],
    {pitch:3.5, formant:2.5, speed:1.12, tone:1.5}],
  ["Oracle", "Soft, with a drifting double", [["af_heart", 1]],
    {pitch:1, formant:-.5, speed:.89, tone:1.5, effect:"ethereal", mix:47}],
  ["Veteran", "Rough around the edges", [["am_fenrir", 3], ["am_santa", 2]],
    {pitch:-1, formant:-1.75, speed:.96, grit:40, tone:-2.5, resonance:2}],
  ["Automaton", "Metallic and steady", [["bm_daniel", 1]],
    {pitch:-1, formant:-.5, speed:.96, effect:"mechanical", mix:82}]
];
const labels = {
  pitch:["Pitch", "Low to high", "st"],
  formant:["Formants", "Larger to smaller", "st"],
  speed:["Speed", "Slow to fast", "×"],
  tone:["Tone", "Warm to bright", "dB"],
  resonance:["Resonance", "Midrange", "dB"],
  grit:["Grit", "Saturation", "%"],
  mix:["Effect mix", "Dry to wet", "%"]
};
const pools = {manual:"Manual only", female:"Female pool", male:"Male pool"};
let catalog, catalogEffects, controls, installed, draft, takes = [], lastImport, removing;
const button = (text, title, fn, cls = "") => {
  const el = document.createElement("button");
  el.textContent = text;
  el.title = title;
  el.setAttribute("aria-label", title);
  el.className = cls;
  el.onclick = fn;
  return el;
};
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
function voiceName(id) {
  const [prefix, ...words] = id.split("_");
  return words.map(cap).join(" ") + " (" + prefix.toUpperCase() + ")";
}
function note(id, text, cls = "") {
  $(id).textContent = text;
  $(id).className = "hint " + cls;
}
function poolMenu(el, current) {
  for (const [value, title] of Object.entries(pools)) el.add(new Option(title, value));
  el.value = current;
}
function voiceMenu(el, current) {
  el.replaceChildren();
  for (const v of catalog) el.add(new Option(voiceName(v), v));
  if (!catalog.includes(current)) el.add(new Option("Removed · " + voiceName(current), current));
  el.value = current;
}
async function request(url, data) {
  const args = data instanceof FormData ? {method:"POST", body:data} :
    data ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)} : {};
  const r = await fetch(url, args);
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw new Error(err.error || (r.status === 413 ? "File too large." : "Request failed. Try again."));
  }
  return r.headers.get("Content-Type").includes("audio/wav") ? r.arrayBuffer() : r.json();
}
function neutral() {
  const values = {effect:"dry"};
  for (const [key, spec] of Object.entries(controls)) values[key] = spec[1];
  return values;
}
function markCustom() {
  $("preset").value = "custom";
}
function controlValue(k, value) {
  const unit = labels[k][2];
  if (k === "speed") return value.toFixed(2) + unit;
  return (controls[k][0] < 0 && value > 0 ? "+" : "") + value + (unit === "%" ? "" : " ") + unit;
}
function paintSlider(k) {
  const el = $(k);
  const percent = n => 100 * (n - el.min) / (el.max - el.min);
  const a = percent(controls[k][1]), b = percent(el.value);
  el.style.setProperty("--fill", "linear-gradient(to right, #414252 " + Math.min(a,b) +
    "%, var(--accent) " + Math.min(a,b) + "% " + Math.max(a,b) + "%, #414252 " + Math.max(a,b) + "%)");
  $(k + "Value").value = controlValue(k, Number(el.value));
  el.setAttribute("aria-valuetext", $(k + "Value").value);
}
function addControl(k) {
  const [min, , max, step] = controls[k];
  const [title, hint] = labels[k];
  const row = document.createElement("div");
  row.className = "control";
  const label = document.createElement("label");
  label.htmlFor = k;
  label.textContent = title;
  const small = document.createElement("small");
  small.textContent = hint;
  label.append(small);
  const el = document.createElement("input");
  Object.assign(el, {type:"range", id:k, min, max, step});
  el.oninput = () => {
    draft.design[k] = Number(el.value);
    markCustom();
    paintSlider(k);
  };
  const output = document.createElement("output");
  output.id = k + "Value";
  output.setAttribute("for", k);
  row.append(label, el, output);
  $(k === "mix" ? "amount" : ["tone","grit","resonance"].includes(k) ? "texture" : "delivery").append(row);
}
function paintControls() {
  for (const k in controls) {
    $(k).value = draft.design[k];
    paintSlider(k);
  }
  $("effect").value = draft.design.effect;
  $("mix").disabled = draft.design.effect === "dry";
  $("amount").hidden = $("mix").disabled;
}
function percentages() {
  const total = draft.parts.reduce((n,p) => n + p.weight, 0);
  $("parts").querySelectorAll("span").forEach((el,i) => {
    el.textContent = total > 0 ? Math.round(100 * draft.parts[i].weight / total) + "%" : "—";
  });
}
function paintSources() {
  const many = draft.parts.length > 1;
  $("parts").replaceChildren();
  draft.parts.forEach((part,i) => {
    const row = document.createElement("div");
    row.className = "part";
    const menu = document.createElement("select");
    menu.setAttribute("aria-label", "Source voice " + (i+1));
    voiceMenu(menu, part.voice);
    menu.onchange = () => {
      part.voice = menu.value;
      if (!many && installed[part.voice]?.design) {
        draft.design = {...installed[part.voice].design};
        paintControls();
      }
      markCustom();
    };
    row.append(menu);
    if (many) {
      const weight = document.createElement("input");
      Object.assign(weight, {type:"number", min:.01, max:1000, step:.01, value:part.weight});
      weight.setAttribute("aria-label", "Weight " + (i+1));
      weight.oninput = () => {
        part.weight = Number(weight.value);
        percentages();
        markCustom();
      };
      row.append(weight, document.createElement("span"), button("×", "Remove source " + (i+1), () => {
        draft.parts.splice(i,1);
        paintSources();
        markCustom();
      }, "plain remove"));
    }
    $("parts").append(row);
  });
  percentages();
  $("blendHint").hidden = !many;
  $("addSource").disabled = draft.parts.length >= 8;
}
function loadDraft(data, title = "", preset = "custom") {
  draft = JSON.parse(JSON.stringify(data));
  $("preset").value = preset;
  // A full-length custom name gains "cu_" on export. A programmatic
  // assignment can exceed maxlength even when the original input fit.
  const name = $("name");
  if (title.length > name.maxLength) title = title.replace(/^cu_/, "");
  name.value = title.slice(0, name.maxLength).replace(/[\uD800-\uDBFF]$/, "");
  $("pool").value = "manual";
  paintControls();
  paintSources();
  note("saveNote", "Saves a verified copy. Existing characters keep their voices.");
}
function starter(i) {
  const [name, , mix, knobs] = starters[i];
  loadDraft({parts:mix.map(([voice,weight]) => ({voice,weight})),
             design:{...neutral(),...knobs}}, i ? name : "", i);
}
function sourceNames(data) {
  return data.parts.map(p => voiceName(p.voice)).join(" + ");
}
function validate(data) {
  if (data.parts.some(p => !catalog.includes(p.voice))) throw new Error("Replace the removed source before continuing.");
  if (data.parts.some(p => !(p.weight >= .01 && p.weight <= 1000))) throw new Error("Use weights from 0.01 to 1000.");
}

// A take is immutable. Keep the actual audio for instant repeats until the
// line or recipe changes. Each browser tab owns its own playback and cache.
const clips = new Map();
let context, playing, generation = 0, rendering = false;
let trace;
function waveform(buffer, fraction = 0) {
  const canvas = $("wave"), width = canvas.clientWidth, height = 52;
  const ratio = window.devicePixelRatio || 1;
  if (!width) return;
  if (!trace || trace.buffer !== buffer || trace.width !== width || trace.ratio !== ratio) {
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    canvas.getContext("2d").scale(ratio, ratio);
    // Scan the audio once per take, then just recolour the bars on playback.
    const audio = buffer?.getChannelData(0);
    const count = Math.ceil(width / 4);
    const bars = [];
    for (let i = 0, j = 0; i < count; i++) {
      let peak = 0;
      if (audio) {
        const end = Math.floor(audio.length * (i + 1) / count);
        for (; j < end; j++) peak = Math.max(peak, Math.abs(audio[j]));
      }
      bars.push(Math.max(2, Math.min(height, Math.sqrt(peak) * 77)));
    }
    trace = {buffer, width, ratio, bars};
  }
  const g = canvas.getContext("2d");
  g.clearRect(0, 0, width, height);
  for (let i = 0; i < trace.bars.length; i++) {
    const x = i * 4, h = trace.bars[i];
    g.fillStyle = x < fraction * width ? "#73e6cb" : buffer ? "#83869e" : "#40465a";
    g.fillRect(x, (height-h)/2, 2, h);
  }
}
const seconds = t => Math.floor(t/60) + ":" + String(Math.floor(t%60)).padStart(2, "0");
function progress() {
  if (!playing) return;
  const {node, start} = playing;
  const pos = Math.max(0,context.currentTime - start);
  waveform(node.buffer, pos / node.buffer.duration);
  $("time").textContent = seconds(pos) + " / " + seconds(node.buffer.duration);
  playing.frame = requestAnimationFrame(progress);
}
function stop() {
  generation++;
  if (playing) {
    cancelAnimationFrame(playing.frame);
    playing.node.stop();
    playing = null;
  }
  $("stop").disabled = true;
  $("now").textContent = "Stopped";
  document.querySelector(".take.focus")?.classList.remove("focus");
}
function playClip(buffer) {
  return new Promise(resolve => {
    const node = context.createBufferSource();
    node.buffer = buffer;
    node.connect(context.destination);
    const current = {node, start:context.currentTime};
    playing = current;
    node.onended = () => {
      cancelAnimationFrame(current.frame);
      node.disconnect();
      if (playing === current) playing = null;
      resolve();
    };
    node.start();
    progress();
  });
}
async function audition(items) {
  if (rendering) {
    note("audioNote", "Finishing the previous render. Try again in a moment.");
    return;
  }
  stop();
  const run = generation;
  const text = $("line").value.trim();
  try {
    if (!text) throw new Error("Type an audition line first.");
    $("stop").disabled = false;
    note("audioNote", "Previews play in this browser, outside game recordings.");
    context ??= new AudioContext();
    await context.resume();
    for (const {data, title, row} of items) {
      if (run !== generation) return;
      validate(data);
      const payload = {...data, text};
      const key = JSON.stringify([text, data.parts.map(p => [p.voice, p.weight]),
        data.design.effect, ...Object.keys(controls).map(k => data.design[k])]);
      row?.classList.add("focus");
      if (!clips.has(key)) {
        $("now").textContent = "Rendering " + title + "…";
        $("time").textContent = "–:––";
        waveform();
        rendering = true;
        try {
          const wav = await request("/api/studio/preview", payload);
          const audio = await context.decodeAudioData(wav);
          if (clips.size >= 12) clips.delete(clips.keys().next().value);
          clips.set(key, audio);
        } finally {
          rendering = false;
        }
      }
      if (run !== generation) return;
      $("now").textContent = "Playing " + title;
      const buffer = clips.get(key);
      await playClip(buffer);
      if (run !== generation) return;
      row?.classList.remove("focus");
      waveform(buffer, 1);
      $("time").textContent = seconds(buffer.duration);
      $("now").textContent = "Played " + title;
    }
  } catch(err) {
    if (run === generation) {
      $("now").textContent = "Preview unavailable";
      note("audioNote", err.message, "error");
    }
  } finally {
    if (run === generation) {
      $("stop").disabled = true;
      document.querySelector(".take.focus")?.classList.remove("focus");
    }
  }
}
function details(title, subtitle) {
  const d = document.createElement("div");
  d.className = "grow";
  const strong = document.createElement("strong");
  strong.textContent = title;
  const p = document.createElement("p");
  p.className = "hint";
  p.textContent = subtitle;
  d.append(strong, p);
  return d;
}
function paintTakes() {
  $("takes").replaceChildren();
  takes.forEach((take, i) => {
    const letter = "ABCD"[i];
    const row = document.createElement("div");
    take.row = row;
    row.className = "take";
    const d = take.data.design;
    const summary = sourceNames(take.data) + " · " + controlValue("pitch",d.pitch) +
      " · " + controlValue("speed",d.speed) + (d.effect !== "dry" ? " · " + d.effect : "");
    row.append(button("▶ " + letter, "Play take " + letter, () => audition([take]), "play"),
               details(take.title, summary),
               button("Load", "Load take " + letter, () => loadDraft(take.data, take.title), "plain"),
               button("×", "Remove take " + letter, () => {
                 takes.splice(i,1);
                 paintTakes();
               }, "plain remove"));
    $("takes").append(row);
  });
  $("pin").disabled = takes.length >= 4;
  $("sequence").disabled = !takes.length;
  note("takeNote", takes.length ? "Load a take to edit or save it. Unused takes clear when you leave this page." :
      "Keep up to four designs here and play them on the same line.");
}
function keep(variations) {
  try { validate(draft); } catch(e) { note("takeNote", e.message, "error"); return; }
  const title = $("name").value.trim() || "Design " + (takes.length + 1);
  const current = {title, data:JSON.parse(JSON.stringify(draft))};
  if (!variations) {
    takes.push(current);
  } else {
    if (takes.length && !confirm("Replace the comparison takes with this design and three variations?")) return;
    takes = [current];
    const variants = [
      ["Velvet", {pitch:-1.5, formant:-1, speed:-.06, tone:-2}],
      ["Spark", {pitch:1.75, formant:1, speed:.07, tone:2}],
      ["Gravel", {pitch:-.75, formant:-.5, resonance:2.5, grit:32}]
    ];
    for (const [name, changes] of variants) {
      const data = JSON.parse(JSON.stringify(draft));
      for (const [k, delta] of Object.entries(changes)) {
        const [min, , max] = controls[k];
        const n = data.design[k] + delta;
        data.design[k] = Number(Math.max(min,Math.min(max,n)).toFixed(2));
      }
      // At the limits a whole variation can clamp to the original.
      if (Object.keys(changes).every(k => data.design[k] === draft.design[k])) {
        data.design.pitch -= Math.sign(changes.pitch) * 1.25;
      }
      takes.push({title:name, data});
    }
  }
  paintTakes();
}

function downloadRecipe(id, pack) {
  const recipe = {format:"hoyovoice-design-v1", name:id, parts:pack.parts, design:pack.design};
  const file = new Blob([JSON.stringify(recipe, null, 2)], {type:"application/json"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = id + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}
async function openRecipe(file) {
  try {
    if (file.size > 16384) throw new Error("Recipe too large.");
    const recipe = JSON.parse(await file.text());
    if (recipe?.format !== "hoyovoice-design-v1" || typeof recipe.name !== "string" ||
        !Array.isArray(recipe.parts) || !recipe.parts.length || recipe.parts.length > 8 ||
        !catalogEffects.includes(recipe.design?.effect)) throw new Error("Choose a HoyoVoice recipe.");
    const parts = recipe.parts.map(p => {
      if (typeof p?.voice !== "string" || !Number.isFinite(p.weight)) throw new Error("Invalid source.");
      if (!catalog.includes(p.voice)) throw new Error("Install the missing voice first · " + p.voice);
      return {voice:p.voice, weight:p.weight};
    });
    const design = {effect:recipe.design.effect};
    for (const [k,[min, ,max]] of Object.entries(controls)) {
      const n = recipe.design[k];
      if (!Number.isFinite(n) || n < min || n > max) throw new Error("Invalid " + k + " setting.");
      design[k] = n;
    }
    validate({parts});
    loadDraft({parts,design}, recipe.name);
    location.hash = "design";
    note("saveNote","Recipe loaded. Preview the voice before saving a local copy.");
    note("libraryNote","");
  } catch(err) {
    note("libraryNote", err instanceof SyntaxError ? "Choose a HoyoVoice recipe." : err.message, "error");
  }
}
function paintLibrary() {
  $("count").textContent = Object.keys(installed).length;
  $("installed").replaceChildren();
  for (const [id, pack] of Object.entries(installed)) {
    const row = document.createElement("div");
    row.className = "saved";
    const name = voiceName(id);
    const pool = document.createElement("select");
    pool.setAttribute("aria-label", "Auto-casting for " + name);
    poolMenu(pool, pack.pool);
    pool.onchange = async () => {
      pool.disabled = true;
      try {
        await request("/api/studio/pool", {voice:id, pool:pool.value});
        pack.pool = pool.value;
        note("libraryNote", name + " · " + pools[pool.value], "success");
      } catch(err) {
        pool.value = pack.pool;
        note("libraryNote", err.message, "error");
      } finally { pool.disabled = false; }
    };
    const load = button("Load", "Load " + name, () => {
      loadDraft({parts:[{voice:id,weight:1}],design:pack.design || neutral()}, name.split(" (")[0] + " copy");
      location.hash = "design";
    });
    const remove = button("×", "Remove " + name, async () => {
      if (!confirm("Remove " + name + "? Assigned characters will be auto-cast on their next line. Defaults using it will reset.")) return;
      try {
        await request("/api/delvoice", {voice:id});
        removing = id;
        note("libraryNote", "Removing " + name + "…");
      } catch(err) { note("libraryNote", err.message, "error"); }
    }, "plain remove");
    const used = pack.uses + (pack.uses === 1 ? " character" : " characters");
    row.append(details(name, used + " · " + pack.source), pool, load);
    if (pack.parts?.length > 1 && pack.parts.every(p => catalog.includes(p.voice))) {
      row.append(button("Remix", "Edit the source weights of " + name, () => {
        loadDraft({parts:pack.parts,design:pack.design}, name.split(" (")[0] + " remix");
        location.hash = "design";
      }));
    }
    if (pack.parts && pack.design) {
      row.append(button("Recipe ↓", "Download recipe for " + name, () => downloadRecipe(id, pack), "plain"));
    }
    row.append(remove);
    $("installed").append(row);
  }
  if (!$("installed").childElementCount) $("installed").textContent = "No saved voices yet.";
}
function view() {
  const library = location.hash === "#library";
  $("design").hidden = library;
  $("library").hidden = !library;
  $(library ? "libraryLink" : "designLink").setAttribute("aria-current","page");
  $(library ? "designLink" : "libraryLink").removeAttribute("aria-current");
  if (library && !$("stop").disabled) stop();
  if (!library && !playing) waveform(trace?.buffer);
  window.scrollTo(0,0);
}
function setup(s) {
  controls = s.controls;
  catalogEffects = s.effects;
  $("openRecipe").onclick = () => $("recipeFile").click();
  $("recipeFile").onchange = () => {
    const file = $("recipeFile").files[0];
    if (file) openRecipe(file);
    $("recipeFile").value = "";
  };
  for (const key of Object.keys(labels)) addControl(key);
  for (const effect of s.effects) $("effect").add(new Option(cap(effect),effect));
  poolMenu($("pool"), "manual");
  starters.forEach(([name, hint],i) => $("preset").add(new Option(name + " · " + hint,i)));
  $("preset").add(new Option("Custom design","custom",false,false));
  $("preset").lastChild.disabled = true;
  $("preset").onchange = () => starter(Number($("preset").value));
  $("reset").onclick = () => {
    draft.design = neutral();
    paintControls();
    markCustom();
  };
  $("effect").onchange = () => {
    draft.design.effect = $("effect").value;
    if (!draft.design.mix) draft.design.mix = 50;
    paintControls();
    markCustom();
  };
  $("addSource").onclick = () => {
    const voice = catalog.find(x => !draft.parts.some(p => p.voice === x));
    draft.parts.push({voice,weight:1});
    markCustom();
    paintSources();
  };
  $("line").value = examples.dialogue;
  $("line").oninput = () => {
    $("example").value = "custom";
    if (!$("stop").disabled) stop();
  };
  $("example").onchange = () => {
    if (!$("stop").disabled) stop();
    $("line").value = $("example").selectedOptions[0].dataset.line || examples[$("example").value] || "";
    if (!$("line").value) $("line").focus();
  };
  $("listen").onclick = () => audition([{data:draft,title:"design"}]);
  $("dry").onclick = () => audition([{data:{...draft,design:neutral()},title:"original mix"}]);
  $("stop").onclick = stop;
  $("pin").onclick = () => keep(false);
  $("variations").onclick = () => keep(true);
  $("sequence").onclick = () => audition([...takes]);
  $("save").onsubmit = async e => {
    e.preventDefault();
    const submit = $("save").querySelector("button");
    try {
      validate(draft);
      submit.disabled = true;
      note("saveNote", "Verifying the voice with Kokoro…");
      const result = await request("/api/studio/save", {...draft,name:$("name").value.trim(),pool:$("pool").value});
      note("libraryNote", "");
      note("saveNote", "Saved " + voiceName(result.voice) + ". Choose it in Dashboard → Casting.", "success");
      await refresh();
    } catch(err) { note("saveNote", err.message, "error"); }
    finally { submit.disabled = false; }
  };
  $("import").onsubmit = async e => {
    e.preventDefault();
    const form = new FormData();
    if ($("file").files.length) form.append("file",$("file").files[0]);
    else {
      const path = prompt("Path to a voice pack on this machine");
      if (!path) return;
      form.append("path", path);
    }
    form.append("name",$("importName").value.trim());
    form.append("key",$("key").value.trim());
    try {
      note("importNote", "Verifying voice…");
      await request("/api/addvoice", form);
      $("import").reset();
      lastImport = null;
    } catch(err) { note("importNote", err.message, "error"); }
  };
  $("test").onsubmit = async e => {
    e.preventDefault();
    try {
      await request("/api/say", {voice:$("testVoice").value,text:$("testLine").value.trim()});
      note("testNote", "Queued on HoyoVoice.");
    } catch(err) { note("testNote", err.message, "error"); }
  };
  starter(0);
  window.onhashchange = view;
  view();
}
async function refresh() {
  const data = await request("/api/studio");
  const first = !catalog;
  const changed = JSON.stringify(data.voices) !== JSON.stringify(catalog);
  const updated = JSON.stringify(data.installed) !== JSON.stringify(installed);
  catalog = data.voices;
  installed = data.installed;
  if (first) setup(data);
  if (changed) {
    voiceMenu($("testVoice"), catalog.includes($("testVoice").value) ? $("testVoice").value : "af_heart");
    paintSources();
    // A removed voice ID may be reused for a different tensor.
    for (const key of clips.keys()) {
      if (JSON.parse(key)[1].some(([v]) => !catalog.includes(v))) clips.delete(key);
    }
  }
  if (updated) paintLibrary();
  const lines = JSON.stringify(data.recent);
  if ($("recent").dataset.lines !== lines && document.activeElement !== $("example")) {
    const selected = $("example").value;
    $("recent").replaceChildren();
    for (const line of data.recent) {
      const option = new Option(line.speaker + " · " + line.text.slice(0, 60), "line-" + line.id);
      option.dataset.line = line.text;
      $("recent").append(option);
    }
    $("recent").hidden = !data.recent.length;
    $("recent").dataset.lines = lines;
    $("example").value = selected;
    if (!$("example").value) $("example").value = "custom";
  }
  if (removing && !installed[removing]) {
    note("libraryNote", "Removed " + voiceName(removing), "success");
    removing = null;
  }
  const vi = data.voice_import;
  if (lastImport !== vi.msg) {
    lastImport = vi.msg;
    // A fresh tab may inherit the previous session action, even if a
    // voice with the same name has since been reinstalled.
    if ((!first || vi.state === "busy") && !vi.msg?.startsWith("removed ")) {
      note("importNote", vi.msg || "", vi.state === "error" ? "error" : "");
    }
  }
  $("connection").hidden = true;
}
async function poll() {
  try { await refresh(); }
  catch(err) {
    $("connection").hidden = false;
    note("connection", "Studio disconnected. Retrying… " + err.message, "error");
  }
  setTimeout(poll, 1800);
}
poll();
