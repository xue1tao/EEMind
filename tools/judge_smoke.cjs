// Optional Playwright checks for the offline HTML report. Pass a fresh report directory.
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const fs=require('node:fs'), path=require('node:path');
const {pathToFileURL}=require('node:url');
async function main(){
  const dir=path.resolve(process.argv[2]);
  const rows=JSON.parse(fs.readFileSync(path.join(dir,'summary.json'),'utf8'));
  const browser=await chromium.launch({headless:true,executablePath:process.env.EEMIND_CHROME});
  try {
    const page=await browser.newPage({viewport:{width:1280,height:960}});
    await page.goto(pathToFileURL(path.join(dir,'index.html')).href);
    assert.equal(rows.length,7);
    assert.match(await page.locator('#extended').innerText(), /扩展复验 · 通过/);
    assert.equal(JSON.parse(fs.readFileSync(path.join(dir,'extended.json'),'utf8')).passed,true);
    for(const href of await page.locator('a').evaluateAll(links=>links.map(a=>a.getAttribute('href')))){
      assert.ok(fs.statSync(path.join(dir,href)).size,href);
    }
    for(const filter of ['fail','pass','all']){
      await page.locator('[data-key="'+filter+'"]').click();
      const n=rows.filter(r=>filter==='all'||r.passed===(filter==='pass')).length;
      assert.equal(await page.locator('tbody tr:visible').count(),n);
      assert.equal(await page.locator('#empty').isVisible(),n===0);
    }
    if(process.env.EEMIND_SCREENSHOTS==='1'){
      fs.mkdirSync('artifacts',{recursive:true});
      await page.screenshot({path:'artifacts/judge-desktop.png',fullPage:true});
    }
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    assert.equal(await page.locator('.steps a').count(),3);
    for (const [index,text] of [/UART-02/,/逐针改线清单/,/两个 RX|UART RX/].entries()){
      await page.locator('.steps a').nth(index).click();
      assert.match(await page.locator('body').innerText(),text);
      await page.goBack();
    }
    await page.locator('a[href="units/report/datasheet_extract.html"]').click();
    const units = page.locator('table').first();
    assert.match(await units.innerText(),/350.0 mA/);
    assert.match(await units.innerText(),/0.4 mA/);
    assert.equal(await units.locator('tr').filter({hasText:'已拦截'}).count(),3);
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await page.goBack();
    await page.locator('a[href="units/stale/datasheet_extract.html"]').click();
    assert.match(await page.locator('main').innerText(), /重新提取/);
    assert.match(await page.locator('table').first().innerText(), /900.0 mA/);
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await page.goBack();
    await page.locator('a[href="cubemx/repair/board/report/cubemx.html"]').click();
    assert.match(await page.locator('header').innerText(), /STM32G071RBTx/);
    assert.equal(await page.locator('table').first().locator('tr').count(),10);
    await page.goBack();
    await page.locator('a[href="cubemx/repair/applied/report/muxrepair.html"]').click();
    assert.match(await page.locator('table').innerText(), /PA9/);
    assert.equal(await page.locator('a[href="repaired.ioc"]').count(),1);
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await page.goBack();
    await page.locator('a[href="cubemx/repair/crossed/report/cubemx.html"]').click();
    const contrast = page.locator('table').first();
    assert.match(await contrast.innerText(), /实际到达端点/);
    for (const [pin,from,to] of [['PA9','2','3'],['PA10','3','2']]) {
      const row = contrast.locator('tr').filter({hasText:pin});
      assert.match(await row.innerText(),/PIN-04/);
      assert.equal(await row.locator('td').nth(11).innerText(),'comm/J1/'+from);
      assert.ok((await row.locator('td').last().innerText()).includes('comm/J1/'+to));
    }
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await page.goBack();
    await page.locator('a[href="cubemx/remap/report/cubemx.html"]').click();
    assert.match(await page.locator('table').first().innerText(), /MUX-06/);
    assert.equal(await page.locator('table').first().locator('tr').count(),3);
    await page.locator('summary').click();
    assert.equal(await page.locator('details table tr').count(),38);
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await page.goBack();
    await page.locator('a[href="cubemx/swapped/report/cubemx.html"]').click();
    assert.match(await page.locator('header').innerText(), /冲突/);
    assert.equal(await page.locator('table').first().locator('tr').count(),5);
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await page.goBack();
    await page.locator('a[href="robot/index.html"]').click();
    assert.match(await page.locator('main').innerText(), /PT-GND-SHORT/);
    assert.equal(await page.locator('table').first().locator('tr').count(),17);
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await page.locator('a[href="pincheck.html"]').click();
    assert.equal(await page.locator('table tr').count(),13);
    assert.match(await page.locator('header').innerText(), /匹配 12/);
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    console.log('PASS links, filters, robot report, pincheck and mobile layout');
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
