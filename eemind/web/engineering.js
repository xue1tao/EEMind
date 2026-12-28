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

  const tabs = [
    {id: 'selection', code: 'P7.8', label: '连接器选型与 BOM'},
    {id: 'ampacity', code: 'P7.9', label: '载流与压降'},
  ];

  function fileUrl(res, file) { return `/files/${res.id}/${file}`; }

  async function saveHarnessPatch(patch, noticeText) {
    const g = active().graph;
    const nextHarness = structuredClone(g.harness || {});
    for (const [k, v] of Object.entries(patch)) {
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
          <div class="engSub">沿用当前工程的网表、线号与端点标识 · 选型、计算、图纸、生产与验收一体化核对</div>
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
    } catch (e) {
      $('engBody').innerHTML = `<div class="engNotice err">${icon('error')}<span>${esc(e.message)}</span></div>`;
    }
  }

  async function loadSelection(doExport) {
    const cleanDraft = Object.keys(selDraft).length ? selDraft : null;
    const res = await api('select', {id: active().id, selection: cleanDraft, export: doExport});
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
      const ports = {};
      host.querySelectorAll('[data-sel-port]').forEach(inp => {
        const port = inp.dataset.selPort;
        const val = inp.value.trim();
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
    const cleanDraft = Object.keys(ampDraft).length ? ampDraft : null;
    const res = await api('ampacity', {id: active().id, ampacity: cleanDraft, export: doExport});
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
      const tid = $('ampTable').value;
      if (tid) next.table = tid;
      const wMap = {};
      host.querySelectorAll('[data-amp-wid]').forEach(inp => {
        const wid = inp.dataset.ampWid;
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

  renderShell();
  loadTab();
}
