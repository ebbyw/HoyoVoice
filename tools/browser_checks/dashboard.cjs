// Use Flask's own templates and response shapes, with no server or capture devices.
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {resolve} = require('node:path');
const playwright = require('playwright');
const root = resolve(__dirname, '../..');
const py = process.env.PYTHON || resolve(root, process.platform === 'win32' ?
  '.venv/Scripts/python.exe' : '.venv/bin/python');
const routes = JSON.parse(execFileSync(py, [resolve(__dirname, 'fixture.py')], {maxBuffer: 4 << 20}));
const state = routes['/api/state'];
const origin = 'https://fixture.test';
const errors = [], posts = [];
let disconnected = false, saveError = false;

async function fixture(route) {
  const req = route.request(), url = new URL(req.url());
  if (url.protocol === 'file:') return route.continue();
  assert.equal(url.origin, origin);
  const path = url.pathname;
  if (disconnected) return route.abort();
  if (req.method() === 'POST') {
    const body = req.postDataJSON();
    posts.push({path,body});
    if (path === '/api/accessibility') {
      if (saveError) return route.fulfill({status:500,json:{error:'Settings unchanged.'}});
      state.accessibility = body.values;
      return route.fulfill({json:body.values});
    }
    return route.fulfill({json:{ok:true}});
  }
  if (path === '/live.jpg' || path.startsWith('/shots/')) return route.fulfill({status:404});
  const body = routes[path];
  assert.ok(body, 'Unexpected request for ' + path);
  return route.fulfill(typeof body === 'string' ? {contentType:'text/html; charset=utf-8',body} : {json:body});
}

async function audit(p, label) {
  await p.addScriptTag({path:require.resolve('axe-core/axe.min.js')});
  const failures = await p.evaluate(async () => (await axe.run()).violations.map(v =>
    [v.id, v.nodes.map(n => n.target.join(', '))]));
  assert.deepEqual(failures, [], label);
  for (const width of [640, 320]) {
    await p.setViewportSize({width, height:720});
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), width, label);
  }
  await p.setViewportSize({width:1280,height:900});
  console.log('ok   ', label, 'axe and reflow');
}

async function run(browser) {
  const p = await browser.newPage();
  p.setDefaultTimeout(5000);
  p.on('pageerror', error => errors.push(error.message));
  await p.route('**/*', fixture);
  // These are live-region writes. Actual speech still needs NVDA on Windows.
  await p.addInitScript(() => {
    window.notices = [];
    new MutationObserver(records => {
      for (const {target} of records) {
        if (!['reader','scan','signal','connection'].includes(target.id) || !target.textContent) continue;
        const live = target.getAttribute('aria-live');
        if (live === 'off' || (!live && !target.matches('[role=status],[role=alert]'))) continue;
        window.notices.push([target.id, target.textContent]);
      }
    }).observe(document, {subtree:true, childList:true});
  });
  const notices = () => p.evaluate(() => window.notices.splice(0));
  const key = k => p.keyboard.press(k);
  const active = selector => p.locator(selector).evaluate(el => el === document.activeElement);
  const tab = process.platform === 'darwin' && browser.browserType().name() === 'webkit' ? 'Alt+Tab' : 'Tab';
  const navigate = async path => {
    await p.goto(origin + path);
    if (path === '/') await p.waitForSelector('#casting select');
    if (path === '/accessibility') await p.waitForSelector('#preferences');
  };
  await navigate('/');
  await audit(p, 'Dashboard');
  assert.ok(await p.locator('#adaptiveOCR').evaluate(input => {
    const label = getComputedStyle(input.parentElement);
    return label.display === 'flex' && parseFloat(label.columnGap) > 0;
  }));
  await key(tab);
  await key('Enter');
  assert.ok(await active('#vidDev'));
  await navigate('/');
  await key(tab);
  await key(tab);
  await key('Enter');
  assert.ok(await active('#sayText'));
  await p.getByRole('button', {name:'Speak',exact:true}).click();
  assert.ok(await active('#sayText'));
  assert.equal(posts.length, 0);
  assert.equal(await p.getByRole('checkbox', {name:'Muted for Mira'}).count(), 1);
  assert.equal(await p.getByRole('combobox', {name:'Voice for Finn'}).count(), 1);
  assert.equal(await p.getByRole('link', {name:/Open live/}).count(), 0);
  const replay = '#log button', del = '[data-ch="Mira"][data-role="del"]';
  for (const [selector, change] of [
    ['#recordings a', () => state.recordings[0].mb++],
    [replay, () => state.events[0].text = 'A second observation.'],
    [del, () => state.characters.Ann = {voice:'af_bella'}],
  ]) {
    await p.locator(selector).focus();
    change();
    await p.waitForTimeout(1300);
    assert.ok(await active(selector), 'focus lost on ' + selector);
  }
  await key(tab);
  await p.waitForSelector('[aria-label="Voice for Ann"]');
  await p.locator('#toggleLog').click();
  assert.equal(await p.locator('#toggleLog').getAttribute('aria-expanded'), 'false');
  await p.locator('#toggleLog').click();
  state.observing = true;
  state.dialogue_engine = 'qwen';
  state.qwen_realtime = true;
  state.can_switch_engine = true;
  await p.waitForSelector('#previewLink');
  await audit(p, 'Live dashboard with Qwen');
  await navigate('/accessibility');
  await audit(p, 'Accessibility');
  const setting = name => p.locator('input[name="'+name+'"]');
  for (const name of ['enabled','repeat','stop','shortcuts','shortcut_repeat','status']) {
    await setting(name).focus();
    await key('Space');
  }
  await p.waitForTimeout(1300);
  assert.ok(await setting('status').isChecked());
  const save = p.getByRole('button',{name:'Save settings'});
  saveError = true;
  await save.focus();
  await key('Enter');
  await p.getByText(/Could not save/).waitFor();
  assert.ok(await active('button[type=submit]'));
  assert.ok(await p.locator('#repeat').isHidden());
  saveError = false;
  await key('Enter');
  await p.getByText('Settings saved.').waitFor();
  assert.ok(await active('button[type=submit]'));
  await p.locator('#jump').focus();
  await key('Enter');
  assert.ok(await active('#repeat'));
  await key('Alt+Shift+r');
  await p.waitForTimeout(200);
  assert.deepEqual(posts.at(-1).body,{action:'repeat',shortcut:true});
  await p.locator('#stop').focus();
  await key('Space');
  await p.getByText('Speech stopped.').waitFor();
  state.reader_status = 'Reader paused';
  await p.getByText('Reader paused',{exact:true}).waitFor();
  disconnected = true;
  await p.locator('#connection').getByText(/Disconnected/).waitFor();
  await notices();
  disconnected = false;
  await p.getByText('Reader paused',{exact:true}).waitFor();
  assert.deepEqual(await notices(), [['reader','Reader paused']]);
  state.accessibility.enabled = false;
  await p.locator('#stop').waitFor({state:'hidden'});
  assert.ok(await setting('enabled').evaluate(el => el === document.activeElement));
  const count = posts.length;
  await key('Alt+Shift+r');
  disconnected = true;
  await p.locator('#connection').getByText(/Disconnected/).waitFor();
  await notices();
  disconnected = false;
  await p.getByText('Reconnected.',{exact:true}).waitFor();
  await p.waitForTimeout(1200);
  assert.deepEqual(await notices(), [['connection','Reconnected.']]);
  assert.ok(await setting('enabled').evaluate(el => el === document.activeElement));
  assert.equal(posts.length, count);
  await navigate('/setup');
  await p.locator('#output:enabled').waitFor();
  await p.locator('#signal').getByText(/Waiting for video/).waitFor();
  const ready = ['reader','Reader paused. Ready for setup.'];
  assert.deepEqual((await notices()).filter(([,s])=>!s.startsWith('Checking')), [ready]);
  await audit(p, 'Setup guide');
  for(const id of ['video','audio']) assert.equal(await p.locator('#'+id).inputValue(), '');
  assert.equal(await p.locator('#apply').getAttribute('aria-disabled'), 'true');
  await p.locator('#output').selectOption('Headphones');
  await p.locator('#test').focus();
  await key('Enter');
  await p.getByText('Output saved.').waitFor();
  assert.ok(await active('#test'));
  assert.deepEqual(posts.at(-1).body.changes, {output:'Headphones'});
  await p.locator('#video').selectOption('Demo card');
  assert.equal(await p.locator('#apply').getAttribute('aria-disabled'), 'true');
  await p.locator('#audio').selectOption('Demo audio');
  await p.locator('#apply').focus();
  await key('Space');
  await p.getByText(/Inputs saved/).waitFor();
  assert.ok(await active('#apply'));
  assert.deepEqual(posts.at(-1).body.changes, {video:'Demo card',audio:'Demo audio'});
  routes['/api/setup/status'].video = true;
  await p.locator('#signal').getByText(/Receiving video/).waitFor();
  assert.deepEqual(await notices(), [['signal','Receiving video. Waiting for audio samples.']]);
  disconnected = true;
  await p.locator('#connection').getByText(/Cannot reach/).waitFor();
  await notices();
  disconnected = false;
  await p.locator('#reader').getByText(/Ready for setup/).waitFor();
  assert.deepEqual(await notices(), [ready]);
  assert.ok(await active('#apply'));
  routes['/api/setup/status'].observing = true;
  await p.getByText(/Pause it on the dashboard/).waitFor();
  assert.equal(await p.locator('#test').getAttribute('aria-disabled'), 'true');
  assert.equal(await p.locator('#apply').getAttribute('aria-disabled'), 'true');
  routes['/api/devices'].audio = [];
  await p.locator('#refresh').click();
  await p.getByText(/input lists are empty/).waitFor();
  assert.ok((await notices()).some(([id,s]) => id==='scan' && s.startsWith('Saved devices missing')));
  await p.getByRole('link',{name:'Open Accessibility'}).click();
  await p.getByRole('link',{name:'Back to setup guide'}).click();
  await p.locator('#output:enabled').waitFor();
  await p.getByRole('link',{name:'Try the offline story'}).click();
  await p.locator('#next').waitFor();
  await audit(p, 'Standalone preview');
  assert.deepEqual(errors, []);
  console.log('ok    keyboard, focus across polls, failed save, stale tabs and reconnect');
}

(async () => {
  const browser = await playwright[process.env.BROWSER || 'chromium'].launch({executablePath:process.env.BROWSER_PATH});
  try { await run(browser); } finally { await browser.close(); }
})();
