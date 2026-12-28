// Only confirmed layouts describe a mating face. Raw pad candidates are read-only.
import {allPorts, esc, key, portId, viewedGrid, wireKey} from './diagram.js';
import {matePanel} from './mating.js';

const $ = id => document.getElementById(id);
const edges = {top:'上', right:'右', bottom:'下', left:'左'};
const viewedEdge = (edge, rear) => (rear && ({left:'right',right:'left'})[edge]) || edge || '';
const mm = n => Number(n.toFixed(6));

function matrix(layout, rear, cell) {
  const grid = viewedGrid(layout, rear ? 'rear' : 'front');
  const edge = viewedEdge(layout.key_edge, rear);
  return `<div class="faceScroll"><div class="facePlate" data-edge="${edge}"
    style="--face-cols:${grid[0].length}">${grid.map((row,y) =>
      row.map((n,x) => cell(n,y,x,`R${y+1}C${x+1}`)).join('')).join('')}</div></div>`;
}

function describe(layout, rear) {
  const edge = viewedEdge(layout.key_edge, rear);
  return [`${layout.grid.length} 行 × ${layout.grid[0].length} 列`, edge ? '键位在'+edges[edge] : '键位未标注',
    layout.pitch_mm ? '列距 / 行距 '+layout.pitch_mm.map(n=>n??'—').join(' / ')+' mm' : '间距未标注'].join(' · ');
}

function origin(item) {
  if (item.source==='library') return '工程库封装 · 局部坐标';
  if (item.source!=='pcb') return '未取得可靠坐标';
  return (item.side==='bottom'?'PCB 底层 · 已左右镜像':'PCB 顶层')+' · '+item.rotation_deg+'°';
}

function measurements(item) {
  if (!item?.pads) return '';
  const rows=item.pads.map(p=>`<tr><td>${esc(p.number)}</td><td>${p.x_mil}</td><td>${p.y_mil}</td></tr>`);
  const frame=item.source==='pcb'?'板上原始坐标':'封装局部坐标';
  return `<details class="padTable"><summary>查看 ${rows.length} 个焊盘中心 · ${frame}（mil）</summary>
    <div><table><thead><tr><th>针号</th><th>X (mil)</th><th>Y (mil)</th></tr></thead>
    <tbody>${rows.join('')}</tbody></table></div></details>`;
}

function pendingFace(item,tools,design) {
  if (!item.layout) return `<div class="faceCard">${tools}<small>需手动配置 · ${esc(item.message)}</small></div>`;
  const plate=matrix(item.layout,false,(n,y,x,slot)=>n===null ?
    `<span class="faceHole" data-slot="${slot}">×</span>` :
    `<span class="facePad ${n==='1'?'pinOne':''}" data-slot="${slot}"><b>${esc(n)}</b><small>${slot}</small></span>`);
  const gaps=item.gaps?' · '+item.gaps+' 个空位':'';
  return `<div class="faceCard pendingFace">${tools}
    <div class="padOrigin"><b>待核对</b>${esc(origin(item))}</div>${plate}
    <small>${describe(item.layout,false)}${gaps}</small>
    <small>${design?'核对插接面后再应用':'进入线束设计核对插接面'} · 未用于装配</small></div>`;
}

export function renderFaces({graph, scope, designer, views, dialog, close, flipView, editProperties, after}) {
  const box = $('connectorFaces');
  const design = designer?.designProps();
  const layouts = design?.layouts || graph.harness?.layouts || {};
  const candidates = graph.layout_candidates || {};
  const mates = design?.mates || graph.harness?.mates || [];
  const pair = design ? [design.leftPort, design.rightPort] : [];
  if (!design && scope && (mates.length || Object.keys(layouts).length || Object.keys(candidates).length)) {
    const ports = new Map(allPorts(graph).map(p => [p.id,p]));
    pair.push(ports.get(portId(scope.left[0])), ports.get(portId(scope.right[0])));
  }
  const ids=pair.map(p=>p.id);
  const index=mates.findIndex(m=>ids.length===2 && ids.every(id=>m.ports.includes(id)));
  box.hidden = !design && index<0 && !pair.some(p => layouts[p.id] || candidates[p.id]);
  if (box.hidden) { box.replaceChildren(); return; }
  const attached = new Map();
  (design?.wires || graph.wires).forEach(([a,b],i) => {
    for (const ep of [a,b]) attached.set(key(ep), {
      peer:ep === a ? b : a, index:i+1, selected:design?.selectedWire === wireKey(a,b)
    });
  });
  const pins = new Map(graph.pins.map(p => [key([p.board,p.ref,p.number]),p]));
  const content = pair.map((p,i) => {
    const layout = layouts[p.id];
    const candidate = candidates[p.id];
    const rear = (design ? designer.views() : views)[p.id] === 'rear';
    const tools = `<div class="faceHead"><b>${esc(p.id)}</b>
      ${layout ? `<button data-turn="${i}">${rear?'背视 · 进线面':'正视 · 插接面'} ⇄</button>` : ''}
      ${design ? `<button class="editFace" data-layout="${i}">${layout?'编辑':candidate?.layout?'核对':'配置'}针位</button>` : ''}
      </div>`;
    if (!layout && candidate) return pendingFace(candidate,tools,design);
    if (!layout) return `<div class="faceCard">${tools}<small>未声明物理布局 · 仅显示逻辑针序</small></div>`;
    const grid = matrix(layout,rear,(n,y,x,slot) => {
      if (n === null) return `<span class="faceHole" data-slot="${slot}" title="${slot} 缺位">×</span>`;
      const ep = [p.board,p.ref,n], k = key(ep), link = attached.get(k);
      const state = !link ? 'free' : portId(link.peer) === pair[1-i].id ? 'paired' : 'external';
      const active = link?.selected || (design?.pendingPin && key(design.pendingPin) === k);
      const pitch = layout.pitch_mm;
      const coord = pitch ? ` · X ${mm(x*pitch[0])} Y ${mm(y*pitch[1])} mm` : '';
      const hint = `${slot}${coord} · ${ep.join('/')} · ${pins.get(k)?.net || '未命名'}${link?' ↔ '+link.peer.join('/'):' · 未接'}`;
      const attr = design ? `data-design-pin="${esc(k)}" data-state="${state}" data-side="${i?'right':'left'}"` :
        `data-face-pin="${esc(k)}" ${after?'disabled':''}`;
      return `<button class="facePad ${n==='1'?'pinOne':''} ${active?'picked':''}" ${attr}
        data-slot="${slot}" title="${esc(hint)}" aria-label="${esc(hint)}"><b>${esc(n)}</b>
        <small>${link?'W'+String(link.index).padStart(2,'0'):'未接'}</small></button>`;
    });
    return `<div class="faceCard">${tools}${grid}<small>${describe(layout,rear)}</small></div>`;
  }).join('');
  box.innerHTML = content + (pair.some(p=>layouts[p.id]) ?
    `<small class="faceCaption">↑ 顶边朝上　·　× 缺位　·　橙角标记 1 号针　·　背视左右镜像，非等比　·　${design?'点针位连线或选线':after?'求解后视图':'点针位查看电气属性'}</small>` : '');
  matePanel({box, ids, mates, index, graph, designer, design, dialog, close});
  box.onclick = e => {
    const btn=e.target.closest('button');
    if (!btn || btn.closest('.matePanel')) return;
    const {layout,turn,facePin} = btn.dataset;
    if (layout != null) {
      const p=pair[+layout];
      const pin=pins.get(key(p.pins[0]));
      editLayout(p,pin,layouts[p.id],dialog,close,value=>designer.setLayout(p.id,value),candidates[p.id]);
    } else if (turn != null) {
      const id=pair[+turn].id;
      if (design) designer.flipPort(id); else flipView(id);
    } else if (design) designer.handleCanvasClick(e);
    else if (facePin) editProperties(JSON.parse(facePin));
  };
}

function parseGrid(raw, numbers) {
  const text=raw.trim();
  if (!text) throw Error('请填写插接面针位。');
  const grid=text.startsWith('[') ? JSON.parse(text) :
    text.split(/\r?\n/).map(line=>line.trim().split(/[\s,，]+/).map(n=>n==='.'?null:n));
  if (!Array.isArray(grid) || !grid.length || grid.length>64 || !Array.isArray(grid[0]) ||
      !grid[0].length || grid[0].length>64 || grid.length*grid[0].length>512 ||
      grid.some(row=>!Array.isArray(row)||row.length!==grid[0].length))
    throw Error('每行列数须相同，缺位请用 . 占位。上限 64 行、64 列、共 512 个位置。');
  const seen=new Set();
  for (const n of grid.flat()) {
    if (n===null) continue;
    if (!numbers.includes(n)) throw Error('网表中没有针号 '+String(n));
    if (seen.has(n)) throw Error('针号重复 '+n);
    seen.add(n);
  }
  const missing=numbers.filter(n=>!seen.has(n));
  if (missing.length) throw Error('缺少针号 '+missing.join('、'));
  return grid;
}

function readPitch(grid) {
  const fields=[$('pitchX'),$('pitchY')];
  if (!fields.some(el=>el.value || el.validity.badInput)) return null;
  const sizes=grid ? [grid[0].length, grid.length] : [];
  const values=fields.map((el,i)=>sizes[i]===1 && !el.value && !el.validity.badInput ? null : el.valueAsNumber);
  if (values.some(n=>n!==null && (!Number.isFinite(n)||n<=0||n>1000||mm(n)!==n)))
    throw Error('请填写有效间距（大于 0 至 1000 mm，最多六位小数）。可同时留空，单行或单列可省略对应间距。');
  return values;
}

// Use integer millionths of a millimetre. Never snap a misplaced or duplicate pad.
function coordinates(text, numbers, pitch, yUp) {
  if (!pitch) throw Error('请先按图纸填写列距与行距。');
  const [dx,dy]=pitch.map(n=>Math.round(n*1e6));
  const lines=text.trim().split(/\r?\n/);
  if (/^(pin|针号)[,\t ]+x[,\t ]+y$/i.test(lines[0])) lines.shift();
  if (lines.length!==numbers.length) throw Error('请为每个实际针号填写一行坐标，共 '+numbers.length+' 行。');
  const seen=new Set();
  const pads=lines.map(line=>{
    const parts=line.trim().split(/\s*[,\t]\s*| +/);
    const n=parts[0];
    if (parts.length!==3 || !numbers.includes(n) || seen.has(n))
      throw Error('针号重复、未知或列数错误，检查 '+line);
    seen.add(n);
    const [x,y]=parts.slice(1).map(s=>{
      if (!/^[+-]?\d{1,7}(\.\d{1,6})?$/.test(s)) throw Error('坐标应为毫米数，最多六位小数。');
      return Math.round(Number(s)*1e6);
    });
    return {n,x,y:yUp?-y:y};
  });
  const left=Math.min(...pads.map(p=>p.x)), top=Math.min(...pads.map(p=>p.y));
  let rows=1, cols=1;
  for (const pad of pads) {
    pad.col=(pad.x-left)/dx;
    pad.row=(pad.y-top)/dy;
    if (!Number.isInteger(pad.col)||!Number.isInteger(pad.row))
      throw Error('针号 '+pad.n+' 偏离所填间距，未自动吸附。');
    rows=Math.max(rows,pad.row+1);
    cols=Math.max(cols,pad.col+1);
  }
  if (rows>64 || cols>64 || rows*cols>512) throw Error('坐标范围超限，请核对单位和间距。');
  const grid=Array.from({length:rows},()=>Array(cols).fill(null));
  for (const {n,row,col} of pads) {
    if (grid[row][col]!==null) throw Error('坐标重合，检查针号 '+n+' 与 '+grid[row][col]);
    grid[row][col]=n;
  }
  return grid;
}

function editLayout(port, pin, current, dialog, close, apply, candidate) {
  const numbers=port.pins.map(ep=>ep[2]);
  const suggested=candidate?.layout;
  const layout=current || suggested || {};
  const pitch=layout.pitch_mm || [];
  dialog('物理针位 · '+port.id,`<div id="layoutEditor">
    <div class="partInfo"><b>${esc(pin.footprint || '网表未提供封装')}</b>
      <span>${esc(pin.supplier_part || '')}　${numbers.length} 针</span></div>
    ${suggested?`<div class="padOrigin"><b>焊盘候选</b>${esc(origin(candidate))}
      <button id="reloadPads">载入识别结果</button></div>
      <small>焊盘朝向可能与插接面不同。载入会替换编辑框并清空键位，应用前请按图纸核对。</small>`:
      candidate?`<small>需手动配置 · ${esc(candidate.message)}</small>`:''}
    ${measurements(candidate)}
    <p>按实物或器件图纸填写<b>插接面</b>，保持顶边朝上。每行代表一排，针号用空格分隔，缺位写 <code>.</code> 。</p>
    <div class="layoutSplit"><div>
      <div class="layoutTools"><button id="byRow">逐行排列</button><button id="byCol">逐列排列</button>
      <label>列数<input type="number" id="layoutCols" min="1" max="64" value="${layout.grid?.[0].length || Math.min(2,numbers.length)}"></label></div>
      <label>插接面针位<textarea id="layoutGrid" spellcheck="false" rows="5" maxlength="16384"></textarea></label>
      <div class="layoutTools"><label>键位所在边<select id="layoutEdge"><option value="">未标注</option>
        ${Object.entries(edges).map(([value,text])=>`<option value="${value}">${text}</option>`).join('')}</select></label>
        <label>列距 mm<input id="pitchX" type="number" step="any" min="0" max="1000" value="${pitch[0]??''}"></label>
        <label>行距 mm<input id="pitchY" type="number" step="any" min="0" max="1000" value="${pitch[1]??''}"></label></div>
      <details id="coordBox"><summary>从坐标表生成针位</summary>
        <small>先填列距与行距。粘贴插接面坐标，X 向右，单位 mm。以最外侧针脚为边界，空位置保留为缺位。</small>
        <label>针号、X、Y（逗号或制表符分隔）<textarea rows="4" maxlength="65536" id="coordText" placeholder="pin,x,y&#10;1,0,0&#10;2,2.54,0"></textarea></label>
        <div class="layoutTools"><label>Y 轴方向<select id="coordAxis"><option value="up">向上为正</option><option value="down">向下为正</option></select></label>
        <button id="coordRead">生成正视矩阵</button><button id="coordDiscard">放弃坐标</button></div>
        <small id="coordError" role="alert"></small>
      </details>
      <label>核对依据（可选）<input id="layoutSource" maxlength="256" placeholder="器件手册页码或图纸编号" value="${esc(layout.source || '')}"></label>
    </div><div class="layoutPreview"><div class="faceHead"><b id="layoutView"></b>
      <button id="layoutFlip">翻面预览</button><button id="layoutRotate">顺时针 90°</button>
      <button id="layoutMirror">左右镜像针位</button></div>
      <div id="layoutSample"></div><small id="layoutHint" role="status"></small></div></div>
    <small>网表针号　${esc(numbers.join(' · '))}</small>
    <p>预设仅供排版。请核对键位和 1 号针，应用后还需保存线束副本。</p>
    ${current?'<button id="clearLayout">移除物理布局</button>':''}</div>`,suggested?'确认插接面并应用':'应用到草稿',()=>{
      const next=read();
      apply(next); close();
    });
  let rear=false, pick=null;
  const raw=$('layoutGrid');
  const edge=$('layoutEdge');
  edge.value=layout.key_edge || '';
  function read() {
    const out={grid:parseGrid(raw.value,numbers)};
    if (edge.value) out.key_edge=edge.value;
    const values=readPitch(out.grid);
    if (values) out.pitch_mm=values;
    if ($('coordText').value.trim()) throw Error('请先生成正视矩阵或放弃未处理的坐标表。');
    const source=$('layoutSource').value.trim();
    if (source) out.source=source;
    for (const field of ['footprint','supplier_part']) if (pin[field]) out[field]=pin[field];
    return out;
  }
  function paint() {
    const hint=$('layoutHint'), sample=$('layoutSample');
    $('layoutView').textContent=rear?'背视 · 进线面':'正视 · 插接面';
    try {
      const value=read();
      sample.innerHTML=matrix(value,rear,(n,y,x,slot)=>{
        const addr=[y,rear?value.grid[0].length-1-x:x].join(',');
        return `<button data-addr="${addr}" data-slot="${slot}" class="facePad ${n===null?'faceHole':''} ${n==='1'?'pinOne':''} ${pick===addr?'picked':''}">
          <b>${n===null?'×':esc(n)}</b><small>${slot}</small></button>`;
      })+`<small>${describe(value,rear)}</small>`;
      hint.textContent=pick?'再点一个位置进行互换。':'点两个位置互换针号或移动缺位。';
      hint.className='';
      $('confirm').disabled=false;
    } catch(e) {
      sample.replaceChildren();hint.textContent=e.message;hint.className='invalid';
      $('confirm').disabled=true;
    }
    $('layoutRotate').disabled=$('confirm').disabled;
    $('layoutMirror').disabled=$('confirm').disabled;
    if (suggested) $('reloadPads').disabled=!!$('coordText').value.trim();
  }
  function set(grid) {
    raw.value=numbers.some(n=>/[\s,，]/.test(n)||n==='.'||n.startsWith('[')) ?
      JSON.stringify(grid) : grid.map(row=>row.map(n=>n??'.').join('  ')).join('\n');
    $('layoutCols').value=grid[0].length;
    pick=null;paint();
  }
  function fill(column) {
    const cols=$('layoutCols').valueAsNumber;
    if (!Number.isInteger(cols)||cols<1||cols>64) {
      $('layoutCols').reportValidity();return;
    }
    const rows=Math.ceil(numbers.length/cols);
    set(Array.from({length:rows},(_,y)=>Array.from({length:cols},(_,x)=>
      numbers[column ? x*rows+y : y*cols+x]??null)));
  }
  $('layoutEditor').oninput=e=>{
    $('coordError').textContent='';
    if(e.target.id!=='layoutCols'){pick=null;paint();}
  };
  function clearCoordinates() {
    $('coordText').value='';
    $('coordError').textContent='';
    $('coordBox').open=false;
  }
  $('coordDiscard').onclick=()=>{clearCoordinates();paint();};
  $('coordRead').onclick=()=>{
    try {
      const grid=coordinates($('coordText').value,numbers,readPitch(),$('coordAxis').value==='up');
      clearCoordinates();
      rear=false;
      set(grid);
    } catch(e) { $('coordError').textContent=e.message; }
  };
  $('byRow').onclick=()=>fill(false);
  $('byCol').onclick=()=>fill(true);
  $('layoutFlip').onclick=()=>{rear=!rear;pick=null;paint();};
  $('layoutRotate').onclick=()=>{
    const grid=read().grid;
    const order=Object.keys(edges);
    if (edge.value) edge.value=order[(order.indexOf(edge.value)+1)%4];
    const x=$('pitchX'),y=$('pitchY');
    [x.value,y.value]=[y.value,x.value];
    rear=false;
    set(grid[0].map((_,i)=>grid.map(row=>row[i]).reverse()));
  };
  $('layoutSample').onclick=e=>{
    const addr=e.target.closest('[data-addr]')?.dataset.addr;
    if (!addr) return;
    if (!pick) {pick=addr;paint();return;}
    const [y,x]=pick.split(','), [v,u]=addr.split(',');
    const grid=read().grid;
    [grid[y][x],grid[v][u]]=[grid[v][u],grid[y][x]];
    set(grid);
  };
  $('layoutMirror').onclick=()=>{
    const grid=read().grid;
    edge.value=viewedEdge(edge.value,true);
    rear=false;
    set(grid.map(row=>[...row].reverse()));
  };
  if (suggested) $('reloadPads').onclick=()=>{
    edge.value='';
    $('pitchX').value=suggested.pitch_mm[0]??'';
    $('pitchY').value=suggested.pitch_mm[1]??'';
    $('layoutSource').value=suggested.source;
    rear=false;
    set(suggested.grid);
  };
  if (current) $('clearLayout').onclick=()=>{apply(null);close();};
  if (layout.grid) set(layout.grid); else fill(false);
}
