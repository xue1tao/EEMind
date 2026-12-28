// End-to-end direct mating review on synthetic offline connector profiles.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');

async function run() {
  const url=new URL(process.argv[2]);
  assert.equal(url.hostname,'127.0.0.1');
  assert.equal(url.protocol,'http:');
  const browser=await chromium.launch({headless:true,executablePath:process.env.EEMIND_CHROME});
  const page=await browser.newPage({viewport:{width:1440,height:1050}});
  page.setDefaultTimeout(6500);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const el=s=>page.locator(s), click=s=>el(s).click();
  const result=code=>el('.mateReason:has-text("'+code+'")').waitFor();
  const shot=async name=>{
    if(process.env.EEMIND_SCREENSHOTS!=='1') return;
    const dir=path.join(__dirname,'../artifacts/mating-ui');
    fs.mkdirSync(dir,{recursive:true});
    await page.evaluate(()=>{document.getElementById('toast').hidden=true;});
    await page.screenshot({path:path.join(dir,name+'.png'),animations:'disabled'});
  };
  const download=async file=>{
    const wait=page.waitForEvent('download');
    await click('a.export[href$="/'+file+'"]');
    return fs.readFileSync(await (await wait).path());
  };
  try {
    await page.goto(url.origin);
    await el('#content:not([hidden])').waitFor();
    await click('#open');
    await click('#useMating');
    await el('#draft:visible').waitFor();
    const original=JSON.parse(await el('#draft').inputValue());
    await click('#confirm');
    await result('FIT-09');
    assert.equal(await el('#rows .badge.error').count(),1);
    await shot('before');
    await click('#mateDetails');
    assert.equal(await el('.mateEvidence .fitBad').count(),4);
    await shot('mapping');
    await click('#close');
    await click('[data-turn="1"]');
    await result('FIT-09');
    await click('[data-turn="1"]');
    await click('#designMode');
    await click('.faceCard:nth-child(1) [data-slot="R1C1"]');
    assert.equal(await el('#hdLength').count(),0);
    assert.match(await el('#harnessInspector').innerText(),/不裁线/);
    await click('[data-layout="1"]');
    await click('#layoutMirror');
    await click('#confirm');
    await result('FIT-00');
    await click('#hdUndo');
    await result('FIT-09');
    await click('#hdRedo');
    await result('FIT-00');
    await click('#editMate');
    await el('#contact1').selectOption('pin');
    await click('#confirm');
    await result('FIT-02');
    await click('#hdUndo');
    await result('FIT-00');
    await click('#editMate');
    await click('#removeMate');
    await el('.matePanel:has-text("普通线束")').waitFor();
    await click('#editMate');
    for(const i of [0,1]){
      await el('#family'+i).fill('DEMO-22');
      await el('#contact'+i).selectOption(i?'socket':'pin');
    }
    await el('#mateSource').fill('Demo fixture');
    await shot('settings');
    await click('#confirm');
    await result('FIT-00');
    await click('[data-layout="0"]');
    await el('#layoutEdge').selectOption('');
    await click('#confirm');
    await result('FIT-05');
    await click('#mateDetails');
    assert.match(await el('.mateEvidence').innerText(),/FIT-11.*180°/s);
    await click('#close');
    await click('#hdUndo');
    await result('FIT-00');
    await click('#hdSave:enabled');
    await el('#harnessBar').waitFor({state:'hidden'});
    await el('#busy').waitFor({state:'hidden'});
    await result('FIT-00');
    await shot('after');
    await click('#exports');
    const system=await download('system.json'),boards=await download('boards.json');
    const saved=JSON.parse(system);
    assert.deepEqual(saved.wires,original.wires);
    assert.deepEqual(saved.harness.mates,original.harness.mates);
    assert.deepEqual(saved.harness.layouts['comm/J1'].grid,[['3','1'],['4','2']]);
    const csv=(await download('harness.csv')).toString('utf8');
    assert.equal((csv.match(/不裁线/g)||[]).length,4);
    await click('#close');
    await click('#open');
    for(const [id,buffer] of [['system',system],['snap',boards]]) {
      await page.setInputFiles('#'+id,{name:id+'.json',mimeType:'application/json',buffer});
    }
    await click('#confirm');
    await el('#name:text-is("system")').waitFor();
    await result('FIT-00');
    await click('#themeToggle');
    await click('#rows tr:has-text("FIT-00") .inspect');
    assert.equal(await el('.mateEvidence .fitGood').count(),4);
    await shot('dark');
    await page.setViewportSize({width:390,height:844});
    assert.ok(await el('#modal').evaluate(d=>d.scrollWidth<=d.clientWidth+1));
    await shot('mobile');
    await click('#close');
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await click('#designMode');
    await click('#editMate');
    assert.ok(await el('#modal').evaluate(d=>d.scrollWidth<=d.clientWidth+1));
    await click('#cancel');
    await click('#hdCancel');
    assert.deepEqual(errors,[]);
    console.log('PASS: direct mating, cable isolation, mapping, reverse risk, undo, correction, replay, CSV and mobile');
  } catch(e) {
    console.error(errors,await el('#formError,#hdStatus,#notice,.matePanel').allTextContents());
    await shot('failed');
    throw e;
  } finally {await browser.close();}
}
run().catch(e=>{console.error(e);process.exitCode=1;});
