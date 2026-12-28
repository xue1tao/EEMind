import {esc, key, portId, wireKey} from './diagram.js';

const $ = id => document.getElementById(id);
const json = data => JSON.stringify(data,null,2);
const modes = {sample:'内置样板',offline:'离线快照',eda:'嘉立创客户端'};
const steps = ['选择工程','勾选连接器','编辑线束'];

export function download(name, text) {
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([text],{type:'application/json'}));
  link.download=name;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),2000);
}

export function openWizard({api,dialog,close,readFile,select,icon},previous) {
  dialog('工程接入向导','<div id="guide"></div>');
  const pane=$('guide'), modal=$('modal');
  const alive=()=>pane.isConnected && modal.open;
  pane.addEventListener('input',()=>{$('formError').hidden=true;});
  let source='sample', names=[], snapshot, revision=0, preview, input, spec, compact;
  let left=0, right=0;
  const fail=message=>{
    $('formError').textContent=message;
    $('formError').hidden=false;
    $('formError').scrollIntoView({block:'center'});
  };
  function screen(step, html, next, action, back) {
    $('formError').hidden=true;
    modal.scrollTop=0;
    pane.innerHTML=`<div class="guideSteps">${steps.map((s,i)=>`<span class="${i===step?'now':i<step?'done':''}"><b>${i<step?icon('check'):i+1}</b>${s}</span>`).join('')}</div>${html}`;
    $('buttons').innerHTML=`<button id="guideBack">${back?'上一步':'取消'}</button><span class="grow"></span>
      <small id="guideStatus" role="status"></small><button class="primary" id="guideNext">${next}</button>`;
    $('guideBack').onclick=back||close;
    $('guideNext').onclick=async()=>{
      const button=$('guideNext');
      $('formError').hidden=true;
      const unlock=()=>{pane.inert=false;button.disabled=false;$('close').disabled=false;
        $('guideBack').disabled=false;modal.oncancel=null;};
      button.disabled=true;
      $('close').disabled=true;
      $('guideBack').disabled=true;
      modal.oncancel=e=>e.preventDefault();
      pane.inert=true;
      try {await action();}
      catch(e){if(alive())fail(e.message);}
      finally {unlock();}
    };
  }
  function projects(restore=false) {
    if(restore===true && input)source=input.source;
    ++revision;
    screen(0,`<div class="sources">${Object.entries(modes).map(([k,v])=>
      `<button data-mode="${k}" aria-pressed="${source===k}">${icon(k==='eda'?'monitor':k==='sample'?'board':'file')}${v}</button>`).join('')}</div>
      ${source==='offline'?'<label>选择 boards.json<input type="file" accept=".json" id="guideFile"></label>':''}
      <p>${source==='eda'?'仅列出配置目录中的本地工程。请先保存并关闭目标工程窗口。':'从两块或更多板卡开始。文件只在本机处理。'}</p>
      <div id="projectChoices" class="guideList"></div>
      <p class="tiny">实例 ID 用于识别同一板位，可使用英文字母、数字、下划线和连字符。位号留空时自动识别连接器。</p>`,
      source==='eda'?'核对工程':'读取连接器',async()=>{
        const boards=[...pane.querySelectorAll('[data-board]:checked')].map(box=>{
          const row=box.closest('.projectChoice');
          const id=row.querySelector('.boardId').value.trim();
          if(!/^[a-zA-Z0-9_-]+$/.test(id))throw Error('请检查实例 ID。');
          const refs=row.querySelector('.boardRefs').value.trim();
          return {id,project:names[+box.dataset.board],...(refs?{connectors:refs.split(/[,，\s]+/)}:{})};
        });
        if(boards.length<2)throw Error('请选择至少两个工程。');
        if(new Set(boards.map(b=>b.id)).size!==boards.length)throw Error('实例 ID 不能重复。');
        input={source,boards,...(source==='offline'?{snapshots:snapshot}:{})};
        if(source!=='eda')return inspect();
        screen(0,`<h3>确认只读采集 · ${boards.length} 个工程</h3>
          <ul>${boards.map(b=>`<li>${esc(b.project)} · ${esc(b.id)}</li>`).join('')}</ul>
          <p>将通过 lceda-pro 逐个读取网表、图页、焊盘和原理图 DRC，不保存设计。客户端打开工程时可能更新 .eprj3 文件。请保持客户端和工作台运行。只关闭本次创建的会话。</p>`,
          '确认读取',inspect,()=>projects(true));
      });
    pane.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>{
      if(source!==b.dataset.mode){source=b.dataset.mode;projects();}
    });
    const list=$('projectChoices');
    async function load() {
      const ticket=++revision;
      $('formError').hidden=true;
      list.textContent='正在读取工程列表…';
      $('guideStatus').textContent='';
      try {
        const text=source==='offline'?(restore?input.snapshots:await readFile('guideFile')):undefined;
        if(ticket!==revision || !alive())return;
        const catalog=await api('catalog',{source,snapshots:text});
        if(ticket!==revision || !alive())return;
        snapshot=text;
        names=catalog;
        list.innerHTML=names.map((name,i)=>`<div class="projectChoice">
          <label><input type="checkbox" data-board="${i}"><span>${esc(name)}</span></label>
          <input class="boardId" aria-label="实例 ID ${i+1}" value="b${i+1}" disabled>
          <input class="boardRefs" aria-label="指定位号 ${i+1}" placeholder="位号（可选） J1,J2" disabled></div>`).join('')||
          '没有找到可用工程，请核对本地工程名与配置目录。';
        if(restore){
          for(const box of list.querySelectorAll('[data-board]')){
            const old=input.boards.find(b=>b.project===names[+box.dataset.board]);
            if(!old)continue;
            box.checked=true;
            const row=box.closest('.projectChoice');
            row.querySelector('.boardId').value=old.id;
            row.querySelector('.boardRefs').value=old.connectors?.join(',')||'';
          }
          restore=false;
        }
        list.onchange=()=>{
          list.querySelectorAll('.projectChoice').forEach(row=>{
            const checked=row.querySelector('[data-board]').checked;
            row.querySelectorAll('.boardId,.boardRefs').forEach(e=>e.disabled=!checked);
          });
          $('guideStatus').textContent=`已选 ${list.querySelectorAll(':checked').length} / ${names.length}`;
        };
        list.onchange();
      } catch(e) {
        if(alive() && ticket===revision){list.textContent='';fail(e.message);}
      }
    }
    if(source==='offline')$('guideFile').onchange=()=>{restore=false;load();};
    if(source!=='offline'||restore)load();
  }
  async function inspect() {
    const button=$('guideNext'), title=button.textContent;
    button.textContent=source==='eda'?'正在采集，请稍候…':'正在解析…';
    try {
      const confirmed=source==='eda'?input.boards.map(b=>b.project):undefined;
      preview=await api('inspect',{...input,confirmed});
      if(!alive())return;
      spec={boards:preview.boards.map(({id,project})=>({id,project,connectors:[]})),wires:[]};
      left=right=0;
      connectors();
    } finally {button.textContent=title;}
  }
  function connectors() {
    screen(1,`<p>每块板至少勾选一个连接器。取消勾选前，需先移除相关导线和电气声明。</p>
      <div class="portGrid">${preview.boards.map((board,i)=>{
        const snap=preview.snapshots[board.project];
        return `<section><strong>${esc(board.project)}</strong>
          <small>${esc(board.id)} · DRC ${board.drc_count??'未知'}</small>
          ${board.selected.map((ref,j)=>{
            const part=snap.netlist.components[ref], pins=Object.values(part.pinInfoMap);
            const pads=preview.pad_summary?.[portId([board.id,ref])];
            const origin=pads?.source==='library'?'工程库':pads?.side==='bottom'?'PCB 底层':'PCB 顶层';
            const summary=pads?.status==='candidate'?
              `${origin} · ${pads.rows} 行 × ${pads.cols} 列 · 待核对`:pads?.message;
            const page=Object.entries(snap.pageRefs||{}).find(([,refs])=>refs.includes(ref))?.[0]||
              (snap.pages?.length===1?snap.pages[0]:'图页未知');
            const used=ep=>ep[0]===board.id && ep[1]===ref;
            const locked=spec.wires.some(w=>w.some(used)) || spec.declarations?.some(d=>used(d.endpoint))
              || !!spec.harness?.views?.[portId([board.id,ref])]
              || spec.harness?.mates?.some(m=>m.ports.includes(portId([board.id,ref])))
              || !!spec.harness?.layouts?.[portId([board.id,ref])];
            return `<label><input type="checkbox" data-port="${i}" value="${j}"
              ${spec.boards[i].connectors.includes(ref)?'checked':''} ${locked?'disabled':''}>
              <span><b>${esc(ref)}</b> · ${esc(page)} · ${pins.length} 针
              <small>${esc(pins.slice(0,5).map(p=>p.net||'未接').join(' / '))}${pins.length>5?' …':''}</small>
              ${summary?`<small>${esc(summary)}</small>`:''}</span></label>`;
          }).join('')}</section>`;
      }).join('')}</div>`,'编辑线束',async()=>{
      const missing=spec.boards.find(b=>!b.connectors.length);
      if(missing)throw Error('请为 '+missing.project+' 选择连接器。');
      const data=await api('inspect',{source:'offline',boards:spec.boards,snapshots:JSON.stringify(preview.snapshots)});
      compact=JSON.stringify(data.snapshots);
      wiring();
    },()=>{
      if((!spec.wires.length && !spec.declarations?.length) ||
          confirm('重新选择工程将清空当前接线和电气声明，继续吗？'))projects(!!input);
    });
    const update=()=>{
      spec.boards.forEach((board,i)=>{
        board.connectors=[...pane.querySelectorAll(`[data-port="${i}"]:checked`)].map(b=>preview.boards[i].selected[+b.value]);
      });
      $('guideStatus').textContent=`已选 ${pane.querySelectorAll('[data-port]:checked').length} 个接口`;
    };
    pane.querySelectorAll('[data-port]').forEach(b=>b.onchange=update);
    update();
  }
  function wiring() {
    const ports=spec.boards.flatMap(b=>b.connectors.map(ref=>{
      const pins=Object.values(preview.snapshots[b.project].netlist.components[ref].pinInfoMap)
        .sort((a,b)=>a.number.localeCompare(b.number,'en',{numeric:true}));
      return {id:b.id,ref,pins,label:b.id+' / '+ref+' · '+b.project};
    }));
    if(!ports[left])left=0;
    screen(2,`<div class="wireActions"><b>按实际线束添加导线</b><span class="grow"></span>
        <button id="saveSystem">下载清单</button><button id="saveBoards">下载快照</button></div>
      <div class="wireEdit">
        <div><select id="leftPort" aria-label="左侧连接器"></select><select id="leftPin" aria-label="左侧针脚"></select></div>
        ${icon('route')}
        <div><select id="rightPort" aria-label="右侧连接器"></select><select id="rightPin" aria-label="右侧针脚"></select></div>
        <button id="addWire">添加导线</button>
      </div>
      <div class="wireActions"><small>仅列出未占用的针脚。批量添加前请核对插头朝向。</small><span class="grow"></span>
        <button id="matchPins">按同针号添加</button></div>
      <div id="wireList" class="guideList"></div>
      <p class="tiny">使用当前快照，不写回工程。清单包含 ${spec.declarations?.length||0} 条端子声明。可在审查页点击针脚补充电气属性。</p>`,
      '运行审查',async()=>{
        if(!spec.wires.length)throw Error('请先添加至少一根板间导线。');
        const data={system:json(spec),snapshots:compact};
        await api('preflight',data);
      const title=spec.boards.map(b=>b.id).join(' + ');
      const item={...data,custom:true,name:previous?title+' · 副本':title,
          projects:spec.boards.map(b=>b.project),tag:'我的工程',wizard:preview};
        close();
        select(item,'offline');
      },connectors);
    $('saveSystem').onclick=()=>download('system.json',json(spec));
    $('saveBoards').onclick=()=>download('boards.json',compact);
    const endpoint=(port,pin)=>[port.id,port.ref,pin.number];
    const details=new Map();
    for(const p of ports)for(const pin of p.pins)details.set(key(endpoint(p,pin)),pin);
    function portOptions(){
      if(!ports[right] || ports[right].id===ports[left].id)
        right=ports.findIndex(p=>p.id!==ports[left].id);
      const options=ports.map((p,i)=>new Option(p.label,i));
      $('leftPort').replaceChildren(...options);
      $('leftPort').value=left;
      $('rightPort').replaceChildren(...ports.flatMap((p,i)=>p.id!==ports[left].id?[new Option(p.label,i)]:[]));
      $('rightPort').value=right;
      refresh();
    }
    const signal=p=>p.net||'未接';
    function display(ep) {
      return `<span><b>${esc(ep.join(' / '))}</b><small>${esc(signal(details.get(key(ep))))}</small></span>`;
    }
    let freeLeft,freeRight;
    function refresh(){
      $('formError').hidden=true;
      const used=new Set(spec.wires.flat().map(key));
      const free=p=>p.pins.filter(pin=>!used.has(key(endpoint(p,pin))));
      freeLeft=free(ports[left]);
      freeRight=free(ports[right]);
      for(const [id,pins] of [['leftPin',freeLeft],['rightPin',freeRight]]){
        $(id).replaceChildren(...pins.map((pin,i)=>new Option(pin.number+' · '+signal(pin),i)));
        if(!pins.length)$(id).add(new Option('针脚已用完',''));
        $(id).disabled=!pins.length;
      }
      $('addWire').disabled=!freeLeft.length || !freeRight.length;
      $('matchPins').disabled=!pairs().length;
      $('guideStatus').textContent=`${spec.wires.length} 根导线`;
      $('wireList').innerHTML=spec.wires.map(([a,b],i)=>`<div class="wireRow">${display(a)}${icon('route')}${display(b)}
        <button data-remove="${i}" aria-label="删除第 ${i+1} 根导线">删除</button></div>`).join('')||
          '<div class="guideEmpty">尚未接线 · 选择两端针脚后添加</div>';
    }
    function pairs(){
      const matching=new Map(freeRight.map(p=>[p.number,p]));
      return freeLeft.filter(p=>matching.has(p.number)).map(p=>[p,matching.get(p.number)]);
    }
    function add(a,b){spec.wires.push([endpoint(ports[left],a),endpoint(ports[right],b)]);}
    $('leftPort').onchange=e=>{left=+e.target.value;portOptions();};
    $('rightPort').onchange=e=>{right=+e.target.value;refresh();};
    $('addWire').onclick=()=>{
      add(freeLeft[+$('leftPin').value],freeRight[+$('rightPin').value]);
      refresh();
    };
    $('matchPins').onclick=()=>{for(const [a,b] of pairs())add(a,b);refresh();};
    $('wireList').onclick=e=>{
      const remove=e.target.closest('[data-remove]');
      if(remove){
        const [wire]=spec.wires.splice(+remove.dataset.remove,1);
        if(spec.harness?.wires){
          const removed=wireKey(...wire);
          spec.harness.wires=spec.harness.wires.filter(r=>wireKey(...r.endpoints)!==removed);
        }
        refresh();
      }
    };
    portOptions();
  }
  if(previous){
    spec=JSON.parse(previous.system);
    preview=previous.wizard;
    compact=previous.snapshots;
    wiring();
  }else projects();
}
