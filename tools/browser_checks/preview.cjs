// Run against real MP3 playback, including the pause between scenes.
const assert = require('node:assert/strict');
const {pathToFileURL} = require('node:url');
const {resolve} = require('node:path');
const fs = require('node:fs');
const playwright = require('playwright');

async function check(browser, file) {
  const page = await browser.newPage();
  page.setDefaultTimeout(8000);
  const failures = [];
  page.on('pageerror', error => failures.push(error.message));
  page.on('request', req => { if (/^https?:/.test(req.url())) failures.push(req.url()); });
  await page.goto(pathToFileURL(file).href);
  // Safari on macOS can limit plain Tab to text fields and lists.
  const macWebKit = process.platform === 'darwin' && browser.browserType().name() === 'webkit';
  const press = key => page.keyboard.press(macWebKit && key === 'Tab' ? 'Alt+Tab' : key);
  const active = () => page.evaluate(() => document.activeElement.id);
  const click = id => page.locator('#' + id).click();
  const transcript = () => page.locator('#transcript').innerText();
  const playing = () => page.waitForFunction(() => audio.currentTime > .05 && !audio.paused);
  assert.equal(await page.evaluate(() => audio.paused), true);
  await press('Tab');
  assert.equal(await active(), 'test');
  await press('Enter');
  await playing();
  assert.match(await transcript(), /narrator/);
  for (const id of ['settings', 'tips', 'next']) {
    await press('Tab');
    assert.equal(await page.evaluate(() => document.activeElement.id || document.activeElement.hash.slice(1)), id);
  }
  await press('Enter');
  await playing();
  assert.match(await transcript(), /^Mira\./);
  assert.equal(await active(), 'next');
  await press('Tab');
  await press('Space');
  assert.equal(await page.evaluate(() => audio.paused), true);
  await press('Space');
  await playing();
  await click('next');
  assert.match(await transcript(), /3 choices.+Option 3/);
  await click('screen');
  assert.doesNotMatch(await transcript(), /Option 3/);
  await click('repeat');
  assert.match(await transcript(), /3 choices/);
  await click('number_choices');
  assert.equal(await page.evaluate(() => audio.paused), true);
  await click('again');
  assert.doesNotMatch(await transcript(), /Option 1/);
  await click('next');
  assert.match(await transcript(), /^Quest\./);
  await click('next');
  assert.match(await transcript(), /^Interaction\./);
  await click('next');
  assert.match(await transcript(), /Brass Key\nThe key/);
  await click('highlighted_items');
  await click('again');
  assert.match(await transcript(), /^The key/);
  await click('item_descriptions');
  await click('again');
  assert.match(await transcript(), /off/);
  await click('screen');
  assert.match(await transcript(), /Inventory capacity/);
  await click('shortcuts');
  await press('Alt+Shift+r');
  assert.match(await transcript(), /Where is the key/);
  await press('Alt+Shift+s');
  assert.equal(await page.evaluate(() => audio.paused), true);
  await click('previous');
  assert.match(await transcript(), /^Interaction/);
  await click('stop');
  await click('download');
  assert.equal(await active(), 'notes');
  await page.locator('#notes').fill('Mira spoke clearly.');
  await page.locator('#notes').press('Alt+Shift+r');
  assert.equal(await page.evaluate(() => audio.paused), true);
  const pending = page.waitForEvent('download');
  await click('download');
  const fileCopy = await pending;
  assert.equal(fs.readFileSync(await fileCopy.path(), 'utf8'), 'Mira spoke clearly.\n');
  await page.reload();
  assert.equal(await page.locator('#notes').inputValue(), '');
  assert.equal(await page.locator('#shortcuts').isChecked(), false);
  await page.locator('#speed').selectOption('2');
  await click('auto');
  await click('next');
  await page.waitForFunction(() => playing?.waiting);
  await click('pause');
  await page.waitForTimeout(1600);
  assert.equal(await page.evaluate(() => index), 0);
  await click('pause');
  await page.waitForFunction(() => index === 1);
  await click('stop');
  await page.waitForTimeout(1600);
  assert.equal(await page.evaluate(() => playing), null);
  assert.equal(await page.evaluate(() => index), 1);
  await click('again');
  await page.waitForFunction(() => index === 7 && !playing, null, {timeout: 55000});
  assert.match(await transcript(), /^Finn/);
  assert.match(await page.locator('#notice').innerText(), /complete/);
  await click('next');
  assert.match(await transcript(), /^Mira/);
  await click('stop');
  assert.equal(await page.locator('#error').innerText(), '');
  assert.deepEqual(failures, []);
  console.log('ok   ', browser.browserType().name(), file);
  await page.close();
}

(async () => {
  const browser = await playwright[process.env.BROWSER || 'chromium'].launch({
    executablePath: process.env.BROWSER_PATH
  });
  try {
    const files = [resolve(__dirname, '../../preview/index.html'), ...process.argv.slice(2)];
    // Only one page can own keyboard focus at a time in Firefox.
    for(const file of files) await check(browser, file);
  } finally { await browser.close(); }
})();
