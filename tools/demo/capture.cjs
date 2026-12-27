// Record actual workbench states and the targets of the associated Playwright actions.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '../..');
const {pathToFileURL} = require('node:url');
const output = path.join(root, 'artifacts/demo65');
fs.mkdirSync(output, {recursive:true});

async function record() {
  const origin = new URL(process.argv[2]).origin;
  const report=pathToFileURL(path.resolve(process.argv[3],'index.html')).href;
  assert.equal(new URL(origin).hostname, '127.0.0.1');
  const browser = await chromium.launch({headless:true, executablePath:process.env.EEMIND_CHROME});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}, deviceScaleFactor:1.5, locale:'zh-CN'});
    const errors = [], shots = {};
    page.on('pageerror', error=>errors.push(error.message));
    page.setDefaultTimeout(8000);
    await page.route('**/*', route=>{
      const url=new URL(route.request().url());
      if(url.href===report) return route.continue();
      if(url.origin!==origin || url.pathname==='/api/capture') return route.abort();
      return route.continue();
    });
    const file = name=>path.join(root, 'examples/phase2', name+'.json');
    const find = sel=>page.locator(sel).first();
    const count = sel=>page.locator(sel).count();
    const wait = sel=>find(sel).waitFor();
    const target = async sel=>{
      const box=await find(sel).boundingBox();
      assert.ok(box, sel);
      return [Math.round(box.x+box.width/2),Math.round(box.y+box.height/2)];
    };
    async function shot(name, action, focus=[]) {
      await page.mouse.move(1,1);
      await page.evaluate(()=>document.fonts.ready);
      await page.evaluate(()=>window.scrollTo(0,0));
      await page.waitForTimeout(250);
      const points = {};
      for(const sel of focus) points[sel]=await target(sel);
      if(action) points.click=await target(action);
      const mask=page.locator('#modal .path');
      await page.screenshot({path:path.join(output,name+'.png'),fullPage:true,animations:'disabled',
        mask:[mask],maskColor:'#e5ebf6'});
      shots[name]=points;
      console.log(name, JSON.stringify(points));
      if(action) await find(action).click();
    }
    await page.goto(origin);
    await wait('#content:not([hidden])');
    await shot('start','#open');
    await wait('#system');
    assert.equal(await find('#mode').inputValue(),'offline');
    await page.setInputFiles('#system',file('upgrade'));
    await page.setInputFiles('#snap',file('boards'));
    await shot('import','#confirm',['#system','#snap']);
    await wait('#name:text-is("upgrade")');
    assert.equal(await count('#rows .error'),2);
    assert.equal(await count('.padlock.closed'),2);
    await shot('review','#rows tr',['[data-lock="1"]','#filters .error']);
    await wait('tr.chosen');
    await shot('trace','#compare',['tr.chosen']);
    assert.equal(await find('#baseSelect').inputValue(),'uart');
    await shot('baseline','#confirm',['#baseSelect']);
    await wait('#comparison:not([hidden])');
    assert.equal(await count('.stage.error'),2);
    assert.equal(await count('#diffTable tbody tr'),2);
    await shot('compare','[data-tab="1"]',['.stage.error','#diffTable']);
    assert.equal(await count('#diffTable tbody tr'),12);
    assert.match(await find('.diffCount').innerText(),/新增 8.*变更 4/);
    await shot('diff','#return',['.diffCount']);
    await wait('#content:not([hidden])');
    await shot('locks','#solve',['[data-lock="0"]','[data-lock="3"]']);
    await wait('#outcome.ok');
    assert.equal(await count('#rows .no_conflict'),4);
    await shot('solved','#exports',['#outcome','#filters']);
    assert.equal(await count('.export'),8);
    for(const link of await page.locator('.export').all()) {
      const url=new URL(await link.getAttribute('href'),origin);
      assert.equal(url.origin,origin);
      const result=await page.request.get(url.href);
      assert.equal(result.status(),200);
      if(url.pathname.endsWith('solved.json')){
        assert.deepEqual((await result.json()).wires,JSON.parse(fs.readFileSync(file('rewired'))).wires);
      }
    }
    await shot('exported','#close',['[href$="wiring.csv"]']);
    await shot('switch','[data-view=old]');
    await shot('unlock','[data-lock="1"]');
    assert.equal(await count('.padlock.closed'),3);
    await shot('locked','#solve',['[data-lock="1"]']);
    await wait('#outcome.bad');
    assert.match(await find('#outcome').innerText(),/UART RX/);
    await shot('blocked','#exports',['#outcome']);
    assert.equal(await count('.export'),4);
    assert.equal(await count('.export[href$="wiring.csv"]'),0);
    await shot('diagnosis','#close');
    await shot('cases','[data-case]:has-text("电平裕量")');
    await wait('tr:has-text("LVL-02")');
    await shot('levels','tr:has-text("LVL-02") .inspect',['tr:has-text("LVL-02")']);
    await wait('.lv-metrics');
    assert.match(await find('.lv-metrics').innerText(),/-300 mV/);
    await shot('margin','#close',['.lv-metrics','.lv-path']);
    await find('[data-case]:has-text("负载下限")').click();
    await wait('tr:has-text("PWR-08")');
    await shot('power','tr:has-text("PWR-08") .inspect',['tr:has-text("PWR-08")']);
    await wait('.evidence');
    assert.match(await find('.evidence').innerText(),/至少超出 150 mA/);
    await shot('overload','#close',['.evidence p']);
    await find('[data-case]:has-text("地址缺失")').click();
    await wait('tr:has-text("I2C-06")');
    await shot('missing',null,['tr:has-text("I2C-06")']);
    await page.goto(report);
    assert.equal(await count('tbody tr.pass'),7);
    assert.deepEqual(await page.locator('.stats em').allTextContents(),['7 / 7','0','31']);
    await shot('judge',null,['.stats']);
    assert.deepEqual(errors,[]);
    fs.writeFileSync(path.join(output,'shots.json'),JSON.stringify(shots,null,2));
  } finally {await browser.close();}
}
record().catch(e=>{console.error(e);process.exitCode=1;});
