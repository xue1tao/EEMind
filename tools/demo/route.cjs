// Record the actual loopback workbench. Hide the local output path before opening the export dialog.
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
    const viewport = {width:1280,height:848};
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
    cue('EEMind   /   换了主控，旧四芯线束还能用吗？');
    await page.goto(url.origin);
    await el('#content:not([hidden])').waitFor();
    await page.evaluate(()=>{
      const dot=document.createElement('div');
      dot.style.cssText='position:fixed;pointer-events:none;width:22px;height:22px;border:3px solid #006ad9;background:#278bff44;border-radius:50%;z-index:10000;transform:translate(-50%,-50%)';
      document.body.append(dot);
      document.addEventListener('mousemove',e=>{dot.style.left=e.clientX+'px';dot.style.top=e.clientY+'px'});
    });
    assert.equal(await el('#rows .badge.error').count(),2);
    assert.equal(await el('.padlock.closed').count(),2);
    await page.addStyleTag({content:'.path{display:none!important}'});
    await pause(3500);
    cue('01   /   离线示例中，第 2 针两端都是 RX，第 3 针两端都是 TX。');
    await show('#rows','UART-02',3100);
    await click('#rows tr:has-text("UART-02")');
    await pause(1600);
    cue('02   /   锁住地线和电源，求解改动最少的接法。');
    await click('#solve');
    await show('#outcome.ok','改动 2 条',3000);
    assert.equal(await el('#rows .no_conflict').count(),4);
    cue('03   /   点原接点，主控第 2 针原来接到通信板第 2 针。');
    await click('[data-route-index="1"][data-side="old"]');
    await show('#outcome','当前显示原始接线',3000);
    cue('04   /   点建议接点，通信板第 2、3 针互换。四组复验通过。');
    await click('[data-route-index="1"][data-side="new"]');
    await show('#outcome','方案复验未见冲突',3300);
    cue('05   /   回到旧线束。假如第 2 针也不能移动呢？');
    await click('[data-view="old"]');
    await click('[data-lock="1"]');
    await pause(2550);
    await click('#solve');
    cue('06   /   两个 RX 被锁在一起。约束无解，不生成新接线表。');
    await show('#outcome.bad','UART RX',3800);
    cue('07   /   假设已确认允许改线，只解除这一对锁定。');
    await click('[data-release="0"]');
    await show('#modal','确认解除锁定',3200);
    await click('#confirm');
    cue('08   /   重新求解后，电源和地线仍锁定。');
    await show('#outcome.ok','撤销本次约束调整',2800);
    assert.equal(await el('.padlock.closed').count(),2);
    cue('09   /   下载本轮约束。原清单、网表和约束一起导入，就能重放。');
    await click('#exports');
    await show('.replayConfig','锁定 2 对',1800);
    const pending=page.waitForEvent('download');
    await click('#saveConstraints');
    const saved=JSON.parse(fs.readFileSync(await (await pending).path(),'utf8'));
    assert.deepEqual(saved.locked.map(w=>w[0][2]),['1','4']);
    await pause(2100);
    await click('#close');
    cue('10   /   撤销本次调整，恢复无解现场。原工程未修改。');
    await click('#undoLockTrial');
    await show('#outcome.bad','UART RX',2800);
    cue('本次使用脱敏网表和示例声明。装配前仍需核对实物针号、电平与额定值。');
    await pause(5800);
    await page.close();
  } finally { await browser.close(); }
  const stamp = ms => new Date(ms).toISOString().slice(11,23).replace('.',',');
  const srt = cues.map(([ms,title],i) => [i+1,stamp(i?ms:0)+' --> '+stamp(cues[i+1]?.[0] ?? ms+5650),title,''].join('\n')).join('\n');
  fs.writeFileSync(path.join(dir,'route.srt'),srt);
  execFileSync(process.env.FFMPEG || 'ffmpeg',['-v','error','-i',await video.path(),'-vf',
    "pad=1280:928:0:0:0x0b1c32,subtitles=route.srt:force_style='FontName=Microsoft YaHei,FontSize=9,MarginV=8,Outline=0,Shadow=0,PrimaryColour=&H00F6F9FF'",
    '-an','-c:v','libx264','-crf','16','-pix_fmt','yuv420p','-movflags','+faststart','route.mp4'],{cwd:dir});
  console.log('PASS',dir);
}
capture().catch(error=>{console.error(error);process.exitCode=1});
