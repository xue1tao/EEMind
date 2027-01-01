import {diagram, scopes, allPorts, key, esc, label, rowPins, portId, wireKey} from './diagram.js';
import {compareView, comparisonDialog} from './compare.js';
import {evidence} from './evidence.js';
import {openImport} from './importer.js';
import {openWizard, download} from './wizard.js';
import {openElectrical} from './electrical.js';
import {createHarnessEditor} from './harness.js';
import {renderFaces} from './layout.js';
import {openEngineering} from './engineering.js';
import {openIntelligence} from './intelligence.js';

const $ = id => document.getElementById(id);
const paths = {
  compare:'M3 5h15l-3-3m3 3-3 3M21 19H6l3-3m-3 3 3 3M3 10v4m18-4v4',
  menu:'M3 6h18M3 12h18M3 18h18', close:'M5 5l14 14M5 19L19 5', minus:'M5 12h14', plus:'M5 12h14M12 5v14',
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 4 2.8Q12 12 12 14m0 3v.1',
  folder:'M3 20V5h7l2 3h9v3M3 20l3-9h16l-3 9z',
  search:'M17 10A7 7 0 1 1 3 10a7 7 0 1 1 14 0zm-2 5 6 6',
  database:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0m0 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
  chevron:'M9 6l6 6-6 6',down:'M6 9l6 6 6-6',scan:'M3 8V4h5m8 0h5v4m0 8v4h-5M8 20H3v-4m4-4 3 3 7-7',
  route:'M8 5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0m13 14a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0M8 5h9a3.5 3.5 0 0 1 0 7H7a3.5 3.5 0 0 0 0 7h9',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  nodes:'M8 3h8v6H8zM3 16h7v5H3zm11 0h7v5h-7zm-2-7v4m-6 3v-3h12v3',
  settings:'M3 6h4m5 0h9M3 12h10m5 0h3M3 18h4m5 0h9M7 4h5v4H7zm6 6h5v4h-5zm-6 6h5v4H7z',
  expand:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',list:'M9 5h12M9 12h12M9 19h12M3 5h1m-1 7h1m-1 7h1',
  external:'M14 4h6v6m0-6L10 14m0-10H4v16h16v-6',
  board:'M5 5h14v14H5zM9 9h6v6H9zm0-7v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  pin:'M5 4h14v7H5zm3 7v9m4-9v9m4-9v9',
  lock:'M5 10h14v11H5zm3 0V7a4 4 0 1 1 8 0v3m-4 4v3',
  locate:'M19.5 12a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M12 1v5m0 12v5M1 12h5m12 0h5',
  bolt:'M14 2 4 14h7l-1 8 10-12h-7z',
  cable:'M4 6h5v4H4zm11 8h5v4h-5zM9 8h3a3 3 0 0 1 3 3v5',
  blueprint:'M4 4h16v16H4zM8 8h8M8 12h5M8 16h8M15 12h1',
  layers:'M12 3 3 8l9 5 9-5-9-5zM3 13l9 5 9-5M3 18l9 5 9-5',
  spark:'M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z',
  sun:'M12 4v2m0 12v2M4 12h2m12 0h2M6.3 6.3l1.4 1.4m8.6 8.6 1.4 1.4M17.7 6.3l-1.4 1.4M7.7 16.3l-1.4 1.4M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  moon:'M20 14.5A8.5 8.5 0 1 1 9.5 4a6.7 6.7 0 0 0 10.5 10.5z',
  check:'M5 12l5 5L20 6', error:'M12 7v6m0 4v.1M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
  monitor:'M3 4h18v13H3zm5 17h8m-4-4v4',file:'M5 3h9l5 5v13H5zM14 3v5h5M9 12h6M9 16h4'
};
const icon = name => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name]}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
document.querySelectorAll('[data-icon]').forEach(n=>n.insertAdjacentHTML('afterbegin', icon(n.dataset.icon)));
function applyTheme(mode) {
  const dark = mode === 'dark';
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  const btn = $('themeToggle');
  if (btn) {
    btn.innerHTML = `${icon(dark ? 'sun' : 'moon')}<span>${dark ? '浅色' : '深色'}</span>`;
    btn.setAttribute('aria-pressed', String(dark));
  }
  try { localStorage.setItem('eemind-theme', dark ? 'dark' : 'light'); } catch {}
}
applyTheme((() => { try { return localStorage.getItem('eemind-theme') === 'dark' ? 'dark' : 'light'; } catch { return 'light'; } })());
$('themeToggle').onclick = () => applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
const statusText={error:'冲突', unknown:'待确认', no_conflict:'未见冲突'};
let cases=[], current, original, solution, after=false, filter='all', focus=-1, pair=0, locks=new Set();
let zoom=1, constraints=null, timer, working=false, views={};
const pairLocks = new Map();
const narrow = matchMedia('(max-width:710px)');
narrow.onchange = () => { if(original) draw(); };
const active=()=>after?solution:original;
let designer;
const graph=()=>designer?.isActive()?designer.graph():active().graph;
const ports=()=>scopes(graph())[pair];
const url=(data,file)=>`/files/${data.id}/${file}`;
const say=text=>{
  $('toast').textContent=text;
  $('toast').hidden=false;
  clearTimeout(timer);
  timer=setTimeout(()=>$('toast').hidden=true,3200);
};
function error(text) {
  $('notice').innerHTML=`${icon('error')}<span>${esc(text)}</span><button class="icon" aria-label="关闭提示">${icon('close')}</button>`;
  $('notice').hidden=false;
  $('notice').querySelector('button').onclick=()=>$('notice').hidden=true;
  $('notice').scrollIntoView({block:'nearest'});
}
async function task(message, run) {
  if (working) return;
  working=true;
  $('notice').hidden=true;
  $('progress').textContent=message;
  $('busy').hidden=false;
  document.querySelector('.shell').inert=true;
  try { await run(); }
  catch(e) { error(e.message); }
  finally {
    $('busy').hidden=true;
    working=false;
    document.querySelector('.shell').inert=false;
  }
}
async function api(action, data) {
  const options=data ? {method:'POST', headers:{'Content-Type':'application/json',
    'X-EEMind':document.querySelector('meta[name=eemind]').content}, body:JSON.stringify(data)} : {};
  let res;
  try { res=await fetch('/api/'+action,options); }
  catch { $('connection').classList.add('offline'); throw new Error('无法连接本地服务，请检查 EEMind 是否仍在运行。'); }
  $('connection').classList.remove('offline');
  const value=await res.json();
  if (!res.ok) throw new Error(value.error || '任务失败');
  return value;
}
function dialog(title,html,action,submit) {
  $('modalTitle').textContent=title;
  $('body').innerHTML=html+'<p id="formError" role="alert" hidden></p>';
  $('buttons').innerHTML=action?`<button id="cancel">取消</button><button id="confirm" class="primary">${esc(action)}</button>`:'';
  if(action) {
    $('cancel').onclick=close;
    $('confirm').onclick=async()=>{
      $('confirm').disabled=true;
      try {await submit();}
      catch(e) {$('formError').hidden=false;$('formError').textContent=e.message;
        $('formError').scrollIntoView({block:'center'});}
      finally {if($('confirm')) $('confirm').disabled=false;}
    };
  }
  if(!$('modal').open) $('modal').showModal();
}
function close() {$('modal').close();}
$('close').onclick=close;
$('hamburger').onclick=()=>document.body.classList.toggle('menu');
$('shade').onclick=()=>document.body.classList.remove('menu');
function nav() {
  const query=$('search').value.toLowerCase().trim();
  let tag='';
  $('cases').innerHTML=cases.map((item,i)=>{
    if(![item.name,item.tag,item.id,...item.projects].join(' ').toLowerCase().replace('²','2').includes(query.replace('²','2'))) return '';
    const heading=item.tag!==tag?`<h3 data-tag="${esc(item.tag)}">${esc(item.tag)}</h3>`:'';
    tag=item.tag;
    return `${heading}<button data-case="${i}" class="${current===item?'active':''}" aria-current="${current===item}">
      ${icon(item.custom?'file':tag==='电源'?'bolt':tag==='系统'?'nodes':'board')}<span>${esc(item.name)}</span></button>`;
  }).join('') || '<p class="hint">没有匹配的工程</p>';
}
$('search').oninput=nav;
$('cases').onclick=e=>{
  const b=e.target.closest('button[data-case]');
  if (b) select(cases[+b.dataset.case]);
};
function select(item, source=item.source || 'offline') {
  if (designer?.isActive() && !designer.close()) return;
  document.body.classList.remove('menu');
  if(source==='eda') {
    dialog('从嘉立创客户端读取',`<p>请确认以下本地工程与清单一致。工作台将通过 lceda-pro 只读采集，每个工程只打开一次。</p>
      <ul>${[...new Set(item.projects)].map(n=>`<li><code>${esc(n)}</code></li>`).join('')}</ul>
      <p>读取网表、焊盘和原理图 DRC，不保存设计。客户端打开工程时可能更新 .eprj3 文件。仅关闭本次创建的会话，请保持终端运行。</p>`,'确认读取',()=>{ close(); return review(item,source); });
  } else review(item,source);
}
function review(item, source, prepared=null, preparedMeta=null) {
  return task(source==='eda'?'正在采集嘉立创工程，请保持客户端运行…':'正在审查跨板连接…',async()=>{
    const data=item.custom ? {system:item.system, snapshots:source==='offline'?item.snapshots:undefined} : {case:item.id};
    const chosen=item===current && source===original.source?constraints:item.constraints;
    const value=prepared || await api('review',{...data,source,confirmed:source==='eda'?item.projects:undefined,
      constraints:chosen??undefined});
    if(item.custom && !cases.includes(item)) {cases.unshift(item);$('search').value='';}
    item.source=source;
    const same = item===current && source===original.source &&
      key(value.graph.wires)===key(original.graph.wires) &&
      key(value.power_locks)===key(original.power_locks);
    if(prepared){
      // Keep valid manual locks on wires that remain present, and protect newly added power rails.
      const prevLocks = new Set([...pairLocks.values()].flatMap(set=>[...set]));
      const oldPower = new Set(original.power_locks.map(key));
      const newPower = new Set(value.power_locks.map(key));
      const addedPower = new Set([...newPower].filter(k=>!oldPower.has(k)));
      const nextMap = new Map();
      for(const p of scopes(value.graph)){
        const hadPair = pairLocks.has(p.id);
        const kept = new Set();
        for(const [a,b] of p.wires){
          const k1 = key([a,b]), k2 = key([b,a]);
          if(hadPair){
            if(prevLocks.has(k1) || prevLocks.has(k2) || addedPower.has(k1) || addedPower.has(k2)) kept.add(k1);
          } else if(newPower.has(k1) || newPower.has(k2)) {
            kept.add(k1);
          }
        }
        nextMap.set(p.id, kept);
      }
      pairLocks.clear();
      for(const [id, set] of nextMap) pairLocks.set(id, set);
    }else if(!same)pairLocks.clear();
    const wiresChanged = !original || key(value.graph.wires)!==key(original.graph.wires);
    original=value;
    current=item;
    views={...(value.graph.harness?.views || {})};
    if(preparedMeta?.chosenPair){
      const idx = scopes(value.graph).findIndex(p=>{
        const id = [portId(p.left[0]), portId(p.right[0])].sort().join('|');
        return id === preparedMeta.chosenPair;
      });
      pair = idx >= 0 ? idx : 0;
    } else if(!prepared) pair=0;
    zoom=1; solution=null; after=false; filter='all'; focus=-1;
    if ((preparedMeta?.kind === 'harness' && wiresChanged) || (prepared && constraints && JSON.parse(constraints).replay)) {
      if (constraints) say('工程已变化，副本已切回图上锁定。请重新核对求解约束。');
      constraints = null;
      item.constraints = null;
    }
    else if (!same) constraints=chosen || null;
    resetLocks();
    $('empty').hidden=true;
    $('comparison').hidden=true;
    $('comparison').replaceChildren();
    $('engineering').hidden=true;
    $('engineering').replaceChildren();
    $('intelligence').hidden=true;
    $('intelligence').replaceChildren();
    $('content').hidden=false;
    nav(); render();
    window.scrollTo(0,0);
  });
}
function resetLocks() {
  locks=new Set();
  if(!ports())return;
  if(pairLocks.has(ports().id)){
    locks=pairLocks.get(ports().id);
    return;
  }
  pairLocks.set(ports().id,locks);
  const fixed=new Set(original.power_locks.map(key));
  for (const wire of ports().wires) {
    if(fixed.has(key(wire)) || fixed.has(key([wire[1],wire[0]])))locks.add(key(wire));
  }
}
$('review').onclick=()=>select(current);
$('source').onclick=()=>{
  if(!current)return;
  dialog('选择数据来源',`<p>切换来源后会重新审查当前清单。</p>
    <button id="local" class="option" ${current.custom&&!current.snapshots?'disabled':''}>${icon('database')}离线网表快照</button>
    <button id="live" class="option">${icon('monitor')}嘉立创 EDA 专业版客户端</button>
    <p class="hint">客户端模式按清单中的工程名读取本机网表和焊盘。没有快照时，请重新导入带快照的清单。</p>`);
  $('local').onclick=()=>{close();select(current,'offline');};
  $('live').onclick=()=>{close();select(current,'eda');};
};
async function readFile(id,required=true) {
  const file=$(id).files[0];
  if(!file && !required)return null;
  if(!file)throw new Error('请选择所需的 JSON 文件');
  if(file.size>12*1024*1024)throw new Error('单个文件不能超过 12 MiB');
  return (await file.text()).replace(/^\uFEFF/,'');
}
function wizard(item) {
  document.body.classList.remove('menu');
  openWizard({api,dialog,close,readFile,select,icon},item);
}
$('wizard').onclick=()=>wizard();
$('editHarness').onclick=()=>wizard(current);
$('open').onclick=()=>{
  document.body.classList.remove('menu');
  openImport({api,dialog,close,readFile,select,example:current?.id||'upgrade'});
};
function draw() {
  $('outcome').querySelector('[aria-current]')?.removeAttribute('aria-current');
  $('canvas').style.width=zoom*100+'%';
  renderFaces({graph:graph(), scope:designer?.isActive()?null:ports(), designer, views,
    dialog, close, flipView, editProperties, after});
  if (designer?.isActive()) {
    $('canvas').innerHTML=diagram(graph(), null, locks, -1, false, narrow.matches, {
      views: designer.views(),
      wireSpecs: designer.specs(),
      design: designer.designProps()
    });
    $('fit').textContent=Math.round(zoom*100)+'%';
    $('locks').innerHTML=icon('cable')+'可视化线束设计 · 点击或拖拽空闲针脚连线，物理针号不变';
    return;
  }
  let shown = locks;
  if (after || constraints) {
    const cfg = after ? solution.solution.constraints : JSON.parse(constraints);
    const fixed = Array.isArray(cfg?.locked) ? cfg.locked : [];
    shown = new Set((ports()?.wires||[]).filter(w=>fixed.some(pair=>
      key(w)===key(pair) || key([w[1],w[0]])===key(pair))).map(key));
  }
  $('canvas').innerHTML=diagram(graph(), ports(), shown, focus, after || !!constraints, narrow.matches, {views});
  $('fit').textContent=Math.round(zoom*100)+'%';
  $('locks').innerHTML=icon('lock')+(constraints?'使用自定义约束':`${shown.size} 对锁定${after?'':'　点击锁图标调整'}`);
}
function flipView(port) {
  views[port] = views[port] === 'rear' ? 'front' : 'rear';
  const rear = views[port] === 'rear';
  draw();
  say(`已切换 ${port} 为${rear ? '背视（进线面）' : '正视（插接面）'} · 物理针号与接线不变`);
}
function startDesign() {
  if (!original) return;
  if (after) { say('请切换到原始接线，再进入线束设计。'); return; }
  if (designer.isActive()) { designer.close(); return; }
  if (designer.open({id: original.id, graph: original.graph, initialPair: ports(), externalViews: views})) {
    render();
  }
}
async function openAssembly() {
  if (!active()) return;
  if (!graph().wires.length) {
    say('清单中没有跨板导线，请先连线后再生成装配图。');
    return;
  }
  await task('正在生成线束装配图与裁线表…', async () => {
    const res = await api('assembly', {id: active().id, views});
    const st = res.summary.status;
    const banner = st === 'error'
      ? `<div class="asmStatus error"><strong>存在审查冲突（${res.summary.errors} 项）· 禁止按此图直接装配</strong>装配图已标红警示，仅用于定位与排错。</div>`
      : st === 'unknown'
      ? `<div class="asmStatus unknown"><strong>审查待确认（${res.summary.unknown} 项）· 信息不足</strong>装配前请补全端子电气声明并核对实物朝向。</div>`
      : `<div class="asmStatus ok"><strong>已实现规则未见冲突（${res.summary.no_conflict} 项已核对）</strong>仅覆盖已声明参数，实际压接与上电前请核对实物朝向和额定值。</div>`;
    dialog('线束装配图', `${banner}
      <div class="path">${esc(res.directory)}</div>
      <a class="export" target="_blank" rel="noopener" href="${url(res, 'assembly.html')}">
        ${icon('blueprint')}打开可打印线束装配图 <code>assembly.html</code><span class="grow"></span>${icon('external')}</a>
      <a class="export" target="_blank" rel="noopener" href="${url(res, 'harness.csv')}">
        ${icon('file')}下载逐根裁线与接线表 <code>harness.csv</code><span class="grow"></span>${icon('download')}</a>
      <p class="hint">装配图已按当前各连接器的观察方向（正视/背视）生成；线色、线径与备注不作为电气额定值依据。</p>`);
  });
}
function renderHealth() {
  const data = graph();
  const wireCount = designer?.designProps()?.wires.length ?? data.wires.length;
  const hasMates=(designer?.designProps()?.mates || data.harness?.mates || []).length;
  $('meta').innerHTML=`${icon('board')}${data.boards.length} 块板卡 <i></i>${icon('pin')}${data.pins.length} 个针脚 <i></i>${icon('route')}${wireCount} ${hasMates?'条连接':'根导线'}`;
  if (designer?.isPending()) {
    $('healthStrip').textContent = '草稿尚未通过复查';
    return;
  }
  const rev = data.review || [];
  const errN = rev.filter(r => r.status === 'error').length;
  const unkN = rev.filter(r => r.status === 'unknown').length;
  const okN = rev.filter(r => r.status === 'no_conflict').length;
  const chips = [];
  if (errN) chips.push(`<button type="button" class="healthChip error" data-health="error">冲突 ${errN}</button>`);
  if (unkN) chips.push(`<button type="button" class="healthChip unknown" data-health="unknown">待确认 ${unkN}</button>`);
  if (!errN && !unkN && okN) chips.push(`<button type="button" class="healthChip" data-health="no_conflict">整图已核对 · ${okN} 项未见冲突</button>`);
  else if (okN) chips.push(`<button type="button" class="healthChip" data-health="no_conflict">未见冲突 ${okN}</button>`);
  $('healthStrip').innerHTML = chips.join('');
}
$('healthStrip').onclick = e => {
  const c = e.target.closest('[data-health]');
  if (!c) return;
  filter = c.dataset.health; focus = -1; rows(); draw();
  document.querySelector('.results')?.scrollIntoView({block: 'nearest', behavior: 'smooth'});
};
designer = createHarnessEditor({
  api, icon, say,
  onRedraw: () => { draw(); rows(); renderHealth(); },
  onSave: (saved, chosenPair) => {
    const baseName = current.baseName || current.name;
    const copy = 1 + cases.filter(c => c.baseName === baseName).length;
    const item = {
      custom: true,
      system: saved.system,
      snapshots: saved.snapshots,
      source: 'offline',
      projects: current.projects,
      tag: '线束副本',
      constraints,
      wizard: current.wizard,
      baseName,
      name: baseName + ' · 线束副本 ' + copy
    };
    return review(item, 'offline', saved, {kind: 'harness', chosenPair});
  },
  onExit: () => render()
});
$('designMode').onclick = startDesign;
window.addEventListener('beforeunload', e => {
  if (designer.isDirty()) {
    e.preventDefault();
    e.returnValue = true;
  }
});
$('assemblyBtn').onclick = openAssembly;
$('engineeringBtn').onclick = () => {
  if (!active()) return;
  openEngineering({
    api, icon, say, active, current,
    onClose: () => render(),
    onSaved: saved => {
      const baseName = current.baseName || current.name;
      const copy = 1 + cases.filter(c => c.baseName === baseName).length;
      const item = {
        custom: true,
        system: saved.system,
        snapshots: saved.snapshots,
        source: 'offline',
        projects: current.projects,
        tag: '线束副本',
        constraints,
        wizard: current.wizard,
        baseName,
        name: baseName + ' · 工程副本 ' + copy
      };
      return review(item, 'offline', saved, {kind: 'harness'});
    }
  });
};
$('intelligenceBtn').onclick = () => {
  if (!active()) return;
  openIntelligence({
    api, icon, say, active, getCurrent: () => current,
    onClose: () => render(),
    onSaved: async (saved, suffix = 'P8 副本') => {
      const baseName = current.baseName || current.name;
      const copy = 1 + cases.filter(c => c.baseName === baseName).length;
      const item = {
        custom: true,
        system: saved.system,
        snapshots: saved.snapshots,
        source: 'offline',
        projects: current.projects,
        tag: 'P8 副本',
        constraints,
        wizard: current.wizard,
        baseName,
        name: `${baseName} · ${suffix} ${copy}`
      };
      await review(item, 'offline', saved, {kind: 'harness'});
      $('content').hidden = true;
      $('intelligence').hidden = false;
    },
    onUndo: async undone => {
      const baseName = current.baseName || current.name;
      const copy = 1 + cases.filter(c => c.baseName === baseName).length;
      const item = {
        custom: true,
        system: undone.system,
        snapshots: undone.snapshots,
        source: 'offline',
        projects: current.projects,
        tag: 'P8 撤销副本',
        constraints,
        wizard: current.wizard,
        baseName,
        name: `${baseName} · 撤销恢复 ${copy}`
      };
      await review(item, 'offline', undone, {kind: 'harness'});
      $('content').hidden = true;
      $('intelligence').hidden = false;
    }
  });
};
function dirty() {
  solution=null; after=false; focus=-1; filter='all';
  render();
}
function toggle(node) {
  if(constraints){say('已使用自定义约束，请在求解约束中切换到图上设置。');return;}
  const k=key(ports().wires[+node.dataset.lock]);
  if(locks.has(k)) locks.delete(k);
  else locks.add(k);
  dirty();
}
function editProperties(endpoint) {
  if(after){say('请切换到原始接线，再修改端子声明并重新求解。');return;}
  openElectrical({api,dialog,close,icon,graph:original.graph,id:original.id,endpoint,
    apply:value=>{
      const baseName=current.baseName||current.name;
      const copy=1+cases.filter(c=>c.baseName===baseName).length;
      const item={custom:true,system:value.system,snapshots:value.snapshots,source:'offline',
        projects:current.projects,tag:'电气副本',wizard:current.wizard,constraints,
        baseName,name:baseName+' · 电气副本 '+copy};
      return review(item,'offline',value);
    }});
}
$('properties').onclick=()=>editProperties(ports()?.left[0]);
$('canvas').onclick=e=>{
  if (e.target.closest('#startDesign')) return startDesign();
  if (designer?.isActive()) {
    designer.handleCanvasClick(e);
    return;
  }
  const flip=e.target.closest('[data-flip-port]');
  if(flip) return flipView(flip.dataset.flipPort);
  const pin=e.target.closest('[data-pin]');
  if(pin)return editProperties(JSON.parse(pin.dataset.pin));
  const lock=e.target.closest('[data-lock]');
  if(lock) return toggle(lock);
  const wire=e.target.closest('[data-row]');
  if(wire) {
    focus=+wire.dataset.row; filter='all'; draw(); rows();
    document.querySelector('tr.chosen')?.scrollIntoView({block:'nearest',behavior:'smooth'});
  }
};
$('canvas').onpointerdown=e=>designer?.handlePointerDown(e);
window.addEventListener('pointermove',e=>designer?.handlePointerMove(e));
window.addEventListener('pointerup',e=>designer?.handlePointerUp(e));
$('canvas').onkeydown=e=>{
  if (designer?.isActive()) {
    if (['Enter',' '].includes(e.key)) {
      const target = e.target.closest('[data-design-pin],[data-design-wire],[data-flip-port]');
      if (target) { e.preventDefault(); designer.handleCanvasClick({target}); }
    }
    return;
  }
  const flip=e.target.closest('[data-flip-port]');
  if(flip&&['Enter',' '].includes(e.key)){e.preventDefault();return flipView(flip.dataset.flipPort);}
  const pin=e.target.closest('[data-pin]');
  if(pin&&['Enter',' '].includes(e.key)){e.preventDefault();return editProperties(JSON.parse(pin.dataset.pin));}
  const lock=e.target.closest('[data-lock]');
  if(lock&&['Enter',' '].includes(e.key)) {e.preventDefault();toggle(lock);}
};
function resize(n) {zoom=Math.min(2,Math.max(.65,n));draw();}
$('fit').onclick=()=>resize(1);
$('minus').onclick=()=>resize(zoom-.15);
$('plus').onclick=()=>resize(zoom+.15);
$('drawing').addEventListener('wheel', e => {
  if (!e.ctrlKey || !original) return;
  e.preventDefault();
  resize(zoom + (e.deltaY < 0 ? .12 : -.12));
}, {passive: false});
$('expand').onclick=()=>{
  const full=document.querySelector('.circuit').classList.toggle('expanded');
  $('expand').setAttribute('aria-label',full?'收起拓扑':'展开拓扑');
};
document.addEventListener('keydown',e=>{
  if(designer?.handleKeyDown(e)) return;
  if(e.key==='Escape'&&!$('modal').open){
    document.querySelector('.circuit').classList.remove('expanded');
    $('expand').setAttribute('aria-label','展开拓扑');
    document.body.classList.remove('menu');
  }
});
function scopeFields() {
  if(constraints)return constraints;
  const p=ports();
  if(!p)throw new Error('没有可选的导线，请先通过求解约束导入端子范围。');
  return {left:p.left,right:p.right,locked:p.wires.filter(w=>locks.has(key(w)))};
}
$('scope').onclick=()=>{
  const p=ports();
  dialog('求解约束',`<p>在当前连接器之间寻找改动最少的配对。范围外的导线保留，并一起复验。</p>
    <label>范围与锁定<select id="lockMode">
    <option value="visual" ${!p?'disabled':''}>图上设置 · 当前连接器对</option>
    <option value="file" ${constraints||!p?'selected':''}>自定义约束 · JSON</option></select></label>
    <div id="lockView">${p?.wires.map((w,i)=>`<label class="check"><input type="checkbox" data-idx="${i}" ${locks.has(key(w))?'checked':''}>${esc(w.map(label).join('　↔　'))}</label>`).join('')||''}
    <small>只要任一端声明为电源或地线就默认锁定，即使原接线存在冲突。取消勾选才允许改接。</small></div>
    <div id="fileView"><label>选择约束文件<input type="file" id="lockFile" accept=".json"></label>
    <label>约束内容<textarea rows="7" id="jsonText" spellcheck="false">${esc(constraints||(p?JSON.stringify(scopeFields(),null,2):''))}</textarea></label>
    <small>使用 left、right 和 locked 声明端子范围和必选配对。适用于空线束与部分接线。</small></div>`,'保存约束',async()=>{
      if($('lockMode').value==='file'){
        const raw=$('jsonText').value;
        await api('preflight',{id:original.id,constraints:raw});
        constraints=raw;
      } else {
        constraints=null;
        locks=new Set([...document.querySelectorAll('[data-idx]:checked')].map(c=>key(p.wires[+c.dataset.idx])));
        pairLocks.set(p.id,locks);
      }
      close(); dirty();
    });
  $('lockMode').onchange=()=>{
    $('lockView').hidden=$('lockMode').value!=='visual';
    $('fileView').hidden=!$('lockView').hidden;
  };
  $('lockMode').onchange();
  $('lockFile').onchange=async()=>{try{$('jsonText').value=await readFile('lockFile');}catch(e){say(e.message);}};
};
$('solve').onclick=()=>task('正在求解并重新审查完整拓扑…',async()=>{
  presentSolution(await api('solve',{id:original.id,constraints:scopeFields()}));
});
function presentSolution(result){
  solution=result; after=result.solution.status==='solved';
  if(after) {
    const chosen=result.solution.mapping[0];
    const index=scopes(graph()).findIndex(s=>s.wires.some(w=>key(w)===key([chosen.left,chosen.right])));
    if(index>=0)pair=index;
  }
  focus=-1; filter='all'; render();
}
function routeSummary(s) {
  const changes=[], retained=[];
  const endpoint=(ep,i,side)=>ep
    ? `<button class="routeEnd" data-route-index="${i}" data-side="${side}"
         aria-label="定位${side==='old'?'原接点':'建议接点'} ${esc(label(ep))}">${esc(label(ep))}</button>`
    : '<span>未接线</span>';
  s.mapping.forEach((row,i)=>{
    const keep=row.action==='keep';
    const action={keep:'保留',move:'改接',add:'新增'}[row.action];
    const tag=row.locked ? '锁定 · '+action : action;
    (keep?retained:changes).push(`<div class="routeLine">
      <span class="routeTag">${tag}</span>
      <span><b>${esc(label(row.left))}</b><small>${esc(row.signals.join(' ↔ '))}</small></span>
      ${endpoint(row.previous,i,'old')}<span aria-hidden="true">→</span>${endpoint(row.right,i,'new')}
    </div>`);
  });
  return `<section id="routeSummary" aria-label="逐针改线对照">
    <div class="routeCaption"><b>逐针改线</b> 原接点 → 建议接点 · 点击接点定位导线</div>
    ${changes.join('')}
    ${retained.length?`<details><summary>保留 ${retained.length} 条，其中锁定 ${s.mapping.filter(r=>r.locked && r.action==='keep').length} 条</summary>${retained.join('')}</details>`:''}
  </section>`;
}
function outcome() {
  const box=$('outcome');
  box.hidden=!solution || designer.isActive();
  if(!solution) return;
  const s=solution.solution;
  const ok=s.status==='solved';
  box.className=ok?'ok':'bad';
  const reason = [s.reason,...Object.entries(s.issues||{}).map(x=>x.join(' '))].filter(Boolean).join(' · ');
  box.innerHTML=ok?`${icon('check')}<b>求解完成</b><span>改动 ${s.changed} 条 · 新增 ${s.added} 条 · ${after?'方案复验未见冲突':'当前显示原始接线'}</span>
    <div class="grow"></div><div class="switch"><button data-view="old" class="${after?'':'active'}">原始接线</button>
    <button data-view="new" class="${after?'active':''}">求解后</button></div>`:
    `${icon('error')}<b>${s.status==='unknown'?'需确认':'约束无解'}</b><span>${esc(reason)}</span>`;
  box.insertAdjacentHTML('beforeend',`<a target="_blank" rel="noopener" href="${url(solution,'solution.html')}">求解报告 ${icon('external')}</a>`);
  if(current.expected){
    const same=current.expected===solution.outcome;
    box.insertAdjacentHTML('beforeend',`<div id="replayCheck" class="${same?'same':'different'}" role="status">${same?
      '离线复算 · 结果与导出时一致':'离线复算 · 结果已变化，请核对锁定、输入和程序版本'}</div>`);
  }
  if(ok)box.insertAdjacentHTML('beforeend',routeSummary(s));
  if(s.ambiguity)box.insertAdjacentHTML('beforeend',
    `<div class="lockActions"><b>核实 ${esc(label(s.ambiguity.endpoint))} 的实际去向后选择。这里只展示两个示例。</b>
    ${s.ambiguity.options.map((ep,i)=>`<button data-bind="${i}">锁定到 ${esc(label(ep))}</button>`).join('')}</div>`);
  if(s.lock_conflicts)box.insertAdjacentHTML('beforeend',
    `<div class="lockActions"><b>请核实 ${s.lock_conflicts.length} 对冲突锁定。仅在允许改线时解除。</b>
    ${s.lock_conflicts.map((row,i)=>`<button data-release="${i}">复核 ${esc(label(row.left))} ↔ ${esc(label(row.right))}</button>`).join('')}</div>`);
  if(solution.previousRun)box.insertAdjacentHTML('beforeend','<button id="undoLockTrial">撤销本次约束调整</button>');
  if(s.shortage)box.insertAdjacentHTML('beforeend',
    '<b>请检查上述端点的信号角色和锁定范围。求解报告列出了各针脚的候选对端。</b>');
}
$('outcome').onclick=e=>{
  if(e.target.closest('#undoLockTrial')){
    const prev=solution.previousRun;
    constraints=prev.constraints; pair=prev.pair; after=false;
    resetLocks();
    presentSolution(prev.result);
    return;
  }
  const change=e.target.closest('[data-bind],[data-release]');
  if(change){
    const run=solution, s=run.solution, adding=change.hasAttribute('data-bind');
    const conflict=adding?null:s.lock_conflicts[Number(change.dataset.release)];
    const wire=adding?[s.ambiguity.endpoint,s.ambiguity.options[Number(change.dataset.bind)]]:[conflict.left,conflict.right];
    const fixed=s.constraints.locked||[];
    const locked=adding?[...fixed,wire]:fixed.filter(w=>key(w)!==key(wire));
    const cfg={...s.constraints,locked};
    const title=adding?'确认新增锁定':'确认解除锁定';
    dialog(title,`<h3>${esc(wire.map(label).join(' ↔ '))}</h3>
      <p>锁定数量 ${fixed.length} → ${locked.length} 对。其余约束保持不变。</p>
      <p>请先核实实物针号和用途。本次只调整当前会话的求解约束，重新审查整图，原工程不变。</p>`,
      adding?'锁定并重新求解':'解除并重新求解',async()=>{
        if(solution!==run)throw new Error('求解结果已更新，请重新核实');
        const sid=original.id, submit=$('confirm');
        const result=await api('solve',{id:sid,constraints:cfg});
        if(solution!==run||original.id!==sid||!$('modal').open||submit!==$('confirm'))return;
        result.previousRun={result:run,constraints,pair};
        constraints=JSON.stringify(cfg,null,2);
        close(); presentSolution(result);
      });
    return;
  }
  const target=e.target.closest('[data-route-index]');
  if(target){
    const row=solution.solution.mapping[+target.dataset.routeIndex];
    const next=target.dataset.side==='new';
    const route=wireKey(row.left,next?row.right:row.previous);
    const index=scopes((next?solution:original).graph).findIndex(p=>p.wires.some(w=>wireKey(...w)===route));
    if(index<0){say('当前图中找不到该配对，请重新求解');return;}
    const expanded=$('routeSummary').querySelector('details')?.open;
    after=next; pair=index; focus=-1; filter='all';
    if(!after)resetLocks();
    render();
    if(expanded)$('routeSummary').querySelector('details').open=true;
    const line=Array.from($('canvas').querySelectorAll('[data-route]')).find(el=>el.dataset.route===route);
    if(line){
      line.classList.add('located');
      const selected=$('outcome').querySelector(`[data-route-index="${target.dataset.routeIndex}"][data-side="${target.dataset.side}"]`);
      selected.setAttribute('aria-current','true');
      selected.focus({preventScroll:true});
      line.scrollIntoView({block:'nearest',inline:'nearest'});
    }
    return;
  }
  const b=e.target.closest('[data-view]');
  if(!b)return;
  const previous=ports()?.id;
  after=b.dataset.view==='new'; focus=-1; filter='all';
  const index=scopes(graph()).findIndex(p=>p.id===previous);
  pair=Math.max(0,index);
  if(previous && index<0 && ports())say('该视图没有原连接器对，请重新核对选择。');
  if(!after) resetLocks();
  render();
};
function rows() {
  if (designer?.isPending()) {
    $('filters').replaceChildren();
    $('rows').innerHTML='<tr><td colspan="5" class="empty">等待当前草稿的整图复查结果</td></tr>';
    return;
  }
  const review=graph().review;
  const statuses=['error','unknown','no_conflict'];
  $('filters').innerHTML=['all',...statuses].map(k=>{
    const n=k==='all'?review.length:review.filter(r=>r.status===k).length;
    return `<button class="${filter===k?'active':''} ${k}" data-filter="${k}">${statusText[k]||'全部'} <span>${n}</span></button>`;
  }).join('');
  $('rows').innerHTML=review.map((row,i)=>({...row,i})).sort((a,b)=>statuses.indexOf(a.status)-statuses.indexOf(b.status))
    .filter(r=>filter==='all'||r.status===filter).map(row=>{
      const codes=[...new Set(row.findings.map(f=>f.code))];
      const names=row.kind==='mating'?row.ports:row.kind==='i2c_bus'?row.devices:row.endpoints.map(label);
      const why=row.findings.map(f=>esc(f.reason)).join('<br>') || '已核对端子声明，未见冲突';
      const details='<button class="inspect" type="button">'+(row.levels?'查看裕量':'查看依据')+'</button>';
      return `<tr data-index="${row.i}" class="${row.i===focus?'chosen':''}">
        <td><span class="badge ${row.status}">${statusText[row.status]}</span></td>
        <td class="code">${codes.length?codes.map(c=>`<span class="ruleChip">${esc(c)}</span>`).join('<br>'):'—'}</td>
        <td class="code ends">${names.map(n=>`<span class="epPill">${esc(n)}</span>`).join(' <em>↔</em> ')}</td>
        <td>${why} ${details}</td><td><button class="icon" aria-label="定位第 ${row.i+1} 项" title="在拓扑中定位">${icon('locate')}</button></td></tr>`;
    }).join('')||`<tr><td colspan="5" class="empty">${review.length?'该分类下没有审查项':'没有跨板审查项，请检查导线声明或导入求解约束。'}</td></tr>`;
}
$('filters').onclick=e=>{
  const b=e.target.closest('button');
  if(b){filter=b.dataset.filter;focus=-1;rows();draw();}
};
$('rows').onclick=e=>{
  const tr=e.target.closest('[data-index]');
  if(!tr)return;
  const index=+tr.dataset.index;
  if(e.target.closest('.inspect')){
    const row=graph().review[index];
    dialog(row.levels?'电平裕量 · mV':'审查依据',evidence(graph(),row,graph()===active().graph ? active().evidence?.[index] : null));
    $('modal').scrollTop=0;
    return;
  }
  focus=index===focus?-1:index;
  const ep=rowPins(graph(),index);
  const all=scopes(graph());
  const related=p=>p.wires.some(w=>w.some(pin=>ep.has(key(pin))));
  if(focus!==-1&&!all.some(related)){say('该项不在跨板导线上，请查看完整报告。');}
  else if(focus!==-1&&!related(ports())){
    pair=all.findIndex(related);
    if(!after)resetLocks();
  }
  render(); $('drawing').scrollIntoView({block:'nearest',behavior:'smooth'});
};
function render() {
  const data=graph();
  const designing=designer?.isActive();
  const multiBoard=new Set(allPorts(original.graph).map(p=>p.board)).size>=2;
  $('name').textContent=current.name;
  $('tag').textContent=current.tag;
  $('editHarness').hidden=!current.wizard || original.source!=='offline' || after || designing;
  $('sourceName').textContent=original.source==='eda'?'嘉立创采集':'离线快照';
  renderHealth();
  const all=scopes(data);
  if(!all[pair])pair=0;
  $('pairs').innerHTML=!designing && all.length>1?`<select aria-label="连接器对" id="pair">${all.map((p,i)=>`<option value="${i}" ${pair===i?'selected':''}>${esc(p.left[0].slice(0,2).join('/')+' ↔ '+p.right[0].slice(0,2).join('/'))}</option>`).join('')}</select>`:'';
  if($('pair')) $('pair').onchange=e=>{
    pair=+e.target.value; focus=-1;
    if(!after)resetLocks();
    render();
  };
  $('full').href=url(active(),'topology.html');
  $('full').hidden=designing;
  $('exports').disabled=designing;
  $('designMode').classList.toggle('active', !!designing);
  $('designMode').setAttribute('aria-pressed', String(!!designing));
  $('designMode').disabled=after || !multiBoard;
  $('assemblyBtn').disabled=designing || !data.wires.length;
  $('engineeringBtn').disabled=designing;
  $('intelligenceBtn').disabled=designing;
  $('scope').disabled=after || designing;
  $('properties').disabled=after || designing;
  $('solve').disabled=after || designing || (!ports() && !constraints);
  $('compare').disabled=designing;
  $('review').disabled=designing;
  $('foot').textContent=(original.source==='eda'?'嘉立创客户端只读采集':'离线网表快照')+
    (current.custom?' · 自定义工程':' · 样例中的电气参数与线束为测试声明')+'　|　观察方向仅翻转图示排布；线色与线径不作为电气额定依据。';
  outcome();draw();rows();
}
$('exports').onclick=()=>{
  const output=solution||original;
  const titles={'topology.html':solution?'改后审查报告':'审查报告','topology.json':solution?'改后拓扑':'拓扑数据',
    'solution.html':'求解报告','solution.json':'求解依据','solved.json':'新系统清单','wiring.csv':'逐针接线表',
    'assembly.html':'线束装配图','harness.csv':'裁线与接线表',
    'system.json':'系统清单副本','boards.json':'配套网表快照',
    'before.html':'原始审查报告','before.json':'原始拓扑'};
  const savedViews=output.graph?.harness?.views || {};
  const sameView=output===active() && [...new Set([...Object.keys(views),...Object.keys(savedViews)])]
    .every(port=>(views[port] || 'front')===(savedViews[port] || 'front'));
  const files=output.files.filter(file=>sameView || !['assembly.html','harness.csv'].includes(file));
  const links=files.map(file=>`<a class="export" target="_blank" rel="noopener" href="${url(output,file)}">
    ${icon('file')}${titles[file]||file} <code>${file}</code><span class="grow"></span>${icon(file.endsWith('.html')?'external':'download')}</a>`);
  const cfg=solution?.solution.constraints;
  const scope=cfg?[cfg.left[0],cfg.right[0]].map(ep=>esc(label(ep.slice(0,2)))).join(' ↔ '):'';
  const saved=current.baseName && !output.files.includes('system.json')?
    '<p>另存副本 · 编辑时的清单与快照</p><button id="copySystem">下载清单</button> <button id="copyBoards">下载快照</button>':'';
  const solved=solution?.solution.status==='solved';
  const context=!solution?'当前审查结果':!solved?'本轮没有可用方案，仅提供诊断文件':
    after?'当前显示求解后接线':'当前显示原始接线。新系统清单和逐针接线表对应求解后方案';
  const asmBtn=(!solution || after) && !files.includes('assembly.html') && graph().wires.length?
    `<button id="genAssembly" class="option">${icon('blueprint')}生成当前视图的线束装配图与裁线表</button>`:'';
  const replay=cfg?`<section class="replayConfig">
    <b>本轮约束 · ${scope}</b><p>${cfg.left.length} 对端子，锁定 ${(cfg.locked||[]).length} 对。重放时核对原清单与网表摘要。</p>
    <button id="saveReplay" class="primary">${icon('download')}下载完整复现文件</button>
    <button id="saveConstraints">${icon('download')}下载约束 constraints.json</button>
    <p>完整文件含原清单、全部网表快照和约束，分享前请检查敏感信息。通过「导入工程 → 打开复现文件」离线重算。</p></section>`:'';
  dialog('导出结果',`<p id="exportContext">${context}。</p>${replay}
    <div class="path">${esc(output.directory)}</div>${links.join('')}${asmBtn}${saved}`);
  if(cfg)$('saveReplay').onclick=async e=>{
    const button=e.currentTarget;
    button.disabled=true;
    try{
      const {file}=await api('replay',{id:solution.id});
      if(button.isConnected)download('eemind-replay.json',file);
    }catch(err){
      if(button.isConnected){$('formError').hidden=false;$('formError').textContent=err.message;}
    }finally{button.disabled=false;}
  };
  if(cfg)$('saveConstraints').onclick=()=>download('constraints.json',JSON.stringify({...cfg,replay:solution.replay},null,2));
  if(saved){
    $('copySystem').onclick=()=>download('system.json',current.system);
    $('copyBoards').onclick=()=>download('boards.json',current.snapshots);
  }
  if(asmBtn){
    $('genAssembly').onclick=()=>{close();openAssembly();};
  }
};
$('compare').onclick=()=>comparisonDialog({
  cases, current, active:active(), after, dialog, close, say, api,
  run:baseline=>task('正在比对版本并复验旧线束…',async()=>{
    const request={id:active().id, baseline};
    if(!after && (constraints || (ports() && graph().review.some(r=>r.status!=='no_conflict')))){
      request.constraints=scopeFields();
    }
    const result=await api('compare',request);
    compareView(result, icon);
  })
});
$('help').onclick=()=>dialog('使用指南',`<h3>01　选择工程</h3>
  <p>点击针脚或「电气属性」查看网络名、确认角色、补充参数和依据。修改后预览整图结果，保存副本后可导出清单和快照。</p>
  <p>选择示例后自动审查离线网表。导入自己的工程时请选系统清单及 boards.json，或确认名称后用嘉立创客户端读取实际网表。</p>
  <h3>02　定位与可视化线束设计</h3><p>点审查行定位导线，点线查看对应检查项。多对连接器可在拓扑标题旁切换。点击连接器卡片上的「正视/背视」可翻转观察方向，物理针号与接线保持不变。</p>
  <p>两个连接器直接插合时，在「线束设计」中确认各自的插接面和键位，选择「设置直接对插」。点击「逐针对照」查看错位。普通线束两端无需启用。可通过「导入工程 → 防误插示例」离线练习。</p>
  <p>从「导入工程 → 双排缺针示例」查看多排针位。在「线束设计」中点「配置针位」或「编辑针位」，按插接面逐排录入，或粘贴器件坐标表。用点号表示缺位。核对顶边、键位与 1 号针，再应用并保存副本。</p>
  <p>点击「线束设计」可直接在拓扑图中连线、改接、互换针脚、撤销重做并记录线色、线径、长度与备注，实时复查整图并保存独立副本。点「装配图」可生成可打印装配图与裁线表；线色与线径不作为电气额定依据。</p>
  <p>点击「查看依据」核对端子与声明来源。「电平裕量」示例可查看收发门限和差额，「负载下限」示例演示部分负载未知时如何判断超额。</p>
  <h3>03　求解与复验</h3><p>默认锁定任一端声明为电源或地线的配对。点击锁图标可保留或释放当前配对。求解只调整所选连接器对，或使用自定义 JSON 约束，其余线束仍参与整图复验。</p>
  <p>同成本多解、资料不足或达到搜索上限时不会生成接线表。求解基于最近一次审查的快照，修改工程后请重新审查。未见冲突仅限已实现规则。</p>
  <h3>04　版本对比</h3><p>将当前快照设为基线，切换或导入新版后点击「版本对比」。也可直接选择离线示例作为基线。旧线束复验与新版当前接线分别检查。</p>
  <h3>05　导出</h3><p>报告和数据保存在本地目录。工作台不修改 EDA 工程。关闭浏览器后，在启动终端按 Ctrl+C 停止服务。</p>`);
task('正在载入本地工程…',async()=>{
  const entries=await api('cases');
  cases=entries.map(([id,name,tag,projects])=>({id,name,tag,projects}));
  nav();
  setTimeout(()=>select(cases[0]),0);
});
