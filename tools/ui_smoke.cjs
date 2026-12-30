// Optional browser checks. Pass a running local workbench URL. No live EDA reads.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const root = path.resolve(__dirname, '..');
const file = name => path.join(root, 'examples', 'phase2', name+'.json');

async function test() {
  const address = new URL(process.argv[2]);
  assert.equal(address.protocol, 'http:');
  assert.equal(address.hostname, '127.0.0.1');
  const options = {headless:true};
  if(process.env.EEMIND_CHROME) options.executablePath = process.env.EEMIND_CHROME;
  const browser = await chromium.launch(options);
  try {
    const page = await browser.newPage({viewport:{width:1440,height:960}});
    const errors = [];
    page.on('pageerror', err=>errors.push(err.message));
    page.setDefaultTimeout(7000);
    const click = sel=>page.locator(sel).first().click();
    async function saveConstraints(){
      const pending=page.waitForEvent('download');
      await click('#saveConstraints');
      const download=await pending;
      assert.equal(download.suggestedFilename(),'constraints.json');
      return JSON.parse(fs.readFileSync(await download.path(),'utf8'));
    }
    const count = sel=>page.locator(sel).count();
    const wait = sel=>page.waitForSelector(sel);
    const ready = ()=>page.locator('#busy').waitFor({state:'hidden'});
    const capture = async name=>{
      if (process.env.EEMIND_SCREENSHOTS==='1') {
        await page.screenshot({path:path.join(root,'artifacts',name+'.png'),fullPage:true});
      }
    };
    await page.goto(address.origin);
    await wait('#content:not([hidden])');
    assert.equal(await count('#rows .error'),2);
    assert.equal(await count('.padlock.closed'),2);
    await capture('workbench-before');
    const compare = async()=>{
      await click('#compare');
      await click('#confirm');
      await wait('#comparison:not([hidden])');
    };
    await compare();
    assert.equal(await count('.stage.error'),2);
    assert.equal(await count('#diffTable tbody tr'),2);
    assert.equal(await count('.proposal tbody tr'),2);
    await page.mouse.move(0,0);
    await capture('workbench-eco');
    await click('[data-tab="1"]');
    assert.equal(await count('#diffTable tbody tr'),12);
    assert.match(await page.locator('.diffCount').innerText(),/新增 8.*变更 4/);
    await click('#return');
    await click('#compare');
    await click('#setBase');
    await page.locator('#modal').waitFor({state:'hidden'});
    await click('#filters .error');
    assert.equal(await count('#rows tr'),2);
    await click('#rows tr');
    await wait('tr.chosen');
    await click('#solve');
    await wait('#outcome.ok');
    assert.equal(await count('#rows .no_conflict'),4);
    await page.mouse.move(0,0);
    await capture('workbench-after');
    assert.equal(await count('#routeSummary > .routeLine'),2);
    assert.match(await page.locator('#routeSummary summary').innerText(),/保留 2 条，其中锁定 2 条/);
    for(const side of ['old','new']){
      await click(`[data-route-index="1"][data-side="${side}"]`);
      assert.equal(await page.locator('#routeSummary [aria-current=true]').getAttribute('data-side'),side);
      const hit=page.locator('.wire.located title');
      assert.match(await hit.textContent(),side==='old'?/main\/J1\/2 ↔ comm\/J1\/2/:/main\/J1\/2 ↔ comm\/J1\/3/);
      assert.equal(await count('#rows .no_conflict'),side==='old'?2:4);
    }
    await compare();
    assert.equal(await count('.stage.error'),2);
    assert.equal(await count('.stage.no_conflict'),1);
    assert.equal(await count('.proposal tbody tr'),0);
    await click('#return');
    await click('#exports');
    assert.equal(await count('.export'),8);
    for(const link of await page.locator('.export').all()){
      const url = new URL(await link.getAttribute('href'), address.origin);
      assert.equal(url.origin,address.origin);
      const res = await page.request.get(url.href);
      assert.equal(res.status(),200);
      if (url.pathname.endsWith('/solved.json')){
        assert.deepEqual((await res.json()).wires, JSON.parse(fs.readFileSync(file('rewired'))).wires);
      }
    }
    await click('#close');
    await click('[data-view=old]');
    await click('[data-lock="1"]');
    await click('#solve');
    await wait('#outcome.bad');
    assert.match(await page.locator('#outcome').innerText(),/UART RX/);
    assert.equal(await count('#routeSummary'),0);
    await click('[data-release="0"]');
    await click('#cancel');
    assert.equal(await count('#outcome.bad'),1);
    await click('[data-release="0"]');
    const retry=page.waitForRequest(r=>r.url().endsWith('/api/solve'));
    await click('#confirm');
    assert.deepEqual((await retry).postDataJSON().constraints.locked.map(w=>w[0][2]),['1','4']);
    await wait('#outcome.ok');
    await click('#exports');
    const trialConfig=await saveConstraints();
    assert.deepEqual(trialConfig.locked.map(w=>w[0][2]),['1','4']);
    await click('#close');
    await click('[data-view=old]');
    await click('#exports');
    assert.match(await page.locator('#exportContext').innerText(),/当前显示原始接线/);
    assert.equal(await count('#genAssembly'),0);
    await click('#close');
    await click('#undoLockTrial');
    await wait('#outcome.bad');
    assert.match(await page.locator('#outcome').innerText(),/请核实 1 对冲突锁定/);
    await compare();
    assert.equal(await count('.proposal [href$="wiring.csv"]'),0);
    assert.match(await page.locator('.proposal').innerText(),/UART RX/);
    await click('#return');
    await click('#exports');
    assert.equal(await count('[href$="wiring.csv"]'),0);
    await click('#close');

    await click('#exports');
    assert.equal(await count('#genAssembly'),0);
    const blockedConfig=await saveConstraints();
    const replayDownload=page.waitForEvent('download');
    await click('#saveReplay');
    const portable=await replayDownload;
    assert.equal(portable.suggestedFilename(),'eemind-replay.json');
    assert.equal(blockedConfig.locked.length,3);
    assert.equal(blockedConfig.replay.version,1);
    assert.deepEqual(blockedConfig.replay,trialConfig.replay);
    assert.match(blockedConfig.replay.boards,/^[a-f0-9]{64}$/);
    await click('#close');
    const items=await count('[data-case]');
    assert.equal(items,16);
    for(let i=0; i<items; i++) {
      await click('[data-case="'+i+'"]');
      await ready();
      assert.equal(await count('#notice:not([hidden])'),0);
      assert.equal(await count('#canvas .graph'),1);
    }
    await click('[data-case]:has-text("电平裕量")');
    await wait('tr:has-text("LVL-02")');
    await click('tr:has-text("LVL-02") .inspect');
    assert.match(await page.locator('.lv-metrics').innerText(),/-300 mV/);
    assert.match(await page.locator('.ev-pin').first().innerText(),/非实测/);
    await capture('levels-evidence');
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.locator('#modal').evaluate(el=>el.scrollWidth<=el.clientWidth));
    await page.setViewportSize({width:1440,height:960});
    await click('#close');
    await click('#solve');
    await wait('#outcome.bad');
    await click('#exports');
    assert.equal(await count('.export[href$="wiring.csv"]'),0);
    await click('#close');
    await click('[data-case]:has-text("负载下限")');
    await wait('tr:has-text("PWR-08")');
    await click('tr:has-text("PWR-08") .inspect');
    assert.match(await page.locator('.evidence').innerText(),/至少超出 150 mA/);
    assert.match(await page.locator('.evidence').innerText(),/负载未声明/);
    await click('#close');
    await page.fill('#search','电流');
    await click('[data-case]');
    await wait('#pair');
    await click('#rows tr');
    await page.selectOption('#pair','1');
    await click('#rows tr');
    assert.equal(await count('.wire[opacity="1"]'),1);
    await page.selectOption('#pair','0');
    await click('[data-lock="0"]');
    await page.selectOption('#pair','1');
    assert.equal(await count('.closed'),1);
    await page.selectOption('#pair','0');
    assert.equal(await count('.closed'),0);

    // Only J1 is wired. The devices on the parallel J2 taps still share both nets.
    const taps=JSON.parse(fs.readFileSync(file('i2c-addr-conflict')));
    for(const device of taps.i2c_devices) {
      for(const line of ['sda','scl']){
        const fact=taps.declarations.find(d=>d.endpoint.join('/')===device[line].join('/'));
        device[line][1]='J2';
        taps.declarations.push({...fact,endpoint:device[line]});
      }
    }
    await click('#open');
    await page.setInputFiles('#system',{name:'taps.json',mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify(taps))});
    await page.setInputFiles('#snap',file('boards'));
    await click('#confirm');
    await wait('#name:text-is("taps")');
    await click('tr:has-text("I2C-03")');
    assert.equal(await count('.wire[opacity="1"]'),2);

    await click('#open');
    await page.setInputFiles('#system',file('upgrade'));
    await page.setInputFiles('#snap',file('boards'));
    const stale={...blockedConfig,replay:{...blockedConfig.replay,system:'0'.repeat(64)}};
    await page.setInputFiles('#config',{name:'stale.json',mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify(stale))});
    await click('#confirm');
    await wait('#formError:has-text("原始清单")');
    await page.setInputFiles('#config',{name:'constraints.json',mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify(blockedConfig))});
    await click('#confirm');
    await wait('#name:text-is("upgrade")');
    await click('#solve');
    await wait('#outcome.bad');
    await click('#scope');
    await page.selectOption('#lockMode','visual');
    await click('#confirm');
    await click('#solve');
    await wait('#outcome.ok');
    await page.setViewportSize({width:390,height:844});
    await wait('svg.graph[viewBox^="0 0 420"]');
    for(const sel of ['#drawing','#content .tablewrap','body']){
      const overflow=await page.locator(sel).evaluate(el=>el.scrollWidth-el.clientWidth);
      assert.ok(overflow<2,sel+' overflows');
    }
    await click('[data-route-index="1"][data-side="new"]');
    await wait('.wire.located');
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await capture('workbench-mobile');
    await compare();
    await click('[data-tab="1"]');
    assert.ok(await page.locator('body').evaluate(el=>el.scrollWidth<=el.clientWidth));
    await page.setViewportSize({width:1440,height:960});
    await page.reload();
    await wait('#content:not([hidden])');
    await click('[data-case]:has-text("多总线寻址")');
    await wait('#pair');
    const selected=()=>page.locator('#pair option:checked').textContent();
    const bus1=await selected();
    assert.match(bus1,/bus1_a/);
    await click('#solve');
    await wait('#outcome.ok');
    for(const side of ['old','new','old']){
      await click('[data-view='+side+']');
      assert.equal(await selected(),bus1);
    }
    const next=page.waitForRequest(req=>req.url().endsWith('/api/solve'));
    await click('#solve');
    assert.equal((await next).postDataJSON().constraints.left[0][0],'bus1_a');
    await wait('#outcome.ok');

    // Two indistinguishable ground pins, without a prior route or a lock.
    const tie=JSON.parse(fs.readFileSync(file('upgrade')));
    const snap=JSON.parse(fs.readFileSync(file('boards')));
    const cfg=JSON.parse(fs.readFileSync(file('uart-pins')));
    tie.wires=[];
    for(const board of tie.boards)snap[board.project].netlist.components.gge1.pinInfoMap['2'].net='GND';
    for(const i of [1,5])Object.assign(tie.declarations[i],{net:'GND',protocol:'POWER',signal:'GND'});
    await click('#open');
    for(const [input,name,value] of [['system','tie',tie],['snap','boards',snap],
      ['config','ambiguous',{left:cfg.left.slice(0,2),right:cfg.right.slice(0,2)}]]){
      await page.setInputFiles('#'+input,{name:name+'.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(value))});
    }
    await click('#confirm');
    await wait('#name:text-is("tie")');
    await click('#solve');
    await wait('#outcome.bad');
    assert.match(await page.locator('#outcome').innerText(),/多个同成本.*main\/J1\/1.*comm\/J1\/1.*comm\/J1\/2/);
    await click('#exports');
    assert.equal(await count('.export[href$="wiring.csv"],.export[href$="solved.json"]'),0);
    await click('#close');

    for(const i of [0,1]){
      await click('[data-bind="'+i+'"]');
      await click('#confirm');
      await wait('#outcome.ok');
      assert.match(await page.locator('[data-route-index="0"][data-side="new"]').innerText(),new RegExp('comm/J1/'+(i+1)));
      await click('#undoLockTrial');
      await wait('#outcome.bad');
    }
    const crossed=JSON.parse(fs.readFileSync(file('upgrade')));
    const wires=crossed.wires;
    [wires[0][1],wires[3][1]]=[wires[3][1],wires[0][1]];
    await click('#open');
    await page.setInputFiles('#system',{name:'crossed.json',mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify(crossed))});
    await page.setInputFiles('#snap',file('boards'));
    await click('#confirm');
    await wait('#name:text-is("crossed")');
    assert.equal(await count('.padlock.closed'),2);
    const proposal=page.waitForResponse(res=>res.url().endsWith('/api/compare'));
    await compare();
    const response=await proposal;
    assert.deepEqual(response.request().postDataJSON().constraints.locked,[wires[0],wires[3]]);
    assert.equal((await response.json()).eco.plan.status,'unsatisfiable');
    assert.equal(await count('.proposal [href$="wiring.csv"]'),0);
    await click('#return');
    await click('[data-lock="0"]');
    await click('[data-lock="3"]');
    await click('#solve');
    await wait('#outcome.ok');
    assert.match(await page.locator('#outcome').innerText(),/改动 4 条/);

    await click('[data-case]:has-text("地址冲突")');
    await wait('tr:has-text("I2C-03")');
    await click('#open');
    await click('#useSample');
    await wait('#draftStatus:has-text("2 个 I²C 设备")');
    const draft=page.locator('#draft');
    const raw=await draft.inputValue();
    assert.match(raw,/i2c_devices/);
    await draft.fill(raw.replace('i2c_devices','i2c_deivces'));
    await wait('#draftStatus.invalid:has-text("i2c_devices")');
    await click('#confirm');
    await wait('#formError:has-text("i2c_devices")');
    assert.ok(await draft.isVisible());
    assert.equal(await draft.evaluate(d=>d.value.slice(d.selectionStart,d.selectionEnd)),'i2c_deivces');
    assert.equal(await page.locator('#draftStatus').isVisible(),false);
    await capture('draft-invalid');
    const corrected=JSON.parse(raw);
    corrected.i2c_devices[1].address=73;
    await draft.fill(JSON.stringify(corrected,null,2));
    await wait('#draftStatus:has-text("结构有效")');
    await capture('draft-valid');
    const download=page.waitForEvent('download');
    await click('#saveDraft');
    const copy=await download;
    assert.deepEqual(JSON.parse(fs.readFileSync(await copy.path(),'utf8')),corrected);
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.locator('#modal').evaluate(el=>el.scrollWidth<=el.clientWidth));
    await page.setViewportSize({width:1440,height:960});
    await click('#confirm');
    await wait('#name:has-text("副本")');
    assert.equal(await count('tr:has-text("I2C-03")'),0);
    await wait('tr:has-text("0x49")');
    // Reopen the actual download as a fresh import. No template data should be needed.
    await click('#open');
    await page.setInputFiles('#system',{name:'roundtrip.json', mimeType:'application/json',
      buffer:fs.readFileSync(await copy.path())});
    await page.setInputFiles('#snap',file('boards'));
    await click('#confirm');
    await wait('#name:text-is("roundtrip")');
    await wait('tr:has-text("0x49")');
    assert.equal(await count('tr:has-text("I2C-03")'),0);
    await click('[data-case]:has-text("地址冲突")');
    await wait('tr:has-text("I2C-03")');
    await click('#open');
    await page.setInputFiles('#system',file('upgrade'));
    await page.setInputFiles('#snap',file('boards'));
    await page.setInputFiles('#config',{name:'invalid.json',mimeType:'application/json',buffer:Buffer.from('null')});
    await click('#confirm');
    await wait('#formError:has-text("JSON 对象")');
    await page.setInputFiles('#config',[]);
    await click('#editDraft');
    await wait('#draft');
    assert.match(await draft.inputValue(), /EEMind-Main-V2/);
    await draft.fill('{"boards":[],"boards":[]}');
    await wait('#draftStatus.invalid:has-text("Duplicate")');
    await click('#cancel');
    await click('#open');
    await click('#openReplay');
    await page.setInputFiles('#replayFile',{name:'portable.json',mimeType:'application/json',
      buffer:fs.readFileSync(await portable.path())});
    await click('#confirm');
    await wait('#name:text-is("portable")');
    await click('#solve');
    await wait('#outcome.bad #replayCheck.same');
    await click('[data-release]');
    await click('#confirm');
    await wait('#outcome.ok #replayCheck.different');
    await click('#undoLockTrial');
    await wait('#outcome.bad #replayCheck.same');
    await capture('replay-verified');
    for(const [sample,status] of [['rewire','ok'],['blocked','bad']]){
      await click('#open');
      await click('#openReplay');
      await page.setInputFiles('#replayFile',path.join(root,'docs/demo',sample+'.json'));
      await click('#confirm');
      await wait('#name:text-is("'+sample+'")');
      await click('#solve');
      await wait('#outcome.'+status+' #replayCheck.same');
      assert.equal(await count('#routeSummary'),status==='ok'?1:0);
    }
    assert.deepEqual(errors,[]);
    console.log('OK: '+items+' examples, pin locks, filters, solve, no solution, 8 exports, JSON editor, validation, download, mobile layout, ECO and pinned baseline');
  } finally { await browser.close(); }
}
test().catch(err=>{console.error(err);process.exitCode=1;});
