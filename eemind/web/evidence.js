// Display backend results without guessing thresholds from a board name or supply rail.
import {key, esc, label} from './diagram.js';
import {mateEvidence} from './mating.js';

function margins(levels, pins) {
  const tx=pins.get(key(levels.driver)).declaration.logic_mv;
  const rx=pins.get(key(levels.receiver)).declaration.logic_mv;
  const metrics=[
    ['高电平裕量','VOH min',tx.voh_min,'VIH min',rx.vih_min,levels.high_mv],
    ['低电平裕量','VIL max',rx.vil_max,'VOL max',tx.vol_max,levels.low_mv],
    ['输入上限余量','VIN max',rx.vin_max,'VOUT max',tx.vout_max,levels.headroom_mv]
  ];
  return `<div class="lv-path">${esc(label(levels.driver))}　→　${esc(label(levels.receiver))}</div>
    <div class="lv-metrics">${metrics.map(([name,a,x,b,y,value],i)=>{
      const color=value<0?'error':value===0 && i<2?'unknown':'no_conflict';
      return `<div><div>${name}<code>${a} − ${b}</code><code>${x} − ${y} mV</code></div>
        <span class="badge ${color}">${value>0?'+':''}${value} mV</span></div>`;
    }).join('')}</div>
    <p>仅核对声明的直流门限和上限。高、低电平裕量为零时需复核，未验证瞬态、时序或实物。</p>`;
}

function terminal(pin,ep) {
  const fact=pin.declaration;
  const values=[];
  if(fact?.range_v)values.push(fact.range_v.join(' – ')+' V');
  if(fact?.max_current_ma!=null)values.push('可供 '+fact.max_current_ma+' mA');
  if(fact?.signal==='SINK')values.push(fact.load_ma==null?'负载未声明':'负载 '+fact.load_ma+' mA');
  if(fact?.logic_mv)for(const [k,v] of Object.entries(fact.logic_mv))values.push(k.toUpperCase()+' '+v+' mV');
  const name=fact?fact.protocol+' '+fact.signal:'未声明';
  const state={declared:'已声明',stale:'网名已过期',conflict:'声明冲突'};
  return `<div class="ev-pin"><b>${esc(label(ep))}</b><strong>${esc(name)}</strong>
    <div>${esc(pin.page||'未标注图页')} · ${esc(pin.net??'无网络')}</div>
    ${values.length?'<div>'+esc(values.join(' · '))+'</div>':''}
    <small>${fact?esc(state[fact.status]+' · '+fact.source):'缺少端子声明'}</small></div>`;
}

export function evidence(graph,row) {
  if (row.kind==='mating') return mateEvidence(row,graph.harness.mates.find(m=>m.ports[0]===row.ports[0]));
  const pins=new Map(graph.pins.map(p=>[key([p.board,p.ref,p.number]),p]));
  const endpoints=row.levels?[row.levels.driver,row.levels.receiver]:row.endpoints;
  const power=endpoints.some(ep=>pins.get(key(ep)).declaration?.protocol==='POWER');
  const note=power?'同一板内电源网络的重复引出仅计一次。':
    !row.levels?'本组未计算电平裕量。请结合端子类型和声明完整性复核。':'';
  const trace=graph.evidence?.[graph.review.indexOf(row)];
  const reasons=row.findings.map((f,i)=>{
    const check=trace?.checks[i];
    return `<p><b>${esc(check?.id || f.code)}</b>　${esc(f.reason)} ${esc(check?.action || '')}</p>`;
  }).join('') + (trace?.related_groups.length ? `<p>相关组 ${esc(trace.related_groups.join('、'))}</p>` : '');
  return `<div class="evidence">${reasons||'<p>按当前声明及已执行的规则，未发现冲突。</p>'}
    ${row.levels?margins(row.levels,pins):''}
    <h3>端子与声明来源</h3>
    ${endpoints.map(ep=>terminal(pins.get(key(ep)),ep)).join('')}
    ${note?'<p>'+note+'</p>':''}</div>`;
}
