// Unified P7.8–P7.13 Harness Engineering Suite UI
import {esc} from './diagram.js';

const $ = id => document.getElementById(id);

export function openEngineering({api, icon, say, active, current, onClose, onSaved}) {
  const host = $('engineering');
  let tab = 'selection';
  let selData = null;
  let selDraft = structuredClone(active().graph.harness?.selection || {});
  let selExport = null;

  const tabs = [
    {id: 'selection', code: 'P7.8', label: '连接器选型与 BOM'},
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

  renderShell();
  loadTab();
}
