// Local browser regression for the pin property editor. Does not access the EDA client.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');

async function run(){
  const url=new URL(process.argv[2]);
  assert.equal(url.protocol,'http:');
  assert.equal(url.hostname,'127.0.0.1');
  const browser=await chromium.launch({headless:true,executablePath:process.env.EEMIND_CHROME});
  const page=await browser.newPage({viewport:{width:1440,height:960}});
  page.setDefaultTimeout(6500);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const el=s=>page.locator(s);
  const click=s=>el(s).first().click();
  const field=k=>el('[data-field="'+k+'"]');
  const pick=t=>el('#pinList button').filter({hasText:t}).first().click();
  const pin=t=>el('[data-pin]').filter({hasText:t}).first();
  const save=async()=>{
    await click('#confirm:enabled');
    await el('#modal').waitFor({state:'hidden'});
    await el('#tag:text-is("电气副本")').waitFor();
    await el('#busy').waitFor({state:'hidden'});
  };
  const load=async name=>{
    await click('[data-case]:has(span:text-is("'+name+'"))');
    await el('#name:text-is("'+name+'")').waitFor();
  };
  const download=async file=>{
    const wait=page.waitForEvent('download');
    await click('a.export[href$="/'+file+'"]');
    const item=await wait;
    return fs.readFileSync(await item.path());
  };
  const shot=async name=>{
    if(process.env.EEMIND_SCREENSHOTS==='1'){
      const dir=path.join(__dirname,'../artifacts/electrical-ui');
      fs.mkdirSync(dir,{recursive:true});
      await page.screenshot({path:path.join(dir,name+'.png')});
    }
  };
  try{
    await page.goto(url.origin);
    await el('#content').waitFor();
    await load('电流预算');
    await pin('comm/J1/4').click();
    assert.equal(await field('load_ma').inputValue(),'320');
    await field('load_ma').fill('-1');
    assert.ok(await el('#confirm').isDisabled());
    await field('load_ma').fill('250');
    await el('#elPreview .error:text-is("冲突 0")').waitFor();
    await el('#confirm:enabled').waitFor();
    await shot('power');
    await save();
    assert.equal(await el('#rows .error').count(),0);
    await click('#exports');
    const system=await download('system.json'), boards=await download('boards.json');
    assert.equal(JSON.parse(system).declarations.find(d=>d.endpoint[0]==='comm').load_ma,250);
    await click('#close');
    await click('#review');
    await el('#busy').waitFor({state:'hidden'});
    await click('#exports');
    const repeat=page.waitForEvent('download');
    await click('#copySystem');
    assert.deepEqual(JSON.parse(fs.readFileSync(await (await repeat).path())),JSON.parse(system));
    await click('#close');
    await load('电流预算');
    assert.equal(await el('#rows .error').count(),1);
    await click('#open');
    for(const [id,name,buffer] of [['system','copy.json',system],['snap','boards.json',boards]])
      await page.setInputFiles('#'+id,{name,mimeType:'application/json',buffer});
    await click('#confirm');
    await el('#name:text-is("copy")').waitFor();
    assert.equal(await el('#rows .error').count(),0);
    await load('电平裕量');
    await pin('main/J1/2').press('Enter');
    await field('voh_min').fill('3400');
    await el('#elPreview .elWarn').waitFor();
    assert.ok(await el('#confirm').isDisabled());
    await field('voh_min').fill('3100');
    await el('#confirm:enabled').waitFor();
    await shot('levels');
    await save();
    assert.equal(await el('#rows .error').count(),0);
    await load('双端终端');
    await pin('left/J1/2').click();
    await field('termination').selectOption('none');
    await el('#elPreview:has-text("CAN-03")').waitFor();
    await save();
    await el('#rows:has-text("CAN-03")').waitFor();
    await load('总线直连');
    await click('#properties');
    for(const id of ['sensor_a','sensor_b']){
      await pick(id+'/J1/2');
      await field('pull').selectOption('present');
      await field('rail').fill('3V3');
      await field('ohm').fill('4700');
      await field('minR').fill('1800');
      await field('maxR').fill('5000');
    }
    await el('#confirm:enabled').waitFor();
    await shot('i2c');
    await save();
    await el('#rows:has-text("I2C-11")').waitFor();
    await load('原版主控');
    await page.setViewportSize({width:390,height:844});
    await pin('main/J1/2').click();
    assert.ok(await el('#modal').evaluate(m=>m.scrollWidth<=m.clientWidth));
    await click('#removePin');
    await el('#elPreview:has-text("DATA-01")').waitFor();
    await save();
    await pin('main/J1/2').click();
    assert.equal(await field('protocol').inputValue(),'');
    await click('#adopt');
    assert.equal(await field('signal').inputValue(),'TX');
    assert.ok(await el('#confirm').isDisabled());
    await field('source').fill('浏览器测试假设');
    await el('#confirm:enabled').waitFor();
    await shot('mobile');
    await save();
    assert.equal(await el('#rows .unknown').count(),0);
    await page.setViewportSize({width:1440,height:960});
    await load('四线直连');
    await pin('host/J3/1').click();
    assert.equal(await field('spi_role').inputValue(),'controller');
    assert.ok(await field('voh_min').isVisible());
    await field('spi_role').selectOption('peripheral');
    assert.ok(await field('vih_min').isVisible());
    await field('protocol').selectOption('GPIO');
    await field('signal').selectOption('OUT');
    await field('drive').selectOption('push_pull');
    assert.ok(await field('voh_min').isVisible());
    await field('drive').selectOption('open_drain');
    assert.equal(await field('voh_min').count(),0);
    await click('#cancel');
    await click('#wizard');
    if(process.env.EEMIND_BOARD_FIXTURE){
      await click('[data-mode=offline]');
      await page.setInputFiles('#guideFile',process.env.EEMIND_BOARD_FIXTURE);
    }
    for(const [name,id] of [['EEMind-Comm','comm'],['EEMind-Main-V2','main']]){
      const row=el('.projectChoice').filter({has:page.getByText(name,{exact:true})});
      await row.locator('input[type=checkbox]').check();
      await row.locator('.boardId').fill(id);
    }
    await click('#guideNext');
    await el('[data-port="0"][value="0"]').check();
    await el('[data-port="1"][value="0"]').check();
    await click('#guideNext');
    await click('#matchPins');
    await click('#guideNext');
    await el('#editHarness:visible').waitFor();
    assert.equal(await el('#rows .unknown').count(),4);
    await click('[data-lock="1"]');
    await click('#properties');
    for(const board of ['comm','main']){
      for(const n of [1,2,3,4]){
        await pick(board+'/J1/'+n);
        await click('#adopt');
        if(n===4){
          assert.equal(await field('signal').inputValue(),'');
          await field('signal').selectOption(board==='main'?'SOURCE':'SINK');
          await field('minV').fill(board==='main'?'3.2':'3');
          await field('maxV').fill(board==='main'?'3.4':'3.6');
        }
        await field('source').fill('接口样板测试假设');
      }
    }
    await el('#elPreview .error:text-is("冲突 2")').waitFor();
    await save();
    assert.equal(await el('.padlock.closed').count(),3);
    await click('[data-lock="1"]');
    assert.equal(await el('#rows .error').count(),2);
    await click('#editHarness');
    const wait=page.waitForEvent('download');
    await click('#saveSystem');
    const wired=JSON.parse(fs.readFileSync(await (await wait).path(),'utf8'));
    assert.equal(wired.declarations.length,8);
    await click('#guideBack');
    assert.equal(await el('[data-port]:disabled').count(),2);
    await click('#guideNext');
    await click('#guideNext');
    await el('#name:has-text("副本"):not(:has-text("电气"))').waitFor();
    assert.equal(await el('#rows .error').count(),2);
    await click('#solve');
    await el('#outcome.ok').waitFor();
    assert.equal(await el('#rows .error').count(),0);
    assert.ok(await el('#properties').isDisabled());
    assert.deepEqual(errors,[]);
    console.log('PASS: power, levels, CAN, I2C, SPI, GPIO, mobile, export, replay, wizard, UART conflicts, locks and solve');
  }catch(e){
    console.error(errors,await el('#notice,#elPreview,#formError').allTextContents());
    await shot('failed');
    throw e;
  }finally{await browser.close();}
}
run().catch(e=>{console.error(e);process.exitCode=1;});
