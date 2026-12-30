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
    await page.waitForFunction(()=>document.querySelector('#classic').duration>120,null,{timeout:8000});
    const film=page.locator('#contestVideo');
    const chaptersFilm=await page.locator('[data-film]').all();
    assert.equal(chaptersFilm.length,6);
    const cues=fs.readFileSync(path.join(root,'docs/demo/contest.srt'),'utf8').trim().split(/\r?\n\r?\n/);
    assert.equal(cues.length,37);
    for(const button of chaptersFilm){
      const t=Number(await button.getAttribute('data-film'));
      const stamp=new Date(t*1000).toISOString().slice(11,23).replace('.',',');
      assert.ok(cues.some(c=>c.includes(stamp+' -->')));
      await button.click();
      await page.waitForFunction(t=>{
        const v=document.getElementById('contestVideo');
        return v.videoWidth===1920 && v.videoHeight===1080 && Math.abs(v.duration-230.2)<0.1 &&
          !v.paused && !v.seeking && v.currentTime>t && v.currentTime<t+3 && v.webkitAudioDecodedByteCount>0;
      },t,{timeout:6000});
    }
    await film.evaluate(v=>v.pause());
    console.log('PASS contest film, 6 chapters, 37 captions, 1080p and audio');
    for(const href of await page.locator('a,video').evaluateAll(nodes=>nodes.flatMap(n=>[n.getAttribute('href'),n.getAttribute('src'),n.getAttribute('poster')]).filter(Boolean))){
      if(!href.startsWith('https://'))assert.ok(fs.statSync(path.join(root,href)).size,href);
    }
    for(const [limit, expected] of [['310','超出 10 mA'],['320','达到上限，余量 0 mA'],['500','余量 180 mA']]){
      await page.locator('#limit').fill(limit);
      assert.equal(await page.locator('#margin').innerText(),expected);
    }
    for(const sample of ['blocked','rewire']){
      await page.locator('#pinToggle').click();
      assert.equal(await page.locator('#pinToggle').getAttribute('aria-pressed'),String(sample==='blocked'));
      assert.equal(await page.locator('#experiment .straight').isVisible(),sample==='blocked');
      const pending=page.waitForEvent('download',{timeout:5000});
      await page.locator('#sampleFile').click();
      const file=await pending;
      assert.equal(file.suggestedFilename(),sample+'.json');
      assert.deepEqual(fs.readFileSync(await file.path()),fs.readFileSync(path.join(root,'docs/demo',sample+'.json')));
    }
    const route=await page.locator('[data-seek]').all();
    assert.equal(route.length,7);
    for(const button of route){
      const t=Number(await button.getAttribute('data-seek'));
      await button.click();
      await page.waitForFunction(t=>{
        const v=document.querySelector('#routeVideo');
        return !v.paused && !v.seeking && v.currentTime>t && v.currentTime<t+3 &&
          v.videoWidth===1280 && v.videoHeight===928 && v.duration>54 && v.duration<57 && v.webkitAudioDecodedByteCount>0;
      },t,{timeout:5000});
    }
    const chapters=await page.locator('[data-t]').all();
    assert.equal(chapters.length,10);
    const duration=await page.locator('#classic').evaluate(v=>v.duration);
    const stamps=fs.readFileSync(path.join(root,'docs/demo/EEMind.srt'),'utf8')
      .match(/\d\d:\d\d:\d\d,\d{3}/g).map(stamp=>{
        const [h,m,s]=stamp.replace(',','.').split(':').map(Number);
        return h*3600+m*60+s;
      });
    assert.ok(Math.abs(duration-stamps.at(-1))<0.15,'SRT and video differ in length');
    let previous=-1;
    for(const button of chapters){
      const t=Number(await button.getAttribute('data-t'));
      assert.ok(t>previous && t<duration && stamps.some((s,i)=>i%2===0 && Math.abs(s-t)<0.001));
      previous=t;
      assert.equal(await button.locator('time').innerText(),new Date(t*1000).toISOString().slice(14,19));
      await button.click();
      await page.waitForFunction(t=>{
        const v=document.querySelector('#classic');
        return !v.paused && !v.seeking && v.currentTime>t && v.currentTime<t+3 && v.videoWidth===1920;
      },t,{timeout:5000});
    }
    assert.ok(await page.locator('#routeVideo').evaluate(v=>v.paused));
    await page.locator('#classic').evaluate(v=>v.pause());
    await page.locator('#pinsDemo summary').click();
    await page.locator('#pinsVideo').evaluate(v => v.play());
    await page.waitForFunction(()=>{
      const v=document.getElementById('pinsVideo');
      return v.currentTime>0.2 && v.videoWidth===1280 && v.videoHeight===800 && v.duration>30;
    },null,{timeout:6000});
    await page.locator('#pinsDemo summary').click();
    await page.waitForFunction(()=>document.getElementById('pinsVideo').paused);
    const output=path.resolve('artifacts/demo');
    fs.mkdirSync(output,{recursive:true});
    await page.screenshot({path:path.join(output,'player.png')});
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
    assert.deepEqual(errors,[]);
    console.log('PASS offline player, local links, 7 + 10 chapters, SRT timing, 1920px video, P10 supplement and mobile width');
  }finally{await browser.close();}
}
test().catch(e=>{console.error(e);process.exitCode=1;});
