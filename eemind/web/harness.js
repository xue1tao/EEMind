// Interactive visual harness designer: direct wiring, rewiring, swap, undo/redo,
// connector viewing direction, and wire assembly specs with live whole-graph pre-review.
import {allPorts, COLOR_SWATCHES, esc, key, label, portId, problems, wireKey} from './diagram.js';

const $ = id => document.getElementById(id);
const validLength = n => Number.isFinite(n) && n >= 0.01 && n <= 100000;
const GAUGES = ['28 AWG', '26 AWG', '24 AWG', '22 AWG', '20 AWG', '18 AWG', '0.3 mm²', '0.5 mm²', '1.0 mm²'];
const STATUS_TEXT = {error:'冲突', unknown:'待确认', no_conflict:'未见冲突'};

function cloneState({wires, views, specs, layouts, mates, engineering}) {
  return {
    engineering, // immutable configuration shared by undo/redo snapshots
    wires: wires.map(([a, b]) => [[...a], [...b]]),
    views: {...views},
    layouts: {...layouts}, // layout records are replaced, never mutated by the editor
    mates: [...(mates || [])],
    specs: new Map([...specs].map(([k, v]) => [k, {...v, endpoints: v.endpoints.map(ep => [...ep])}]))
  };
}

function serializeState(state) {
  const wires = state.wires;
  const views = Object.fromEntries(Object.entries(state.views).filter(([, v]) => v === 'rear').sort());
  const specList = [];
  for (const [a, b] of wires) {
    const rec = state.specs.get(wireKey(a, b));
    if (!rec) continue;
    const item = {endpoints: [[...a], [...b]]};
    if (rec.color) item.color = rec.color;
    if (rec.gauge) item.gauge = rec.gauge;
    if (rec.length_mm != null && rec.length_mm !== '') item.length_mm = rec.length_mm;
    if (rec.note) item.note = rec.note;
    if (Object.keys(item).length > 1) specList.push(item);
  }
  const harness = {...state.engineering};
  if (state.mates.length) harness.mates = state.mates;
  if (Object.keys(state.layouts).length) harness.layouts = Object.fromEntries(Object.entries(state.layouts).sort());
  if (Object.keys(views).length) harness.views = views;
  if (specList.length) harness.wires = specList;
  return {wires, harness: Object.keys(harness).length ? harness : null};
}

function draftSignature(state) {
  const rawLengths = [...state.specs.entries()]
    .filter(([, v]) => v.lengthRaw !== undefined)
    .map(([k, v]) => [k, v.lengthRaw])
    .sort();
  return JSON.stringify([serializeState(state), rawLengths]);
}

export function createHarnessEditor({api, icon, say, onRedraw, onSave, onExit}) {
  let active = false;
  let sessionId = null;
  let baseGraph = null;
  let previewGraph = null;
  let ports = [];
  let leftIdx = 0;
  let rightIdx = 1;
  let state = null;
  let initialSig = '';
  let undoStack = [];
  let redoStack = [];
  let pendingPin = null;
  let pendingSide = null;
  let selectedWire = null;
  let previewTimer = null;
  let revision = 0;
  let pendingReq = Promise.resolve();
  let previewError = '';
  let previewReady = true;
  let saving = false;
  let drag = null;
  let suppressClick = false;
  let activeEditTag = '';

  const currentLeft = () => ports[leftIdx];
  const currentRight = () => ports[rightIdx];

  function ensureDistinctRight() {
    if (!ports[leftIdx]) leftIdx = 0;
    if (!ports[rightIdx] || ports[rightIdx].board === ports[leftIdx].board) {
      const idx = ports.findIndex(p => p.board !== ports[leftIdx].board);
      rightIdx = idx >= 0 ? idx : leftIdx;
    }
  }

  function isDirty() {
    return active && draftSignature(state) !== initialSig;
  }

  function pushHistory(mutate, {coalesce = false, tag = '', keepInspector = false} = {}) {
    if (saving) return false;
    const before = cloneState(state);
    const prevSig = draftSignature(state);
    mutate(state);
    const nextSig = draftSignature(state);
    if (nextSig === prevSig) return false;
    if (!(coalesce && tag && activeEditTag === tag)) {
      undoStack.push(before);
      if (undoStack.length > 80) undoStack.shift();
      redoStack = [];
    }
    activeEditTag = coalesce ? tag : '';
    if (selectedWire && !state.wires.some(([a, b]) => wireKey(a, b) === selectedWire)) {
      selectedWire = null;
    }
    schedulePreview();
    if (keepInspector) {
      renderBarStatus();
      onRedraw();
    } else {
      renderAll();
    }
    return true;
  }

  function undo() {
    if (!active || !undoStack.length || saving) return;
    activeEditTag = '';
    redoStack.push(cloneState(state));
    state = undoStack.pop();
    pendingPin = pendingSide = null;
    if (selectedWire && !state.wires.some(([a, b]) => wireKey(a, b) === selectedWire)) selectedWire = null;
    schedulePreview();
    renderAll();
  }

  function redo() {
    if (!active || !redoStack.length || saving) return;
    activeEditTag = '';
    undoStack.push(cloneState(state));
    state = redoStack.pop();
    pendingPin = pendingSide = null;
    if (selectedWire && !state.wires.some(([a, b]) => wireKey(a, b) === selectedWire)) selectedWire = null;
    schedulePreview();
    renderAll();
  }

  function resetAll() {
    if (!active || !isDirty() || saving) return;
    pushHistory(s => {
      const fresh = initState(baseGraph);
      s.wires = fresh.wires;
      s.views = fresh.views;
      s.layouts = fresh.layouts;
      s.mates = fresh.mates;
      s.specs = fresh.specs;
    });
    pendingPin = pendingSide = selectedWire = null;
    renderAll();
  }

  function initState(graph, externalViews = {}) {
    const views = {...(graph.harness?.views || {}), ...externalViews};
    const specs = new Map();
    for (const item of graph.harness?.wires || []) {
      specs.set(wireKey(item.endpoints[0], item.endpoints[1]), {
        ...item,
        endpoints: item.endpoints.map(ep => [...ep])
      });
    }
    const {views: originalViews, wires: originalSpecs, layouts, mates, ...engineering} = graph.harness || {};
    return cloneState({wires:graph.wires, views, specs, layouts, mates, engineering});
  }

  function validateLocalSpecs() {
    for (const [a, b] of state.wires) {
      const rec = state.specs.get(wireKey(a, b));
      if (!rec) continue;
      if (rec.lengthRaw !== undefined && rec.lengthRaw !== '') {
        const num = Number(rec.lengthRaw);
        if (!validLength(num)) {
          return `${label(a)} ↔ ${label(b)} · 长度需在 0.01 至 100000 mm 之间`;
        }
      }
    }
    return '';
  }

  function schedulePreview() {
    clearTimeout(previewTimer);
    const version = ++revision;
    previewError = '';
    const localErr = validateLocalSpecs();
    if (localErr) {
      previewError = localErr;
      previewReady = false;
      renderBarStatus();
      return;
    }
    previewReady = false;
    renderBarStatus();
    const payload = serializeState(state);
    previewTimer = setTimeout(() => {
      pendingReq = pendingReq.then(async () => {
        if (!active || version !== revision) return;
        try {
          const res = await api('harness', {
            id: sessionId,
            action: 'preview',
            wires: payload.wires,
            harness: payload.harness
          });
          if (!active || version !== revision) return;
          previewGraph = res.graph;
          previewError = '';
          previewReady = true;
          // Never replace the input or its IME composition when a preview arrives.
          renderBarStatus();
          renderInspector(true);
          onRedraw();
        } catch (e) {
          if (!active || version !== revision) return;
          previewError = e.message;
          previewReady = false;
          renderBarStatus();
          onRedraw();
        }
      });
    }, 160);
  }

  function addWire(a, b) {
    if (a[0] === b[0]) {
      say('导线必须连接不同板卡的连接器。');
      return false;
    }
    const used = new Set(state.wires.flat().map(key));
    if (used.has(key(a)) || used.has(key(b))) {
      say('端点已被占用，请先改接或删除原导线。');
      return false;
    }
    const leftFirst = portId(a) === currentLeft().id ? [a, b] : [b, a];
    pushHistory(s => {
      s.wires.push(leftFirst);
    });
    selectedWire = wireKey(leftFirst[0], leftFirst[1]);
    pendingPin = pendingSide = null;
    renderAll();
    return true;
  }

  function deleteWire(wk) {
    const idx = state.wires.findIndex(([a, b]) => wireKey(a, b) === wk);
    if (idx < 0) return;
    pushHistory(s => {
      s.wires.splice(idx, 1);
      s.specs.delete(wk);
    });
    if (selectedWire === wk) selectedWire = null;
    renderAll();
  }

  function rewireOrSwap(wk, side, targetEp) {
    const idx = state.wires.findIndex(([a, b]) => wireKey(a, b) === wk);
    if (idx < 0) return;
    const wire = state.wires[idx];
    const [leftEnd, rightEnd] = portId(wire[0]) === currentLeft().id ? [wire[0], wire[1]] : [wire[1], wire[0]];
    const currentEnd = side === 'left' ? leftEnd : rightEnd;
    if (key(currentEnd) === key(targetEp)) return;

    const otherIdx = state.wires.findIndex((w, i) => i !== idx && (key(w[0]) === key(targetEp) || key(w[1]) === key(targetEp)));
    if (otherIdx >= 0) {
      // Check if the other wire belongs to the same connector pair so we can perform a clean atomic swap!
      const ow = state.wires[otherIdx];
      const inPair = (portId(ow[0]) === currentLeft().id && portId(ow[1]) === currentRight().id)
        || (portId(ow[1]) === currentLeft().id && portId(ow[0]) === currentRight().id);
      if (!inPair) {
        say('目标针脚已被其他连接器的导线占用，无法直接互换。');
        return;
      }
      const [oLeft, oRight] = portId(ow[0]) === currentLeft().id ? [ow[0], ow[1]] : [ow[1], ow[0]];
      const spec1 = state.specs.get(wk);
      const wk2 = wireKey(ow[0], ow[1]);
      const spec2 = state.specs.get(wk2);
      const next1 = side === 'left' ? [targetEp, rightEnd] : [leftEnd, targetEp];
      const next2 = side === 'left' ? [currentEnd, oRight] : [oLeft, currentEnd];
      pushHistory(s => {
        s.wires[idx] = next1;
        s.wires[otherIdx] = next2;
        s.specs.delete(wk);
        s.specs.delete(wk2);
        if (spec1) s.specs.set(wireKey(next1[0], next1[1]), {...spec1, endpoints: next1.map(ep => [...ep])});
        if (spec2) s.specs.set(wireKey(next2[0], next2[1]), {...spec2, endpoints: next2.map(ep => [...ep])});
      });
      selectedWire = wireKey(next1[0], next1[1]);
      renderAll();
      return;
    }

    const next = side === 'left' ? [targetEp, rightEnd] : [leftEnd, targetEp];
    const spec = state.specs.get(wk);
    pushHistory(s => {
      s.wires[idx] = next;
      s.specs.delete(wk);
      if (spec) s.specs.set(wireKey(next[0], next[1]), {...spec, endpoints: next.map(ep => [...ep])});
    });
    selectedWire = wireKey(next[0], next[1]);
    renderAll();
  }

  function matchByPinNumber() {
    const left = currentLeft(), right = currentRight();
    if (!left || !right || left.board === right.board) return;
    const used = new Set(state.wires.flat().map(key));
    const freeLeft = left.pins.filter(ep => !used.has(key(ep)));
    const freeRight = new Map(right.pins.filter(ep => !used.has(key(ep))).map(ep => [ep[2], ep]));
    const pairs = freeLeft.filter(ep => freeRight.has(ep[2])).map(ep => [ep, freeRight.get(ep[2])]);
    if (!pairs.length) {
      say('当前连接器对没有可按同针号配对的空闲针脚。');
      return;
    }
    pushHistory(s => {
      for (const [a, b] of pairs) s.wires.push([a, b]);
    });
    pendingPin = pendingSide = null;
    renderAll();
  }

  function clearCurrentPair() {
    const left = currentLeft(), right = currentRight();
    const removed = [];
    const kept = [];
    for (const w of state.wires) {
      const pa = portId(w[0]), pb = portId(w[1]);
      if ((pa === left.id && pb === right.id) || (pa === right.id && pb === left.id)) removed.push(w);
      else kept.push(w);
    }
    if (!removed.length) return;
    pushHistory(s => {
      s.wires = kept;
      for (const [a, b] of removed) s.specs.delete(wireKey(a, b));
    });
    pendingPin = pendingSide = selectedWire = null;
    renderAll();
  }

  function flipPort(port) {
    if (!active) return false;
    pushHistory(s => {
      s.views[port] = s.views[port] === 'rear' ? 'front' : 'rear';
    });
    const rear = state.views[port] === 'rear';
    say(`已切换 ${port} 为${rear ? '背视（进线面）' : '正视（插接面）'} · 物理针号与接线不变`);
    return true;
  }

  function updateWireSpec(wk, patch, opts = {}) {
    const wire = state.wires.find(([a, b]) => wireKey(a, b) === wk);
    if (!wire) return;
    pushHistory(s => {
      const prev = s.specs.get(wk) || {endpoints: wire.map(ep => [...ep])};
      const next = {...prev, ...patch};
      if ('color' in patch) {
        const trimmed = String(patch.color || '').trim();
        if (trimmed) next.color = trimmed;
        else delete next.color;
      }
      if ('gauge' in patch) {
        const trimmed = String(patch.gauge || '').trim();
        if (trimmed) next.gauge = trimmed;
        else delete next.gauge;
      }
      if ('note' in patch) {
        const trimmed = String(patch.note || '').trim();
        if (trimmed) next.note = trimmed;
        else delete next.note;
      }
      if ('lengthRaw' in patch) {
        const raw = String(patch.lengthRaw ?? '').trim();
        if (!raw) {
          delete next.length_mm;
          delete next.lengthRaw;
        } else {
          const num = Number(raw);
          if (validLength(num)) {
            next.length_mm = num;
            delete next.lengthRaw;
          } else {
            next.lengthRaw = raw;
            delete next.length_mm;
          }
        }
      }
      const hasAny = next.color || next.gauge || next.length_mm != null || next.lengthRaw || next.note;
      if (hasAny) s.specs.set(wk, next);
      else s.specs.delete(wk);
    }, opts);
  }

  function renderBarStatus() {
    const statusEl = $('hdStatus');
    const saveBtn = $('hdSave');
    if (!statusEl || !saveBtn) return;
    const rev = previewGraph?.review || [];
    const errors = rev.filter(r => r.status === 'error').length;
    const unknown = rev.filter(r => r.status === 'unknown').length;
    const ok = rev.filter(r => r.status === 'no_conflict').length;
    if (previewError) {
      statusEl.innerHTML = `<span class="hdErr">${esc(previewError)}</span>`;
    } else if (!previewReady) {
      statusEl.innerHTML = `<span class="hdMeta">正在复查整图…</span>`;
    } else {
      statusEl.innerHTML = `<span class="badge error">冲突 ${errors}</span>
        <span class="badge unknown">待确认 ${unknown}</span>
        <span class="badge">未见冲突 ${ok}</span>
        <span class="hdMeta">${state.wires.length} 根线${isDirty() ? ' · 已修改' : ''}</span>`;
    }
    saveBtn.disabled = saving || !previewReady || !!previewError || !isDirty();
    if ($('hdUndo')) $('hdUndo').disabled = saving || !undoStack.length;
    if ($('hdRedo')) $('hdRedo').disabled = saving || !redoStack.length;
    if ($('hdReset')) $('hdReset').disabled = saving || !isDirty();
  }

  function renderBar() {
    const bar = $('harnessBar');
    if (!active) {
      bar.hidden = true;
      bar.replaceChildren();
      return;
    }
    bar.hidden = false;
    const left = currentLeft(), right = currentRight();
    const used = new Set(state.wires.flat().map(key));
    const freeL = left.pins.filter(ep => !used.has(key(ep)));
    const freeR = new Set(right.pins.filter(ep => !used.has(key(ep))).map(ep => ep[2]));
    const canMatch = freeL.some(ep => freeR.has(ep[2]));
    const pairCount = state.wires.filter(([a, b]) =>
      (portId(a) === left.id && portId(b) === right.id) || (portId(b) === left.id && portId(a) === right.id)).length;

    bar.innerHTML = `<div class="hdRow">
        <div class="hdGroup">
          <select id="hdLeftPort" aria-label="左侧连接器">${ports.map((p, i) =>
            `<option value="${i}" ${i === leftIdx ? 'selected' : ''}>${esc(p.id + ' · ' + p.project)}</option>`).join('')}</select>
          <span class="hdSep">↔</span>
          <select id="hdRightPort" aria-label="右侧连接器">${ports.flatMap((p, i) =>
            p.board !== left.board ? [`<option value="${i}" ${i === rightIdx ? 'selected' : ''}>${esc(p.id + ' · ' + p.project)}</option>`] : []).join('')}</select>
        </div>
        <div class="grow"></div>
        <div id="hdStatus" role="status"></div>
      </div>
      <div class="hdRow">
        <div class="hdGroup">
          <button id="hdMatchPins" ${canMatch ? '' : 'disabled'}>按同针号连线</button>
          <button id="hdClearPair" ${pairCount ? '' : 'disabled'}>清空当前对</button>
          <span class="hdDivider" aria-hidden="true"></span>
          <button id="hdUndo" title="撤销 (Ctrl+Z)" ${undoStack.length ? '' : 'disabled'}>撤销 <kbd>Ctrl+Z</kbd></button>
          <button id="hdRedo" title="重做 (Ctrl+Y)" ${redoStack.length ? '' : 'disabled'}>重做 <kbd>Ctrl+Y</kbd></button>
          <button id="hdReset" ${isDirty() ? '' : 'disabled'}>还原</button>
        </div>
        <div class="grow"></div>
        <div class="hdGroup">
          <button id="hdCancel">退出设计</button>
          <button id="hdSave" class="primary">保存副本并审查</button>
        </div>
      </div>`;

    $('hdLeftPort').onchange = e => {
      leftIdx = +e.target.value;
      ensureDistinctRight();
      pendingPin = pendingSide = selectedWire = null;
      renderAll();
    };
    $('hdRightPort').onchange = e => {
      rightIdx = +e.target.value;
      pendingPin = pendingSide = selectedWire = null;
      renderAll();
    };
    $('hdMatchPins').onclick = matchByPinNumber;
    $('hdClearPair').onclick = clearCurrentPair;
    $('hdUndo').onclick = undo;
    $('hdRedo').onclick = redo;
    $('hdReset').onclick = resetAll;
    $('hdCancel').onclick = () => close();
    $('hdSave').onclick = save;
    renderBarStatus();
  }

  function renderInspector(previewOnly = false) {
    const box = $('harnessInspector');
    if (!active) {
      box.hidden = true;
      box.replaceChildren();
      return;
    }
    box.hidden = false;
    const pinsMap = new Map(previewGraph.pins.map(p => [key([p.board, p.ref, p.number]), p]));

    if (pendingPin) {
      const net = pinsMap.get(key(pendingPin))?.net || '未命名';
      const opposite = pendingSide === 'left' ? '右侧' : '左侧';
      box.innerHTML = `<div class="hdTip"><b>连线中</b>
        <span>已选 <code>${esc(label(pendingPin))}</code>（${esc(net)}），请点击${opposite}连接器上的空闲针脚完成连线，或按 Esc 取消。</span>
        <button id="hdCancelPick">取消选针</button></div>`;
      $('hdCancelPick').onclick = () => { pendingPin = pendingSide = null; renderAll(); };
      return;
    }

    const wire = selectedWire && state.wires.find(([a, b]) => wireKey(a, b) === selectedWire);
    if (!wire) {
      box.innerHTML = `<div class="hdTip"><span>直接点击或拖拽左右空闲针脚连线；点击已有导线可改接、互换针脚、删除或记录线色与线径；点击连接器顶部的「正视 / 背视」切换观察方向（物理针号与接线不变）。</span></div>`;
      return;
    }

    const left = currentLeft(), right = currentRight();
    const [leftEnd, rightEnd] = portId(wire[0]) === left.id ? [wire[0], wire[1]] : [wire[1], wire[0]];
    const wk = wireKey(leftEnd, rightEnd);
    const spec = state.specs.get(wk) || {};
    const status = problems(previewGraph).get(key(leftEnd))?.status || 'unknown';
    if (previewOnly && box.querySelector('input:focus')) {
      const badge = box.querySelector('.hdWireHead .badge');
      badge.className = 'badge ' + status;
      badge.textContent = STATUS_TEXT[status];
      return;
    }
    const used = new Map();
    for (const [a, b] of state.wires) {
      used.set(key(a), b);
      used.set(key(b), a);
    }

    function targetOptions(port, currentEnd, oppositePort) {
      return port.pins.flatMap(ep => {
        const k = key(ep);
        const net = pinsMap.get(k)?.net || '未命名';
        if (k === key(currentEnd)) {
          return [`<option value="${esc(k)}" selected>${esc(ep[2] + ' · ' + net)}（当前）</option>`];
        }
        const peer = used.get(k);
        if (!peer) {
          return [`<option value="${esc(k)}">${esc(ep[2] + ' · ' + net)}（空闲）</option>`];
        }
        if (portId(peer) === oppositePort.id) {
          return [`<option value="${esc(k)}">${esc(ep[2] + ' · ' + net)}（与 ${esc(peer[2])} 互换）</option>`];
        }
        return [];
      }).join('');
    }

    const swatches = Object.entries(COLOR_SWATCHES).map(([code, info]) =>
      `<button type="button" class="hdSwatch" data-color="${code}" aria-pressed="${spec.color === code}">
        <i style="background:${info.hex}"></i>${code} ${info.name}</button>`).join('');

    const lengthVal = spec.lengthRaw !== undefined ? spec.lengthRaw : (spec.length_mm ?? '');
    box.innerHTML = `<div class="hdWireHead">
        <code>${esc(label(leftEnd))} ↔ ${esc(label(rightEnd))}</code>
        <span class="badge ${status}">${STATUS_TEXT[status]}</span>
        <button type="button" id="hdDeleteWire" class="hdDanger">删除导线</button>
      </div>
      <div class="hdPanels">
        <div class="hdPanel">
          <div class="hdPanelTitle"><span>端点改接与互换</span></div>
          <div class="hdStack">
            <label>左端针脚（改接或互换）<select id="hdLeftTarget">${targetOptions(left, leftEnd, right)}</select></label>
            <label>右端针脚（改接或互换）<select id="hdRightTarget">${targetOptions(right, rightEnd, left)}</select></label>
          </div>
        </div>
        <div class="hdPanel">
          <div class="hdPanelTitle"><span>装配线材记录</span><span>IEC 60757 预设</span></div>
          <div class="hdSwatches">${swatches}
            <button type="button" class="hdSwatch" data-color="">清除</button></div>
          <div class="hdGrid">
            <label>线色（IEC / 自定义）<input id="hdColor" type="text" maxlength="40" value="${esc(spec.color || '')}" placeholder="如 BK / RD / 红白"></label>
            <label>线径<input id="hdGauge" type="text" maxlength="32" list="hdGaugeList" value="${esc(spec.gauge || '')}" placeholder="如 22 AWG / 0.5 mm²"></label>
            <label>长度（mm）<input id="hdLength" type="number" step="any" min="0.01" max="100000" value="${esc(lengthVal)}" placeholder="如 150"></label>
            <label class="hdSpan3">装配备注<input id="hdNote" type="text" maxlength="160" value="${esc(spec.note || '')}" placeholder="如 双绞、压接端子型号、测试假设"></label>
          </div>
          <p class="hdBound">线色、线径、长度与备注仅作装配记录，不作为电气额定值或载流能力依据。</p>
        </div>
      </div>
      <datalist id="hdGaugeList">${GAUGES.map(g => `<option value="${g}"></option>`).join('')}</datalist>`;

    if (state.mates.some(m=>wire.some(ep=>m.ports.includes(portId(ep))))) {
      const panel=box.querySelector('.hdPanels .hdPanel:last-child');
      panel.innerHTML='<div class="hdPanelTitle">直接对插 · 不裁线</div><p class="hdBound">此连接只记录触点对应关系。原有线材数据保留在清单中，取消对插后可继续编辑。</p>';
      $('hdDeleteWire').textContent='删除连接';
    }
    $('hdDeleteWire').onclick = () => deleteWire(wk);
    $('hdLeftTarget').onchange = e => rewireOrSwap(wk, 'left', JSON.parse(e.target.value));
    $('hdRightTarget').onchange = e => rewireOrSwap(wk, 'right', JSON.parse(e.target.value));
    box.querySelectorAll('[data-color]').forEach(btn => {
      btn.onclick = () => updateWireSpec(wk, {color: btn.dataset.color});
    });
    const bindInput = (id, keyName) => {
      const el = $(id);
      if (!el) return;
      el.oninput = () => updateWireSpec(wk, {[keyName]: el.validity.badInput ? '?' : el.value},
        {coalesce: true, tag: wk + ':' + keyName, keepInspector: true});
      el.onblur = () => { activeEditTag = ''; };
    };
    bindInput('hdColor', 'color');
    bindInput('hdGauge', 'gauge');
    bindInput('hdLength', 'lengthRaw');
    bindInput('hdNote', 'note');
  }

  function renderAll() {
    if (!active) return;
    renderBar();
    renderInspector();
    onRedraw();
  }

  async function save() {
    if (!active || saving || !previewReady || !isDirty()) return;
    const localErr = validateLocalSpecs();
    if (localErr) {
      previewError = localErr;
      renderBarStatus();
      return;
    }
    saving = true;
    document.querySelector('.shell').inert = true;
    renderBarStatus();
    const payload = serializeState(state);
    const chosenPair = [currentLeft().id, currentRight().id].sort().join('|');
    try {
      const saved = await api('harness', {
        id: sessionId,
        action: 'save',
        wires: payload.wires,
        harness: payload.harness
      });
      close(true);
      await onSave(saved, chosenPair, payload.wires);
    } catch (e) {
      previewError = e.message;
      previewReady = false;
    } finally {
      saving = false;
      document.querySelector('.shell').inert = false;
      if (active) renderBarStatus();
    }
  }

  function open({id, graph, initialPair, externalViews}) {
    const all = allPorts(graph);
    const boardSet = new Set(all.map(p => p.board));
    if (boardSet.size < 2) {
      say('至少需要两块板卡的连接器才能设计跨板线束。');
      return false;
    }
    active = true;
    sessionId = id;
    baseGraph = graph;
    previewGraph = graph;
    ports = all;
    initialSig = draftSignature(initState(graph));
    state = initState(graph, externalViews);
    undoStack = [];
    redoStack = [];
    activeEditTag = '';
    pendingPin = pendingSide = selectedWire = null;
    previewError = '';
    previewReady = true;
    leftIdx = 0;
    rightIdx = 1;
    if (initialPair) {
      const lId = portId(initialPair.left[0]);
      const rId = portId(initialPair.right[0]);
      const li = ports.findIndex(p => p.id === lId);
      const ri = ports.findIndex(p => p.id === rId);
      if (li >= 0) leftIdx = li;
      if (ri >= 0) rightIdx = ri;
    }
    ensureDistinctRight();
    renderAll();
    return true;
  }

  function close(silent = false) {
    if (!active) return true;
    if (!silent && (saving || (isDirty() && !confirm('线束修改尚未保存，确定放弃并退出设计吗？')))) return false;
    clearTimeout(previewTimer);
    ++revision;
    active = false;
    pendingPin = pendingSide = selectedWire = null;
    drag = null;
    $('harnessBar').hidden = true;
    $('harnessBar').replaceChildren();
    $('harnessInspector').hidden = true;
    $('harnessInspector').replaceChildren();
    if (!silent) onExit();
    return true;
  }

  function handleCanvasClick(e) {
    if (!active) return false;
    if (suppressClick) {
      suppressClick = false;
      return true;
    }
    const flip = e.target.closest('[data-flip-port]');
    if (flip) return flipPort(flip.dataset.flipPort);

    const wireEl = e.target.closest('[data-design-wire]');
    if (wireEl) {
      const wk = wireEl.dataset.designWire;
      pendingPin = pendingSide = null;
      selectedWire = selectedWire === wk ? null : wk;
      renderAll();
      return true;
    }

    const pinEl = e.target.closest('[data-design-pin]');
    if (!pinEl) return false;
    const ep = JSON.parse(pinEl.dataset.designPin);
    const side = pinEl.dataset.side;
    const pinState = pinEl.dataset.state;

    if (pinState === 'external') {
      say('该针脚已连接到其他连接器，请切换连接器对查看或先解除原连线。');
      return true;
    }
    if (pinState === 'paired') {
      // Clicking an already-wired pin selects its wire for quick rewire/swap/spec editing.
      const found = state.wires.find(([a, b]) => key(a) === key(ep) || key(b) === key(ep));
      if (found) {
        pendingPin = pendingSide = null;
        selectedWire = wireKey(found[0], found[1]);
        renderAll();
      }
      return true;
    }
    if (!pendingPin) {
      selectedWire = null;
      pendingPin = ep;
      pendingSide = side;
      renderAll();
      return true;
    }
    if (key(pendingPin) === key(ep)) {
      pendingPin = pendingSide = null;
      renderAll();
      return true;
    }
    if (pendingSide === side) {
      pendingPin = ep;
      renderAll();
      return true;
    }
    addWire(pendingPin, ep);
    return true;
  }

  function handlePointerDown(e) {
    if (!active || e.button !== 0) return;
    const pinEl = e.target.closest('[data-design-pin]');
    if (!pinEl) return;
    const pinState = pinEl.dataset.state;
    if (pinState !== 'free' && pinState !== 'targetable') return;
    const svg = pinEl.closest('svg.design-graph');
    if (!svg) return;
    drag = {
      svg,
      ep: JSON.parse(pinEl.dataset.designPin),
      side: pinEl.dataset.side,
      x1: Number(pinEl.dataset.tx),
      y1: Number(pinEl.dataset.ty),
      startX: e.clientX,
      startY: e.clientY,
      moved: false
    };
  }

  function svgPoint(svg, clientX, clientY) {
    const pt = svg.createSVGPoint();
    pt.x = clientX;
    pt.y = clientY;
    const ctm = svg.getScreenCTM();
    return ctm ? pt.matrixTransform(ctm.inverse()) : {x:0, y:0};
  }

  function handlePointerMove(e) {
    if (!drag || !active) return;
    const dx = e.clientX - drag.startX, dy = e.clientY - drag.startY;
    if (!drag.moved && Math.hypot(dx, dy) < 6) return;
    drag.moved = true;
    const line = drag.svg.querySelector('#dragWire');
    if (!line) return;
    const pt = svgPoint(drag.svg, e.clientX, e.clientY);
    const mid = (drag.x1 + pt.x) / 2;
    line.setAttribute('d', `M${drag.x1} ${drag.y1} C${mid} ${drag.y1} ${mid} ${pt.y} ${pt.x} ${pt.y}`);
    line.hidden = false;
  }

  function handlePointerUp(e) {
    if (!drag || !active) return;
    const currentDrag = drag;
    drag = null;
    const line = currentDrag.svg.querySelector('#dragWire');
    if (line) {
      line.hidden = true;
      line.setAttribute('d', '');
    }
    if (!currentDrag.moved) return;
    suppressClick = true;
    setTimeout(() => { suppressClick = false; }, 60);
    const target = document.elementFromPoint(e.clientX, e.clientY)?.closest('[data-design-pin]');
    if (!target) return;
    const side = target.dataset.side;
    const pinState = target.dataset.state;
    if (side === currentDrag.side || (pinState !== 'free' && pinState !== 'targetable')) return;
    addWire(currentDrag.ep, JSON.parse(target.dataset.designPin));
  }

  function handleKeyDown(e) {
    if (!active || $('modal').open) return false;
    const tag = document.activeElement?.tagName;
    const typing = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
    if ((e.ctrlKey || e.metaKey) && !e.altKey) {
      const k = e.key.toLowerCase();
      if (k === 'z' && !e.shiftKey && !typing) {
        e.preventDefault();
        undo();
        return true;
      }
      if ((k === 'y' || (k === 'z' && e.shiftKey)) && !typing) {
        e.preventDefault();
        redo();
        return true;
      }
    }
    if (e.key === 'Escape' && !$('modal').open) {
      if (pendingPin) {
        pendingPin = pendingSide = null;
        renderAll();
        return true;
      }
      if (selectedWire) {
        selectedWire = null;
        renderAll();
        return true;
      }
    }
    if ((e.key === 'Delete' || e.key === 'Backspace') && selectedWire && !typing && !$('modal').open) {
      e.preventDefault();
      deleteWire(selectedWire);
      return true;
    }
    return false;
  }

  return {
    isActive: () => active,
    isDirty,
    isPending: () => active && !previewReady,
    open,
    close,
    flipPort,
    setLayout: (id, value) => pushHistory(s => {
      if (value) s.layouts[id] = value;
      else delete s.layouts[id];
    }),
    setMate: (index, value) => pushHistory(s => {
      if (index < 0 && value) s.mates.push(value);
      else if (index >= 0) s.mates.splice(index,1,...(value?[value]:[]));
    }),
    graph: () => active ? previewGraph : null,
    views: () => active ? state.views : null,
    specs: () => active ? state.specs : null,
    designProps: () => active ? {
      leftPort: currentLeft(),
      rightPort: currentRight(),
      layouts: state.layouts,
      mates: state.mates,
      wires: state.wires,
      pendingPin,
      pendingSide,
      selectedWire
    } : null,
    handleCanvasClick,
    handlePointerDown,
    handlePointerMove,
    handlePointerUp,
    handleKeyDown
  };
}
