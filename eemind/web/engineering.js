// Unified P7.8–P7.13 Harness Engineering Suite UI
import {esc} from './diagram.js';

const $ = id => document.getElementById(id);

export function openEngineering({api, icon, say, active, current, onClose, onSaved}) {
  const host = $('engineering');
  let tab = 'selection';
  let selData = null;
  let selDraft = structuredClone(active().graph.harness?.selection || {});
  let selExport = null;
  let ampData = null;
  let ampDraft = structuredClone(active().graph.harness?.ampacity || {});
  let ampExport = null;
  let routeData = null;
  let routeDraft = structuredClone(active().graph.harness?.routing || {});
  let routeExport = null;
  let dwgData = null;
  let procDraft = structuredClone(active().graph.harness?.process || {});
  let mfgData = null;
  let mfgExport = null;
  let tstData = null;
  let tstDraft = structuredClone(active().graph.harness?.test_records || null);
  let tstExport = null;

  function engineeringDrafts() {
    const input = {selection:selDraft, ampacity:ampDraft, routing:routeDraft, process:procDraft};
    return Object.fromEntries(Object.entries(input).map(([key,value]) =>
      [key, Object.keys(value).length ? value : null]));
  }

  const tabs = [
    {id: 'selection', code: 'P7.8', label: '连接器选型与 BOM'},
    {id: 'ampacity', code: 'P7.9', label: '载流与压降'},
    {id: 'routing', code: 'P7.10', label: '长度与空间规划'},
    {id: 'drawing', code: 'P7.11', label: '专业线束工程图'},
    {id: 'manufacturing', code: 'P7.12', label: '生产文件包'},
    {id: 'testing', code: 'P7.13', label: '测试与验收'},
  ];

  function fileUrl(res, file) { return `/files/${res.id}/${file}`; }

  async function saveHarnessPatch(patch, noticeText) {
    const g = active().graph;
    const nextHarness = structuredClone(g.harness || {});
    for (const [k, v] of Object.entries({...engineeringDrafts(), ...patch})) {
      if (v === null || v === undefined || (typeof v === 'object' && !Object.keys(v).length)) {
        delete nextHarness[k];
      } else {
        nextHarness[k] = v;
      }
    }
    const saved = await api('harness', {
      id: active().id,
      action: 'save',
      wires: g.wires,
      harness: Object.keys(nextHarness).length ? nextHarness : null,
    });
    await onSaved(saved);
    say(noticeText || '已保存工程副本并完成复查');
  }

  function renderShell() {
    $('content').hidden = true;
    $('comparison').hidden = true;
    host.hidden = false;
    host.innerHTML = `
      <div class="engHead">
        <div>
          <h1>${esc(current.name)} · 线束工程套件</h1>
          <div class="engSub">重算后的工程参数在各页签同步生效。保存副本可保留这些参数，退出前请先保存。</div>
        </div>
        <div class="engInline">
          <button id="engBack">${icon('chevron')}返回拓扑审查</button>
        </div>
      </div>
      <div class="engTabs" role="tablist">
        ${tabs.map(t => `<button type="button" role="tab" class="engTab ${tab === t.id ? 'active' : ''}"
          aria-selected="${tab === t.id}" data-eng-tab="${t.id}">
          <span class="tabCode">${t.code}</span>${esc(t.label)}</button>`).join('')}
      </div>
      <div id="engBody" class="engBody"><div class="empty">正在加载模块数据…</div></div>
    `;
    $('engBack').onclick = () => {
      host.hidden = true;
      $('content').hidden = false;
      onClose();
    };
    host.querySelectorAll('[data-eng-tab]').forEach(btn => {
      btn.onclick = () => { tab = btn.dataset.engTab; renderShell(); loadTab(); };
    });
  }

  async function loadTab() {
    try {
      if (tab === 'selection') await loadSelection(false);
      else if (tab === 'ampacity') await loadAmpacity(false);
      else if (tab === 'routing') await loadRouting(false);
      else if (tab === 'drawing') await loadDrawing();
      else if (tab === 'manufacturing') await loadManufacturing('preview');
      else if (tab === 'testing') await loadTesting(false);
    } catch (e) {
      $('engBody').innerHTML = `<div class="engNotice err">${icon('error')}<span>${esc(e.message)}</span></div>`;
    }
  }

  async function loadSelection(doExport) {
    const res = await api('select', {id: active().id, ...engineeringDrafts(), export: doExport});
    selData = res;
    if (doExport) selExport = res;
    renderSelection();
  }

  function renderSelection() {
    const rep = selData.selection;
    const cat = selData.catalog;
    const allBoardParts = cat.families.flatMap(f => f.board_parts.map(pn => ({pn, fam: f.family_id, name: f.name})));
    const noticeCls = rep.status === 'verified' ? 'ok' : rep.status === 'incompatible' ? 'err' : 'warn';
    const portRows = rep.ports.map(p => {
      const ov = (selDraft.ports && selDraft.ports[p.port]) || {};
      const boardInput = p.status === 'direct_mate'
        ? `<span class="code">${esc(p.board_part)}</span>`
        : `<input type="text" list="eemindBoardParts" data-sel-port="${esc(p.port)}" data-sel-field="board_part"
            value="${esc(ov.board_part ?? (p.board_part === '未标注' ? '' : p.board_part))}"
            placeholder="输入原厂板端型号如 B4B-XH-A" aria-label="${esc(p.port)} 板端型号">`;
      const housingCell = p.housing
        ? `<div class="code">${esc(p.housing.part_number)}</div><div class="engMuted">${esc(p.housing.manufacturer)} · ${p.housing.pitch_mm}mm · 额定 ${p.housing.rated_current_a}A/${p.housing.rated_voltage_v}V</div>`
        : '<span class="engMuted">—</span>';
      const termCell = p.terminal
        ? `<div class="code">${esc(p.terminal.part_number)}</div><div class="engMuted">${esc(p.terminal.awg_range)} · 剥线 ${esc(p.terminal.strip_mm)}mm · 数量 ${p.terminal.quantity}</div>`
        : '<span class="engMuted">—</span>';
      const wireCell = p.wire
        ? `<div class="code">${esc(p.wire.part_number)}</div><div class="engMuted">${p.wire.awg} AWG (${p.wire.area_mm2} mm²)</div>`
        : '<span class="engMuted">—</span>';
      return `<tr>
        <td class="code"><strong>${esc(p.port)}</strong><div class="engMuted">${p.pin_count} 针（已连 ${p.wired_count}）${p.pitch_mm ? ' · ' + p.pitch_mm + 'mm' : ''}</div></td>
        <td>${boardInput}<div class="engMuted">${esc(p.footprint || '无封装')}</div></td>
        <td><span class="engBadge ${p.status}">${esc(p.status_label)}</span></td>
        <td>${housingCell}</td>
        <td>${termCell}</td>
        <td>${wireCell}</td>
        <td><div>${esc(p.basis)} <span class="code">${esc(p.version)}</span></div>
          <ul class="engReasons">${p.reasons.map(r => `<li>${esc(r)}</li>`).join('')}</ul></td>
      </tr>`;
    }).join('');

    const bomRows = rep.bom.map(item => `<tr>
      <td>${esc(item.item_type)}</td>
      <td class="code"><strong>${esc(item.part_number)}</strong></td>
      <td>${esc(item.manufacturer)}</td>
      <td>${esc(item.spec)}</td>
      <td class="code">${esc(String(item.quantity))} ${esc(item.unit)}</td>
      <td><span class="engBadge ${item.status}">${esc(item.status_label)}</span></td>
      <td>${esc(item.basis)} <span class="code">${esc(item.version)}</span></td>
      <td class="engMuted">未查询</td>
      <td class="engMuted">未查询</td>
      <td class="code">${esc(item.references.join(', '))}</td>
    </tr>`).join('') || '<tr><td colspan="10" class="empty">当前没有可生成的采购 BOM 条目（请先核实或补充板端型号）。</td></tr>';

    const downloads = selExport ? `<div class="engDownloads">
      <span class="engMuted">已导出至 ${esc(selExport.directory)}</span>
      <a target="_blank" rel="noopener" href="${fileUrl(selExport, 'bom_draft.csv')}">${icon('download')}下载采购 BOM 初稿 <code>bom_draft.csv</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(selExport, 'selection.json')}">${icon('download')}下载选型明细 <code>selection.json</code></a>
    </div>` : '';

    const famRows = cat.families.map(f => `<tr>
      <td class="code">${esc(f.family_id)}</td>
      <td>${esc(f.name)}</td>
      <td class="code">${f.pitch_mm} mm</td>
      <td class="code">${f.rated_current_a}A / ${f.rated_voltage_v}V</td>
      <td class="code">${esc(f.board_parts.slice(0, 4).join(', '))}${f.board_parts.length > 4 ? ' …' : ''}</td>
      <td>${esc(f.basis)} <span class="code">${esc(f.version)}</span></td>
    </tr>`).join('');

    $('engBody').innerHTML = `
      <datalist id="eemindBoardParts">
        ${allBoardParts.map(x => `<option value="${esc(x.pn)}">${esc(x.fam + ' · ' + x.name)}</option>`).join('')}
      </datalist>
      <div class="engNotice ${noticeCls}">
        <strong>选型结论：${esc(rep.status_label)}</strong>
        <span>离线目录版本 <code>${esc(rep.catalog_version)}</code> · ${esc(rep.commercial_notice)}</span>
      </div>
      <div class="engKpis">
        <div class="engKpi ok"><small>已核实端口</small><strong>${rep.counts.verified}</strong></div>
        <div class="engKpi warn"><small>候选（待核对手册）</small><strong>${rep.counts.candidate}</strong></div>
        <div class="engKpi warn"><small>资料不足</small><strong>${rep.counts.insufficient}</strong></div>
        <div class="engKpi err"><small>不兼容</small><strong>${rep.counts.incompatible}</strong></div>
        <div class="engKpi"><small>采购 BOM 项</small><strong>${rep.bom.length}</strong></div>
      </div>
      <div class="engCard">
        <div class="bar">
          <b>${icon('board')}端口连接器与端子选型</b>
          <div class="barActions">
            <label class="engInline"><span class="engMuted">端子备品</span>
              <input type="number" id="selDefaultSpare" min="0" max="50" step="1" style="width:72px"
                value="${selDraft.default_spare_terminals ?? 0}"></label>
            <button id="selRecompute">重新匹配</button>
            <button id="selSaveCopy" class="primary">保存选型副本</button>
            <button id="selExportBtn">${icon('download')}导出 BOM 初稿</button>
          </div>
        </div>
        <div class="tablewrap">
          <table><thead><tr>
            <th>连接器端口</th><th>板端型号（可录入核实）</th><th>核实状态</th>
            <th>配套壳体</th><th>配套端子与线规</th><th>推荐线材</th><th>手册依据与判定说明</th>
          </tr></thead><tbody>${portRows}</tbody></table>
        </div>
      </div>
      <div class="engCard">
        <div class="bar"><b>${icon('list')}采购 BOM 初稿（不含实时库存与单价）</b></div>
        <div class="tablewrap">
          <table><thead><tr>
            <th>类别</th><th>推荐型号</th><th>厂商</th><th>规格与适用线规</th><th>数量</th>
            <th>状态</th><th>依据与版本</th><th>库存</th><th>单价</th><th>关联端口/线号</th>
          </tr></thead><tbody>${bomRows}</tbody></table>
        </div>
        ${downloads}
      </div>
      <details class="engCatalog">
        <summary>查看离线厂商核实目录（${cat.families.length} 个连接器系列 · ${cat.wires.length} 种标准线材）</summary>
        <div class="tablewrap">
          <table><thead><tr>
            <th>系列代码</th><th>名称</th><th>针距</th><th>额定值</th><th>已收录板端型号示例</th><th>手册依据与版本</th>
          </tr></thead><tbody>${famRows}</tbody></table>
        </div>
      </details>
    `;

    function collectSelectionDraft() {
      const next = {};
      const sp = parseInt($('selDefaultSpare').value, 10);
      if (Number.isInteger(sp) && sp > 0) next.default_spare_terminals = sp;
      const ports = structuredClone(selDraft.ports || {});
      host.querySelectorAll('[data-sel-port]').forEach(inp => {
        const port = inp.dataset.selPort;
        const val = inp.value.trim();
        if (!val && ports[port]) delete ports[port][inp.dataset.selField];
        if (val) ports[port] = {...(ports[port] || {}), [inp.dataset.selField]: val};
      });
      if (Object.keys(ports).length) next.ports = ports;
      selDraft = next;
    }

    $('selRecompute').onclick = async () => {
      collectSelectionDraft();
      selExport = null;
      await loadSelection(false);
      say('已按当前板端型号与适用条件更新选型结果');
    };
    $('selExportBtn').onclick = async () => {
      collectSelectionDraft();
      await loadSelection(true);
      say('已生成采购 BOM 初稿 (bom_draft.csv) 与 selection.json');
    };
    $('selSaveCopy').onclick = async () => {
      collectSelectionDraft();
      await saveHarnessPatch({selection: selDraft}, '已将连接器选型写入新工程副本');
    };
  }

  async function loadAmpacity(doExport) {
    const res = await api('ampacity', {id: active().id, ...engineeringDrafts(), export: doExport});
    ampData = res;
    if (doExport) ampExport = res;
    renderAmpacity();
  }

  function renderAmpacity() {
    const rep = ampData.ampacity;
    const cond = rep.conditions;
    const noticeCls = rep.status === 'normal' ? 'ok' : rep.status === 'over_limit' ? 'err' : 'warn';
    const wRows = rep.wires.map(w => {
      const ov = (ampDraft.wires && ampDraft.wires[w.wire_id]) || {};
      const loadInput = w.status === 'direct_mate' ? '—'
        : `<input type="number" min="0" max="200000" step="10" style="width:92px" data-amp-wid="${esc(w.wire_id)}" data-amp-field="load_ma"
            value="${ov.load_ma ?? (w.current_a !== null ? Math.round(w.current_a * 1000) : '')}" placeholder="mA" aria-label="${esc(w.wire_id)} 负载电流">`;
      const voltInput = w.status === 'direct_mate' ? '—'
        : `<input type="number" min="0.1" max="1000" step="0.1" style="width:76px" data-amp-wid="${esc(w.wire_id)}" data-amp-field="voltage_v"
            value="${ov.voltage_v ?? (w.voltage_v ?? '')}" placeholder="V" aria-label="${esc(w.wire_id)} 标称电压">`;
      return `<tr>
        <td class="code"><strong>${esc(w.wire_id)}</strong><div class="engMuted">${esc(w.endpoints[0].join('/'))} ↔ ${esc(w.endpoints[1].join('/'))}</div></td>
        <td class="code">${esc(w.gauge)}${w.area_mm2 ? `<div class="engMuted">${w.area_mm2} mm²</div>` : ''}</td>
        <td><div class="code">${w.one_way_mm !== null ? w.one_way_mm + ' mm' : '—'} / ${w.effective_length_mm !== null ? w.effective_length_mm + ' mm' : '—'}</div>
          <div class="engMuted">${esc(w.path_mode_label)} · ${esc(w.length_source)}</div></td>
        <td>${loadInput}</td>
        <td>${voltInput}</td>
        <td class="code">${w.ampacity_limit_a !== null ? w.ampacity_limit_a + ' A' : '—'}</td>
        <td class="code">${w.voltage_drop_mv !== null ? w.voltage_drop_mv + ' mV' + (w.voltage_drop_pct !== null ? ' (' + w.voltage_drop_pct + '%)' : '') : '—'}
          <div class="engMuted">${w.power_loss_mw !== null ? '损耗 ' + w.power_loss_mw + ' mW · R=' + w.resistance_ohm + ' Ω' : ''}</div></td>
        <td><span class="engBadge ${w.status}">${esc(w.status_label)}</span></td>
        <td><div class="engMuted">${esc(w.ampacity_source)}</div>
          <ul class="engReasons">${w.reasons.map(r => `<li>${esc(r)}</li>`).join('')}</ul></td>
      </tr>`;
    }).join('');

    const downloads = ampExport ? `<div class="engDownloads">
      <span class="engMuted">已导出至 ${esc(ampExport.directory)}</span>
      <a target="_blank" rel="noopener" href="${fileUrl(ampExport, 'ampacity.csv')}">${icon('download')}下载载流与压降表 <code>ampacity.csv</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(ampExport, 'ampacity.json')}">${icon('download')}下载计算依据 <code>ampacity.json</code></a>
    </div>` : '';

    $('engBody').innerHTML = `
      <div class="engNotice ${noticeCls}">
        <strong>载流与压降结论：${esc(rep.status_label)}</strong>
        <span>${esc(cond.copper_rho_basis)} · 有效电阻率 ρ = ${cond.copper_rho_ohm_mm2_per_m} Ω·mm²/m (${cond.conductor_temp_c}°C)</span>
      </div>
      <div class="engKpis">
        <div class="engKpi ok"><small>正常导线</small><strong>${rep.counts.normal}</strong></div>
        <div class="engKpi err"><small>超限导线</small><strong>${rep.counts.over_limit}</strong></div>
        <div class="engKpi warn"><small>缺资料（待确认）</small><strong>${rep.counts.insufficient}</strong></div>
        <div class="engKpi"><small>载流标准表</small><strong style="font-size:14px">${esc(cond.table_id || '未指定')}</strong></div>
      </div>
      <div class="engCard">
        <div class="bar">
          <b>${icon('bolt')}计算条件与限值标准（不凭线色或线规推定安全电流）</b>
          <div class="barActions">
            <button id="ampCalc">重新计算</button>
            <button id="ampSaveCopy" class="primary">保存参数副本</button>
            <button id="ampExportBtn">${icon('download')}导出计算表</button>
          </div>
        </div>
        <div class="engPad engGrid2">
          <label class="engField">载流限值标准表
            <select id="ampTable">
              <option value="">不指定（保持待确认 · 不推定安全电流）</option>
              ${rep.tables.map(t => `<option value="${esc(t.id)}" ${cond.table_id === t.id ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}
            </select>
          </label>
          <label class="engField">路径计算模式（单程 vs 回路）
            <select id="ampPathMode">
              <option value="round_trip" ${cond.default_path_mode === 'round_trip' ? 'selected' : ''}>回路（去程 + 回流路径，默认电源线）</option>
              <option value="one_way" ${cond.default_path_mode === 'one_way' ? 'selected' : ''}>单程（仅计算单根导线压降）</option>
            </select>
          </label>
          <div class="engInline">
            <label class="engField" style="flex:1">环境温度 (°C)<input type="number" id="ampAmbient" value="${cond.ambient_c}" min="-40" max="150" step="1"></label>
            <label class="engField" style="flex:1">成束根数<input type="number" id="ampBundle" value="${cond.bundle_count}" min="1" max="100" step="1"></label>
            <label class="engField" style="flex:1">压降上限 (%)<input type="number" id="ampMaxDrop" value="${cond.max_drop_pct}" min="0.1" max="50" step="0.5"></label>
          </div>
          <div class="engMuted" style="align-self:end">限值来源：${esc(cond.table_source)}</div>
        </div>
      </div>
      <div class="engCard">
        <div class="bar"><b>${icon('list')}逐根导线载流、压降与损耗明细</b></div>
        <div class="tablewrap">
          <table><thead><tr>
            <th>线号与端点</th><th>线径与截面积</th><th>单程 / 计算长度</th><th>负载 (mA)</th>
            <th>电压 (V)</th><th>载流限值</th><th>压降与损耗</th><th>状态</th><th>限值来源与说明</th>
          </tr></thead><tbody>${wRows}</tbody></table>
        </div>
        ${downloads}
      </div>
    `;

    function collectAmpDraft() {
      const next = {
        ambient_c: parseFloat($('ampAmbient').value),
        bundle_count: parseInt($('ampBundle').value, 10),
        path_mode: $('ampPathMode').value,
        max_drop_pct: parseFloat($('ampMaxDrop').value),
      };
      for (const field of ['conductor_temp_c', 'max_drop_v']) {
        if (ampDraft[field] != null) next[field] = ampDraft[field];
      }
      const tid = $('ampTable').value;
      if (tid) next.table = tid;
      const wMap = structuredClone(ampDraft.wires || {});
      host.querySelectorAll('[data-amp-wid]').forEach(inp => {
        const wid = inp.dataset.ampWid;
        if (wMap[wid]) delete wMap[wid][inp.dataset.ampField];
        const raw = inp.value.trim();
        if (raw !== '') {
          const num = parseFloat(raw);
          if (Number.isFinite(num)) wMap[wid] = {...(wMap[wid] || {}), [inp.dataset.ampField]: num};
        }
      });
      if (Object.keys(wMap).length) next.wires = wMap;
      ampDraft = next;
    }

    $('ampCalc').onclick = async () => {
      collectAmpDraft();
      ampExport = null;
      await loadAmpacity(false);
      say('已按当前计算条件更新载流与压降结果');
    };
    $('ampExportBtn').onclick = async () => {
      collectAmpDraft();
      await loadAmpacity(true);
      say('已导出 ampacity.csv 与 ampacity.json');
    };
    $('ampSaveCopy').onclick = async () => {
      collectAmpDraft();
      await saveHarnessPatch({ampacity: ampDraft}, '已将载流与压降条件写入新工程副本');
    };
  }

  function routingSvg(rep) {
    const placedPorts = Object.values(rep.ports).filter(p => p.placed);
    const pts = [];
    for (const p of placedPorts) pts.push(p.global_xyz_mm);
    for (const wp of rep.waypoints || []) pts.push([wp.x_mm, wp.y_mm, wp.z_mm || 0]);
    for (const b of Object.values(rep.boards)) {
      if (b.placed) pts.push([b.pose.x_mm, b.pose.y_mm, b.pose.z_mm || 0]);
    }
    if (!pts.length) {
      return '<div class="noview">尚未配置板卡共同坐标系安装位置。请在下方录入各板卡 X / Y / Z 坐标后重算空间路径。</div>';
    }
    const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
    const minX = Math.min(...xs) - 40, maxX = Math.max(...xs) + 40;
    const minY = Math.min(...ys) - 40, maxY = Math.max(...ys) + 40;
    const spanX = Math.max(maxX - minX, 120), spanY = Math.max(maxY - minY, 100);
    const W = 880, H = 320, pad = 42;
    const scale = Math.min((W - pad * 2) / spanX, (H - pad * 2) / spanY);
    const sx = x => (pad + (x - minX) * scale).toFixed(1);
    const sy = y => (H - pad - (y - minY) * scale).toFixed(1);

    const out = [`<svg class="engMapSvg" viewBox="0 0 ${W} ${H}" role="img" aria-label="共同坐标系板卡与线束路径俯视图">`];
    // Branches
    for (const [bi, br] of (rep.branches || []).entries()) {
      const d = br.polyline_mm.map((p, i) => `${i ? 'L' : 'M'}${sx(p[0])} ${sy(p[1])}`).join(' ');
      out.push(`<path d="${d}" fill="none" stroke="#38bdf8" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>`);
      const last = br.polyline_mm[br.polyline_mm.length - 1];
      const prev = br.polyline_mm[Math.max(0, br.polyline_mm.length - 2)];
      const mx = (parseFloat(sx(last[0])) + parseFloat(sx(prev[0]))) / 2;
      const my = (parseFloat(sy(last[1])) + parseFloat(sy(prev[1]))) / 2 + (bi % 2 ? 14 : -14);
      const lbl = `路径 ${br.path_mm}mm · 裁线 ${br.cut_mm}mm`;
      const tw = lbl.length * 7.2 + 16;
      out.push(`<rect x="${(mx - tw / 2).toFixed(1)}" y="${(my - 11).toFixed(1)}" width="${tw.toFixed(1)}" height="18" rx="9" fill="#0d192b" fill-opacity="0.88" stroke="#38bdf8" stroke-opacity="0.55" stroke-width="1"/>`);
      out.push(`<text x="${mx.toFixed(1)}" y="${(my + 2).toFixed(1)}" text-anchor="middle" fill="#a5f3fc" font-size="11" font-family="Consolas,monospace">${esc(lbl)}</text>`);
    }
    // Boards
    for (const b of Object.values(rep.boards)) {
      if (!b.placed) continue;
      const bx = parseFloat(sx(b.pose.x_mm)), by = parseFloat(sy(b.pose.y_mm));
      out.push(`<rect x="${(bx - 36).toFixed(1)}" y="${(by - 20).toFixed(1)}" width="72" height="40" rx="7" fill="rgba(41,82,232,.28)" stroke="#60a5fa" stroke-width="1.6"/>`);
      out.push(`<text x="${bx.toFixed(1)}" y="${(by - 2).toFixed(1)}" text-anchor="middle" fill="#e8f1ff" font-size="12" font-weight="700">${esc(b.id)}</text>`);
      out.push(`<text x="${bx.toFixed(1)}" y="${(by + 13).toFixed(1)}" text-anchor="middle" fill="#93c5fd" font-size="10" font-family="Consolas,monospace">(${b.pose.x_mm},${b.pose.y_mm})</text>`);
    }
    // Ports
    for (const p of placedPorts) {
      const px = sx(p.global_xyz_mm[0]), py = sy(p.global_xyz_mm[1]);
      out.push(`<circle cx="${px}" cy="${py}" r="5.5" fill="#10b981" stroke="#fff" stroke-width="1.5"/>`);
      out.push(`<text x="${px}" y="${(parseFloat(py) - 10).toFixed(1)}" text-anchor="middle" fill="#6ee7b7" font-size="11" font-family="Consolas,monospace">${esc(p.port)}</text>`);
    }
    // Waypoints
    for (const wp of rep.waypoints || []) {
      const wx = sx(wp.x_mm), wy = sy(wp.y_mm);
      out.push(`<polygon points="${wx},${(parseFloat(wy) - 6).toFixed(1)} ${(parseFloat(wx) + 6).toFixed(1)},${wy} ${wx},${(parseFloat(wy) + 6).toFixed(1)} ${(parseFloat(wx) - 6).toFixed(1)},${wy}" fill="#f59e0b" stroke="#fff" stroke-width="1.2"/>`);
      out.push(`<text x="${wx}" y="${(parseFloat(wy) + 18).toFixed(1)}" text-anchor="middle" fill="#fde68a" font-size="11" font-family="Consolas,monospace">${esc(wp.id)} (${wp.x_mm},${wp.y_mm})</text>`);
    }
    out.push('</svg>');
    return out.join('');
  }

  async function loadRouting(doExport) {
    const res = await api('route', {id: active().id, ...engineeringDrafts(), export: doExport});
    routeData = res;
    if (doExport) routeExport = res;
    renderRouting();
  }

  function renderRouting() {
    const rep = routeData.routing;
    const noticeCls = rep.status === 'manual_short' ? 'err' : rep.status === 'missing_placement' ? 'warn' : 'ok';
    const boardRows = Object.values(rep.boards).map(b => {
      const pose = (routeDraft.boards && routeDraft.boards[b.id]) || b.pose || {};
      return `<tr>
        <td class="code"><strong>${esc(b.id)}</strong></td>
        <td><span class="engBadge ${b.placed ? 'ok' : 'insufficient'}">${b.placed ? '已定位' : '缺少安装位置'}</span></td>
        <td><input type="number" step="1" style="width:82px" data-rt-board="${esc(b.id)}" data-rt-field="x_mm" value="${pose.x_mm ?? ''}" placeholder="X (mm)"></td>
        <td><input type="number" step="1" style="width:82px" data-rt-board="${esc(b.id)}" data-rt-field="y_mm" value="${pose.y_mm ?? ''}" placeholder="Y (mm)"></td>
        <td><input type="number" step="1" style="width:76px" data-rt-board="${esc(b.id)}" data-rt-field="z_mm" value="${pose.z_mm ?? 0}" placeholder="Z"></td>
        <td><input type="number" step="15" style="width:76px" data-rt-board="${esc(b.id)}" data-rt-field="rotation_deg" value="${pose.rotation_deg ?? 0}" placeholder="0°"></td>
        <td><input type="text" style="width:160px" data-rt-board="${esc(b.id)}" data-rt-field="origin_note" value="${esc(pose.origin_note || '')}" placeholder="如 机箱底板基准"></td>
      </tr>`;
    }).join('');

    const wpList = routeDraft.waypoints || rep.waypoints || [];
    const wpRows = wpList.map((wp, i) => `<tr>
      <td class="code"><input type="text" style="width:74px" data-wp-idx="${i}" data-wp-field="id" value="${esc(wp.id)}"></td>
      <td><input type="number" step="1" style="width:82px" data-wp-idx="${i}" data-wp-field="x_mm" value="${wp.x_mm}"></td>
      <td><input type="number" step="1" style="width:82px" data-wp-idx="${i}" data-wp-field="y_mm" value="${wp.y_mm}"></td>
      <td><input type="number" step="1" style="width:74px" data-wp-idx="${i}" data-wp-field="z_mm" value="${wp.z_mm ?? 0}"></td>
      <td><input type="text" style="width:160px" data-wp-idx="${i}" data-wp-field="label" value="${esc(wp.label || '')}" placeholder="扎带卡扣/过线孔"></td>
      <td><button type="button" class="plain" data-wp-del="${i}">移除</button></td>
    </tr>`).join('') || '<tr><td colspan="6" class="empty">暂无路径点（将按两端点直接计算折线/直线路径）</td></tr>';

    const wireRows = rep.wires.map(w => {
      const mVal = (routeDraft.manual_lengths && routeDraft.manual_lengths[w.wire_id]) ?? (w.manual_mm ?? '');
      const manualInput = w.status === 'direct_mate' ? '—'
        : `<input type="number" step="1" min="0.01" max="100000" style="width:92px" data-rt-manual="${esc(w.wire_id)}" value="${mVal}" placeholder="留空按估算">`;
      const dropTxt = w.linked_voltage_drop_mv !== null && w.linked_voltage_drop_mv !== undefined
        ? `${w.linked_voltage_drop_mv} mV${w.linked_voltage_drop_pct !== null ? ' (' + w.linked_voltage_drop_pct + '%)' : ''}`
        : '—';
      const estDrop = w.estimated_cut_drop_mv !== null && w.estimated_cut_drop_mv !== undefined && w.manual_mm !== null
        ? `<div class="engMuted">若按重算裁线长: ${w.estimated_cut_drop_mv} mV</div>` : '';
      return `<tr>
        <td class="code"><strong>${esc(w.wire_id)}</strong><div class="engMuted">${esc(w.pair)}</div></td>
        <td class="code">${w.path_mm !== null ? w.path_mm + ' mm' : '—'}</td>
        <td class="code">${w.margin_mm !== null ? w.margin_mm + ' mm' : '—'}</td>
        <td class="code"><strong>${w.cut_mm !== null ? w.cut_mm + ' mm' : '—'}</strong></td>
        <td>${manualInput}</td>
        <td class="code">${w.effective_mm !== null ? w.effective_mm + ' mm' : '—'}<div class="engMuted">${esc(w.effective_source)}</div></td>
        <td class="code">${esc(dropTxt)}${estDrop}</td>
        <td><span class="engBadge ${w.status === 'manual_short' ? 'error' : w.status === 'missing_placement' ? 'insufficient' : 'ok'}">${esc(w.status_label)}</span></td>
      </tr>`;
    }).join('');

    const downloads = routeExport ? `<div class="engDownloads">
      <span class="engMuted">已导出至 ${esc(routeExport.directory)}</span>
      <a target="_blank" rel="noopener" href="${fileUrl(routeExport, 'routing.csv')}">${icon('download')}下载线长与空间规划表 <code>routing.csv</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(routeExport, 'routing.json')}">${icon('download')}下载空间坐标明细 <code>routing.json</code></a>
    </div>` : '';

    $('engBody').innerHTML = `
      <div class="engNotice ${noticeCls}">
        <strong>空间规划状态：${esc(rep.status_label)}</strong>
        <span>${esc(rep.coordinate_system)} · ${esc(rep.metric_label)} · 联动压降结论：${esc(rep.linked_ampacity.status_label)}</span>
      </div>
      <div class="engKpis">
        <div class="engKpi ok"><small>已估算导线</small><strong>${rep.counts.estimated}</strong></div>
        <div class="engKpi"><small>保留人工确认值</small><strong>${rep.counts.manual_confirmed}</strong></div>
        <div class="engKpi warn"><small>缺少安装位置</small><strong>${rep.counts.missing_placement}</strong></div>
        <div class="engKpi err"><small>人工值偏短风险</small><strong>${rep.counts.manual_short}</strong></div>
      </div>
      <div class="engCard">
        <div class="bar">
          <b>${icon('route')}共同坐标系俯视路径图（改变板位或路径点将重算线长并联动压降，保留人工确认值）</b>
          <div class="barActions">
            <select id="rtMetric">
              <option value="manhattan" ${rep.metric === 'manhattan' ? 'selected' : ''}>折线直角 (Manhattan)</option>
              <option value="euclidean" ${rep.metric === 'euclidean' ? 'selected' : ''}>欧氏直线 (Euclidean)</option>
            </select>
            <label class="engInline"><span class="engMuted">固定预留(mm)</span><input type="number" id="rtFixed" style="width:68px" value="${rep.reserve_fixed_mm}" min="0" max="5000" step="5"></label>
            <label class="engInline"><span class="engMuted">比例(%)</span><input type="number" id="rtPct" style="width:64px" value="${rep.reserve_pct}" min="0" max="100" step="1"></label>
            <button id="rtCalc">重算并联动压降</button>
            <button id="rtSaveCopy" class="primary">保存空间规划副本</button>
            <button id="rtExportBtn">${icon('download')}导出线长表</button>
          </div>
        </div>
        <div class="engMapWrap">${routingSvg(rep)}</div>
      </div>
      <div class="engGrid2">
        <div class="engCard">
          <div class="bar"><b>${icon('board')}板卡共同坐标系安装位置（mm）</b></div>
          <div class="tablewrap">
            <table><thead><tr><th>板卡</th><th>状态</th><th>X</th><th>Y</th><th>Z</th><th>旋转°</th><th>基准说明</th></tr></thead>
            <tbody>${boardRows}</tbody></table>
          </div>
        </div>
        <div class="engCard">
          <div class="bar">
            <b>${icon('nodes')}线束路径点（卡扣 / 过线孔）</b>
            <div class="barActions"><button id="rtAddWp" type="button">+ 添加路径点</button></div>
          </div>
          <div class="tablewrap">
            <table><thead><tr><th>ID</th><th>X</th><th>Y</th><th>Z</th><th>备注</th><th></th></tr></thead>
            <tbody>${wpRows}</tbody></table>
          </div>
        </div>
      </div>
      <div class="engCard">
        <div class="bar"><b>${icon('list')}路径长度 · 预留量 · 裁线长度 · 人工确认值与联动压降</b></div>
        <div class="tablewrap">
          <table><thead><tr>
            <th>线号</th><th>路径长度</th><th>预留量</th><th>估算裁线长</th><th>人工确认值 (mm)</th>
            <th>生效长度</th><th>联动压降 (P7.9)</th><th>状态</th>
          </tr></thead><tbody>${wireRows}</tbody></table>
        </div>
        ${downloads}
      </div>
    `;

    function collectRouteDraft() {
      const next = {
        metric: $('rtMetric').value,
        reserve_fixed_mm: parseFloat($('rtFixed').value) || 0,
        reserve_pct: parseFloat($('rtPct').value) || 0,
      };
      if (routeDraft.coordinate_system) next.coordinate_system = routeDraft.coordinate_system;
      if (routeDraft.ports) next.ports = routeDraft.ports;
      if (routeDraft.pair_waypoints) next.pair_waypoints = routeDraft.pair_waypoints;
      const boards = {};
      const boardIds = new Set([...host.querySelectorAll('[data-rt-board]')].map(el => el.dataset.rtBoard));
      for (const bid of boardIds) {
        const get = f => host.querySelector(`[data-rt-board="${bid}"][data-rt-field="${f}"]`)?.value.trim() ?? '';
        const xs = get('x_mm'), ys = get('y_mm');
        if (xs !== '' && ys !== '') {
          boards[bid] = {
            flipped: routeDraft.boards?.[bid]?.flipped ?? false,
            x_mm: parseFloat(xs),
            y_mm: parseFloat(ys),
            z_mm: parseFloat(get('z_mm')) || 0,
            rotation_deg: parseFloat(get('rotation_deg')) || 0,
          };
          const note = get('origin_note');
          if (note) boards[bid].origin_note = note;
        }
      }
      if (Object.keys(boards).length) next.boards = boards;
      const wps = [];
      const wpIdxs = new Set([...host.querySelectorAll('[data-wp-idx]')].map(el => el.dataset.wpIdx));
      for (const idx of wpIdxs) {
        const get = f => host.querySelector(`[data-wp-idx="${idx}"][data-wp-field="${f}"]`)?.value.trim() ?? '';
        const id = get('id') || `WP${Number(idx) + 1}`;
        const x = parseFloat(get('x_mm')), y = parseFloat(get('y_mm')), z = parseFloat(get('z_mm')) || 0;
        if (Number.isFinite(x) && Number.isFinite(y)) {
          const rec = {id, x_mm: x, y_mm: y, z_mm: z};
          const lbl = get('label');
          if (lbl) rec.label = lbl;
          wps.push(rec);
        }
      }
      if (wps.length) next.waypoints = wps;
      const manuals = {};
      host.querySelectorAll('[data-rt-manual]').forEach(inp => {
        const raw = inp.value.trim();
        if (raw !== '') {
          const v = parseFloat(raw);
          if (Number.isFinite(v) && v > 0) manuals[inp.dataset.rtManual] = v;
        }
      });
      if (Object.keys(manuals).length) next.manual_lengths = manuals;
      routeDraft = next;
    }

    $('rtAddWp').onclick = () => {
      collectRouteDraft();
      const list = routeDraft.waypoints || [];
      list.push({id: `WP${list.length + 1}`, x_mm: 100, y_mm: 60, z_mm: 0, label: '过线卡扣'});
      routeDraft.waypoints = list;
      loadRouting(false);
    };
    host.querySelectorAll('[data-wp-del]').forEach(btn => {
      btn.onclick = () => {
        collectRouteDraft();
        const idx = parseInt(btn.dataset.wpDel, 10);
        if (routeDraft.waypoints) routeDraft.waypoints.splice(idx, 1);
        if (routeDraft.waypoints && !routeDraft.waypoints.length) delete routeDraft.waypoints;
        loadRouting(false);
      };
    });
    $('rtCalc').onclick = async () => {
      collectRouteDraft();
      routeExport = null;
      await loadRouting(false);
      say('已按共同坐标系重算路径长度并联动更新压降，人工确认值已保留');
    };
    $('rtExportBtn').onclick = async () => {
      collectRouteDraft();
      await loadRouting(true);
      say('已导出 routing.csv 与 routing.json');
    };
    $('rtSaveCopy').onclick = async () => {
      collectRouteDraft();
      await saveHarnessPatch({routing: routeDraft}, '已将空间规划与人工确认值写入新工程副本');
    };
  }

  async function loadDrawing() {
    dwgData = await api('drawing', {id: active().id, ...engineeringDrafts()});
    renderDrawing();
  }

  function renderDrawing() {
    const m = dwgData.drawing;
    const tb = m.title_block;
    const noticeCls = m.drawing_status === 'confirmed' ? 'ok' : m.drawing_status === 'error' ? 'err' : 'warn';
    const noticeText = m.drawing_status === 'confirmed'
      ? '工程图全部工艺与审查项已核对，可直接打印或另存 PDF'
      : m.drawing_status === 'error'
      ? `存在 ${m.review_summary.errors} 项审查冲突，本图仅用于定位排错`
      : `存在 ${m.unconfirmed_items.length} 项工艺或审查待确认，缺少工艺依据处已标为「待确认」`;

    const brRows = m.branches.map(b => `<tr>
      <td class="code"><strong>${esc(b.branch_id)}</strong></td>
      <td class="code">${esc(b.port_a)} ↔ ${esc(b.port_b)}</td>
      <td class="code">${esc(b.wire_ids.join(', '))}</td>
      <td class="code">${esc(b.length_label)}</td>
      <td>${b.waypoint_ids.length ? esc(b.waypoint_ids.join(' → ')) : '<span class="engMuted">直连</span>'}</td>
    </tr>`).join('');

    const portRows = Object.values(m.ports).map(p => `<tr>
      <td class="code"><strong>${esc(p.port)}</strong></td>
      <td>${esc(p.view_label)}</td>
      <td class="code">${esc(p.housing_part)}</td>
      <td class="code">${esc(p.terminal_part)}</td>
      <td class="${p.strip_confirmed ? 'code' : 'engMuted'}">${esc(p.strip_mm)}</td>
      <td>${esc(p.strip_basis)}</td>
    </tr>`).join('');

    const unconfHtml = m.unconfirmed_items.length
      ? `<div class="engCard"><div class="bar"><b>${icon('error')}待确认工艺清单（${m.unconfirmed_items.length} 项）</b></div>
         <div class="engPad"><ul class="engReasons" style="font-size:13px;color:var(--amber)">${m.unconfirmed_items.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div></div>`
      : '';

    $('engBody').innerHTML = `
      <div class="engNotice ${noticeCls}">
        <strong>${esc(noticeText)}</strong>
        <span>图号 <code>${esc(tb.drawing_no)}</code> · 版本 <code>${esc(tb.revision)}</code></span>
      </div>
      <div class="engCard">
        <div class="bar">
          <b>${icon('blueprint')}图纸标题栏与加工工艺依据</b>
          <div class="barActions">
            <button id="dwgRefresh">更新工程图</button>
            <button id="dwgSaveCopy" class="primary">保存工艺副本</button>
            <a class="primary" style="padding:0 14px;min-height:36px;border-radius:9px" target="_blank" rel="noopener"
              href="${fileUrl(dwgData, 'drawing.html')}">${icon('external')}打开可打印工程图 (HTML / PDF)</a>
          </div>
        </div>
        <div class="engPad engGrid2">
          <label class="engField">图号<input type="text" id="prNo" value="${esc(procDraft.drawing_no || '')}" placeholder="如 DWG-EEMIND-001"></label>
          <label class="engField">版本<input type="text" id="prRev" value="${esc(procDraft.revision || '')}" placeholder="如 Rev. A"></label>
          <label class="engField">图名<input type="text" id="prTitle" value="${esc(procDraft.title || '')}" placeholder="如 主控-通信多分支线束工程图"></label>
          <label class="engField">编制人<input type="text" id="prAuthor" value="${esc(procDraft.author || '')}" placeholder="留空标为待确认"></label>
          <label class="engField">长度公差依据<input type="text" id="prTol" value="${esc(procDraft.length_tolerance || '')}" placeholder="如 ±5 mm (IPC/WHMA-A-620 Class 2)"></label>
          <label class="engField">护套与绑扎工艺<input type="text" id="prSleeve" value="${esc(procDraft.sleeve_spec || '')}" placeholder="如 Ø6mm 阻燃波纹管 + 端头热缩管"></label>
          <label class="engField">线号标识工艺<input type="text" id="prLabel" value="${esc(procDraft.label_spec || '')}" placeholder="如 热缩线号管，距壳体 25mm"></label>
          <label class="engField">压接检验标准<input type="text" id="prCrimp" value="${esc(procDraft.crimp_standard || '')}" placeholder="如 IPC/WHMA-A-620 压接拉力抽检"></label>
        </div>
        <div class="engDownloads">
          <span class="engMuted">已输出至 ${esc(dwgData.directory)}</span>
          <a target="_blank" rel="noopener" href="${fileUrl(dwgData, 'drawing.html')}">${icon('external')}打开可打印工程图 <code>drawing.html</code></a>
          <a target="_blank" rel="noopener" href="${fileUrl(dwgData, 'drawing.json')}">${icon('download')}下载结构化图纸数据 <code>drawing.json</code></a>
        </div>
      </div>
      ${unconfHtml}
      <div class="engCard">
        <div class="bar"><b>${icon('route')}分支尺寸汇总（${m.branches.length} 个分支 · ${m.wires.length} 条连接）</b></div>
        <div class="tablewrap">
          <table><thead><tr><th>分支号</th><th>两端连接器</th><th>包含线号</th><th>分支裁线长度</th><th>路径点</th></tr></thead>
          <tbody>${brRows}</tbody></table>
        </div>
      </div>
      <div class="engCard">
        <div class="bar"><b>${icon('board')}连接器视向、端子与剥线长度核对表</b></div>
        <div class="tablewrap">
          <table><thead><tr><th>端口</th><th>观察方向</th><th>壳体型号</th><th>压接端子</th><th>剥线长度</th><th>工艺依据</th></tr></thead>
          <tbody>${portRows}</tbody></table>
        </div>
      </div>
    `;

    function collectProcDraft() {
      const fields = [
        ['prNo', 'drawing_no'], ['prRev', 'revision'], ['prTitle', 'title'], ['prAuthor', 'author'],
        ['prTol', 'length_tolerance'], ['prSleeve', 'sleeve_spec'], ['prLabel', 'label_spec'], ['prCrimp', 'crimp_standard'],
      ];
      const next = {};
      if (procDraft.strip_overrides) next.strip_overrides = procDraft.strip_overrides;
      if (procDraft.notes) next.notes = procDraft.notes;
      for (const [id, key] of fields) {
        const v = $(id).value.trim();
        if (v) next[key] = v;
      }
      procDraft = next;
    }

    $('dwgRefresh').onclick = async () => {
      collectProcDraft();
      await loadDrawing();
      say('已按最新工艺说明重新生成可打印线束工程图');
    };
    $('dwgSaveCopy').onclick = async () => {
      collectProcDraft();
      await saveHarnessPatch({process: procDraft}, '已将图纸与工艺说明写入新工程副本');
    };
  }

  async function loadManufacturing(mode) {
    const res = await api('manufacture', {id: active().id, ...engineeringDrafts(), mode});
    if (mode === 'preview') mfgExport = null;
    if (mode !== 'draft' || !mfgData) mfgData = res;
    if (mode !== 'preview') mfgExport = res;
    renderManufacturing();
  }

  function renderManufacturing() {
    const pkg = mfgData.manufacturing;
    const noticeCls = pkg.confirmed_ready ? 'ok' : pkg.release_status === 'blocked_conflict' ? 'err' : 'warn';
    const blockers = [...pkg.conflicts.map(x => ({t: '冲突拦截', text: x, cls: 'error'})),
      ...pkg.incomplete.map(x => ({t: '资料不全', text: x, cls: 'insufficient'}))];
    const blockerHtml = blockers.length
      ? `<div class="engCard"><div class="bar"><b>${icon('error')}生产放行拦截项（${blockers.length} 项）</b></div>
         <div class="tablewrap"><table><thead><tr><th>类型</th><th>阻断原因（补齐前禁止作为已确认生产文件导出）</th></tr></thead>
         <tbody>${blockers.map(b => `<tr><td><span class="engBadge ${b.cls}">${b.t}</span></td><td>${esc(b.text)}</td></tr>`).join('')}</tbody></table></div></div>`
      : '';

    const cutRows = pkg.cut_list.map(r => `<tr>
      <td class="code"><strong>${esc(r.wire_id)}</strong></td>
      <td class="code">${esc(r.endpoint_a)} ↔ ${esc(r.endpoint_b)}</td>
      <td>${esc(r.color || '—')}</td>
      <td class="code">${esc(r.gauge || '—')}</td>
      <td class="code">${r.cut_mm ? r.cut_mm + ' mm' : '—'}</td>
      <td>${esc(r.strip_a)} / ${esc(r.strip_b)}</td>
      <td><span class="engBadge ${r.cut_class.includes('不裁线') ? 'direct_mate' : 'ok'}">${esc(r.cut_class)}</span></td>
    </tr>`).join('');

    const verHtml = mfgExport?.manufacturing?.verification
      ? `<div class="engNotice ok"><strong>回读交叉核对通过</strong><span>${esc(mfgExport.manufacturing.verification.checks.join(' · '))}</span></div>`
      : '';

    const downloads = mfgExport ? `<div class="engDownloads">
      <span class="engMuted">已输出至 ${esc(mfgExport.directory)}</span>
      <a target="_blank" rel="noopener" href="${fileUrl(mfgExport, 'procurement_bom.csv')}">${icon('download')}采购 BOM <code>procurement_bom.csv</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(mfgExport, 'cut_list.csv')}">${icon('download')}裁线表 <code>cut_list.csv</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(mfgExport, 'crimp_table.csv')}">${icon('download')}压接表 <code>crimp_table.csv</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(mfgExport, 'wire_labels.csv')}">${icon('download')}线号标签 <code>wire_labels.csv</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(mfgExport, 'assembly_sop.html')}">${icon('external')}装配工艺单 <code>assembly_sop.html</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(mfgExport, 'drawing.html')}">${icon('external')}工程图纸 <code>drawing.html</code></a>
    </div>` : '';

    $('engBody').innerHTML = `
      <div class="engNotice ${noticeCls}">
        <strong>${esc(pkg.release_label)}</strong>
        <span>涵盖采购 BOM、裁线表、压接表、线号标签与装配工艺单，导出后自动回读校验数量和长度</span>
      </div>
      ${verHtml}
      <div class="engKpis">
        <div class="engKpi"><small>BOM 物料项</small><strong>${pkg.counts.bom_items}</strong></div>
        <div class="engKpi"><small>常规裁线数</small><strong>${pkg.counts.cuttable_wires}</strong></div>
        <div class="engKpi"><small>直接对插（不裁线）</small><strong>${pkg.counts.direct_mate_contacts}</strong></div>
        <div class="engKpi"><small>总裁线长度</small><strong>${pkg.counts.total_cut_length_mm} mm</strong></div>
        <div class="engKpi"><small>压接 / 标签数</small><strong>${pkg.counts.crimp_operations} / ${pkg.counts.label_count}</strong></div>
      </div>
      <div class="engCard">
        <div class="bar">
          <b>${icon('file')}生产文件导出控制</b>
          <div class="barActions">
            <button id="mfgConfirmed" class="primary" ${pkg.confirmed_ready ? '' : 'disabled'} title="${pkg.confirmed_ready ? '导出已确认生产包' : '存在冲突或关键资料不全，禁止作为已确认生产文件导出'}">
              ${icon('download')}导出已确认生产文件包</button>
            <button id="mfgDraft">${icon('file')}导出带草稿警示复核包</button>
          </div>
        </div>
        ${downloads}
        <div class="tablewrap">
          <table><thead><tr><th>线号</th><th>端点</th><th>线色</th><th>线径</th><th>裁线长度</th><th>剥线 A / B</th><th>裁线类别</th></tr></thead>
          <tbody>${cutRows}</tbody></table>
        </div>
      </div>
      ${blockerHtml}
    `;

    $('mfgConfirmed').onclick = async () => {
      try {
        await loadManufacturing('confirmed');
        say('已确认生产文件包导出并回读校验通过');
      } catch (e) { say(e.message); }
    };
    $('mfgDraft').onclick = async () => {
      await loadManufacturing('draft');
      say('已导出带草稿警示的复核包并完成回读核对');
    };
  }

  async function loadTesting(doExport) {
    const res = await api('testplan', {id: active().id, ...engineeringDrafts(), records: tstDraft, export: doExport});
    tstData = res;
    if (doExport) tstExport = res;
    renderTesting();
  }

  function renderTesting() {
    const rep = tstData.testplan;
    const noticeCls = rep.overall_status === 'pass' ? 'ok' : rep.overall_status === 'fail' ? 'err' : 'warn';
    if (tstDraft && !rep.stale && rep.data_origin === 'constructed_demo') tstDraft.plan_id = rep.plan_id;
    if (rep.stale || rep.data_origin === 'expected_only') tstDraft = {data_origin:rep.data_origin, continuity:{}, isolation_tested:false};
    const cont = rep.continuity;
    const allEps = [...new Set(cont.flatMap(r => [r.endpoint_a, r.endpoint_b]))];

    const cRows = cont.map(r => {
      const rec = (tstDraft?.continuity && tstDraft.continuity[r.wire_id]) || {};
      const miswire = tstDraft?.miswires?.find(v => v.wire_id === r.wire_id);
      const short = tstDraft?.shorts?.find(pair => [r.endpoint_a,r.endpoint_b].includes(pair[0]));
      const target = miswire?.actual_b || rec.actual_b || short?.[1] || rec.shorted_to?.[0];
      const selMode = miswire || rec.actual_b && rec.actual_b !== r.endpoint_b ? 'miswire'
        : short || rec.shorted_to?.length ? 'short'
        : rec.status !== 'measured' ? 'untested' : rec.connected === false ? 'open' : 'pass';
      return `<tr>
        <td class="code"><strong>${esc(r.wire_id)}</strong><div class="engMuted">${esc(r.test_id)}</div></td>
        <td class="code">${esc(r.endpoint_a)} ↔ ${esc(r.endpoint_b)}<div class="engMuted">${esc(r.net_a)} / ${esc(r.net_b)}</div></td>
        <td>${esc(r.expected)}</td>
        <td>
          <select data-tst-wid="${esc(r.wire_id)}" data-tst-mode="1" aria-label="${esc(r.wire_id)} 实测状态">
            <option value="untested" ${selMode === 'untested' ? 'selected' : ''}>未测（不得判合格）</option>
            <option value="pass" ${selMode === 'pass' ? 'selected' : ''}>正常导通</option>
            <option value="open" ${selMode === 'open' ? 'selected' : ''}>断路 (Open)</option>
            <option value="short" ${selMode === 'short' ? 'selected' : ''}>短路 (Short)</option>
            <option value="miswire" ${selMode === 'miswire' ? 'selected' : ''}>错接 (Miswire)</option>
          </select>
          <select data-target="${esc(r.wire_id)}" aria-label="${esc(r.wire_id)} 故障对端" ${['short','miswire'].includes(selMode) ? '' : 'hidden'}>
            <option value="">请选择故障对端</option>
            ${allEps.filter(ep=>ep!==r.endpoint_a && ep!==r.endpoint_b).map(ep=>`<option ${ep===target?'selected':''}>${esc(ep)}</option>`).join('')}
          </select>
        </td>
        <td><input type="number" step="any" min="0" style="width:76px" data-tst-wid="${esc(r.wire_id)}" data-tst-res="1"
          value="${rec.resistance_ohm ?? ''}" placeholder="Ω"></td>
        <td><span class="engBadge ${r.verdict}">${esc(r.verdict_label)}</span></td>
        <td>${esc(r.trace)}</td>
      </tr>`;
    }).join('');

    const defectHtml = rep.defects.length
      ? `<div class="engCard"><div class="bar"><b>${icon('error')}缺陷端点追溯（${rep.defects.length} 项）</b></div>
         <div class="tablewrap"><table><thead><tr><th>缺陷类型</th><th>线号</th><th>涉及端点</th><th>追溯说明</th></tr></thead>
         <tbody>${rep.defects.map(d => `<tr><td><span class="engBadge ${d.type}">${esc(d.type)}</span></td>
           <td class="code">${esc(d.wire_id)}</td><td class="code">${esc(d.endpoints.join(', '))}</td><td>${esc(d.detail)}</td></tr>`).join('')}</tbody></table></div></div>`
      : '';

    const downloads = tstExport ? `<div class="engDownloads">
      <span class="engMuted">已导出至 ${esc(tstExport.directory)}</span>
      <a target="_blank" rel="noopener" href="${fileUrl(tstExport, 'test_report.html')}">${icon('external')}验收测试报告 <code>test_report.html</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(tstExport, 'continuity_table.csv')}">${icon('download')}通断测试表 <code>continuity_table.csv</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(tstExport, 'miswire_matrix.csv')}">${icon('download')}错接检查表 <code>miswire_matrix.csv</code></a>
      <a target="_blank" rel="noopener" href="${fileUrl(tstExport, 'test_record_template.json')}">${icon('download')}空白实测模板 <code>test_record_template.json</code></a>
    </div>` : '';

    $('engBody').innerHTML = `
      <div class="engNotice ${noticeCls}">
        <strong>测试验收判定：${esc(rep.overall_label)}</strong>
        <span>当前数据性质：<strong>${esc(rep.data_origin_label)}</strong> · 导通门限 ≤ ${rep.continuity_threshold_ohm} Ω</span>
      </div>
      <div class="engKpis">
        <div class="engKpi ok"><small>通断合格</small><strong>${rep.counts.continuity.pass}</strong></div>
        <div class="engKpi err"><small>断路 / 短路 / 错接</small><strong>${rep.counts.continuity.open} / ${rep.counts.continuity.short} / ${rep.counts.continuity.miswire}</strong></div>
        <div class="engKpi warn"><small>未测通断项</small><strong>${rep.counts.continuity.untested}</strong></div>
        <div class="engKpi"><small>错接隔离矩阵</small><strong>${rep.counts.isolation_total} 组 (未测 ${rep.counts.isolation.untested})</strong></div>
      </div>
      <div class="engCard">
        <div class="bar">
          <b>${icon('scan')}测试记录与构造样例验证（严格区分预期、构造与实测）</b>
          <div class="barActions">
            <button id="tstPresetUntested" type="button">重置未测</button>
            <button id="tstPresetPass" type="button">构造: 全部正常</button>
            <button id="tstPresetOpen" type="button">构造: 断路</button>
            <button id="tstPresetShort" type="button">构造: 短路</button>
            <button id="tstPresetMiswire" type="button">构造: 错接</button>
            <button id="tstEval" class="primary">重新判定</button>
            <button id="tstSaveCopy">保存记录副本</button>
            <button id="tstExportBtn">${icon('download')}导出测试表与报告</button>
          </div>
        </div>
        <div class="engPad engGrid2">
          <label class="engField">数据来源分类
            <select id="tstOrigin">
              <option value="field_measured" ${rep.data_origin === 'field_measured' ? 'selected' : ''}>实物实测记录</option>
              <option value="constructed_demo" ${rep.data_origin === 'constructed_demo' ? 'selected' : ''}>构造验证样例（非实物实测）</option>
              <option value="expected_only" ${rep.data_origin === 'expected_only' ? 'selected' : ''}>仅预期测试计划</option>
            </select>
          </label>
          <div class="engInline">
            <label class="engField" style="flex:1">测试时间<input type="text" id="tstTime" value="${esc(tstDraft?.timestamp || '')}" placeholder="YYYY-MM-DD HH:mm"></label>
            <label class="engField" style="flex:1">测试员<input type="text" id="tstOp" value="${esc(tstDraft?.operator || '')}" placeholder="实测人员"></label>
            <label class="engField" style="flex:1">仪表<input type="text" id="tstInst" value="${esc(tstDraft?.instrument || '')}" placeholder="导通仪/万用表"></label>
            <label class="engField" style="flex:0 0 auto;padding-top:18px"><span class="engInline"><input type="checkbox" id="tstIsoDone" ${rep.isolation_tested ? 'checked' : ''} style="width:auto"> 已完成全端隔离/错接扫描</span></label>
          </div>
        </div>
        <div class="tablewrap">
          <table><thead><tr>
            <th>线号</th><th>预期端点与网络</th><th>预期标准</th><th>实测状态</th><th>阻值 (Ω)</th><th>判定</th><th>端点追溯</th>
          </tr></thead><tbody>${cRows}</tbody></table>
        </div>
        ${downloads}
      </div>
      ${defectHtml}
    `;

    let dirty = false;
    const form = $('tstOrigin').closest('.engCard');
    form.oninput = () => {
      dirty = true;
      const banner = $('engBody').querySelector('.engNotice');
      banner.className = 'engNotice warn';
      banner.textContent = '记录已修改，请重新判定。';
      $('engBody').querySelector('.engDownloads')?.remove();
    };
    for (const mode of form.querySelectorAll('[data-tst-mode]')) {
      mode.onchange = () => {
        const target = form.querySelector(`[data-target="${mode.dataset.tstWid}"]`);
        target.hidden = !['short','miswire'].includes(mode.value);
        target.value = '';
      };
    }
    $('tstOrigin').onchange = async () => {
      tstDraft = {data_origin:$('tstOrigin').value, continuity:{}, isolation_tested:false};
      tstExport = null;
      form.querySelectorAll('input,select,button').forEach(e=>e.disabled=true);
      await loadTesting(false);
      say('已切换来源。请重新录入该来源的测试记录。');
    };

    function collectTestDraft() {
      if (!dirty && tstDraft) return;
      const origin = $('tstOrigin').value;
      if (origin === 'expected_only') {
        tstDraft = {data_origin: 'expected_only', isolation_tested: false, continuity: {}, shorts: [], miswires: []};
        return;
      }
      const continuity = {};
      const shorts = [];
      const miswires = [];
      cont.forEach((r) => {
        const mode = host.querySelector(`[data-tst-wid="${r.wire_id}"][data-tst-mode]`)?.value || 'untested';
        const resRaw = host.querySelector(`[data-tst-wid="${r.wire_id}"][data-tst-res]`)?.value.trim() ?? '';
        const resVal = resRaw !== '' && Number.isFinite(parseFloat(resRaw)) ? parseFloat(resRaw) : null;
        const target = form.querySelector(`[data-target="${r.wire_id}"]`).value;
        if (['short','miswire'].includes(mode) && !target) throw new Error(r.wire_id + ' 请选择故障对端');
        if (mode === 'untested' || (mode === 'pass' && resVal === null)) {
          continuity[r.wire_id] = {status: 'untested'};
        } else if (mode === 'pass') {
          continuity[r.wire_id] = {status: 'measured', connected: true, resistance_ohm: resVal};
        } else if (mode === 'open') {
          continuity[r.wire_id] = {status: 'measured', connected: false, note: '实测开路'};
        } else if (mode === 'short') {
          continuity[r.wire_id] = {status:'measured', resistance_ohm:resVal};
          const previous = tstDraft?.shorts?.find(pair => [r.endpoint_a,r.endpoint_b].includes(pair[0]));
          shorts.push([previous?.[0] || r.endpoint_a, target]);
        } else if (mode === 'miswire') {
          continuity[r.wire_id] = {status:'measured', connected:false, actual_b:target};
          miswires.push({wire_id:r.wire_id, actual_b:target});
        }
      });
      tstDraft = {
        data_origin: origin, plan_id: rep.plan_id,
        operator: $('tstOp').value.trim(), instrument: $('tstInst').value.trim(),
        timestamp: $('tstTime').value.trim(),
        isolation_tested: $('tstIsoDone').checked,
        continuity_threshold_ohm: rep.continuity_threshold_ohm,
        continuity, shorts, miswires,
      };
    }

    function applyPreset(kind) {
      if (kind === 'untested') {
        tstDraft = {data_origin: 'expected_only', isolation_tested: false, continuity: {}, shorts: [], miswires: []};
        tstExport = null;
        loadTesting(false);
        return;
      }
      const continuity = {};
      const shorts = [];
      const miswires = [];
      cont.forEach((r, idx) => {
        continuity[r.wire_id] = {status: 'measured', connected: true, resistance_ohm: 0.15};
        if (kind === 'open' && idx === Math.min(1, cont.length - 1)) {
          continuity[r.wire_id] = {status: 'measured', connected: false, note: '构造断路样例'};
        }
      });
      if (kind === 'short' && cont.length >= 2) {
        shorts.push([cont[0].endpoint_a, cont[cont.length - 1].endpoint_a]);
      }
      if (kind === 'miswire' && cont.length >= 2) {
        const i = Math.min(1, cont.length - 2);
        miswires.push({wire_id: cont[i].wire_id, actual_b: cont[i + 1].endpoint_b, note: '构造错接样例'});
        continuity[cont[i].wire_id] = {status: 'measured', connected: false, actual_b: cont[i + 1].endpoint_b};
      }
      tstDraft = {
        data_origin: 'constructed_demo',
        operator: 'EEMind 构造验证',
        instrument: '模拟验证数据（非实物实测）',
        isolation_tested: true,
        continuity_threshold_ohm: 1.0,
        continuity,
        shorts,
        miswires,
      };
      tstExport = null;
      loadTesting(false);
    }

    $('tstPresetUntested').onclick = () => applyPreset('untested');
    $('tstPresetPass').onclick = () => applyPreset('pass');
    $('tstPresetOpen').onclick = () => applyPreset('open');
    $('tstPresetShort').onclick = () => applyPreset('short');
    $('tstPresetMiswire').onclick = () => applyPreset('miswire');
    function handleTest(action) {
      return async () => {
        try {
          collectTestDraft();
          tstExport = null;
          await action();
        } catch (e) { say(e.message); }
      };
    }
    $('tstEval').onclick = handleTest(() => loadTesting(false));
    $('tstExportBtn').onclick = handleTest(() => loadTesting(true));
    $('tstSaveCopy').onclick = handleTest(() => saveHarnessPatch({test_records: tstDraft}, '已将测试记录写入新工程副本'));
  }

  renderShell();
  loadTab();
}
