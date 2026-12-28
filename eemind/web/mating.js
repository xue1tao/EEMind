// Mating assumptions are opt-in. Never infer a direct pair from harness wiring.
import {esc, key, label} from './diagram.js';

const $ = id=>document.getElementById(id);
const states = {error:'对插冲突',unknown:'待确认',no_conflict:'未见对插冲突'};
const contacts = {pin:'插针',socket:'插孔'};
const pairLabel = mate=>mate.ports.map(esc).join(' ↔ ');
const badge = row=>`<span class="badge ${row.status}">${states[row.status]}</span>`;

export function mateEvidence(row,mate) {
  const comparison=row.mapping.map(m=>{
    const ok=key(m.expected)===key(m.declared);
    const result=!m.declared?'未声明':ok?'一致':'错位';
    return `<tr><td>${m.slot}</td><td>${esc(m.left[2])}</td><td>${esc(m.expected[2])}</td>
      <td>${!m.declared?'—':esc(m.declared.slice(0,2).join('/')===mate.ports[1]?m.declared[2]:label(m.declared))}</td>
      <td class="${ok?'fitGood':'fitBad'}">${result}</td></tr>`;
  }).join('');
  return `<div class="mateEvidence">
    <div class="mateLine">${badge(row)} <b>${pairLabel(mate)}</b></div>
    <p>以 A 端为准。B 端插接面先左右镜像，再顺时针转 ${mate.rotation_deg}°。</p>
    <div class="mateProfiles">${mate.ports.map((port,i)=>`<div><b>${i?'B':'A'} · ${esc(port)}</b>
      <span>${esc(mate.families?.[i]||'系列未知')} · ${contacts[mate.contacts?.[i]]||'触点未知'}</span></div>`).join('')}</div>
    ${comparison?`<div class="mateScroll"><table><thead><tr><th>格位</th><th>A 针</th><th>B 应接</th>
      <th>实际声明</th><th>结果</th></tr></thead><tbody>${comparison}</tbody></table></div>`:''}
    ${row.findings.filter(f=>f.code!=='FIT-09').map(f=>`<p><b>${esc(f.code)}</b>　${esc(f.reason)}</p>`).join('')}
    ${row.findings.some(f=>f.code==='FIT-09')?'<p><b>FIT-09</b>　请按图纸核对两端插接面针序。切换正视和背视只改变观察方向。</p>':''}
    <small>核对依据　${esc(mate.source||'未标注')}。仅检查声明的几何与配接条件，请另核实外壳、尺寸公差和额定值。</small></div>`;
}

function editMate(ids,mate,dialog,close,apply) {
  // Preserve the declared A/B order even if the user swaps the canvas sides.
  const ports=mate?.ports||ids;
  dialog('直接对插设置',`<div id="mateForm">
    <p>仅用于两个连接器直接插合。普通线束、转接板或两端不同的线缆无需启用。</p>
    <div class="mateProfiles">${ports.map((p,i)=>`<div><b>${i?'B':'A'} · ${esc(p)}</b>
      <label>配接系列代号<input id="family${i}" maxlength="80" placeholder="按配套表填写"
        value="${esc(mate?.families?.[i]||'')}"></label>
      <label>触点类型<select id="contact${i}"><option value="">未知</option>
        <option value="pin">插针</option><option value="socket">插孔</option></select></label></div>`).join('')}</div>
    <label>B 端左右镜像后，按 A 端视角顺时针旋转<select id="mateAngle">
      ${[0,90,180,270].map(a=>`<option value="${a}">${a}°</option>`).join('')}</select></label>
    <label>核对依据（可选）<input id="mateSource" maxlength="256" value="${esc(mate?.source||'')}" placeholder="器件手册或配套表编号"></label>
    <small>同一配接系列请填写相同代号。插接面、间距与键位在「编辑针位」中设置。此操作保留原连接关系；直接对插触点不计入裁线。</small>
    ${mate?'<button id="removeMate">取消直接对插，恢复为线束</button>':''}</div>`,
    mate?'应用并复查':'启用直接对插',()=>{
      const result={ports,rotation_deg:Number($('mateAngle').value),
        families:ports.map((_,i)=>$('family'+i).value.trim()||null),
        contacts:ports.map((_,i)=>$('contact'+i).value||null)};
      const source=$('mateSource').value.trim();
      if(source) result.source=source;
      apply(result);close();
    });
  $('mateAngle').value=mate?.rotation_deg??0;
  for(let i=0;i<2;i++) $('contact'+i).value=mate?.contacts?.[i]||'';
  if(mate) $('removeMate').onclick=()=>{apply(null);close();};
}

export function matePanel({box,ids,mates,index,graph,designer,design,dialog,close}) {
  const mate=mates[index];
  if(!design && !mate) return;
  const busy=design && designer.isPending();
  const row=!busy && mate && graph.review?.find(r=>r.kind==='mating' && r.ports[0]===mate.ports[0]);
  const occupied=!mate && mates.find(m=>ids.some(id=>m.ports.includes(id)));
  const panel=document.createElement('section');
  panel.className='matePanel';
  const issue=row?.findings?.[0];
  const summary=mate?`<b>直接对插 · ${mate.rotation_deg}°</b>${row?badge(row):'等待整图复查'}`:
    occupied?`<span>已有对插关系　${pairLabel(occupied)}</span>`:
    '<b>普通线束</b><span>两端独立，不比较插接面</span>';
  panel.innerHTML=`<div class="mateLine">${summary}<span class="grow"></span>
    ${row?'<button id="mateDetails">逐针对照</button>':''}
    ${design && !occupied?`<button id="editMate">${mate?'对插设置':'设置直接对插'}</button>`:''}</div>
    ${issue?`<div class="mateReason"><b>${esc(issue.code)}</b>　${esc(issue.reason)}
      ${row.findings.length>1?' · 共 '+row.findings.length+' 项':''}</div>`:''}`;
  box.append(panel);
  if(row) $('mateDetails').onclick=()=>dialog('插接面逐针对照',mateEvidence(row,mate));
  if(design && !occupied) $('editMate').onclick=()=>editMate(ids,mate,dialog,close,v=>designer.setMate(index,v));
}
