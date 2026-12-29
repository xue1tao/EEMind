// Record the actual loopback workbench. Only the pointer and subtitles are added.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');

async function capture() {
  const url = new URL(process.argv[2]);
  assert.equal(url.hostname, '127.0.0.1');
  assert.equal(url.protocol, 'http:');
  const dir = path.resolve(process.argv[3]);
  fs.mkdirSync(dir);
  const browser = await chromium.launch({executablePath:process.env.EEMIND_CHROME});
  let video;
  const cues = [];
  try {
    const viewport = {width:1280,height:720};
    const page = await browser.newPage({viewport, recordVideo:{dir,size:viewport},locale:'zh-CN'});
    page.setDefaultTimeout(9000);
    video = page.video();
    const el = sel => page.locator(sel);
    const pause = ms => page.waitForTimeout(ms);
    const start = Date.now();
    const cue = title => cues.push([Date.now()-start,title]);
    const click = async sel => {
      await el(sel).hover();
      await pause(380);
      await el(sel).click();
    };
    async function show(sel, text, ms) {
      await el(sel).filter({hasText:text}).first().waitFor();
      await el(sel).first().evaluate(e => e.scrollIntoView({block:'center',behavior:'smooth'}));
      await pause(650);
      assert.doesNotMatch(await el('body').innerText(), /[A-Z]:\\Users\\/i);
      await page.screenshot({path:path.join(dir,cues.length+'.png')});
      await pause(ms);
    }
    cue('EEMind   /   串口引脚冲突，能保留已经接线的 PB6 吗？');
    await page.goto(url.origin);
    await click('#intelligenceBtn');
    await click('[data-p8-tab="cubemx"]');
    await page.evaluate(()=>{
      const dot=document.createElement('div');
      dot.style.cssText='position:fixed;pointer-events:none;width:22px;height:22px;border:3px solid #006ad9;background:#278bff44;border-radius:50%;z-index:10000;transform:translate(-50%,-50%)';
      document.body.append(dot);
      document.addEventListener('mousemove',e=>{dot.style.left=e.clientX+'px';dot.style.top=e.clientY+'px'});
    });
    await pause(1400);
    cue('01   /   导入 F103 测试配置，先查芯片复用。');
    await el('#cubeFile').setInputFiles(path.resolve(__dirname,'../../examples/p95/remap-conflict.ioc'));
    await page.waitForFunction(()=>document.querySelector('#cubeText').value.includes('PB6.Signal'));
    await pause(2700);
    await click('#cubeMatrix');
    cue('02   /   PB6 和 PA10 分属两套重映射，无法同时使用。');
    await show('#cubeResult','MUX-06',4200);
    cue('03   /   同时锁住两个引脚，检查工具会不会强行改动。');
    await el('#cubeLocks').pressSequentially('PB6,PA10',{delay:160});
    await pause(1200);
    await click('#cubeRepair');
    await show('#cubeResult','无法修复',2600);
    assert.equal(await el('#cubeApply').count(),0);
    cue('04   /   只锁 PB6，允许调整接收端。');
    await el('#cubeLocks').fill('PB6');
    await pause(1700);
    await click('#cubeRepair');
    await show('#cubeResult','PA10 → PB7',2400);
    cue('05   /   确认将 RX 从 PA10 移到 PB7，原始输入保留。');
    await click('#cubeApply');
    await show('#cubeResult','副本已生成',2800);
    cue('06   /   重新读取副本，比对 SHA-256，再检查两个引脚。');
    await click('#cubeVerify');
    await show('#cubeResult','矩阵匹配 2 个引脚',3400);
    cue('仅验证配置。实际接线、固件和上电仍需核实。');
    assert.match(await el('#cubeText').inputValue(),/PA10.Signal/);
    await pause(3500);
    await page.close();
  } finally { await browser.close(); }
  const stamp = ms => new Date(ms).toISOString().slice(11,23).replace('.',',');
  const srt = cues.map(([ms,title],i) => [i+1,stamp(i?ms:0)+' --> '+stamp(cues[i+1]?.[0] ?? ms+3300),title,''].join('\n')).join('\n');
  fs.writeFileSync(path.join(dir,'pins.srt'),srt);
  execFileSync(process.env.FFMPEG || 'ffmpeg',['-v','error','-i',await video.path(),'-vf',
    "pad=1280:800:0:0:0x0b1c32,subtitles=pins.srt:force_style='FontName=Microsoft YaHei,FontSize=10,MarginV=8,Outline=0,Shadow=0,PrimaryColour=&H00F6F9FF'",
    '-an','-c:v','libx264','-crf','16','-pix_fmt','yuv420p','-movflags','+faststart','pins.mp4'],{cwd:dir});
  console.log('PASS',dir);
}
capture().catch(error=>{console.error(error);process.exitCode=1});
