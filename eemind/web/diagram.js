// A port is an instance and a connector. Net names never identify cross-board wires.
export const key = ep => JSON.stringify(ep);
export const label = ep => ep.join('/');
export const portId = ep => ep[0] + '/' + ep[1];
export const wireKey = (a, b) => {
  const ka = key(a), kb = key(b);
  return ka <= kb ? ka + '|' + kb : kb + '|' + ka;
};
export const esc = text => String(text ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));

const order = (a, b) => a[2].localeCompare(b[2], 'en', {numeric:true});

export const COLOR_SWATCHES = {
  BK: {name:'黑', hex:'#1f2937'},
  BN: {name:'棕', hex:'#7c4a21'},
  RD: {name:'红', hex:'#dc2626'},
  OG: {name:'橙', hex:'#ea580c'},
  YE: {name:'黄', hex:'#eab308'},
  GN: {name:'绿', hex:'#16a34a'},
  BU: {name:'蓝', hex:'#2563eb'},
  VT: {name:'紫', hex:'#7c3aed'},
  GY: {name:'灰', hex:'#64748b'},
  WH: {name:'白', hex:'#f8fafc'},
  PK: {name:'粉', hex:'#ec4899'},
  TQ: {name:'青', hex:'#0891b2'}
};

export function allPorts(graph) {
  const boards = new Map(graph.boards.map(b => [b.id, b.project]));
  const map = new Map();
  for (const p of graph.pins) {
    const id = p.board + '/' + p.ref;
    if (!map.has(id)) {
      map.set(id, {id, board:p.board, ref:p.ref, project:boards.get(p.board) || p.board, pins:[]});
    }
    map.get(id).pins.push([p.board, p.ref, p.number]);
  }
  for (const port of map.values()) port.pins.sort(order);
  return [...map.values()];
}

export function scopes(graph) {
  const entries = new Map();
  for (const [a, b] of graph.wires) {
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
  const row = graph.review[index];
  return new Set(row ? (row.groups || [row.group]).flatMap(g => graph.groups[g-1]).map(key) : []);
}

export function problems(graph) {
  const map = new Map();
  const rank = {no_conflict:0, unknown:1, error:2};
  graph.review.forEach((row, index) => {
    for (const pin of rowPins(graph, index)) {
      const last = map.get(pin);
      if (!last || rank[last.status] < rank[row.status]) map.set(pin, {status:row.status, index});
    }
  });
  return map;
}

function specIndex(graph, override) {
  if (override instanceof Map) return override;
  const map = new Map();
  for (const item of graph.harness?.wires || []) {
    map.set(wireKey(item.endpoints[0], item.endpoints[1]), item);
  }
  return map;
}

function specBadgeText(spec) {
  if (!spec) return '';
  const parts = [];
  if (spec.color) parts.push(spec.color);
  if (spec.gauge) parts.push(spec.gauge);
  if (!parts.length && spec.length_mm != null) parts.push(spec.length_mm + 'mm');
  return parts.join(' · ');
}

function specTitle(spec) {
  if (!spec) return '';
  const parts = [];
  if (spec.color) {
    const cn = COLOR_SWATCHES[spec.color]?.name;
    parts.push(cn ? `${spec.color}(${cn})` : spec.color);
  }
  if (spec.gauge) parts.push(spec.gauge);
  if (spec.length_mm != null) parts.push(spec.length_mm + 'mm');
  if (spec.note) parts.push(spec.note);
  return parts.length ? ' · ' + parts.join(' / ') : '';
}

function chip(x, y, side) {
  const col = side ? '#1777cc' : '#008e89';
  const pins = Array.from({length:5}, (_, i) =>
    `<path d="M${16+i*4} 10v5m0 21v5M10 ${17+i*4}h5m21 0h5" stroke="#aac7d2" stroke-width="2.2"/>`).join('');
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
  return `<path d="M-4 -1v-3a4 4 0 0 1 8 0${locked ? 'v3' : ''}"/>
    <rect x="-6" y="-1" width="12" height="9" rx="2"/><path d="M0 2v3"/>`;
}

function orderedPins(list, view) {
  return view === 'rear' ? [...list].reverse() : list;
}

function viewPillDesktop(x, port, view) {
  const rear = view === 'rear';
  const fill = rear ? '#432e12' : '#18374a';
  const stroke = rear ? '#eab354' : '#4a7f99';
  const textFill = rear ? '#ffd789' : '#a8e8dc';
  const caption = rear ? '背视 · 进线面 ⇄' : '正视 · 插接面 ⇄';
  const tip = `切换 ${port} 观察方向（当前：${rear ? '背视/进线面' : '正视/插接面'}，仅翻转图示针序，不改变物理针号与接线）`;
  return `<g class="viewFlip" data-flip-port="${esc(port)}" role="button" tabindex="0"
    aria-label="${esc(tip)}" aria-pressed="${rear}">
    <title>${esc(tip)}</title>
    <rect x="${x}" y="89" width="122" height="21" rx="10.5" fill="${fill}" stroke="${stroke}" stroke-width="1"/>
    <text x="${x+61}" y="103" text-anchor="middle" font-size="11" font-weight="600" fill="${textFill}">${caption}</text>
  </g>`;
}

function viewPillCompact(x, port, view) {
  const rear = view === 'rear';
  const fill = rear ? '#432e12' : '#18374a';
  const stroke = rear ? '#eab354' : '#4a7f99';
  const textFill = rear ? '#ffd789' : '#a8e8dc';
  const caption = rear ? '背视 ⇄' : '正视 ⇄';
  const tip = `切换 ${port} 观察方向（不改变物理针号与接线）`;
  return `<g class="viewFlip" data-flip-port="${esc(port)}" role="button" tabindex="0"
    aria-label="${esc(tip)}" aria-pressed="${rear}">
    <title>${esc(tip)}</title>
    <rect x="${x+34}" y="58" width="76" height="19" rx="9.5" fill="${fill}" stroke="${stroke}" stroke-width="1"/>
    <text x="${x+72}" y="71" text-anchor="middle" font-size="10.5" font-weight="600" fill="${textFill}">${caption}</text>
  </g>`;
}

function layoutPills(items, minGap = 23) {
  items.sort((a, b) => a.y - b.y);
  for (let i = 1; i < items.length; i++) {
    if (items[i].y - items[i - 1].y < minGap) items[i].y = items[i - 1].y + minGap;
  }
  return items;
}

function wirePillSvg(midX, midY, spec, statusColor, compact) {
  const text = specBadgeText(spec);
  if (!text) return '';
  const swatch = spec.color ? COLOR_SWATCHES[spec.color]?.hex : null;
  const maxLen = compact ? 10 : 18;
  const shown = text.length > maxLen ? text.slice(0, maxLen - 1) + '…' : text;
  const w = Math.max(compact ? 42 : 54, shown.length * (compact ? 6.5 : 7.2) + (swatch ? 24 : 14));
  const h = compact ? 17 : 20;
  const tx = swatch ? midX + 5 : midX;
  return `<g class="wireSpecPill" pointer-events="none">
    <rect x="${(midX - w/2).toFixed(1)}" y="${(midY - h/2).toFixed(1)}" width="${w.toFixed(1)}" height="${h}" rx="${h/2}"
      fill="#0f1d30" fill-opacity=".92" stroke="${statusColor}" stroke-width="1"/>
    ${swatch ? `<circle cx="${(midX - w/2 + 9).toFixed(1)}" cy="${midY.toFixed(1)}" r="4" fill="${swatch}" stroke="#94a3b8" stroke-width=".8"/>` : ''}
    <text x="${tx.toFixed(1)}" y="${(midY + 3.5).toFixed(1)}" text-anchor="middle" fill="#e6f0fb"
      font-size="${compact ? 9.5 : 10.5}" font-family="Consolas,monospace">${esc(shown)}</text>
  </g>`;
}

const palette = {no_conflict:'#41d8bf', error:'#ff7775', unknown:'#ffc163'};

export function diagram(graph, scope, locks, focus, solved, compact, opts = {}) {
  const views = opts.views || graph.harness?.views || {};
  const specs = specIndex(graph, opts.wireSpecs);
  const design = opts.design || null;

  if (design) {
    return compact
      ? compactDesignDiagram(graph, design, views, specs)
      : desktopDesignDiagram(graph, design, views, specs);
  }

  if (!scope) {
    const canDesign = new Set(graph.boards.map(b => b.id)).size >= 2 && graph.pins.length > 0;
    return `<div class="noview"><p>清单中暂无跨板导线。${canDesign ? '可直接进入线束设计连线，' : ''}也可在求解约束中导入端子配对范围。</p>
      ${canDesign ? '<button id="startDesign" class="primary">进入线束设计连线</button>' : ''}</div>`;
  }

  const pins = new Map(graph.pins.map(p => [key([p.board, p.ref, p.number]), p]));
  const problemsByPin = problems(graph);
  const leftPort = portId(scope.left[0]);
  const rightPort = portId(scope.right[0]);
  const leftView = views[leftPort] || 'front';
  const rightView = views[rightPort] || 'front';
  const leftList = orderedPins(scope.left, leftView);
  const rightList = orderedPins(scope.right, rightView);
  const selected = rowPins(graph, focus);

  if (compact) {
    return compactDiagram(scope, leftList, rightList, leftPort, rightPort, leftView, rightView,
      pins, problemsByPin, locks, selected, solved, specs);
  }

  const rowCount = Math.max(leftList.length, rightList.length, 1);
  const height = 152 + 42 * rowCount;
  const y = i => 144 + i * 42;

  function board(side, list, port, view) {
    const [id, ref] = list[0];
    const project = graph.boards.find(b => b.id === id).project;
    const x = side ? 686 : 48;
    const name = project.length > 20 ? project.slice(0, 18) + '…' : project;
    const inst = id.length > 18 ? id.slice(0, 16) + '…' : id;
    const terminal = side ? 686 : 338;
    return `<g>
      <rect x="${x}" y="23" width="290" height="${height - 46}" rx="13" fill="#16273d" stroke="#405572"/>
      ${chip(x+18, 36, side)}
      <text x="${x+82}" y="55" font-size="17" font-weight="650" fill="#f1f6ff">${esc(name)}<title>${esc(project)}</title></text>
      <text x="${x+82}" y="76" font-size="13" fill="#a7bcd4">${esc(inst)}　·　${esc(ref)}</text>
      ${viewPillDesktop(x + 154, port, view)}
      <path d="M${x} 118h290" stroke="#354b63"/>
      ${list.map((end, i) => {
        const net = pins.get(key(end))?.net || '未命名';
        const status = problemsByPin.get(key(end))?.status || 'unknown';
        const color = palette[status];
        const active = selected.has(key(end));
        const num = end[2];
        const pin1Mark = num === '1'
          ? `<circle cx="${x + (side ? 282 : 8)}" cy="${y(i)}" r="3.5" fill="#f59e0b"><title>Pin 1 定位标记</title></circle>`
          : '';
        return `<g class="terminal" data-pin="${esc(key(end))}" role="button" tabindex="0" aria-label="编辑电气属性 ${esc(label(end))}">
          <title>${esc(label(end))} · ${esc(net)}</title>
          <rect x="${x+7}" y="${y(i)-17}" width="276" height="34" rx="5" fill="${color}" opacity="${active ? '.17' : '0'}"/>
          ${pin1Mark}
          <rect x="${x+(side ? 17 : 237)}" y="${y(i)-12}" width="36" height="24" rx="5" fill="#273c56"/>
          <text class="code" x="${x+(side ? 35 : 255)}" y="${y(i)+5}" text-anchor="middle" fill="#d6e2f1" font-size="14">${esc(num.length > 4 ? '…' : num)}</text>
          <text class="code" x="${x+(side ? 70 : 220)}" y="${y(i)+5}" text-anchor="${side ? 'start' : 'end'}" font-size="15" fill="${status === 'no_conflict' ? '#e0eaf7' : color}">${esc(net.length > 20 ? net.slice(0, 18) + '…' : net)}</text>
          <circle cx="${terminal}" cy="${y(i)}" r="5.2" fill="#142436" stroke="${color}" stroke-width="2.8"/>
        </g>`;
      }).join('')}
    </g>`;
  }

  const controls = [];
  const pillItems = [];
  const wires = scope.wires.map(([a, b], i) => {
    const y1 = y(leftList.findIndex(p => key(p) === key(a)));
    const y2 = y(rightList.findIndex(p => key(p) === key(b)));
    const {status, index} = problemsByPin.get(key(a)) || {status:'unknown', index:-1};
    const color = palette[status];
    const active = selected.has(key(a));
    const d = `M338 ${y1} H407 C497 ${y1} 527 ${y2} 617 ${y2} H686`;
    const locked = locks.has(key([a, b]));
    const warning = status !== 'no_conflict';
    const spec = specs.get(wireKey(a, b));
    if (spec && specBadgeText(spec)) {
      pillItems.push({x: 468, y: y1 + 0.156 * (y2 - y1), spec, color});
    }
    const badge = warning ? `<g transform="translate(617,${y2})">
      <circle r="11" fill="#192737" stroke="${color}" stroke-width="1.6"/>
      <text text-anchor="middle" y="5" font-size="15" font-weight="bold" fill="${color}">${status === 'error' ? '!' : '?'}</text></g>` : '';
    const text = (locked ? '解除锁定 ' : '锁定 ') + label(a) + ' → ' + label(b);
    if (!solved || locked) controls.push(`<g class="padlock ${locked ? 'closed' : ''}" transform="translate(401,${y1})"
        ${solved ? '' : `role="button" tabindex="0" data-lock="${i}" aria-label="${esc(text)}" aria-pressed="${locked}"`}>
        <title>${solved ? '已锁定' : esc(text)}</title><circle r="14" fill="#142538" stroke="${locked ? '#7591ad' : '#415570'}"/>
        <g fill="none" stroke="${locked ? '#dae8fb' : '#95adc7'}" stroke-width="1.6" stroke-linecap="round">${lockIcon(locked)}</g></g>`);
    return `<g class="wire" data-row="${index}" opacity="${selected.size && !active ? '.46' : '1'}">
      <title>${esc(label(a) + ' ↔ ' + label(b) + specTitle(spec))}</title>
      <path d="${d}" fill="none" stroke="#101d30" stroke-width="9"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="${active ? 4 : 2.4}" ${warning ? 'stroke-dasharray="8 5"' : ''}/>
      <path d="${d}" fill="none" stroke="transparent" stroke-width="17"/>${badge}</g>`;
  });
  const pills = layoutPills(pillItems).map(p => wirePillSvg(p.x, p.y, p.spec, p.color, false));

  return `<svg class="graph" viewBox="0 0 1024 ${height}" role="group" aria-label="线束拓扑图">
    ${wires.join('')}${board(false, leftList, leftPort, leftView)}${board(true, rightList, rightPort, rightView)}${pills.join('')}${controls.join('')}</svg>`;
}

function compactDiagram(scope, leftList, rightList, leftPort, rightPort, leftView, rightView,
                        pins, byPin, locks, selected, solved, specs) {
  const y = i => 104 + i * 48;
  const h = 92 + Math.max(leftList.length, rightList.length, 1) * 48;
  const short = s => s.length > 13 ? s.slice(0, 12) + '…' : s;
  const sides = [
    [leftList, leftPort, leftView],
    [rightList, rightPort, rightView]
  ];
  const boards = sides.map(([list, port, view], side) => {
    const x = side ? 268 : 8;
    return `<rect x="${x}" y="10" width="144" height="${h - 20}" rx="9" fill="#16273d" stroke="#405572"/>
      <text x="${x+72}" y="32" text-anchor="middle" fill="#fff" font-weight="650" font-size="15">${esc(short(list[0][0]))}</text>
      <text x="${x+72}" y="49" text-anchor="middle" fill="#adbfda" font-size="12">${esc(short(list[0][1]))}</text>
      ${viewPillCompact(x, port, view)}
      ${list.map((pin, i) => {
        const net = pins.get(key(pin)).net || '未命名';
        const color = palette[byPin.get(key(pin))?.status || 'unknown'];
        return `<g class="terminal" data-pin="${esc(key(pin))}" role="button" tabindex="0" aria-label="编辑电气属性 ${esc(label(pin))}"><title>${esc(label(pin) + ' · ' + net)}</title>
          <rect x="${x+5}" y="${y(i)-17}" width="134" height="34" rx="4" fill="${color}" opacity="${selected.has(key(pin)) ? '.18' : '0'}"/>
          <text class="code" x="${x+(side ? 36 : 108)}" y="${y(i)+5}" text-anchor="${side ? 'start' : 'end'}" fill="#e3eefa">${esc(net.length > 10 ? net.slice(0, 9) + '…' : net)}</text>
          <text class="code" x="${x+(side ? 17 : 127)}" y="${y(i)+5}" text-anchor="middle" fill="${color}">${esc(pin[2].length > 3 ? '…' : pin[2])}</text>
        </g>`;
      }).join('')}`;
  });
  const wires = scope.wires.map(([a, b], i) => {
    const from = y(leftList.findIndex(p => key(p) === key(a)));
    const to = y(rightList.findIndex(p => key(p) === key(b)));
    const {index, status} = byPin.get(key(a)) || {index:-1, status:'unknown'};
    const color = palette[status], locked = locks.has(key([a, b]));
    const spec = specs.get(wireKey(a, b));
    const d = `M152 ${from}H185C224 ${from} 218 ${to} 268 ${to}`;
    return `<g data-row="${index}" class="wire">
      <title>${esc(label(a) + ' ↔ ' + label(b) + specTitle(spec))}</title>
      <path d="${d}" fill="none" stroke="#101d30" stroke-width="9"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="2.5" ${status === 'no_conflict' ? '' : 'stroke-dasharray="6 4"'}/>
      <path d="${d}" fill="none" stroke="transparent" stroke-width="18"/></g>
      ${solved && !locked ? '' : `<g class="padlock" transform="translate(181,${from})"
      ${solved ? '' : `role="button" aria-label="${locked ? '解除锁定' : '锁定'} ${esc(label(a))}" aria-pressed="${locked}" tabindex="0" data-lock="${i}"`}>
      <circle r="18" fill="#132337" stroke="${color}"/><g transform="scale(1.25)" stroke="${locked ? 'white' : '#9ab4cc'}" stroke-width="1.6" fill="none">${lockIcon(locked)}</g></g>`}`;
  });
  return `<svg class="graph" viewBox="0 0 420 ${h}" role="group" aria-label="接线拓扑">${boards.join('')}${wires.join('')}</svg>`;
}

function designContext(graph, design) {
  const pins = new Map(graph.pins.map(p => [key([p.board, p.ref, p.number]), p]));
  const byPin = problems(graph);
  const {leftPort, rightPort, wires} = design;
  const peer = new Map();
  const pairWires = [];
  for (const [a, b] of wires) {
    peer.set(key(a), b);
    peer.set(key(b), a);
    const pa = portId(a), pb = portId(b);
    if (pa === leftPort.id && pb === rightPort.id) pairWires.push([a, b]);
    else if (pa === rightPort.id && pb === leftPort.id) pairWires.push([b, a]);
  }
  const pairSet = new Set(pairWires.flat().map(key));
  const pinState = (ep, side) => {
    const k = key(ep);
    if (design.pendingPin && key(design.pendingPin) === k) return 'picking';
    if (pairSet.has(k)) return 'paired';
    if (peer.has(k)) return 'external';
    if (design.pendingPin && design.pendingSide && design.pendingSide !== side) return 'targetable';
    return 'free';
  };
  return {pins, byPin, peer, pairWires, pinState};
}

function desktopDesignDiagram(graph, design, views, specs) {
  const {leftPort, rightPort} = design;
  const {pins, byPin, peer, pairWires, pinState} = designContext(graph, design);
  const leftView = views[leftPort.id] || 'front';
  const rightView = views[rightPort.id] || 'front';
  const leftList = orderedPins(leftPort.pins, leftView);
  const rightList = orderedPins(rightPort.pins, rightView);
  const rowCount = Math.max(leftList.length, rightList.length, 1);
  const height = 152 + 44 * rowCount;
  const y = i => 144 + i * 44;

  function board(side, port, list, view) {
    const x = side ? 686 : 48;
    const name = port.project.length > 20 ? port.project.slice(0, 18) + '…' : port.project;
    const inst = port.board.length > 18 ? port.board.slice(0, 16) + '…' : port.board;
    const terminal = side ? 686 : 338;
    const sideName = side ? 'right' : 'left';
    return `<g>
      <rect x="${x}" y="23" width="290" height="${height - 46}" rx="13" fill="#16273d" stroke="#4c678b"/>
      ${chip(x+18, 36, side)}
      <text x="${x+82}" y="55" font-size="17" font-weight="650" fill="#f1f6ff">${esc(name)}<title>${esc(port.project)}</title></text>
      <text x="${x+82}" y="76" font-size="13" fill="#a7bcd4">${esc(inst)}　·　${esc(port.ref)}</text>
      ${viewPillDesktop(x + 154, port.id, view)}
      <path d="M${x} 118h290" stroke="#354b63"/>
      ${list.map((ep, i) => {
        const net = pins.get(key(ep))?.net || '未命名';
        const state = pinState(ep, sideName);
        const ext = peer.get(key(ep));
        const reviewStatus = state === 'paired' ? (byPin.get(key(ep))?.status || 'unknown') : null;
        const color = state === 'picking' ? '#7aa4ff'
          : state === 'targetable' ? '#5ae2cb'
          : state === 'paired' ? palette[reviewStatus]
          : state === 'external' ? '#63768f' : '#8ea8c6';
        const rowFill = state === 'picking' ? '#315cef'
          : state === 'targetable' ? '#179b88'
          : state === 'paired' ? color : '#7b97b8';
        const rowOpacity = state === 'picking' ? '.32' : state === 'targetable' ? '.16' : '0';
        const num = ep[2];
        const pin1Mark = num === '1'
          ? `<circle cx="${x + (side ? 282 : 8)}" cy="${y(i)}" r="3.5" fill="#f59e0b"><title>Pin 1 定位标记</title></circle>`
          : '';
        const sub = state === 'external' ? '已接 ' + label(ext) : state === 'free' || state === 'targetable' ? '空闲 · 点击连线' : '';
        const aria = state === 'external'
          ? `${label(ep)} 已连接到 ${label(ext)}`
          : state === 'paired'
          ? `选中导线端点 ${label(ep)}`
          : `连线端点 ${label(ep)} (${net})`;
        return `<g class="terminal design-pin ${state}" data-design-pin="${esc(key(ep))}"
          data-side="${sideName}" data-state="${state}" data-tx="${terminal}" data-ty="${y(i)}"
          role="button" tabindex="0" aria-label="${esc(aria)}">
          <title>${esc(label(ep) + ' · ' + net + (sub ? ' · ' + sub : ''))}</title>
          <rect class="pin-hit" x="${x+7}" y="${y(i)-18}" width="276" height="36" rx="6" fill="${rowFill}" opacity="${rowOpacity}"/>
          ${pin1Mark}
          <rect x="${x+(side ? 17 : 237)}" y="${y(i)-12}" width="36" height="24" rx="5" fill="${state === 'external' ? '#1c2d42' : '#273c56'}"/>
          <text class="code" x="${x+(side ? 35 : 255)}" y="${y(i)+5}" text-anchor="middle" fill="${state === 'external' ? '#7a8da6' : '#d6e2f1'}" font-size="14">${esc(num.length > 4 ? '…' : num)}</text>
          <text class="code" x="${x+(side ? 70 : 220)}" y="${sub ? y(i) - 1 : y(i) + 5}" text-anchor="${side ? 'start' : 'end'}" font-size="14.5" fill="${state === 'external' ? '#7f93ad' : state === 'paired' && reviewStatus !== 'no_conflict' ? color : '#e0eaf7'}">${esc(net.length > 18 ? net.slice(0, 17) + '…' : net)}</text>
          ${sub ? `<text x="${x+(side ? 70 : 220)}" y="${y(i)+12}" text-anchor="${side ? 'start' : 'end'}" font-size="10.5" fill="${state === 'targetable' ? '#7ff0de' : '#8da3bc'}">${esc(sub.length > 22 ? sub.slice(0, 21) + '…' : sub)}</text>` : ''}
          <circle class="pin-dot" cx="${terminal}" cy="${y(i)}" r="${state === 'picking' || state === 'targetable' ? 6.5 : 5.5}"
            fill="${state === 'picking' ? '#315cef' : '#142436'}" stroke="${color}" stroke-width="2.6"
            ${state === 'free' || state === 'targetable' ? 'stroke-dasharray="3 2"' : ''}/>
        </g>`;
      }).join('')}
    </g>`;
  }

  const pillItems = [];
  const handles = [];
  const wiresSvg = pairWires.map(([a, b], i) => {
    const y1 = y(leftList.findIndex(p => key(p) === key(a)));
    const y2 = y(rightList.findIndex(p => key(p) === key(b)));
    const wk = wireKey(a, b);
    const active = design.selectedWire === wk;
    const status = byPin.get(key(a))?.status || 'unknown';
    const color = palette[status];
    const warning = status !== 'no_conflict';
    const spec = specs.get(wk);
    const d = `M338 ${y1} H407 C497 ${y1} 527 ${y2} 617 ${y2} H686`;
    if (spec && specBadgeText(spec)) {
      pillItems.push({x: 468, y: y1 + 0.156 * (y2 - y1), spec, color: active ? '#87abff' : color});
    }
    const badge = warning ? `<g transform="translate(617,${y2})">
      <circle r="11" fill="#192737" stroke="${color}" stroke-width="1.6"/>
      <text text-anchor="middle" y="5" font-size="15" font-weight="bold" fill="${color}">${status === 'error' ? '!' : '?'}</text></g>` : '';
    const swatch = spec?.color ? COLOR_SWATCHES[spec.color]?.hex : null;
    handles.push(`<g class="wire-handle ${active ? 'selected' : ''}" data-design-wire="${esc(wk)}" role="button" tabindex="0"
      aria-label="选中导线 W${i+1} ${esc(label(a) + ' 到 ' + label(b))}" aria-pressed="${active}">
      <title>${esc(`W${i+1} · ${label(a)} ↔ ${label(b)}${specTitle(spec)}`)} · 点击改接、互换、删除或编辑规格</title>
      <rect x="358" y="${y1 - 12}" width="44" height="24" rx="12" fill="${active ? '#2b52d9' : '#142538'}"
        stroke="${active ? '#9db8ff' : color}" stroke-width="${active ? 1.8 : 1.3}"/>
      ${swatch ? `<circle cx="368" cy="${y1}" r="3.6" fill="${swatch}" stroke="#94a3b8" stroke-width=".7"/>` : ''}
      <text x="${swatch ? 384 : 380}" y="${y1 + 4}" text-anchor="middle" fill="${active ? '#ffffff' : '#dce8f8'}"
        font-size="11" font-weight="650" font-family="Consolas,monospace">W${i+1}</text>
    </g>`);
    return `<g class="wire design-wire ${active ? 'selected' : ''}" data-design-wire="${esc(wk)}">
      <title>${esc(label(a) + ' ↔ ' + label(b) + specTitle(spec))} · 点击编辑规格、改接或删除</title>
      <path d="${d}" fill="none" stroke="${active ? '#315cef' : '#101d30'}" stroke-width="${active ? 11 : 9}" stroke-opacity="${active ? '.45' : '1'}"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="${active ? 4.2 : 2.6}" ${warning ? 'stroke-dasharray="8 5"' : ''}/>
      <path d="${d}" fill="none" stroke="transparent" stroke-width="19"/>${badge}</g>`;
  });

  const pills = layoutPills(pillItems).map(p => wirePillSvg(p.x, p.y, p.spec, p.color, false));
  const emptyHint = !pairWires.length
    ? `<text x="512" y="${Math.round(height / 2)}" text-anchor="middle" fill="#8ca3be" font-size="13.5">点击或拖拽左右空闲针脚直接连线</text>`
    : '';

  return `<svg class="graph design-graph" viewBox="0 0 1024 ${height}" role="group" aria-label="可视化线束设计画布">
    ${emptyHint}${wiresSvg.join('')}<path id="dragWire" class="drag-wire" d="" hidden/>
    ${board(false, leftPort, leftList, leftView)}${board(true, rightPort, rightList, rightView)}${pills.join('')}${handles.join('')}</svg>`;
}

function compactDesignDiagram(graph, design, views, specs) {
  const {leftPort, rightPort} = design;
  const {pins, byPin, peer, pairWires, pinState} = designContext(graph, design);
  const leftView = views[leftPort.id] || 'front';
  const rightView = views[rightPort.id] || 'front';
  const leftList = orderedPins(leftPort.pins, leftView);
  const rightList = orderedPins(rightPort.pins, rightView);
  const y = i => 104 + i * 48;
  const h = 92 + Math.max(leftList.length, rightList.length, 1) * 48;
  const short = s => s.length > 13 ? s.slice(0, 12) + '…' : s;

  const sides = [
    [leftPort, leftList, leftView, 'left'],
    [rightPort, rightList, rightView, 'right']
  ];
  const boards = sides.map(([port, list, view, sideName], side) => {
    const x = side ? 268 : 8;
    const terminal = side ? 268 : 152;
    return `<rect x="${x}" y="10" width="144" height="${h - 20}" rx="9" fill="#16273d" stroke="#4c678b"/>
      <text x="${x+72}" y="32" text-anchor="middle" fill="#fff" font-weight="650" font-size="15">${esc(short(port.board))}</text>
      <text x="${x+72}" y="49" text-anchor="middle" fill="#adbfda" font-size="12">${esc(short(port.ref))}</text>
      ${viewPillCompact(x, port.id, view)}
      ${list.map((ep, i) => {
        const net = pins.get(key(ep))?.net || '未命名';
        const state = pinState(ep, sideName);
        const color = state === 'picking' ? '#7aa4ff'
          : state === 'targetable' ? '#5ae2cb'
          : state === 'paired' ? palette[byPin.get(key(ep))?.status || 'unknown']
          : state === 'external' ? '#63768f' : '#8ea8c6';
        return `<g class="terminal design-pin ${state}" data-design-pin="${esc(key(ep))}"
          data-side="${sideName}" data-state="${state}" data-tx="${terminal}" data-ty="${y(i)}"
          role="button" tabindex="0" aria-label="连线端点 ${esc(label(ep))}">
          <title>${esc(label(ep) + ' · ' + net)}</title>
          <rect x="${x+5}" y="${y(i)-17}" width="134" height="34" rx="4" fill="${color}" opacity="${state === 'picking' ? '.3' : state === 'targetable' ? '.16' : '0'}"/>
          <text class="code" x="${x+(side ? 36 : 108)}" y="${y(i)+5}" text-anchor="${side ? 'start' : 'end'}" fill="${state === 'external' ? '#7c90a8' : '#e3eefa'}">${esc(net.length > 9 ? net.slice(0, 8) + '…' : net)}</text>
          <text class="code" x="${x+(side ? 17 : 127)}" y="${y(i)+5}" text-anchor="middle" fill="${color}">${esc(ep[2].length > 3 ? '…' : ep[2])}</text>
        </g>`;
      }).join('')}`;
  });

  const wiresSvg = pairWires.map(([a, b]) => {
    const from = y(leftList.findIndex(p => key(p) === key(a)));
    const to = y(rightList.findIndex(p => key(p) === key(b)));
    const wk = wireKey(a, b);
    const active = design.selectedWire === wk;
    const status = byPin.get(key(a))?.status || 'unknown';
    const color = palette[status];
    const spec = specs.get(wk);
    const d = `M152 ${from}H185C224 ${from} 218 ${to} 268 ${to}`;
    return `<g data-design-wire="${esc(wk)}" class="wire design-wire ${active ? 'selected' : ''}" role="button" tabindex="0" aria-pressed="${active}">
      <title>${esc(label(a) + ' ↔ ' + label(b) + specTitle(spec))}</title>
      <path d="${d}" fill="none" stroke="${active ? '#315cef' : '#101d30'}" stroke-width="${active ? 10 : 9}" stroke-opacity="${active ? '.45' : '1'}"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="${active ? 3.8 : 2.5}" ${status === 'no_conflict' ? '' : 'stroke-dasharray="6 4"'}/>
      <path d="${d}" fill="none" stroke="transparent" stroke-width="18"/></g>`;
  });

  return `<svg class="graph design-graph" viewBox="0 0 420 ${h}" role="group" aria-label="可视化线束设计画布">${boards.join('')}${wiresSvg.join('')}<path id="dragWire" class="drag-wire" d="" hidden/></svg>`;
}
