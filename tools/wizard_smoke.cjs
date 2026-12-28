// Offline by default. --live-six reads only the six named local sample projects.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');
const samples=['Comm','Main','Main-V2','Motor','Power','Sensor'].map(n=>'EEMind-'+n);
const base=new URL(process.argv[2]);
assert.equal(base.protocol,'http:');
assert.equal(base.hostname,'127.0.0.1');
const live=process.argv[3]==='--live-six';

async function smoke(){
  const browser=await chromium.launch({headless:true,executablePath:process.env.EEMIND_CHROME});
  const page=await browser.newPage({viewport:{width:1360,height:920}});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const inspections=[];
  page.on('request',req=>{
    if(req.url().endsWith('/api/inspect'))inspections.push(req.postDataJSON().source);
  });
  page.setDefaultTimeout(6500);
  const el=s=>page.locator(s);
  const click=s=>el(s).first().click();
  const next=()=>click('#guideNext');
  const shot=async name=>{
    if(process.env.EEMIND_SCREENSHOTS==='1'){
      const dir=path.join(__dirname,'../artifacts/wizard-ui');
      fs.mkdirSync(dir,{recursive:true});
      await el('#modal').screenshot({path:path.join(dir,name+'.png')});
    }
  };
  const narrow=async()=>{
    await page.setViewportSize({width:390,height:844});
    assert.ok(await el('#modal').evaluate(d=>d.scrollWidth<=d.clientWidth));
    await page.setViewportSize({width:1360,height:920});
  };
  const read=async id=>{
    const wait=page.waitForEvent('download');
    await click(id);
    return fs.readFileSync(await (await wait).path());
  };
  try{
    await page.goto(base.origin);
    await el('#content').waitFor();
    await click('#wizard');
    if(live)await click('[data-mode=eda]');
    await el('.projectChoice').first().waitFor();
    const choose=async name=>{
      const row=el('.projectChoice').filter({has:page.getByText(name,{exact:true})});
      await row.locator('input[type=checkbox]').check();
    };
    await choose(samples[0]);
    await next();
    await el('#formError:visible').waitFor();
    for(const name of samples.slice(1))await choose(name);
    assert.ok(await el('#formError').isHidden());
    await narrow();
    await shot('projects');
    await next();
    if(live){
      assert.deepEqual(inspections,[]);
      await click('#guideBack');
      await el('[data-board]:checked').first().waitFor();
      assert.equal(await el('[data-board]:checked').count(),6);
      await next();
      const selected=await el('#guide li').allTextContents();
      assert.deepEqual(selected.map(s=>s.split(' · ')[0]).sort(),samples);
      await next();
    }
    await el('.portGrid').waitFor({timeout:live?240000:7000});
    assert.equal(await el('[data-port]').count(),14);
    await next();
    await el('#formError:visible').waitFor();
    for(const box of await el('[data-port][value="0"]').all())await box.check();
    assert.ok(await el('#formError').isHidden());
    await narrow();
    await el('#modal').evaluate(d=>d.scrollTop=0);
    await el('.portGrid').evaluate(d=>d.scrollTop=0);
    await shot('connectors');
    await next();
    await el('#addWire').waitFor();
    await next();
    await el('#formError:visible').waitFor();
    assert.equal(await el('#rightPort option').count(),5);
    await el('#rightPort').selectOption('2');
    await click('#addWire');
    assert.equal(await el('#leftPin option').count(),3);
    await click('#matchPins');
    assert.equal(await el('.wireRow').count(),4);
    assert.ok(await el('#addWire').isDisabled());
    await click('[data-remove]');
    await click('#addWire');
    await click('#guideBack');
    assert.equal(await el('[data-port]:disabled').count(),2);
    await next();
    await el('.wireRow').first().waitFor();
    await narrow();
    await shot('harness');
    const system=await read('#saveSystem'),snapshots=await read('#saveBoards');
    assert.equal(JSON.parse(system).wires.length,4);
    const parts=Object.values(JSON.parse(snapshots));
    assert.equal(parts.length,6);
    assert.ok(parts.every(p=>Object.keys(p.netlist.components).length===1));
    await next();
    await el('#editHarness:visible').waitFor();
    assert.match(await el('#meta').innerText(),/6 块板卡.*24 个针脚.*4 根导线/s);
    assert.equal(await el('#rows .badge.unknown').count(),4);
    await click('#designMode');
    await click('.wire-handle[data-design-wire]');
    await el('#hdGauge').fill('22 AWG');
    await click('#hdSave:enabled');
    await el('#harnessBar').waitFor({state:'hidden'});
    await click('#editHarness');
    const withSpec=JSON.parse(await read('#saveSystem'));
    const record=withSpec.harness.wires[0];
    assert.equal(record.gauge,'22 AWG');
    const index=withSpec.wires.findIndex(w=>JSON.stringify(w)===JSON.stringify(record.endpoints));
    assert.ok(index>=0);
    await click('[data-remove="'+index+'"]');
    assert.equal(JSON.parse(await read('#saveSystem')).harness.wires.length,0);
    await next();
    await el('#meta:has-text("3 根导线")').waitFor();
    assert.match(await el('#meta').innerText(),/3 根导线/);
    await click('#open');
    await page.setInputFiles('#system',{name:'saved.json',mimeType:'application/json',buffer:system});
    await page.setInputFiles('#snap',{name:'boards.json',mimeType:'application/json',buffer:snapshots});
    await click('#confirm');
    await el('#name:text-is("saved")').waitFor();
    assert.match(await el('#meta').innerText(),/4 根导线/);
    await click('#wizard');
    await click('[data-mode=offline]');
    await page.setInputFiles('#guideFile',{name:'boards.json',mimeType:'application/json',buffer:snapshots});
    await el('.projectChoice').first().waitFor();
    await choose(samples[0]);await choose(samples[1]);
    await next();
    await el('.portGrid').waitFor();
    assert.equal(await el('[data-port]').count(),2);
    assert.equal(inspections.filter(x=>x==='eda').length,live?1:0);
    assert.deepEqual(errors,[]);
    console.log('PASS',live?'live':'offline',inspections,'6 boards, 14 ports, 24 selected pins, wire edit, download, replay, mobile');
  }catch(e){
    console.error(errors,await el('#formError, #notice').allTextContents());
    await shot('failed');
    throw e;
  }finally{await browser.close();}
}
smoke().catch(e=>{console.error(e);process.exitCode=1;});
