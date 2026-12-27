// Check the offline reviewer entry point, including decoding, chapter navigation and local links.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {chromium}=require('playwright');
async function test(){
  const root=path.resolve(process.argv[2] || '.');
  const browser=await chromium.launch({headless:true,executablePath:process.env.EEMIND_CHROME});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:960}});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(pathToFileURL(path.join(root,'评审入口.html')).href);
    await page.waitForFunction(()=>document.querySelector('video').duration>120,null,{timeout:8000});
    for(const href of await page.locator('a,video').evaluateAll(nodes=>nodes.flatMap(n=>[n.getAttribute('href'),n.getAttribute('src'),n.getAttribute('poster')]).filter(Boolean))){
      if(!href.startsWith('https://'))assert.ok(fs.statSync(path.join(root,href)).size,href);
    }
    const chapters=await page.locator('button').all();
    assert.equal(chapters.length,8);
    for(const button of chapters){
      const t=Number(await button.getAttribute('data-t'));
      await button.click();
      await page.waitForFunction(t=>{
        const v=document.querySelector('video');
        return !v.paused && !v.seeking && v.currentTime>t && v.currentTime<t+3 && v.videoWidth===1920;
      },t,{timeout:5000});
    }
    await page.locator('video').evaluate(v=>v.pause());
    const output=path.resolve('artifacts/demo');
    fs.mkdirSync(output,{recursive:true});
    await page.screenshot({path:path.join(output,'player.png')});
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    assert.deepEqual(errors,[]);
    console.log('PASS offline player, local links, 8 chapters, 1920px video and mobile width');
  }finally{await browser.close();}
}
test().catch(e=>{console.error(e);process.exitCode=1;});
