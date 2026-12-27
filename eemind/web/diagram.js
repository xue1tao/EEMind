// A port is an instance and a connector. Net names never identify cross-board wires.
export const key = ep => JSON.stringify(ep);
export const label = ep => ep.join('/');
export const esc = text => String(text ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
const order = (a,b) => a[2].localeCompare(b[2], 'en', {numeric:true});
export function scopes(graph) {
  const entries = new Map();
  for (const [a,b] of graph.wires) {
    const direct = key([a.slice(0,2), b.slice(0,2)]);
    const reverse = key([b.slice(0,2), a.slice(0,2)]);
    if (!entries.has(direct) && !entries.has(reverse)) entries.set(direct, []);
    if (entries.has(direct)) entries.get(direct).push([a,b]);
    else entries.get(reverse).push([b,a]);
  }
  return [...entries.values()].map(wires => ({
    id:key(wires[0].map(ep=>key(ep.slice(0,2))).sort()), wires,
    left:wires.map(w=>w[0]).sort(order), right:wires.map(w=>w[1]).sort(order)
  }));
}

// A device can be declared on J2 while the harness uses a J1 tap on the same net.
export function rowPins(graph, index) {
  const row=graph.review[index];
  return new Set(row?(row.groups||[row.group]).flatMap(g=>graph.groups[g-1]).map(key):[]);
}

export function problems(graph) {
  const map = new Map();
  const rank = {no_conflict:0,unknown:1,error:2};
  graph.review.forEach((row,index) => {
    for (const pin of rowPins(graph,index)) {
      const last = map.get(pin);
      if (!last || rank[last.status] < rank[row.status]) map.set(pin, {status:row.status, index});
    }
  });
  return map;
}

function chip(x, y, side) {
  const col = side ? '#1777cc' : '#008e89';
  const pins = Array.from({length:5}, (_,i)=>`<path d="M${16+i*4} 10v5m0 21v5M10 ${17+i*4}h5m21 0h5" stroke="#aac7d2" stroke-width="2.2"/>`).join('');
  return `<g transform="translate(${x},${y})">
    <rect x="0" y="0" width="50" height="50" rx="7" fill="${col}" stroke="#a1eadf" stroke-opacity=".45"/>
    <path d="M5 12h4l4 4m-8 8h7m-7 9h4l5-5M39 7v5l-5 5M21 38v6h10l5-5M8 38v4h7M37 23h9" stroke="#fff" stroke-opacity=".4" fill="none"/>
    ${pins}<rect x="14" y="14" width="22" height="22" rx="3" fill="#122333" stroke="#0c1621"/>
    <rect x="16" y="16" width="18" height="18" rx="1.5" fill="#26394b"/>
    <circle cx="19" cy="19" r="1.5" fill="#8299a9"/>
    <g fill="#ffd878"><circle cx="6" cy="6" r="2.3"/><circle cx="44" cy="44" r="2.3"/>
    <path d="M13 4h6v4h-6zm9 0h6v4h-6zm20 24h5v4h-5zm0-7h5v4h-5z"/></g>
  </g>`;
}

function lockIcon(locked) {
  return `<path d="M-4 -1v-3a4 4 0 0 1 8 0${locked?'v3':''}"/>
    <rect x="-6" y="-1" width="12" height="9" rx="2"/><path d="M0 2v3"/>`;
}

const palette = {no_conflict:'#41d8bf', error:'#ff7775', unknown:'#ffc163'};
export function diagram(graph, scope, locks, focus, solved, compact) {
  if (!scope) return '<div class="noview">清单中没有导线。请在求解约束中导入端子配对范围。</div>';
  const pins = new Map(graph.pins.map(p=>[key([p.board,p.ref,p.number]), p]));
  const problemsByPin = problems(graph);
  const height = 139 + 42 * scope.left.length;
  const y = i => 130+i*42;
  const selected = rowPins(graph,focus);
  if (compact) return compactDiagram(scope, pins, problemsByPin, locks, selected, solved);
  function board(side, list) {
    const [id,ref] = list[0];
    const project = graph.boards.find(b => b.id===id).project;
    const x = side ? 686 : 48;
    const name = project.length>20 ? project.slice(0,18)+'…' : project;
    const inst = id.length > 18 ? id.slice(0,16)+'…' : id;
    const terminal = side ? 686 : 338;
    return `<g>
      <rect x="${x}" y="23" width="290" height="${height-46}" rx="13" fill="#16273d" stroke="#405572"/>
      ${chip(x+18,40,side)}
      <text x="${x+82}" y="60" font-size="17" font-weight="650" fill="#f1f6ff">${esc(name)}<title>${esc(project)}</title></text>
      <text x="${x+82}" y="82" font-size="13" fill="#a7bcd4">${esc(inst)}　·　${esc(ref)}</text>
      <path d="M${x} 105h290" stroke="#354b63"/>
      ${list.map((end,i) => {
        const net = pins.get(key(end))?.net || '未命名';
        const status = problemsByPin.get(key(end))?.status || 'unknown';
        const color = palette[status];
        const active = selected.has(key(end));
        const num = end[2];
        return `<g class="terminal" data-pin="${esc(key(end))}" role="button" tabindex="0" aria-label="编辑电气属性 ${esc(label(end))}">
          <title>${esc(label(end))} · ${esc(net)}</title>
          <rect x="${x+7}" y="${y(i)-17}" width="276" height="34" rx="5" fill="${color}" opacity="${active?'.17':'0'}"/>
          <rect x="${x+(side?17:237)}" y="${y(i)-12}" width="36" height="24" rx="5" fill="#273c56"/>
          <text class="code" x="${x+(side?35:255)}" y="${y(i)+5}" text-anchor="middle" fill="#d6e2f1" font-size="14">${esc(num.length>4?'…':num)}</text>
          <text class="code" x="${x+(side?70:220)}" y="${y(i)+5}" text-anchor="${side?'start':'end'}" font-size="15" fill="${status==='no_conflict'?'#e0eaf7':color}">${esc(net.length>20 ? net.slice(0,18)+'…' : net)}</text>
          <circle cx="${terminal}" cy="${y(i)}" r="5.2" fill="#142436" stroke="${color}" stroke-width="2.8"/>
        </g>`;
      }).join('')}
    </g>`;
  }
  const controls = [];
  const wires = scope.wires.map(([a,b], i) => {
    const y1 = y(scope.left.findIndex(p=>key(p)===key(a)));
    const y2 = y(scope.right.findIndex(p=>key(p)===key(b)));
    const {status,index} = problemsByPin.get(key(a)) || {status:'unknown',index:-1};
    const color = palette[status];
    const active = selected.has(key(a));
    const d = `M338 ${y1} H407 C497 ${y1} 527 ${y2} 617 ${y2} H686`;
    const locked = locks.has(key([a,b]));
    const warning = status!=='no_conflict';
    const badge = warning ? `<g transform="translate(617,${y2})">
      <circle r="11" fill="#192737" stroke="${color}" stroke-width="1.6"/>
      <text text-anchor="middle" y="5" font-size="15" font-weight="bold" fill="${color}">${status==='error'?'!':'?'}</text></g>` : '';
    const text = (locked?'解除锁定 ':'锁定 ')+label(a)+' → '+label(b);
    if (!solved || locked) controls.push(`<g class="padlock ${locked?'closed':''}" transform="translate(401,${y1})"
        ${solved?'':`role="button" tabindex="0" data-lock="${i}" aria-label="${esc(text)}" aria-pressed="${locked}"`}>
        <title>${solved?'已锁定':esc(text)}</title><circle r="14" fill="#142538" stroke="${locked?'#7591ad':'#415570'}"/>
        <g fill="none" stroke="${locked?'#dae8fb':'#95adc7'}" stroke-width="1.6" stroke-linecap="round">${lockIcon(locked)}</g></g>`);
    return `<g class="wire" data-row="${index}" opacity="${selected.size && !active?'.46':'1'}">
      <title>${esc(label(a)+' ↔ '+label(b))}</title>
      <path d="${d}" fill="none" stroke="#101d30" stroke-width="9"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="${active?4:2.4}" ${warning?'stroke-dasharray="8 5"':''}/>
      <path d="${d}" fill="none" stroke="transparent" stroke-width="17"/>${badge}</g>`;
  });
  return `<svg class="graph" viewBox="0 0 1024 ${height}" role="group" aria-label="线束拓扑图">
    ${wires.join('')}${board(false,scope.left)}${board(true,scope.right)}${controls.join('')}</svg>`;
}
function compactDiagram(scope, pins, byPin, locks, selected, solved) {
  const y=i=>86+i*48;
  const h=75+scope.left.length*48;
  const short=s=>s.length>13?s.slice(0,12)+'…':s;
  const boards=[scope.left,scope.right].map((list,side)=>{
    const x=side?268:8;
    return `<rect x="${x}" y="10" width="144" height="${h-20}" rx="9" fill="#16273d" stroke="#405572"/>
      <text x="${x+72}" y="34" text-anchor="middle" fill="#fff" font-weight="650" font-size="15">${esc(short(list[0][0]))}</text>
      <text x="${x+72}" y="53" text-anchor="middle" fill="#adbfda" font-size="12">${esc(short(list[0][1]))}</text>
      ${list.map((pin,i)=>{
        const net=pins.get(key(pin)).net||'未命名';
        const color=palette[byPin.get(key(pin))?.status||'unknown'];
        return `<g class="terminal" data-pin="${esc(key(pin))}" role="button" tabindex="0" aria-label="编辑电气属性 ${esc(label(pin))}"><title>${esc(label(pin)+' · '+net)}</title>
          <rect x="${x+5}" y="${y(i)-17}" width="134" height="34" rx="4" fill="${color}" opacity="${selected.has(key(pin))?'.18':'0'}"/>
          <text class="code" x="${x+(side?36:108)}" y="${y(i)+5}" text-anchor="${side?'start':'end'}" fill="#e3eefa">${esc(net.length>10?net.slice(0,9)+'…':net)}</text>
          <text class="code" x="${x+(side?17:127)}" y="${y(i)+5}" text-anchor="middle" fill="${color}">${esc(pin[2].length>3?'…':pin[2])}</text>
        </g>`;
      }).join('')}`;
  });
  const wires=scope.wires.map(([a,b],i)=>{
    const from=y(scope.left.findIndex(p=>key(p)===key(a)));
    const to=y(scope.right.findIndex(p=>key(p)===key(b)));
    const {index,status}=byPin.get(key(a))||{index:-1,status:'unknown'};
    const color=palette[status], locked=locks.has(key([a,b]));
    const d=`M152 ${from}H185C224 ${from} 218 ${to} 268 ${to}`;
    return `<g data-row="${index}" class="wire">
      <path d="${d}" fill="none" stroke="#101d30" stroke-width="9"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="2.5" ${status==='no_conflict'?'':'stroke-dasharray="6 4"'}/>
      <path d="${d}" fill="none" stroke="transparent" stroke-width="18"/></g>
      ${solved&&!locked?'':`<g class="padlock" transform="translate(181,${from})"
      ${solved?'':`role="button" aria-label="${locked?'解除锁定':'锁定'} ${esc(label(a))}" aria-pressed="${locked}" tabindex="0" data-lock="${i}"`}>
      <circle r="18" fill="#132337" stroke="${color}"/><g transform="scale(1.25)" stroke="${locked?'white':'#9ab4cc'}" stroke-width="1.6" fill="none">${lockIcon(locked)}</g></g>`}`;
  });
  return `<svg class="graph" viewBox="0 0 420 ${h}" role="group" aria-label="接线拓扑">${boards.join('')}${wires.join('')}</svg>`;
}
