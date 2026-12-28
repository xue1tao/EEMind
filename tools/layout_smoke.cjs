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
    await click('#coordBox summary');
    const coords=['pin,x,y','1,-1,5','2,0.27,5','3,-1,2.46','4,0.27,2.46','5,-1,-0.08',
      '6,0.27,-0.08','8,0.27,-2.62','9,-1,-5.16','10,0.27,-5.16'].join('\n');
    await el('#coordText').fill(coords.replace('2,0.27','2,-1'));
    await click('#coordRead');
    assert.match(await el('#coordError').innerText(),/重合/);
    assert.ok(await el('#confirm').isDisabled());
    await el('#coordText').fill(coords.replace('3,-1','3,-0.9'));
    await click('#coordRead');
    assert.match(await el('#coordError').innerText(),/偏离/);
    await el('#coordText').fill(coords.replaceAll(',','\t'));
    await click('#coordRead');
    assert.equal(await el('#layoutGrid').inputValue(),initial);
    assert.ok(await el('#confirm').isEnabled());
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
    if (process.env.EEMIND_BOARD_FIXTURE) {
      // Real four-pin schematic snapshots, with a deliberately explicit test orientation.
      const snapshots=fs.readFileSync(process.env.EEMIND_BOARD_FIXTURE);
      const projects=['Main-V2','Comm','Power','Motor','Main','Sensor'];
      const boards=projects.map((name,i)=>({id:'b'+i,project:'EEMind-'+name,connectors:['J1']}));
      const layouts=Object.fromEntries(boards.map(({id})=>[id+'/J1',{
        grid:[['1','2','3','4']],footprint:'HDR-TH_4P-P2.54-V-M',supplier_part:'C124378',
        source:'单排针序回放假设'
      }]));
      const wires=[0,2,4].flatMap(i=>['1','2','3','4'].map(n=>[['b'+i,'J1',n],['b'+(i+1),'J1',n]]));
      const input=Buffer.from(JSON.stringify({boards,wires,harness:{layouts}}));
      await click('#open');
      await page.setInputFiles('#system',{name:'six-rows.json',mimeType:'application/json',buffer:input});
      await page.setInputFiles('#snap',{name:'boards.json',mimeType:'application/json',buffer:snapshots});
      await click('#confirm');
      await el('#name:text-is("six-rows")').waitFor();
      await ready();
      assert.equal(await el('#pair option').count(),3);
      await el('#pair').selectOption('2');
      await click('#designMode');
      await click('[data-layout="1"]');
      assert.match(await el('.partInfo').innerText(),/C124378/);
      await click('#coordBox summary');
      await el('#pitchX').fill('2.54');
      await el('#pitchY').fill('2.54');
      await el('#coordText').fill('1,0,0\n2,2.54,0\n3,5.08,0\n4,7.62,0');
      await click('#coordRead');
      await click('#confirm');
      await click('[data-turn="1"]');
      await save();
      assert.equal(await physical(2,'R1C1'),'4');
      await click('#exports');
      const saved=JSON.parse(await download('system.json'));
      assert.deepEqual(saved.wires,wires);
      assert.equal(Object.keys(saved.harness.layouts).length,6);
      assert.equal(saved.harness.layouts['b5/J1'].supplier_part,'C124378');
      const table=(await download('harness.csv')).toString('utf8');
      const row=table.split(/\r?\n/).find(line=>line.startsWith('W09,'));
      assert.match(row,/b5\/J1\/1/);
      assert.deepEqual(row.split(',').slice(-5,-1).map(Number),[1,4,7.62,0]);
      await click('#close');
      console.log('PASS: 6 captured boards, 24 pins, 3 pairs, footprint and part binding, W09 rear X');
    }
    assert.deepEqual(errors,[]);
    console.log('PASS: dual row, missing cavity, front/rear, rotate, swap, undo, rewire, mobile, print, CSV and replay');
  } catch(e) {
    console.error(errors,await el('#formError, #hdStatus, #notice').allTextContents());
    await shot('failed');
    throw e;
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
