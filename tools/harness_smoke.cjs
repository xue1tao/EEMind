// Local browser regression for P7.4 visual harness design, view flip, wire specs, and assembly export.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');

async function run() {
  const url = new URL(process.argv[2]);
  assert.equal(url.protocol, 'http:');
  assert.equal(url.hostname, '127.0.0.1');
  const browser = await chromium.launch({headless: true, executablePath: process.env.EEMIND_CHROME});
  const page = await browser.newPage({viewport: {width: 1440, height: 960}});
  page.setDefaultTimeout(7000);
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));

  const el = s => page.locator(s);
  const click = s => el(s).first().click();
  const ready = () => el('#busy').waitFor({state: 'hidden'});
  const load = async name => {
    await click('[data-case]:has(span:text-is("' + name + '"))');
    await el('#name:text-is("' + name + '")').waitFor();
    await ready();
  };
  const shot = async name => {
    if (process.env.EEMIND_SCREENSHOTS === '1') {
      await page.evaluate(() => { const t = document.getElementById('toast'); if (t) t.hidden = true; });
      const dir = path.join(__dirname, '../artifacts/harness-ui');
      fs.mkdirSync(dir, {recursive: true});
      await page.screenshot({path: path.join(dir, name + '.png')});
    }
  };
  const downloadExport = async file => {
    const wait = page.waitForEvent('download');
    await click('a.export[href$="/' + file + '"]');
    return fs.readFileSync(await (await wait).path());
  };

  try {
    await page.goto(url.origin);
    await el('#content:not([hidden])').waitFor();
    await ready();

    // 1. Connector view orientation flip in default review mode keeps physical pin numbers, locks, and review intact.
    assert.equal(await el('#rows .error').count(), 2);
    assert.equal(await el('.padlock.closed').count(), 2);
    assert.equal(await el('#healthStrip .healthChip.error:has-text("冲突 2")').count(), 1);
    assert.equal(await el('.pin1Key').count(), 2);
    await shot('light-review');
    await click('#themeToggle');
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), 'dark');
    await shot('dark-review');
    await click('#themeToggle');
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), 'light');
    const pinY = async ep => el(`[data-pin='${JSON.stringify(ep)}']`).boundingBox().then(b => b.y);
    const y1Before = await pinY(['comm', 'J1', '1']);
    const y4Before = await pinY(['comm', 'J1', '4']);
    assert.ok(y1Before < y4Before, 'Front view should place pin 1 above pin 4');

    await click('[data-flip-port="comm/J1"]');
    assert.equal(await el('[data-flip-port="comm/J1"]').getAttribute('aria-pressed'), 'true');
    const y1Rear = await pinY(['comm', 'J1', '1']);
    const y4Rear = await pinY(['comm', 'J1', '4']);
    assert.ok(y4Rear < y1Rear, 'Rear view should place pin 4 above pin 1 visually');
    assert.equal(await el('#rows .error').count(), 2);
    assert.equal(await el('.padlock.closed').count(), 2);

    // Assembly drawing on conflicted harness must carry red prohibition banner and rear orientation.
    await click('#assemblyBtn');
    await el('.asmStatus.error').waitFor();
    assert.match(await el('.asmStatus.error').innerText(), /禁止按此图直接装配/);
    const badAsmHref = await el('a.export[href$="/assembly.html"]').getAttribute('href');
    const badCsvHref = await el('a.export[href$="/harness.csv"]').getAttribute('href');
    const badAsmHtml = await (await page.request.get(new URL(badAsmHref, url.origin).href)).text();
    const badCsvText = await (await page.request.get(new URL(badCsvHref, url.origin).href)).text();
    assert.match(badAsmHtml, /禁止按此图直接装配/);
    assert.match(badAsmHtml, /comm\/J1 · 背视 · 进线面/);
    assert.match(badAsmHtml, /UART-01/);
    assert.match(badCsvText, /背视 · 进线面/);
    assert.match(badCsvText, /冲突/);
    await click('#close');

    // 2. Enter Harness Design Mode, swap pins 2 & 3, test undo/redo, edit wire color/gauge/length/note, save copy.
    await click('#designMode');
    await el('#harnessBar:not([hidden])').waitFor();
    assert.ok(await el('#properties').isDisabled());
    assert.ok(await el('#exports').isDisabled());
    assert.ok(await el('#full').isHidden());
    assert.ok(await el('#solve').isDisabled());
    assert.equal(await el('[data-flip-port="comm/J1"]').getAttribute('aria-pressed'), 'true');

    // Select wire main/J1/2 <-> comm/J1/2 via its unobstructed wire handle and 1-click swap with comm/J1/3.
    const wire2Key = JSON.stringify(['comm', 'J1', '2']) + '|' + JSON.stringify(['main', 'J1', '2']);
    await click(`.wire-handle[data-design-wire='${wire2Key}']`);
    await el('#hdRightTarget').waitFor();
    await el('#hdRightTarget').selectOption(JSON.stringify(['comm', 'J1', '3']));
    await el('#hdStatus .error:text-is("冲突 0")').waitFor();
    assert.equal(await el('#rows .error').count(), 0);
    assert.equal(await el('#rows .no_conflict').count(), 4);

    // Undo restores 2 conflicts; Redo clears them again.
    await click('#hdUndo');
    await el('#hdStatus .error:text-is("冲突 2")').waitFor();
    assert.equal(await el('#rows .error').count(), 2);
    await click('#hdRedo');
    await el('#hdStatus .error:text-is("冲突 0")').waitFor();
    assert.equal(await el('#rows .error').count(), 0);

    // Edit wire specs on pins 1, 2, 4; verify invalid length disables save cleanly.
    const wire1Key = JSON.stringify(['comm', 'J1', '1']) + '|' + JSON.stringify(['main', 'J1', '1']);
    await click(`.wire-handle[data-design-wire='${wire1Key}']`);
    await click('[data-color="BK"]');
    // A preview can arrive between keystrokes. It must not detach the active field.
    await el('#hdGauge').focus();
    await page.keyboard.type('22 AWG', {delay: 240});
    await el('#hdSave:enabled').waitFor();
    assert.equal(await el('#hdGauge').inputValue(), '22 AWG');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'hdGauge');
    await el('#hdLength').fill('0.001');
    await el('#hdStatus .hdErr').waitFor();
    assert.ok(await el('#hdSave').isDisabled());
    await el('#hdLength').fill('-10');
    await el('#hdStatus .hdErr').waitFor();
    assert.ok(await el('#hdSave').isDisabled());
    await el('#hdLength').fill('150');
    await el('#hdNote').fill('主地测试样线');
    await el('#hdSave:enabled').waitFor();
    let prompted = false;
    page.once('dialog', async d => { prompted = true; await d.dismiss(); });
    await click('#hdCancel');
    assert.ok(prompted);
    assert.equal(await el('#hdNote').inputValue(), '主地测试样线');

    const wire2SwappedKey = JSON.stringify(['comm', 'J1', '3']) + '|' + JSON.stringify(['main', 'J1', '2']);
    await click(`.wire-handle[data-design-wire='${wire2SwappedKey}']`);
    await click('[data-color="YE"]');
    await el('#hdGauge').fill('26 AWG');
    await el('#hdLength').fill('150');

    const wire4Key = JSON.stringify(['comm', 'J1', '4']) + '|' + JSON.stringify(['main', 'J1', '4']);
    await click(`.wire-handle[data-design-wire='${wire4Key}']`);
    await click('[data-color="RD"]');
    await el('#hdGauge').fill('22 AWG');
    await el('#hdLength').fill('150');
    await el('#hdSave:enabled').waitFor();
    assert.ok(await el('.wireSpecPill').count() >= 3);
    assert.match(await el('.hdBound').innerText(), /不作为电气额定值或载流能力依据/);
    await shot('design-desktop');

    // Mobile 390px layout check while inside Harness Design Mode with Wire Inspector open.
    await page.setViewportSize({width: 390, height: 844});
    await el('svg.design-graph[viewBox^="0 0 420"]').waitFor();
    for (const sel of ['body', '#drawing', '#harnessBar', '#harnessInspector']) {
      const overflow = await el(sel).evaluate(n => n.scrollWidth - n.clientWidth);
      assert.ok(overflow <= 1, sel + ' overflows on 390px viewport by ' + overflow);
    }
    await shot('design-mobile');
    await page.setViewportSize({width: 1440, height: 960});
    await el('svg.design-graph[viewBox^="0 0 1024"]').waitFor();

    // Save isolated harness copy.
    await click('#hdSave');
    await el('#harnessBar').waitFor({state: 'hidden'});
    await el('#tag:text-is("线束副本")').waitFor();
    await ready();
    assert.equal(await el('#rows .error').count(), 0);
    assert.equal(await el('#rows .no_conflict').count(), 4);
    assert.equal(await el('.padlock.closed').count(), 2);
    assert.equal(await el('[data-flip-port="comm/J1"]').getAttribute('aria-pressed'), 'true');
    assert.ok(await el('.wireSpecPill').count() >= 3);
    assert.equal(await el('#healthStrip .healthChip:has-text("整图已核对")').count(), 1);
    await shot('harness-saved');
    await click('#themeToggle');
    await shot('dark-saved');
    await click('#themeToggle');

    // Verify export files (including system.json, boards.json, assembly.html, harness.csv).
    await click('#exports');
    const savedSystem = await downloadExport('system.json');
    const savedBoards = await downloadExport('boards.json');
    const asmHref = await el('a.export[href$="/assembly.html"]').getAttribute('href');
    const asmUrl = new URL(asmHref, url.origin).href;
    const asmHtml = await (await page.request.get(asmUrl)).text();
    assert.match(asmHtml, /已实现规则未见冲突/);
    assert.match(asmHtml, /BK（黑）/);
    assert.match(asmHtml, /YE（黄）/);
    assert.match(asmHtml, /RD（红）/);
    assert.match(asmHtml, /22 AWG/);
    assert.match(asmHtml, /150 mm/);
    assert.match(asmHtml, /comm\/J1 · 背视 · 进线面/);
    const asmPage = await browser.newPage({viewport: {width: 716, height: 1020}});
    await asmPage.emulateMedia({media:'print'});
    await asmPage.goto(asmUrl);
    assert.ok(await asmPage.evaluate(() => document.body.scrollWidth <= innerWidth &&
      [...document.querySelectorAll('table')].every(t => t.scrollWidth <= t.parentNode.clientWidth + 1)),
      'Printable cut list must fit within the page including its review status column');
    if (process.env.EEMIND_SCREENSHOTS === '1') {
      await asmPage.emulateMedia({media:'screen'});
      await asmPage.setViewportSize({width:1280,height:1100});
      await asmPage.screenshot({path: path.join(__dirname, '../artifacts/harness-ui/assembly.png'), fullPage: true});
    }
    await asmPage.close();
    await click('#close');

    const parsed = JSON.parse(savedSystem);
    assert.equal(parsed.harness.views['comm/J1'], 'rear');
    assert.equal(parsed.harness.wires.length, 3);
    assert.equal(parsed.declarations.length, 8);

    // A saved rear-view drawing must not be served as a front-view export.
    await click('[data-flip-port="comm/J1"]');
    await click('#exports');
    assert.equal(await el('a.export[href$="/assembly.html"],a.export[href$="/harness.csv"]').count(), 0);
    await click('#genAssembly');
    await ready();
    const frontHref = await el('a.export[href$="/assembly.html"]').getAttribute('href');
    assert.match(await (await page.request.get(new URL(frontHref, url.origin).href)).text(), /comm\/J1 · 正视 · 插接面/);
    const frontCsv = await el('a.export[href$="/harness.csv"]').getAttribute('href');
    assert.doesNotMatch(await (await page.request.get(new URL(frontCsv, url.origin).href)).text(), /背视 · 进线面/);
    await click('#close');

    // View-only edits must preserve custom solve constraints.
    await click('#scope');
    await el('#lockMode').selectOption('file');
    const custom = await el('#jsonText').inputValue();
    await click('#confirm');
    await click('#designMode');
    await el('#hdSave:enabled').waitFor();
    await click('#hdSave');
    await el('#harnessBar').waitFor({state: 'hidden'});
    await ready();
    await click('#scope');
    assert.equal(await el('#lockMode').inputValue(), 'file');
    assert.equal(await el('#jsonText').inputValue(), custom);
    await click('#close');

    // Verify original built-in example remained untouched.
    await load('主控改版');
    assert.equal(await el('#rows .error').count(), 2);

    // Round-trip re-import downloaded system.json + boards.json.
    await click('#open');
    await page.setInputFiles('#system', {name: 'harness-copy.json', mimeType: 'application/json', buffer: savedSystem});
    await page.setInputFiles('#snap', {name: 'boards.json', mimeType: 'application/json', buffer: savedBoards});
    await click('#confirm');
    await el('#name:text-is("harness-copy")').waitFor();
    await ready();
    assert.equal(await el('#rows .error').count(), 0);
    assert.equal(await el('#rows .no_conflict').count(), 4);
    assert.equal(await el('[data-flip-port="comm/J1"]').getAttribute('aria-pressed'), 'true');
    assert.ok(await el('.wireSpecPill').count() >= 3);

    // Compare re-imported harness copy against baseline '原版主控'.
    await click('#compare');
    await el('#baseSelect').selectOption('uart');
    await click('#confirm');
    await el('#comparison:not([hidden])').waitFor();
    assert.equal(await el('.stage.no_conflict').count(), 2);
    assert.equal(await el('.stage.error').count(), 1);
    await click('#return');

    // 3. Empty harness, click-to-wire, pointer drag-to-wire, batch match, unwired connector pair & keyboard Delete/Ctrl+Z.
    await load('五板拓扑');
    await click('#designMode');
    await el('#harnessBar:not([hidden])').waitFor();
    await click('#hdClearPair');
    await el('#hdStatus:has-text("0 根线")').waitFor();

    // Click-to-wire main/J1/1 <-> comm/J1/1.
    const dpin = ep => el(`[data-design-pin='${JSON.stringify(ep)}']`);
    await dpin(['main', 'J1', '1']).click();
    await el('#harnessInspector:has-text("连线中")').waitFor();
    await dpin(['comm', 'J1', '1']).click();
    await el('#hdStatus:has-text("1 根线")').waitFor();

    // Pointer drag-to-wire main/J1/2 -> comm/J1/2.
    const srcBox = await dpin(['main', 'J1', '2']).boundingBox();
    const dstBox = await dpin(['comm', 'J1', '2']).boundingBox();
    await page.mouse.move(srcBox.x + srcBox.width - 8, srcBox.y + srcBox.height / 2);
    await page.mouse.down();
    await page.mouse.move(dstBox.x + 8, dstBox.y + dstBox.height / 2, {steps: 10});
    await page.mouse.up();
    await el('#hdStatus:has-text("2 根线")').waitFor();

    // Batch match remaining pins 3 and 4.
    await click('#hdMatchPins');
    await el('#hdStatus:has-text("4 根线")').waitFor();

    // Switch to unwired connectors (main/J2 <-> sensor/J1) and add a 5th wire!
    const leftOpts = await el('#hdLeftPort option').evaluateAll(o => o.map(x => [x.value, x.textContent]));
    const mainJ2 = leftOpts.find(([, t]) => t.startsWith('main/J2'))[0];
    await el('#hdLeftPort').selectOption(mainJ2);
    const rightOpts = await el('#hdRightPort option').evaluateAll(o => o.map(x => [x.value, x.textContent]));
    const sensorJ1 = rightOpts.find(([, t]) => t.startsWith('sensor/J1'))[0];
    await el('#hdRightPort').selectOption(sensorJ1);
    await dpin(['main', 'J2', '1']).click();
    await dpin(['sensor', 'J1', '1']).click();
    await el('#hdStatus:has-text("5 根线")').waitFor();
    assert.match(await el('#meta').innerText(), /5 根导线/);
    assert.equal(await el('.wire-handle text').textContent(), 'W05');

    // Keyboard Delete removes the newly selected wire; Ctrl+Z restores it.
    await page.keyboard.press('Delete');
    await el('#hdStatus:has-text("4 根线")').waitFor();
    await page.keyboard.press('Control+z');
    await el('#hdStatus:has-text("5 根线")').waitFor();
    await el('#hdSave:enabled').waitFor();
    await click('#hdSave');
    await el('#harnessBar').waitFor({state: 'hidden'});
    await ready();
    assert.equal(await el('#pair option').count(), 2);

    // Save an empty harness copy and verify empty-harness CTA enters design mode and disables assembly button.
    await load('原版主控');
    await click('#designMode');
    await click('#hdClearPair');
    await el('#hdSave:enabled').waitFor();
    await click('#hdSave');
    await el('#startDesign').waitFor();
    assert.ok(await el('#assemblyBtn').isDisabled());
    await click('#startDesign');
    await el('#harnessBar:not([hidden])').waitFor();
    await click('#hdCancel');

    // 4. Optional real captured fixture replay (EEMIND_BOARD_FIXTURE) when provided.
    if (process.env.EEMIND_BOARD_FIXTURE) {
      const fixtureText = fs.readFileSync(process.env.EEMIND_BOARD_FIXTURE, 'utf8');
      const emptyDraft = JSON.stringify({
        boards: [
          {id: 'main', project: 'EEMind-Main-V2', connectors: ['J1']},
          {id: 'comm', project: 'EEMind-Comm', connectors: ['J1']}
        ],
        wires: []
      });
      await click('#open');
      await page.setInputFiles('#system', {name: 'fixture-empty.json', mimeType: 'application/json', buffer: Buffer.from(emptyDraft)});
      await page.setInputFiles('#snap', {name: 'boards.json', mimeType: 'application/json', buffer: Buffer.from(fixtureText)});
      await click('#confirm');
      await el('#name:text-is("fixture-empty")').waitFor();
      await el('#startDesign').waitFor();
      await click('#startDesign');
      await click('#hdMatchPins');
      await el('#hdStatus:has-text("4 根线")').waitFor();
      await click('[data-flip-port="comm/J1"]');
      await el('#hdSave:enabled').waitFor();
      await click('#hdSave');
      await ready();
      assert.equal(await el('#rows .unknown').count(), 4);
      await click('#assemblyBtn');
      await el('.asmStatus.unknown').waitFor();
      assert.match(await el('.asmStatus.unknown').innerText(), /审查待确认/);
      await click('#close');
    }

    assert.deepEqual(errors, []);
    console.log('PASS: view flip, click/drag wire, swap, undo/redo, wire specs, save/roundtrip, empty harness, assembly drawing, mobile layout' +
      (process.env.EEMIND_BOARD_FIXTURE ? ', real fixture replay' : ''));
  } catch (e) {
    console.error(errors, await el('#notice, #hdStatus, #formError').allTextContents());
    await shot('failed');
    throw e;
  } finally {
    await browser.close();
  }
}
run().catch(e => { console.error(e); process.exitCode = 1; });
