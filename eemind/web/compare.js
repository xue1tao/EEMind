import {esc, label} from './diagram.js';

const $ = id => document.getElementById(id);
const source = id => id==='eda'?'嘉立创采集':'离线快照';
let pinned=null;

export function comparisonDialog({cases,current,active,after,dialog,close,say,run,api}) {
  const name=current.name+(after?' · 求解后':'');
  const defaults=cases.filter(c=>!c.custom);
  const selected=pinned?'pinned':current.id==='uart'?'upgrade':'uart';
  const projectNames=active.graph.boards.map(b=>esc(b.project)).join('、');
  dialog('版本对比',`<label>基线版本<select id="baseSelect">
    ${pinned?`<option value="pinned">已固定 · ${esc(pinned.name)} · ${source(pinned.source)}</option>`:''}
    <optgroup label="内置示例 · 离线快照">${defaults.map(c=>`<option value="${esc(c.id)}">${esc(c.tag+' · '+c.name)}</option>`).join('')}</optgroup>
    </select></label><small id="baseProjects"></small>
    <div class="versionBox"><b>目标版本　${esc(name)}</b><p>${source(active.source)} · ${projectNames}</p>
    <button id="setBase">将当前快照设为基线</button></div>
    <p>按板卡实例、位号和针号对齐。对比使用现有快照，不重新打开客户端。固定基线后可切换或导入其他工程，再次打开版本对比。</p>
    <small>工作台保留最近固定的一份快照。重启服务或刷新页面后请重新固定。</small>`,'开始对比',()=>{
      const id=$('baseSelect').value;
      const baseline=id==='pinned'?{id:pinned.id}:{case:id};
      close();return run(baseline);
    });
  const sel=$('baseSelect');
  sel.value=selected;
  sel.onchange=()=>{
    const src=sel.value==='pinned'?pinned:defaults.find(c=>c.id===sel.value);
    $('baseProjects').textContent=src.projects.join('、');
  };
  sel.onchange();
  $('setBase').onclick=async()=>{
    try {
      await api('pin',{id:active.id});
      pinned={name,id:active.id,source:active.source,projects:active.graph.boards.map(b=>b.project)};
      close(); say('已固定基线 · '+name+'。请选择目标版本。');
    } catch(e) {
      $('formError').hidden=false;
      $('formError').textContent=e.message;
    }
  };
}

const stages=[['baseline','基线版本'],['reuse','新版沿用旧线束'],['target','新版当前接线']];
const states={no_conflict:'未见冲突',error:'发现冲突',unknown:'待确认',missing:'缺少端子'};
const why={missing:'端子缺失',disconnected:'已移除原配对',terminal:'端子或器件变化',network:'同网变化',review:'审查结论变化'};
const action={added:'新增',removed:'移除',modified:'变更'};
const fieldNames={net:'网络',name:'针名',page:'图页',supplier_part:'物料号',footprint:'封装',declaration:'端子声明',
  role:'角色',signal:'信号',range_v:'电压范围 (V)',logic_mv:'静态电平 (mV)',load_ma:'负载 (mA)',max_current_ma:'供电 (mA)',
  spi_role:'SPI 角色',can_termination_ohm:'终端 (Ω)',drive:'驱动方式',pullup:'上拉配置',
  address:'设备地址',via_mux:'经由复用器',project:'工程',schematic:'原理图',pages:'图页',selected:'连接器',drc_count:'DRC 数量'};
function declaration(value,net) {
  const quality={stale:'网名过期',declared:'已声明',conflict:'声明冲突'};
  const lines=[value.protocol+' '+value.signal+' · '+quality[value.status]];
  if(value.net!==net)lines.push('绑定网络 '+value.net);
  for(const [k,v] of Object.entries(value)){
    if(['net','signal','protocol','status'].includes(k)) continue;
    const content=v===null?'未装':Array.isArray(v)?v.join(' – '):typeof v==='object'?JSON.stringify(v):v;
    lines.push((fieldNames[k]||k)+' '+content);
  }
  return lines.join(' · ');
}
function describe(row,side) {
  const obj=row[side];
  if(!obj)return '—';
  const keys=row.fields.length?row.fields:Object.keys(obj);
  return keys.filter(k=>obj[k]!=null).map(k=>{
    const value=obj[k];
    if(k==='declaration'&&!Object.keys(value).length)return '';
    const val=k==='declaration'?declaration(value,obj.net):k==='address'?'0x'+value.toString(16).toUpperCase():
      Array.isArray(value)?value.join(' / '):
      typeof value==='object'?JSON.stringify(value):value;
    return `<div><small>${esc(fieldNames[k]||k)}</small> ${esc(val)}</div>`;
  }).join('')||'—';
}
function grid(head,rows) {
  return rows.length?`<div class="tablewrap"><table><thead><tr>${head.map(h=>`<th>${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(row=>`<tr>${row.map((v,i)=>`<td data-label="${head[i]}"><div>${v}</div></td>`).join('')}</tr>`).join('')}</tbody>
    </table></div>`:'<p class="clear">两版在此范围内没有差异</p>';
}
const wireText=w=>w.map(p=>esc(label(p))).join(' <em>↔</em> ');
function tabsFor(data) {
  const {wires,boards,pins,devices}=data;
  const records=[...boards.map(b=>['板卡',b]),...devices.map(d=>['器件',d])];
  const diffRows=arr=>arr.map(([kind,r])=>[action[r.kind],esc(label(r.key)),kind,describe(r,'before'),describe(r,'after')]);
  const diffHeads=['变化','标识','类型','基线值','新版值'];
  const evidence=stages.flatMap(([k,title])=>(data[k].issues||[]).map(f=>
    [title,esc(f.code),wireText(f.endpoints),esc(f.reason)]));
  return [
    ['受影响导线',wires.affected.length,()=>grid(['旧线束配对','原因','基线问题','沿用旧线束时'],
      wires.affected.map(r=>[wireText(r.wire),r.reasons.map(k=>why[k]).join('、'),
        esc(r.before_codes.join(' · '))||'—',r.reuse_codes===null?'未复验':esc(r.reuse_codes.join(' · '))||'未见异常']))],
    ['针脚差异',pins.length,()=>pins.length?
      '<div class="diffCount">'+Object.entries(action).map(([kind,text])=>
        text+' '+pins.filter(p=>p.kind===kind).length).join('　·　')+'</div>'+
        grid(diffHeads,diffRows(pins.map(p=>['针脚',p]))):grid([],[])],
    ['板卡与器件',records.length,()=>grid(diffHeads,diffRows(records))],
    ['接线增减',wires.added.length+wires.removed.length,()=>grid(['操作','配对'],[
      ...wires.removed.map(w=>['移除',wireText(w)]),...wires.added.map(w=>['新增',wireText(w)])])],
    ['审查证据',evidence.length,()=>grid(['接线场景','规则','关联端子','诊断'],evidence)]
  ];
}

export function compareView(result, icon) {
  const root=$('comparison'), data=result.eco, plan=data.plan;
  const url=f=>'/files/'+result.id+'/'+f;
  const link=(f,t)=>`<a href="${url(f)}" target="_blank" rel="noopener">${icon(f.endsWith('.html')?'external':'download')}${t}</a>`;
  const chips=stages.map(([k,title],i)=>{
    const stage=data[k];
    const message=stage.status==='missing'?stage.missing.length+' 个旧端子未匹配':
      `${stage.wire_count} 根导线　${stage.errors} 项冲突　${stage.unknown} 项待确认`;
    return `<div class="stage ${stage.status}"><div><span>0${i+1}</span>${title}</div>
      <strong>${icon(stage.status==='no_conflict'?'check':'error')}${states[stage.status]}</strong>
      <small>${message}</small></div>`;
  }).join('');
  const choices=tabsFor(data);
  const boardLabel=k=>data[k].boards.map(b=>esc(b.project)+' ('+esc(b.id)+')').join('、');
  const moves=plan.mapping?.filter(m=>m.action!=='keep')||[];
  const missing=data.reuse.status==='missing'?`<p id="missing">旧线束无法完整复验 · ${esc(data.reuse.missing.map(label).join('、'))}</p>`:'';
  root.innerHTML=`<button class="plain" id="return">${icon('chevron')}返回工作台</button>
    <div class="heading"><div class="title"><h1>工程变更分析</h1><span class="ecoTag">ECO</span></div>
    <div class="actions">${link('changes.csv','差异表') }${link('eco.json','JSON')}
      <a class="primary" target="_blank" rel="noopener" href="${url('eco.html')}">${icon('external')}变更报告</a></div></div>
    <div class="versions">
      <div><b>基线</b>${source(data.sources.baseline)}　${boardLabel('baseline')}</div>
      <div><b>新版</b>${source(data.sources.target)}　${boardLabel('target')}</div>
    </div>
    <div class="stages">${chips}</div>${missing}
    <section class="changes"><div id="tabs">${choices.map(([t,n],i)=>`<button data-tab="${i}">${t}<b>${n}</b></button>`).join('')}</div>
      <div id="diffTable"></div></section>
    <section class="proposal"><div class="bar"><b>${icon('route')}改版建议</b>
      <div class="grow"></div>${plan.status==='solved'?link('solution.html','复验与接线图'):''}</div>
      ${plan.status==='solved'?`<div class="planText"><strong>${icon('check')}整图复验未见冲突</strong>
        基于新版当前接线，改动 ${plan.changed} 条，新增 ${plan.added} 条。
        <div class="grow"></div>${link('wiring.csv','接线表')}${link('solved.json','建议清单')}</div>
        ${moves.length?grid(['动作','固定端','当前对端','建议对端','信号配对'],moves.map(m=>[
           m.action==='move'?'换针':'新增',esc(label(m.left)),m.previous?esc(label(m.previous)):'—',
           '<strong>'+esc(label(m.right))+'</strong>',esc(m.signals.join(' ↔ '))])):''}`:
        `<p class="planText">${esc([plan.reason,...Object.values(plan.issues||{})].join(' · '))}</p>`}
      ${plan.constraints?`<p class="planText">本次锁定 ${plan.constraints.locked?.length||0} 对
        ${esc((plan.constraints.locked||[]).map(w=>w.map(label).join(' ↔ ')).join('、'))}</p>`:''}
    </section><footer>端子按实例、位号和针号对齐。建议不会自动改写工程。
    <details><summary>查看报告保存位置</summary><code>${esc(result.directory)}</code></details></footer>`;
  function tab(i) {
    root.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',+b.dataset.tab===i));
    $('diffTable').innerHTML=choices[i][2]();
  }
  $('tabs').onclick=e=>{const b=e.target.closest('button');if(b)tab(+b.dataset.tab);};
  $('return').onclick=()=>{root.hidden=true;root.replaceChildren();$('content').hidden=false;window.scrollTo(0,0);};
  tab(Math.max(0,choices.findIndex(c=>c[1]>0)));
  $('content').hidden=true;
  root.hidden=false;
  window.scrollTo(0,0);
}
