import {key, label, esc, rowPins} from './diagram.js';

const $=id=>document.getElementById(id);
const endpoint=p=>[p.board,p.ref,p.number];
const signals={
  POWER:{SOURCE:'供电输出',SINK:'负载输入',GND:'接地'},
  UART:{TX:'TX · 发送',RX:'RX · 接收',RTS:'RTS',CTS:'CTS'},
  GPIO:{IN:'输入',OUT:'输出',BIDIR:'双向'},
  I2C:{SDA:'SDA · 数据',SCL:'SCL · 时钟'},
  SPI:{MOSI:'MOSI',MISO:'MISO',SCK:'SCK',CS:'CS'},
  CAN:{H:'CAN_H',L:'CAN_L'}
};
const protocols={POWER:'电源与地',UART:'UART',GPIO:'GPIO',I2C:'I²C',SPI:'SPI',CAN:'CAN'};
const labels={declared:'已声明',conflict:'名称冲突',stale:'网络已变'};
const levels={
  output:['vol_max','voh_min','vout_max'],input:['vil_max','vih_min','vin_max']
};
function direction(d){
  if(d.protocol==='UART')return {TX:'output',RX:'input'}[d.signal];
  if(d.protocol==='GPIO'){
    if(d.signal==='IN')return 'input';
    if(d.signal==='OUT'&&d.drive==='push_pull')return 'output';
  }
  if(d.protocol==='SPI'&&d.spi_role&&d.signal)
    return (d.spi_role==='controller')!==(d.signal==='MISO')?'output':'input';
}

function initial(p){
  const f=p.declaration||{}, pu=f.pullup;
  return {protocol:f.protocol,signal:f.signal,source:f.source,spi_role:f.spi_role,drive:f.drive,
    minV:f.range_v?.[0],maxV:f.range_v?.[1],max_current_ma:f.max_current_ma,load_ma:f.load_ma,
    termination:f.can_termination_ohm===null?'none':f.can_termination_ohm!=null?'present':'',
    resistance:f.can_termination_ohm,
    pull:!pu?'':pu.ohm===null?'none':'present',ohm:pu?.ohm,rail:pu?.rail,
    minR:pu?.window_ohm[0],maxR:pu?.window_ohm[1],...f.logic_mv};
}
const filled=v=>v!==undefined && v!==null && String(v).trim()!=='';
function fields(d,p){
  if(d.remove)return null;
  if(!p.net)throw Error('该针脚没有网络，不能绑定声明');
  if(!d.protocol || !d.signal)throw Error('请选择接口类型和端子角色');
  if(!d.source?.trim())throw Error('请填写声明依据');
  const {protocol,signal}=d;
  const result={protocol,signal,source:d.source.trim()};
  function number(k,decimal=false){
    if(!filled(d[k]))throw Error('请补齐同一组参数，或将整组留空');
    const v=Number(d[k]);
    if(!Number.isFinite(v) || Math.abs(v)>Number.MAX_SAFE_INTEGER)throw Error('数值超出范围');
    if(!decimal&&(!Number.isSafeInteger(v)||v<0))throw Error('请填写非负整数');
    return v;
  }
  if(protocol==='POWER'&&signal!=='GND'){
    if(filled(d.minV)||filled(d.maxV)){
      result.range_v=[number('minV',true),number('maxV',true)];
      if(result.range_v[0]>result.range_v[1])throw Error('电压下限不能高于上限');
    }
    const k=signal==='SOURCE'?'max_current_ma':'load_ma';
    if(filled(d[k]))result[k]=number(k);
    if(result.max_current_ma===0)throw Error('供电能力必须大于零');
  }
  if(protocol==='SPI'&&d.spi_role)result.spi_role=d.spi_role;
  if(protocol==='GPIO'&&signal==='OUT'&&d.drive)result.drive=d.drive;
  if(protocol==='CAN'&&signal==='H'&&d.termination){
    result.can_termination_ohm=d.termination==='none'?null:number('resistance');
    if(result.can_termination_ohm===0)throw Error('终端电阻必须大于零');
  }
  if(protocol==='I2C'&&d.pull){
    if(!d.rail?.trim())throw Error('请填写上拉电源网络');
    const range=[number('minR'),number('maxR')],ohm=d.pull==='none'?null:number('ohm');
    if(!range[0]||range[0]>range[1]||ohm===0)throw Error('请核对上拉阻值及允许范围');
    result.pullup={rail:d.rail.trim(),ohm,window_ohm:range};
  }
  const keys=levels[direction(d)];
  if(keys?.some(k=>filled(d[k])))result.logic_mv=Object.fromEntries(keys.map(k=>[k,number(k)]));
  return result;
}

function form(d,p){
  function select(k,title,options,empty='未指定'){
    return `<label>${title}<select data-field="${k}"><option value="">${empty}</option>${
      Object.entries(options).map(([value,text])=>`<option value="${value}" ${d[k]===value?'selected':''}>${text}</option>`).join('')
    }</select></label>`;
  }
  function input(k,title,placeholder='',type='number'){
    return `<label>${title}<input type="${type}" step="any" data-field="${k}" value="${esc(d[k])}" placeholder="${placeholder}"></label>`;
  }
  const {protocol,signal}=d;
  let detail='';
  if(protocol==='POWER'&&signal&&signal!=='GND'){
    detail=input('minV','电压下限（V）')+input('maxV','电压上限（V）')+
      (signal==='SOURCE'?input('max_current_ma','最大供电电流（mA）'):input('load_ma','负载电流（mA）'));
  }
  if(protocol==='GPIO'&&signal==='OUT')detail=select('drive','驱动方式',{push_pull:'推挽',open_drain:'开漏'});
  if(protocol==='SPI')detail=select('spi_role','设备角色',{controller:'控制器',peripheral:'外设'});
  if(protocol==='CAN'&&signal==='H'){
    detail=select('termination','CAN 终端',{present:'装有终端电阻',none:'确认无终端电阻'},'未知');
    if(d.termination==='present')detail+=input('resistance','终端电阻（Ω）');
  }
  if(protocol==='I2C'){
    detail=select('pull','本端上拉',{present:'有上拉电阻',none:'确认无本地上拉'},'未知');
    if(d.pull){
      detail+=input('rail','上拉电源网络','按原理图填写','text');
      if(d.pull==='present')detail+=input('ohm','上拉电阻（Ω）');
      detail+=input('minR','等效阻值下限（Ω）')+input('maxR','等效阻值上限（Ω）');
    }
  }
  const keys=levels[direction(d)];
  if(keys)detail+=`<small class="elWide">逻辑电平（mV） · 可选，三项须一同填写</small>`+
    keys.map(k=>input(k,k.toUpperCase())).join('');
  const hint=p.hint;
  const candidate=hint.status==='candidate';
  const advice=candidate?`${protocols[hint.protocol]} · ${signals[hint.protocol][hint.signal]||'请确认方向'}`:
    hint.status==='ambiguous'?'针名与网络提示不一致，请人工核对':'未识别角色，请按原理图填写';
  const reason=hint.evidence.map(e=>(e.field==='net'?'网络 ':'针名 ')+e.label).join(' / ');
  return `<div class="elNet"><span>${esc(label(endpoint(p)))}</span><strong>${esc(p.net||'无网络')}</strong></div>
    ${p.declaration?.status==='stale'?`<p class="elWarn">原声明绑定 ${esc(p.declaration.net)}，请按当前网络重新核实。</p>`:''}
    ${d.remove?'<p>已标记移除，保存后该端子将失去原有声明。</p>':!p.net?'<p>该针脚没有网络，无法添加电气声明。</p>':`
      <div class="elHint"><span>信号建议　${advice}<small>${esc(reason)}</small></span>
      ${candidate?'<button id="adopt">采用建议</button>':''}</div>
      <div class="elFields">
        ${select('protocol','接口类型',protocols,'选择接口')}
        ${select('signal','端子角色',signals[protocol]||{},'选择角色')}
        ${detail}
        <div class="elWide">${input('source','声明依据（必填）','原理图页码、器件手册或明确标注的测试假设','text')}</div>
      </div>`}
      <div class="elTools"><button id="resetPin" class="plain">还原本针</button>
      ${p.declaration&&!d.remove?'<button id="removePin" class="plain">移除声明</button>':''}</div>`;
}

export function openElectrical({api,dialog,close,icon,graph,id,endpoint:start,apply}){
  const wired=new Set(graph.wires.flat().map(key));
  const pins=[...graph.pins].sort((a,b)=>Number(wired.has(key(endpoint(b))))-Number(wired.has(key(endpoint(a)))));
  let index=Math.max(0,pins.findIndex(p=>key(endpoint(p))===key(start)));
  const edits=new Map();
  let timer,revision=0,pending=Promise.resolve(),saving=false;
  dialog('电气属性',`<div id="electric">
      <div class="elSide">
        <label class="search">${icon('search')}<input type="search" id="pinSearch" placeholder="搜索板卡、针脚或网络" aria-label="搜索针脚"></label>
        <div id="pinList"></div>
      </div>
      <div class="elRight"><div id="elEditor"></div>
        <div id="elPreview" role="status"></div>
      </div>
    </div>`,'保存副本并审查',save);
  const pane=$('electric'), modal=$('modal'), button=$('confirm');
  const alive=()=>pane.isConnected&&modal.open;
  const changed=document.createElement('small');
  changed.id='pinChanges';
  $('buttons').prepend(changed);
  function pinList(){
    const search=$('pinSearch').value.trim().toLowerCase();
    $('pinList').innerHTML=pins.map((p,i)=>{
      const title=label(endpoint(p)), status=edits.has(i)?'已修改':labels[p.declaration?.status]||'未声明';
      if(![title,p.net,p.name,status].some(v=>v?.toLowerCase().includes(search)))return '';
      return `<button data-terminal="${i}" aria-pressed="${i===index}" class="${edits.has(i)?'edited':''}">
        <b>${esc(title)}</b><small>${status}</small><span>${esc(p.net||'无网络')}</span></button>`;
    }).join('')||'<p>找不到对应针脚</p>';
  }
  function changes(){
    return [...edits].map(([i,d])=>{
      const p=pins[i];
      try{
        if(d.invalid?.length)throw Error('请填写有效的数值');
        return {endpoint:endpoint(p),net:p.net,fields:fields(d,p)};
      }catch(e){throw Error(label(endpoint(p))+' · '+e.message);}
    });
  }
  function summary(rows){
    const count=status=>rows.filter(r=>r.status===status).length;
    const pin=key(endpoint(pins[index]));
    const data={...graph,review:rows};
    const related=rows.filter((r,i)=>rowPins(data,i).has(pin));
    const advice=related.flatMap(r=>r.findings).filter(f=>f.level!=='info');
    const reason=advice.length?advice.map(f=>esc(f.code+' · '+f.reason)).join('<br>'):
      related.length?'该针脚相关检查未见冲突。':'当前针脚未参与跨板审查。';
    $('elPreview').innerHTML=`<div><b>整图预览</b>
      <span class="badge error">冲突 ${count('error')}</span>
      <span class="badge unknown">待确认 ${count('unknown')}</span>
      <span class="badge">未见冲突 ${count('no_conflict')}</span></div>
      <small>${reason}</small>`;
  }
  function schedule(){
    clearTimeout(timer);
    const version=++revision;
    button.disabled=true;
    $('formError').hidden=true;
    changed.textContent=`已修改 ${edits.size} 个针脚 · 仅保存到本机副本`;
    const output=$('elPreview');
    if(!edits.size){summary(graph.review);return;}
    const invalid=e=>{output.innerHTML=`<span class="elWarn">${esc(e.message)}</span>`;};
    let patch;
    try{patch=changes();}catch(e){invalid(e);return;}
    output.textContent='正在复查整图…';
    timer=setTimeout(()=>{
      pending=pending.then(async()=>{
        if(!alive()||revision!==version)return;
        try{
          const value=await api('electrical',{action:'preview',id,changes:patch});
          if(!alive()||revision!==version)return;
          summary(value.review);
          button.disabled=false;
        }catch(e){if(alive()&&revision===version)invalid(e);}
      });
    },220);
  }
  function edit(){
    const p=pins[index], d=edits.get(index)||initial(p);
    $('elEditor').innerHTML=form(d,p);
    const touch=redraw=>{
      edits.set(index,d);
      if(redraw)edit();
      else {pinList();schedule();}
    };
    const role=(protocol,signal)=>{
      if(protocol!==d.protocol||signal!==d.signal){
        const source=d.source;
        for(const k of Object.keys(d))delete d[k];
        Object.assign(d,{protocol,signal,source});
      }
      touch(true);
    };
    for(const input of $('elEditor').querySelectorAll('[data-field]')){
      const name=input.dataset.field;
      input[input.tagName==='SELECT'?'onchange':'oninput']=()=>{
        if(name==='protocol')return role(input.value,'');
        if(name==='signal')return role(d.protocol,input.value);
        if(name==='drive'||name==='spi_role'){
          for(const k of Object.values(levels).flat())delete d[k];
        }
        d[name]=input.value;
        d.invalid=[...$('elEditor').querySelectorAll('input:invalid')].map(e=>e.dataset.field);
        touch(input.tagName==='SELECT');
      };
    }
    if($('adopt'))$('adopt').onclick=()=>{
      const h=p.hint;
      role(h.protocol,signals[h.protocol][h.signal]?h.signal:d.protocol===h.protocol?d.signal:'');
    };
    $('resetPin').onclick=()=>{edits.delete(index);edit();};
    if($('removePin'))$('removePin').onclick=()=>{edits.set(index,{remove:true});edit();};
    pinList();
    schedule();
  }
  async function save(){
    saving=true;
    pane.inert=true;
    $('cancel').disabled=$('close').disabled=true;
    modal.oncancel=e=>e.preventDefault();
    try {
      const value=await api('electrical',{id,action:'save',changes:changes()});
      close();
      await apply(value);
    }finally{
      saving=false;pane.inert=false;
      $('cancel').disabled=$('close').disabled=false;
      modal.oncancel=null;
    }
  }
  $('pinList').onclick=e=>{
    const entry=e.target.closest('[data-terminal]');
    if(!entry||saving)return;
    index=+entry.dataset.terminal;
    edit();
    $('pinList').querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
  };
  $('pinSearch').oninput=pinList;
  edit();
  $('pinList').querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});
}
