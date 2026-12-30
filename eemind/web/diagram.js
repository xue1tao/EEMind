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

const ROLE_COLORS = {
  POWER:'#fbbf24',
  UART:'#7dd3fc',
  I2C:'#c4b5fd',
  SPI:'#67e8f9',
  CAN:'#fdba74',
  GPIO:'#6ee7b7'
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
  if (row?.kind==='mating') return new Set(row.endpoints.map(key));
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

function pinRoleTag(pin) {
  const f = pin?.declaration;
  if (!f) return {text:'未声明', color:'#7086a3'};
  const p = f.protocol, s = f.signal;
  if (f.status === 'stale') return {text:`网名已变 · ${p} ${s}`, color:'#f7b948'};
  if (f.status === 'conflict') return {text:`名称冲突 · ${p} ${s}`, color:'#f7b948'};
  let text = `${p} ${s}`;
  if (p === 'POWER') {
    if (s === 'GND') text = 'POWER GND';
    else if (s === 'SOURCE') {
      const cap = f.max_current_ma != null ? `${f.max_current_ma}mA`
        : f.range_v ? `${f.range_v[0]}–${f.range_v[1]}V` : '';
      text = cap ? `供电 · ${cap}` : '供电 SOURCE';
    } else {
      const load = f.load_ma != null ? `${f.load_ma}mA`
        : f.range_v ? `${f.range_v[0]}–${f.range_v[1]}V` : '';
      text = load ? `负载 · ${load}` : '负载 SINK';
    }
  } else if (p === 'I2C') {
    const r = f.pullup?.ohm;
    text = r ? `I²C ${s} · ${r >= 1000 ? (r/1000).toFixed(r%1000?1:0)+'kΩ' : r+'Ω'}` : `I²C ${s}`;
  } else if (p === 'SPI') {
    const r = f.spi_role === 'controller' ? ' · 主' : f.spi_role === 'peripheral' ? ' · 从' : '';
    text = `SPI ${s}${r}`;
  } else if (p === 'CAN') {
    const r = f.can_termination_ohm;
    text = r ? `CAN_${s} · ${r}Ω` : `CAN_${s}`;
  } else if (p === 'GPIO') {
    const d = f.drive === 'open_drain' ? ' · OD' : f.drive === 'push_pull' ? ' · PP' : '';
    text = `GPIO ${s}${d}`;
  }
  return {text, color: ROLE_COLORS[p] || '#94b2d4'};
}

function specIndex(graph, override, design) {
  const direct=new Set((design?.mates || graph.harness?.mates || []).flatMap(m=>m.ports));
  const records=override instanceof Map ? override.values() : (graph.harness?.wires || []);
  const map=new Map();
  for (const item of records) {
    if (!item.endpoints.some(ep=>direct.has(portId(ep)))) map.set(wireKey(...item.endpoints),item);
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
  const col = side ? '#1c77cf' : '#0b9488';
  const pins = Array.from({length:5}, (_, i) =>
    `<path d="M${16+i*4} 10v5m0 21v5M10 ${17+i*4}h5m21 0h5" stroke="#b3d0dc" stroke-width="2.1"/>`).join('');
  return `<g transform="translate(${x},${y})">
    <rect x="0" y="0" width="48" height="48" rx="8" fill="${col}" stroke="#a9f0e4" stroke-opacity=".42"/>
    <path d="M5 12h4l4 4m-8 8h7m-7 9h4l5-5M38 7v5l-5 5M21 37v5h9l5-5M8 37v4h7M36 22h8" stroke="#fff" stroke-opacity=".38" fill="none"/>
    ${pins}<rect x="13" y="13" width="22" height="22" rx="3" fill="#0f1e30" stroke="#09131f"/>
    <rect x="15.5" y="15.5" width="17" height="17" rx="1.5" fill="#23384d"/>
    <circle cx="18.5" cy="18.5" r="1.4" fill="#8fa7ba"/>
    <g fill="#ffd878"><circle cx="5.5" cy="5.5" r="2.1"/><circle cx="42.5" cy="42.5" r="2.1"/></g>
  </g>`;
}

function boardFrame(x, height, side, strokeColor = '#3f5776') {
  const accent = side ? '#3b82f6' : '#14b8a6';
  const h = height - 46;
  const holes = [[x+10, 33], [x+280, 33], [x+10, 23+h-10], [x+280, 23+h-10]]
    .map(([cx, cy]) => `<circle cx="${cx}" cy="${cy}" r="2.6" fill="#0d1829" stroke="#3c5472" stroke-width="1"/>`).join('');
  return `<rect x="${x}" y="23" width="290" height="${h}" rx="14" fill="#14243a" stroke="${strokeColor}" stroke-width="1.2"/>
    <path d="M${x+14} 23.6h262" stroke="${accent}" stroke-width="2.6" stroke-linecap="round" stroke-opacity=".85"/>
    ${holes}`;
}

function housingShroud(x, side, list, yFn) {
  if (!list.length) return '';
  const top = yFn(0) - 21;
  const bottom = yFn(list.length - 1) + 21;
  const edgeX = side ? x - 2 : x + 280;
  const notchIdx = list.findIndex(ep => ep[2] === '1');
  const notch = notchIdx >= 0 ? (() => {
    const ny = yFn(notchIdx);
    const nx = side ? x + 266 : x + 10;
    const kx = side ? x - 5 : x + 291;
    return `<g class="pin1Key">
      <title>Pin 1 防呆缺口与丝印标记（随正视/背视翻转）</title>
      <rect x="${kx}" y="${ny - 8}" width="4" height="16" rx="2" fill="#f59e0b"/>
      <rect x="${nx}" y="${ny - 8}" width="18" height="16" rx="4" fill="#3a280e" stroke="#f59e0b" stroke-width=".9"/>
      <text x="${nx + 9}" y="${ny + 3.5}" text-anchor="middle" fill="#fcd34d" font-size="9.5" font-weight="700" font-family="Consolas,monospace">P1</text>
    </g>`;
  })() : '';
  return `<rect x="${edgeX}" y="${top}" width="12" height="${bottom - top}" rx="4" fill="#0d192b" stroke="#2d4360" stroke-width="1"/>${notch}`;
}

function lockIcon(locked) {
  return `<path d="M-4 -1v-3a4 4 0 0 1 8 0${locked ? 'v3' : ''}"/>
    <rect x="-6" y="-1" width="12" height="9" rx="2"/><path d="M0 2v3"/>`;
}

export function viewedGrid(layout, view) {
  return layout.grid.map(row => view === 'rear' ? [...row].reverse() : [...row]);
}

function orderedPins(list, view, layouts) {
  const layout = layouts?.[portId(list[0])];
  if (layout) {
    const pins = new Map(list.map(ep => [ep[2], ep]));
    return viewedGrid(layout, view).flat().filter(n => pins.has(n)).map(n => pins.get(n));
  }
  return view === 'rear' ? [...list].reverse() : list;
}

function viewPillDesktop(x, port, view) {
  const rear = view === 'rear';
  const fill = rear ? '#432d12' : '#133746';
  const stroke = rear ? '#eab354' : '#3a869b';
  const textFill = rear ? '#ffd789' : '#9eeae0';
  const caption = rear ? '背视 · 进线面 ⇄' : '正视 · 插接面 ⇄';
  const tip = `切换 ${port} 观察方向（当前：${rear ? '背视/进线面' : '正视/插接面'}，仅翻转图示针序，不改变物理针号与接线）`;
  return `<g class="viewFlip" data-flip-port="${esc(port)}" role="button" tabindex="0"
    aria-label="${esc(tip)}" aria-pressed="${rear}">
    <title>${esc(tip)}</title>
    <rect x="${x}" y="90" width="122" height="22" rx="11" fill="${fill}" stroke="${stroke}" stroke-width="1"/>
    <text x="${x+61}" y="104.5" text-anchor="middle" font-size="11" font-weight="620" fill="${textFill}">${caption}</text>
  </g>`;
}

function viewPillCompact(x, port, view) {
  const rear = view === 'rear';
  const fill = rear ? '#432d12' : '#133746';
  const stroke = rear ? '#eab354' : '#3a869b';
  const textFill = rear ? '#ffd789' : '#9eeae0';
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
  const w = Math.max(compact ? 42 : 56, shown.length * (compact ? 6.5 : 7.2) + (swatch ? 24 : 14));
  const h = compact ? 17 : 20;
  const tx = swatch ? midX + 5 : midX;
  return `<g class="wireSpecPill" pointer-events="none">
    <rect x="${(midX - w/2).toFixed(1)}" y="${(midY - h/2).toFixed(1)}" width="${w.toFixed(1)}" height="${h}" rx="${h/2}"
      fill="#0d1a2c" fill-opacity=".95" stroke="${statusColor}" stroke-width="1"/>
    ${swatch ? `<circle cx="${(midX - w/2 + 9.5).toFixed(1)}" cy="${midY.toFixed(1)}" r="4" fill="${swatch}" stroke="#94a3b8" stroke-width=".8"/>` : ''}
    <text x="${tx.toFixed(1)}" y="${(midY + 3.5).toFixed(1)}" text-anchor="middle" fill="#eaf2fc"
      font-size="${compact ? 9.5 : 10.5}" font-family="Consolas,monospace">${esc(shown)}</text>
  </g>`;
}

const palette = {no_conflict:'#36d9bc', error:'#ff6e76', unknown:'#ffc057'};

export function diagram(graph, scope, locks, focus, solved, compact, opts = {}) {
  const views = opts.views || graph.harness?.views || {};
  const specs = specIndex(graph, opts.wireSpecs, opts.design);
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
  const leftList = orderedPins(scope.left, leftView, graph.harness?.layouts);
  const rightList = orderedPins(scope.right, rightView, graph.harness?.layouts);
  const selected = rowPins(graph, focus);

  if (compact) {
    return compactDiagram(scope, leftList, rightList, leftPort, rightPort, leftView, rightView,
      pins, problemsByPin, locks, selected, solved, specs);
  }

  const rowCount = Math.max(leftList.length, rightList.length, 1);
  const rowH = 46;
  const height = 158 + rowH * rowCount;
  const y = i => 149 + i * rowH;

  function board(side, list, port, view) {
    const [id, ref] = list[0];
    const project = graph.boards.find(b => b.id === id).project;
    const x = side ? 686 : 48;
    const name = project.length > 20 ? project.slice(0, 18) + '…' : project;
    const inst = id.length > 18 ? id.slice(0, 16) + '…' : id;
    const terminal = side ? 686 : 338;
    return `<g>
      ${boardFrame(x, height, side)}
      ${chip(x+18, 37, side)}
      <text x="${x+79}" y="56" font-size="16.5" font-weight="680" fill="#f3f8ff">${esc(name)}<title>${esc(project)}</title></text>
      <text x="${x+79}" y="77" font-size="12.5" fill="#9eb6d1">${esc(inst)}　·　${esc(ref)}</text>
      ${viewPillDesktop(x + 154, port, view)}
      <path d="M${x} 121h290" stroke="#2d4360"/>
      ${housingShroud(x, side, list, y)}
      ${list.map((end, i) => {
        const pinObj = pins.get(key(end));
        const net = pinObj?.net || '未命名';
        const role = pinRoleTag(pinObj);
        const status = problemsByPin.get(key(end))?.status || 'unknown';
        const color = palette[status];
        const active = selected.has(key(end));
        const num = end[2];
        const textX = x + (side ? 66 : 224);
        const anchor = side ? 'start' : 'end';
        return `<g class="terminal" data-pin="${esc(key(end))}" role="button" tabindex="0" aria-label="编辑电气属性 ${esc(label(end))}">
          <title>${esc(label(end))} · ${esc(net)}</title>
          <rect x="${x+8}" y="${y(i)-19}" width="274" height="38" rx="6" fill="${color}" opacity="${active ? '.18' : '0'}"/>
          <rect x="${x+(side ? 16 : 238)}" y="${y(i)-12}" width="36" height="24" rx="5" fill="#233a56" stroke="#375375" stroke-width=".9"/>
          <text class="code" x="${x+(side ? 34 : 256)}" y="${y(i)+5}" text-anchor="middle" fill="#e1ecfa" font-size="13.5">${esc(num.length > 4 ? '…' : num)}</text>
          <text class="code" x="${textX}" y="${y(i)-1}" text-anchor="${anchor}" font-size="14" fill="${status === 'no_conflict' ? '#e7f0fb' : color}">${esc(net.length > 17 ? net.slice(0, 16) + '…' : net)}</text>
          <text x="${textX}" y="${y(i)+13}" text-anchor="${anchor}" font-size="10.5" fill="${role.color}">${esc(role.text.length > 21 ? role.text.slice(0, 20) + '…' : role.text)}</text>
          <circle cx="${terminal}" cy="${y(i)}" r="5.4" fill="#101f33" stroke="${color}" stroke-width="2.6"/>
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
      pillItems.push({x: 472, y: y1 + 0.156 * (y2 - y1), spec, color});
    }
    const badge = warning ? `<g transform="translate(617,${y2})">
      <circle r="11" fill="#132236" stroke="${color}" stroke-width="1.7"/>
      <text text-anchor="middle" y="5" font-size="14.5" font-weight="bold" fill="${color}">${status === 'error' ? '!' : '?'}</text></g>` : '';
    const text = (locked ? '解除锁定 ' : '锁定 ') + label(a) + ' → ' + label(b);
    if (!solved || locked) controls.push(`<g class="padlock ${locked ? 'closed' : ''}" transform="translate(401,${y1})"
        ${solved ? '' : `role="button" tabindex="0" data-lock="${i}" aria-label="${esc(text)}" aria-pressed="${locked}"`}>
        <title>${solved ? '已锁定' : esc(text)}</title><circle r="14" fill="#112136" stroke="${locked ? '#83a4c7' : '#3e5472'}"/>
        <g fill="none" stroke="${locked ? '#e4effe' : '#8ea7c4'}" stroke-width="1.6" stroke-linecap="round">${lockIcon(locked)}</g></g>`);
    return `<g class="wire ${active ? 'focused' : ''} ${warning ? 'warn-wire' : ''}" data-row="${index}" data-route="${esc(wireKey(a,b))}" opacity="${selected.size && !active ? '.42' : '1'}" style="color:${color}">
      <title>${esc(label(a) + ' ↔ ' + label(b) + specTitle(spec))}</title>
      <path d="${d}" fill="none" stroke="#0d192b" stroke-width="9.5"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="${active ? 4 : 2.5}" ${warning ? 'stroke-dasharray="8 5"' : ''} stroke-linecap="round"/>
      <path d="${d}" fill="none" stroke="transparent" stroke-width="18"/>${badge}</g>`;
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
    return `<rect x="${x}" y="10" width="144" height="${h - 20}" rx="10" fill="#14243a" stroke="#3f5776"/>
      <path d="M${x+10} 10.6h124" stroke="${side ? '#3b82f6' : '#14b8a6'}" stroke-width="2.2" stroke-linecap="round"/>
      <text x="${x+72}" y="32" text-anchor="middle" fill="#fff" font-weight="650" font-size="14.5">${esc(short(list[0][0]))}</text>
      <text x="${x+72}" y="49" text-anchor="middle" fill="#a8bed9" font-size="12">${esc(short(list[0][1]))}</text>
      ${viewPillCompact(x, port, view)}
      ${list.map((pin, i) => {
        const net = pins.get(key(pin)).net || '未命名';
        const color = palette[byPin.get(key(pin))?.status || 'unknown'];
        return `<g class="terminal" data-pin="${esc(key(pin))}" role="button" tabindex="0" aria-label="编辑电气属性 ${esc(label(pin))}"><title>${esc(label(pin) + ' · ' + net)}</title>
          <rect x="${x+5}" y="${y(i)-17}" width="134" height="34" rx="5" fill="${color}" opacity="${selected.has(key(pin)) ? '.18' : '0'}"/>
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
    return `<g data-row="${index}" data-route="${esc(wireKey(a,b))}" class="wire">
      <title>${esc(label(a) + ' ↔ ' + label(b) + specTitle(spec))}</title>
      <path d="${d}" fill="none" stroke="#0d192b" stroke-width="9"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="2.5" ${status === 'no_conflict' ? '' : 'stroke-dasharray="6 4"'}/>
      <path d="${d}" fill="none" stroke="transparent" stroke-width="18"/></g>
      ${solved && !locked ? '' : `<g class="padlock" transform="translate(181,${from})"
      ${solved ? '' : `role="button" aria-label="${locked ? '解除锁定' : '锁定'} ${esc(label(a))}" aria-pressed="${locked}" tabindex="0" data-lock="${i}"`}>
      <circle r="18" fill="#122236" stroke="${color}"/><g transform="scale(1.25)" stroke="${locked ? 'white' : '#9ab4cc'}" stroke-width="1.6" fill="none">${lockIcon(locked)}</g></g>`}`;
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
  const leftList = orderedPins(leftPort.pins, leftView, design.layouts);
  const rightList = orderedPins(rightPort.pins, rightView, design.layouts);
  const rowCount = Math.max(leftList.length, rightList.length, 1);
  const rowH = 46;
  const height = 158 + rowH * rowCount;
  const y = i => 149 + i * rowH;

  function board(side, port, list, view) {
    const x = side ? 686 : 48;
    const name = port.project.length > 20 ? port.project.slice(0, 18) + '…' : port.project;
    const inst = port.board.length > 18 ? port.board.slice(0, 16) + '…' : port.board;
    const terminal = side ? 686 : 338;
    const sideName = side ? 'right' : 'left';
    return `<g>
      ${boardFrame(x, height, side, '#4d6a90')}
      ${chip(x+18, 37, side)}
      <text x="${x+79}" y="56" font-size="16.5" font-weight="680" fill="#f3f8ff">${esc(name)}<title>${esc(port.project)}</title></text>
      <text x="${x+79}" y="77" font-size="12.5" fill="#9eb6d1">${esc(inst)}　·　${esc(port.ref)}</text>
      ${viewPillDesktop(x + 154, port.id, view)}
      <path d="M${x} 121h290" stroke="#2d4360"/>
      ${housingShroud(x, side, list, y)}
      ${list.map((ep, i) => {
        const pinObj = pins.get(key(ep));
        const net = pinObj?.net || '未命名';
        const role = pinRoleTag(pinObj);
        const state = pinState(ep, sideName);
        const ext = peer.get(key(ep));
        const reviewStatus = state === 'paired' ? (byPin.get(key(ep))?.status || 'unknown') : null;
        const color = state === 'picking' ? '#7aa4ff'
          : state === 'targetable' ? '#5ae2cb'
          : state === 'paired' ? palette[reviewStatus]
          : state === 'external' ? '#60748e' : '#8ea8c6';
        const rowFill = state === 'picking' ? '#2952e8'
          : state === 'targetable' ? '#149a86'
          : state === 'paired' ? color : '#7b97b8';
        const rowOpacity = state === 'picking' ? '.32' : state === 'targetable' ? '.16' : '0';
        const num = ep[2];
        const sub = state === 'external' ? '已接 ' + label(ext)
          : state === 'free' || state === 'targetable' ? `${role.text} · 空闲`
          : role.text;
        const subColor = state === 'targetable' ? '#7ff0de'
          : state === 'external' ? '#7c91ab' : role.color;
        const textX = x + (side ? 66 : 224);
        const anchor = side ? 'start' : 'end';
        const aria = state === 'external'
          ? `${label(ep)} 已连接到 ${label(ext)}`
          : state === 'paired'
          ? `选中导线端点 ${label(ep)}`
          : `连线端点 ${label(ep)} (${net})`;
        return `<g class="terminal design-pin ${state}" data-design-pin="${esc(key(ep))}"
          data-side="${sideName}" data-state="${state}" data-tx="${terminal}" data-ty="${y(i)}"
          role="button" tabindex="0" aria-label="${esc(aria)}">
          <title>${esc(label(ep) + ' · ' + net + (sub ? ' · ' + sub : ''))}</title>
          <rect class="pin-hit" x="${x+8}" y="${y(i)-19}" width="274" height="38" rx="6" fill="${rowFill}" opacity="${rowOpacity}"/>
          <rect x="${x+(side ? 16 : 238)}" y="${y(i)-12}" width="36" height="24" rx="5" fill="${state === 'external' ? '#1a2b40' : '#233a56'}" stroke="${state === 'external' ? '#2a3d56' : '#375375'}" stroke-width=".9"/>
          <text class="code" x="${x+(side ? 34 : 256)}" y="${y(i)+5}" text-anchor="middle" fill="${state === 'external' ? '#7a8da6' : '#e1ecfa'}" font-size="13.5">${esc(num.length > 4 ? '…' : num)}</text>
          <text class="code" x="${textX}" y="${y(i)-1}" text-anchor="${anchor}" font-size="14" fill="${state === 'external' ? '#7f93ad' : state === 'paired' && reviewStatus !== 'no_conflict' ? color : '#e7f0fb'}">${esc(net.length > 17 ? net.slice(0, 16) + '…' : net)}</text>
          <text x="${textX}" y="${y(i)+13}" text-anchor="${anchor}" font-size="10.5" fill="${subColor}">${esc(sub.length > 22 ? sub.slice(0, 21) + '…' : sub)}</text>
          <circle class="pin-dot" cx="${terminal}" cy="${y(i)}" r="${state === 'picking' || state === 'targetable' ? 6.5 : 5.5}"
            fill="${state === 'picking' ? '#2952e8' : '#101f33'}" stroke="${color}" stroke-width="2.6"
            ${state === 'free' || state === 'targetable' ? 'stroke-dasharray="3 2"' : ''}/>
        </g>`;
      }).join('')}
    </g>`;
  }

  const pillItems = [];
  const handles = [];
  const wireIds = new Map(design.wires.map(([a,b],i) => [wireKey(a,b),'W'+String(i+1).padStart(2,'0')]));
  const wiresSvg = pairWires.map(([a, b]) => {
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
      pillItems.push({x: 472, y: y1 + 0.156 * (y2 - y1), spec, color: active ? '#87abff' : color});
    }
    const badge = warning ? `<g transform="translate(617,${y2})">
      <circle r="11" fill="#132236" stroke="${color}" stroke-width="1.7"/>
      <text text-anchor="middle" y="5" font-size="14.5" font-weight="bold" fill="${color}">${status === 'error' ? '!' : '?'}</text></g>` : '';
    const swatch = spec?.color ? COLOR_SWATCHES[spec.color]?.hex : null;
    handles.push(`<g class="wire-handle ${active ? 'selected' : ''}" data-design-wire="${esc(wk)}" role="button" tabindex="0"
      aria-label="选中导线 ${wireIds.get(wk)} ${esc(label(a) + ' 到 ' + label(b))}" aria-pressed="${active}">
      <title>${esc(`${wireIds.get(wk)} · ${label(a)} ↔ ${label(b)}${specTitle(spec)}`)} · 点击改接、互换、删除或编辑规格</title>
      <rect x="358" y="${y1 - 12}" width="44" height="24" rx="12" fill="${active ? '#2952e8' : '#122236'}"
        stroke="${active ? '#9db8ff' : color}" stroke-width="${active ? 1.8 : 1.3}"/>
      ${swatch ? `<circle cx="368" cy="${y1}" r="3.6" fill="${swatch}" stroke="#94a3b8" stroke-width=".7"/>` : ''}
      <text x="${swatch ? 384 : 380}" y="${y1 + 4}" text-anchor="middle" fill="${active ? '#ffffff' : '#dce8f8'}"
        font-size="11" font-weight="650" font-family="Consolas,monospace">${wireIds.get(wk)}</text>
    </g>`);
    return `<g class="wire design-wire ${active ? 'selected focused' : ''} ${warning ? 'warn-wire' : ''}" data-design-wire="${esc(wk)}" style="color:${color}">
      <title>${esc(label(a) + ' ↔ ' + label(b) + specTitle(spec))} · 点击编辑规格、改接或删除</title>
      <path d="${d}" fill="none" stroke="${active ? '#2952e8' : '#0d192b'}" stroke-width="${active ? 11.5 : 9.5}" stroke-opacity="${active ? '.48' : '1'}"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="${active ? 4.2 : 2.6}" ${warning ? 'stroke-dasharray="8 5"' : ''} stroke-linecap="round"/>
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
  const leftList = orderedPins(leftPort.pins, leftView, design.layouts);
  const rightList = orderedPins(rightPort.pins, rightView, design.layouts);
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
    return `<rect x="${x}" y="10" width="144" height="${h - 20}" rx="10" fill="#14243a" stroke="#4d6a90"/>
      <path d="M${x+10} 10.6h124" stroke="${side ? '#3b82f6' : '#14b8a6'}" stroke-width="2.2" stroke-linecap="round"/>
      <text x="${x+72}" y="32" text-anchor="middle" fill="#fff" font-weight="650" font-size="14.5">${esc(short(port.board))}</text>
      <text x="${x+72}" y="49" text-anchor="middle" fill="#a8bed9" font-size="12">${esc(short(port.ref))}</text>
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
          <rect x="${x+5}" y="${y(i)-17}" width="134" height="34" rx="5" fill="${color}" opacity="${state === 'picking' ? '.3' : state === 'targetable' ? '.16' : '0'}"/>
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
      <path d="${d}" fill="none" stroke="${active ? '#2952e8' : '#0d192b'}" stroke-width="${active ? 10 : 9}" stroke-opacity="${active ? '.45' : '1'}"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="${active ? 3.8 : 2.5}" ${status === 'no_conflict' ? '' : 'stroke-dasharray="6 4"'}/>
      <path d="${d}" fill="none" stroke="transparent" stroke-width="18"/></g>`;
  });

  return `<svg class="graph design-graph" viewBox="0 0 420 ${h}" role="group" aria-label="可视化线束设计画布">${boards.join('')}${wiresSvg.join('')}<path id="dragWire" class="drag-wire" d="" hidden/></svg>`;
}
