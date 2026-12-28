// End-to-end physical pin mapping regression. Runs against an offline local workspace only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

async function run() {
  const url = new URL(process.argv[2]);
  assert.equal(url.hostname, '127.0.0.1');
  assert.equal(url.protocol, 'http:');
  const browser = await chromium.launch({headless:true, executablePath:process.env.EEMIND_CHROME});
  const page = await browser.newPage({viewport:{width:1440,height:1050}});
  page.setDefaultTimeout(6500);
  const errors = [];
  page.on('pageerror',e=>errors.push(e.message));
  const el = s=>page.locator(s);
  const click = s=>el(s).click();
  const slot = (side,pos)=>'#connectorFaces .faceCard:nth-child('+side+') [data-slot="'+pos+'"]';
  const physical = async (side,pos)=>el(slot(side,pos)+' b').innerText();
  const shot = async name=>{
    if (process.env.EEMIND_SCREENSHOTS==='1') {
      const dir=path.join(__dirname,'../artifacts/layout-ui');
      fs.mkdirSync(dir,{recursive:true});
      await page.evaluate(()=>{ document.getElementById('toast').hidden=true; });
      await page.screenshot({path:path.join(dir,name+'.png')});
    }
  };
  const ready = ()=>el('#busy').waitFor({state:'hidden'});
  const save = async()=>{
    await click('#hdSave:enabled');
    await el('#harnessBar').waitFor({state:'hidden'});
    await ready();
  };
  const download = async file=>{
    const download=page.waitForEvent('download');
    await click('a.export[href$="/'+file+'"]');
    return fs.readFileSync(await (await download).path());
  };
  try {
    await page.goto(url.origin);
    await el('#content:not([hidden])').waitFor();
    await click('#open');
    await click('#useLayout');
    await el('#draft:visible').waitFor();
    await click('#confirm');
    await el('#connectorFaces:visible').waitFor();
    await ready();
    assert.equal(await physical(1,'R1C1'),'1');
    assert.equal(await physical(2,'R1C2'),'1');
    assert.equal(await physical(2,'R4C1'),'8');
    assert.equal(await el(slot(2,'R4C2')+'.faceHole').count(),1);
    assert.equal(await el('#connectorFaces .facePad').count(),18);
    const counts=await el('#healthStrip').innerText();
    await click('[data-turn="1"]');
    assert.equal(await physical(2,'R4C2'),'8');
    assert.equal(await el('#healthStrip').innerText(),counts);
    await click('[data-turn="1"]');
    await click('#designMode');
    await click('[data-layout="1"]');
    const initial=await el('#layoutGrid').inputValue();
    await el('#layoutGrid').fill('1 2\n3 3');
    assert.ok(await el('#confirm').isDisabled());
    assert.match(await el('#layoutHint').innerText(),/重复/);
    await el('#layoutGrid').fill(initial);
    await el('#pitchX').fill('1.27');
    assert.ok(await el('#confirm').isDisabled());
    await el('#pitchY').fill('2.54');
    await el('#layoutEdge').selectOption('left');
    await el('#layoutSource').fill('布局验证 · 构造键位和间距');
    await click('#layoutRotate');
    assert.equal(await el('#layoutCols').inputValue(),'5');
    assert.equal(await el('#layoutEdge').inputValue(),'top');
    assert.equal(await el('#pitchX').inputValue(),'2.54');
    for(let i=0;i<3;i++) await click('#layoutRotate');
    assert.equal(await el('#layoutGrid').inputValue(),initial);
    await click('#layoutFlip');
    assert.equal(await el('#layoutSample .facePlate').getAttribute('data-edge'),'right');
    const swap=async()=>{
      await click('#layoutSample [data-slot="R4C1"]');
      await click('#layoutSample [data-slot="R4C2"]');
    };
    await swap();
    assert.match(await el('#layoutGrid').inputValue(),/8\s+\./);
    await swap();
    assert.equal(await el('#layoutGrid').inputValue(),initial);
    await shot('editor');
    await click('#confirm');
    await el('#hdSave:enabled').waitFor();
    await click('#hdUndo');
    await el('#hdStatus:has-text("9 根线")').waitFor();
    assert.ok(await el('#hdSave').isDisabled());
    await click('#hdRedo');
    await el('#hdSave:enabled').waitFor();
    await click(slot(1,'R4C2'));
    await click('#hdDeleteWire');
    await el('#hdStatus:has-text("8 根线")').waitFor();
    await click(slot(1,'R4C2'));
    await click(slot(2,'R4C1'));
    await el('#hdStatus:has-text("9 根线")').waitFor();
    await save();
    assert.equal(await el('#healthStrip').innerText(),counts);
    await shot('saved');
    await click('#themeToggle');
    await shot('dark');
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await click('#designMode');
    await click('[data-layout="0"]');
    assert.ok(await el('#modal').evaluate(d=>d.scrollWidth<=d.clientWidth+1));
    await click('#byCol');
    await click('#byRow');
    await click('#cancel');
    await click('#hdCancel');
    await page.setViewportSize({width:1440,height:1050});
    await click('#exports');
    const system=await download('system.json'), boards=await download('boards.json');
    const parsed=JSON.parse(system);
    assert.deepEqual(parsed.harness.layouts['target/J1'].grid[3],[null,'8']);
    assert.equal(parsed.harness.layouts['target/J1'].key_edge,'left');
    assert.equal(parsed.harness.layouts['target/J1'].footprint,'DEMO-DEBUG-2x5-KEY7');
    const csv=(await download('harness.csv')).toString('utf8');
    assert.match(csv,/4,1,0\.0,7\.62,right/);
    const asm=await el('a.export[href$="/assembly.html"]').getAttribute('href');
    const print=await browser.newPage({viewport:{width:716,height:1020}});
    await print.emulateMedia({media:'print'});
    await print.goto(new URL(asm,url.origin).href);
    assert.equal(await print.locator('.face-card').count(),2);
    assert.ok(await print.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await print.close();
    await click('#close');
    await click('#open');
    for(const [id,buffer] of [['system',system],['snap',boards]]) {
      await page.setInputFiles('#'+id,{name:id+'.json',mimeType:'application/json',buffer});
    }
    await click('#confirm');
    await el('#name:text-is("system")').waitFor();
    await ready();
    assert.equal(await physical(2,'R4C1'),'8');
    assert.equal(await el('.facePlate').last().getAttribute('data-edge'),'right');
    assert.deepEqual(errors,[]);
    console.log('PASS: dual row, missing cavity, front/rear, rotate, swap, undo, rewire, mobile, print, CSV and replay');
  } catch(e) {
    console.error(errors,await el('#formError, #hdStatus, #notice').allTextContents());
    await shot('failed');
    throw e;
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
