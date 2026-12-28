// End-to-end browser regression for P7.8–P7.13 Engineering Suite UI.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

async function run() {
  const url = new URL(process.argv[2]);
  assert.equal(url.hostname, '127.0.0.1');
  assert.equal(url.protocol, 'http:');
  const browser = await chromium.launch({headless: true, executablePath: process.env.EEMIND_CHROME});
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
  page.setDefaultTimeout(7000);
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const el = s => page.locator(s);
  const click = s => el(s).first().click();

  const shot = async name => {
    if (process.env.EEMIND_SCREENSHOTS !== '1') return;
    const dir = path.join(__dirname, '../artifacts/p7-ui');
    fs.mkdirSync(dir, {recursive: true});
    await page.evaluate(() => { document.getElementById('toast').hidden = true; });
    await page.screenshot({path: path.join(dir, name + '.png'), animations: 'disabled'});
  };

  try {
    await page.goto(url.origin);
    await el('#content:not([hidden])').waitFor();

    // 1. Check conflict blocking on default upgrade case
    await click('#engineeringBtn');
    await el('#engineering:not([hidden])').waitFor();
    await click('[data-eng-tab="manufacturing"]');
    await el('#mfgConfirmed[disabled]').waitFor();
    assert.match(await el('#engBody').innerText(), /冲突拦截/);
    await click('#engBack');
    await el('#content:not([hidden])').waitFor();

    // 2. Load unified P7 end-to-end case
    await click('#open');
    await click('#useP7E2E');
    await el('#draft:visible').waitFor();
    await click('#confirm');
    await el('#name:has-text("P7 全流程")').waitFor();
    assert.equal(await el('#rows .badge.error').count(), 0);
    assert.equal(await el('#rows .badge.unknown').count(), 0);

    // 3. Open Engineering Suite -> P7.8 Selection & Draft BOM
    await click('#engineeringBtn');
    await el('#engineering:not([hidden])').waitFor();
    await el('#engBody:has-text("XHP-4")').waitFor();
    assert.match(await el('#engBody').innerText(), /已核实/);
    assert.match(await el('#engBody').innerText(), /未查询/);
    await click('#selExportBtn');
    await el('.engDownloads a[href$="/bom_draft.csv"]').waitFor();
    await shot('p78-selection');

    // 4. P7.9 Ampacity & Voltage Drop
    await click('[data-eng-tab="ampacity"]');
    await el('#engBody:has-text("正常（未超限）")').waitFor();
    assert.match(await el('#engBody').innerText(), /MIL-W-5088L/);
    assert.match(await el('#engBody').innerText(), /回路/);
    await click('#ampExportBtn');
    await el('.engDownloads a[href$="/ampacity.csv"]').waitFor();
    await shot('p79-ampacity');

    // 5. P7.10 Spatial Routing -> Move comm board X from 220 to 620 & verify cascade + manual value preserved
    await click('[data-eng-tab="routing"]');
    await el('.engMapSvg').waitFor();
    const beforeText = await el('#engBody').innerText();
    assert.match(beforeText, /420/);
    await el('[data-rt-board="comm"][data-rt-field="x_mm"]').fill('620');
    await click('#rtCalc');
    await el('#engBody:has-text("人工值短于路径长度")').waitFor();
    assert.equal(await el('[data-rt-manual="W02"]').inputValue(), '420');
    await shot('p710-routing');
    await click('[data-eng-tab="manufacturing"]');
    await el('#mfgConfirmed[disabled]').waitFor();
    assert.match(await el('#engBody').innerText(), /人工确认长度短于空间路径长度/);
    await click('[data-eng-tab="routing"]');
    await el('.engMapSvg').waitFor();
    // Restore X=220
    await el('[data-rt-board="comm"][data-rt-field="x_mm"]').fill('220');
    await click('#rtCalc');
    await el('#engBody:has-text("采用人工确认值")').waitFor();

    // 6. P7.11 Engineering Drawing
    await click('[data-eng-tab="drawing"]');
    await el('#engBody:has-text("DWG-EEMIND-P7E2E-001")').waitFor();
    assert.match(await el('#engBody').innerText(), /SXH-001T-P0\.6/);
    const dwgHref = await el('.engDownloads a[href$="/drawing.html"]').getAttribute('href');
    const dwgRes = await page.request.get(new URL(dwgHref, url.origin).href);
    assert.equal(dwgRes.status(), 200);
    assert.match(await dwgRes.text(), /主干分支点 JNC-01/);
    await shot('p711-drawing');

    // 7. P7.12 Manufacturing Files (confirmed button enabled + read-back verification passes!)
    await click('[data-eng-tab="manufacturing"]');
    await el('#mfgConfirmed:enabled').waitFor();
    await click('#mfgConfirmed');
    await el('#engBody:has-text("回读交叉核对通过")').waitFor();
    assert.equal(await el('.engDownloads a').count(), 6);
    await shot('p712-manufacturing');

    // 8. P7.13 Testing & Acceptance (pass, untested, open, short, miswire)
    await click('[data-eng-tab="testing"]');
    await el('#engBody:has-text("构造验证通过")').waitFor();
    assert.match(await el('#engBody').innerText(), /构造验证数据/);
    await el('#tstOrigin').selectOption('field_measured');
    await el('#engBody:has-text("未测不得判合格")').waitFor();
    assert.equal(await el('[data-tst-res]').first().inputValue(),'');
    assert.equal(await el('#tstIsoDone').isChecked(),false);
    await el('[data-tst-mode]').first().selectOption('pass');
    const result = page.waitForResponse(r=>r.url().endsWith('/api/testplan'));
    await click('#tstEval');
    const response = await result;
    assert.equal(response.status(),200);
    await el('#engBody:has-text("未测不得判合格")').waitFor();
    assert.equal(await el('[data-tst-res]').first().inputValue(),'');
    assert.equal(await el('[data-tst-mode]').first().inputValue(),'untested');
    await el('[data-tst-mode]').first().selectOption('miswire');
    const target = el('[data-target="W01"]');
    assert.equal(await target.inputValue(),'');
    await target.selectOption('comm/J1/2');
    await click('#tstEval');
    await el('#engBody:has-text("验收不合格")').waitFor();
    assert.equal(await target.inputValue(),'comm/J1/2');
    await click('#tstPresetUntested');
    await el('#engBody:has-text("未测不得判合格")').waitFor();
    await click('#tstPresetOpen');
    await el('#engBody:has-text("断路")').waitFor();
    await click('#tstPresetShort');
    await el('#engBody:has-text("短路")').waitFor();
    await click('#tstPresetMiswire');
    await el('#engBody:has-text("错接")').waitFor();
    await click('#tstExportBtn');
    await el('.engDownloads a[href$="/test_report.html"]').waitFor();
    await shot('p713-testing');

    // 9. Dark mode + 390px mobile responsive check
    await click('#themeToggle');
    await page.setViewportSize({width: 390, height: 844});
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(overflow <= 1, 'Mobile horizontal overflow: ' + overflow);
    await shot('p7-mobile-dark');

    await page.setViewportSize({width:1440,height:1000});
    await click('#engBack');
    await click('#designMode');
    await el('.wire-handle[data-design-wire]').first().click();
    await el('#hdGauge').fill('24 AWG');
    await click('#hdSave:enabled');
    await el('#harnessBar').waitFor({state:'hidden'});
    await el('#busy').waitFor({state:'hidden'});
    await click('#exports');
    const pending = page.waitForEvent('download');
    await click('a.export[href$="/system.json"]');
    const saved = JSON.parse(fs.readFileSync(await (await pending).path(),'utf8'));
    for (const key of ['selection','ampacity','routing','process','test_records']) {
      assert.ok(saved.harness[key], 'Missing ' + key + ' after gauge edit');
    }
    assert.equal(saved.harness.routing.manual_lengths.W02,420);
    assert.deepEqual(errors, []);
    console.log('PASS: P7.8–P7.13 engineering suite, parameter cascade, release gate, fault presets, dark theme and mobile');
  } catch (e) {
    console.error(errors);
    await shot('p7-failed');
    throw e;
  } finally {
    await browser.close();
  }
}

run().catch(e => { console.error(e); process.exitCode = 1; });
