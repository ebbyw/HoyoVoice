'use strict';

const el = id => document.getElementById(id);
const scenes = story.scenes;
let index = -1, lastStory = null, playing = null;
const audio = new Audio();

// NVDA can visit the transcript at any time. Only send short action results
// to the live region, never a second copy of the line that is playing.
function report(message) {
  el('notice').replaceChildren(document.createTextNode(message));
}

function stop(message = '') {
  if (playing) clearTimeout(playing.timer);
  playing = null;
  audio.pause();
  audio.onended = null;
  audio.onerror = null;
  el('pause').textContent = 'Pause';
  el('error').textContent = '';
  report(message);
}

function fail(run) {
  if (playing !== run) return;
  stop();
  el('error').textContent = 'Could not play this clip. The transcript is below. If you downloaded a ZIP, extract the whole folder, then try again.';
}

function playClip(run) {
  if (playing !== run || run.paused) return;
  run.waiting = false;
  const key = run.keys.shift();
  audio.src = typeof recordings === 'undefined' ? 'speech/' + key + '.mp3' : recordings[key];
  audio.playbackRate = Number(el('speed').value);
  audio.volume = Number(el('volume').value);
  audio.onerror = () => { if (audio.error) fail(run); };
  audio.onended = () => {
    if (playing !== run || !audio.ended) return;
    if (run.keys.length) {
      playClip(run);
    } else {
      finish(run);
    }
  };
  startAudio(run);
}

function startAudio(run) {
  audio.play().catch(error => {
    // An interrupted play promise can reject after Pause or a new scene.
    if (error.name !== 'AbortError' && !run.paused) fail(run);
  });
}

function finish(run) {
  if (run.sequence && index < scenes.length - 1 && el('auto').checked) {
    run.waiting = true;
    run.timer = setTimeout(() => {
      if (playing === run && !run.paused) visit(index + 1);
    }, 1400);
  } else {
    stop(run.done);
  }
}

function play(keys, done, sequence = false) {
  stop();
  const run = playing = {keys, sequence, done, paused: false};
  el('transcript').textContent = keys.map(key => story.clips[key].text).join('\n');
  if (keys.length) {
    playClip(run);
  } else {
    el('transcript').textContent = 'This announcement is off. Use Read screen or change Preview settings.';
    run.done = 'Announcement off. Choose Next scene or Read screen.';
    finish(run);
  }
}

function selections(scene) {
  return scene.parts.map(part => el(part.feature).checked ? part.clip : part.plain).filter(Boolean);
}

function visit(i) {
  if (i < 0) return report('You are at the beginning. Choose Start story.');
  index = i;
  const scene = scenes[index];
  const last = index === scenes.length - 1;
  el('position').textContent = 'Scene ' + (i + 1) + ' of ' + scenes.length + ' · ' + scene.title;
  el('next').textContent = last ? 'Start again' : 'Next scene';
  if (i === 0) lastStory = null;
  if (scene.story) lastStory = scene;
  play(selections(scene), last ? 'Story complete. You can start again.' :
    'Scene ' + (i + 1) + ' complete. Choose Next scene.', el('auto').checked);
}

function pause() {
  if (!playing) return report('Nothing is playing.');
  const run = playing;
  run.paused = !run.paused;
  el('pause').textContent = run.paused ? 'Resume' : 'Pause';
  if (run.paused) {
    clearTimeout(run.timer);
    audio.pause();
    report('Paused.');
  } else {
    report('');
    if (run.waiting) finish(run);
    else startAudio(run);
  }
}

el('next').onclick = () => visit((index + 1) % scenes.length);
el('previous').onclick = () => index > 0 ? visit(index - 1) : report('No earlier scene.');
el('again').onclick = () => visit(index);
el('pause').onclick = pause;
el('stop').onclick = () => stop('Speech stopped.');
el('screen').onclick = () => index < 0 ? report('Start the story first.') :
  play([scenes[index].screen], 'Screen reading complete.');
el('test').onclick = () => play(['test'], 'Sound check complete.');
el('repeat').onclick = () => lastStory ? play(selections(lastStory), 'Repeat complete.') :
  report('No story line yet. Choose Start story.');
el('speed').onchange = () => { audio.playbackRate = Number(el('speed').value); };
el('volume').onchange = () => { audio.volume = Number(el('volume').value); };
el('auto').onchange = () => {
  if (!playing || el('auto').checked) return;
  playing.sequence = false;
  if (playing.waiting) stop('Automatic playback off.');
};
for (const box of document.querySelectorAll('fieldset input')) {
  box.onchange = () => {
    if (!box.checked && playing) stop('Speech stopped. Replay the scene to hear your changes.');
  };
}

document.addEventListener('keydown', event => {
  const button = {KeyP:'pause', KeyS:'stop', KeyR:'repeat', KeyD:'screen'}[event.code];
  if (!button || !el('shortcuts').checked || event.defaultPrevented || event.repeat ||
      event.isComposing || !event.altKey || !event.shiftKey || event.ctrlKey || event.metaKey ||
      event.target.matches('select, textarea, input:not([type=checkbox])') || event.target.isContentEditable) return;
  event.preventDefault();
  el(button).click();
});
el('notes').value = '';
el('download').onclick = () => {
  const notes = el('notes').value.trim();
  if (!notes) {
    el('notesResult').textContent = 'Write a note first.';
    el('notes').focus();
    return;
  }
  const file = new Blob([notes + '\n'], {type:'text/plain;charset=utf-8'});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(file);
  link.download = 'HoyoVoice-preview-notes.txt';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  el('notesResult').textContent = 'Check your browser downloads for HoyoVoice-preview-notes.txt.';
};
window.addEventListener('pagehide', () => stop());
if (typeof recordings === 'undefined' && location.pathname.endsWith('/preview/')) {
  el('back').hidden = el('liveNote').hidden = false;
}
// Firefox may restore inputs when the user reloads the file.
for (const box of document.querySelectorAll('input')) box.checked = box.defaultChecked;
el('speed').value = el('volume').value = '1';
el('launchError').hidden = true;
el('controls').hidden = false;
