// Unified P8.1–P8.6 Intelligent Analysis, Assistant & Auto-Repair Suite UI
import {esc} from './diagram.js';

const $ = id => document.getElementById(id);

export function openIntelligence({api: send, icon, say, active, getCurrent, onClose, onSaved, onUndo}) {
  const host = $('intelligence');
  let tab = 'recognize';
  let recData = null, recExport = null;
  let dsDraft = null, dsRevision = 0;
  let dsData = null, dsExport = null, dsDecisions = {}, dsCustomDocs = null;
  let ptData = null, ptExport = null, ptDraft = null;
  let diagData = null, diagExport = null;
  let aiReply = null, aiExport = null, aiAdapters = [];
  let aiConfig = {enabled: false, adapter: 'offline_rule', allow_external_upload: false, model: '', endpoint: '', timeout_s: 10};
  let repData = null, repPreview = null, repApplied = null, repExtraLocked = new Set();

  let powerEdited = false;
  function api(route, request) {
    if (powerEdited && route !== 'recognize') request.power_tree = ptDraft;
    return send(route, request);
  }

  function invalidateReports() {
    recExport = dsExport = ptExport = diagExport = aiExport = aiReply = repPreview = null;
  }

  function resetCopy() {
    invalidateReports();
    ptDraft = dsDraft = dsCustomDocs = null;
    dsRevision++;
    powerEdited = false;
    dsDecisions = {};
    repExtraLocked.clear();
  }

  let pinConfig = '', pinSource = '', overrideSource = false;
  let cubeText = '', cubeController = '', cubeTargets = '', cubeLocks = '', cubeScope = 'matrix';
  const tabs = [
    {id: 'recognize', code: 'P8.1', label: '智能接口识别'},
    {id: 'datasheets', code: 'P8.2', label: '器件资料与属性'},
    {id: 'powertree', code: 'P8.3', label: '跨板电源树'},
    {id: 'diagnose', code: 'P8.4', label: '智能故障诊断'},
    {id: 'assistant', code: 'P8.5', label: '可选多模型助手'},
    {id: 'cubemx', code: 'P10', label: 'CubeMX 映射与复用'},
    {id: 'pincheck', code: 'P9.3', label: '引脚一致性'},
    {id: 'repair', code: 'P8.6', label: '工程自动修复'},
  ];

  function fileUrl(res, file) { return `/files/${res.id}/${file}`; }

  function renderShell() {
    $('content').hidden = true;
    $('comparison').hidden = true;
    $('engineering').hidden = true;
    host.hidden = false;
    host.innerHTML = `
      <div class="p8Head">
        <div>
          <h1>${esc(getCurrent().name)} · P8 智能审查与修复套件</h1>
          <div class="p8Sub">离线规则与确定性算法全程本地可用；AI 助手为显式可选只读能力；所有修复仅写入独立副本，不改动原工程。</div>
        </div>
        <div class="p8Inline">
          <button id="p8Back">${icon('chevron')}返回拓扑审查</button>
        </div>
      </div>
      <div class="p8Tabs" role="tablist">
        ${tabs.map(t => `<button type="button" role="tab" class="p8Tab ${tab === t.id ? 'active' : ''}"
          aria-selected="${tab === t.id}" data-p8-tab="${t.id}">
          <span class="tabCode">${t.code}</span>${esc(t.label)}</button>`).join('')}
      </div>
      <div id="p8Body" class="p8Body"><div class="empty">正在加载 P8 智能分析数据…</div></div>
    `;
    $('p8Back').onclick = () => {
      host.hidden = true;
      $('content').hidden = false;
      onClose();
    };
    host.querySelectorAll('[data-p8-tab]').forEach(btn => {
      btn.onclick = () => { tab = btn.dataset.p8Tab; renderShell(); loadTab(); };
    });
  }

  async function loadTab() {
    try {
      if (tab === 'recognize') await loadRecognize(false);
      else if (tab === 'datasheets') await loadDatasheets(false);
      else if (tab === 'powertree') await loadPowerTree(false);
      else if (tab === 'diagnose') await loadDiagnose(false);
      else if (tab === 'assistant') await loadAssistantInit();
      else if (tab === 'cubemx') renderCubeMX();
      else if (tab === 'pincheck') renderPincheck();
      else if (tab === 'repair') await loadRepairProposals();
    } catch (e) {
      $('p8Body').innerHTML = `<div class="p8Notice err">${icon('error')}<span>${esc(e.message)}</span></div>`;
    }
  }

  // P9.3 firmware-to-pad checks
  function renderCubeMX() {
    $('p8Body').innerHTML = `
      <div class="p8Card">
        <div class="bar"><b>STM32CubeMX 工程</b>
          <div class="barActions">
            <button id="cubeMatrix">仅查复用</button>
            <button id="cubeRepair">预览重分配</button>
            <button class="primary" id="cubeRun">解析并核对</button>
            <button id="cubeExport">核对并导出</button>
          </div>
        </div>
        <div class="p8Pad p8Grid2 pinFields">
          <label class="p8Field">选择 .ioc 文件或粘贴配置
            <input id="cubeFile" type="file" accept=".ioc">
            <textarea id="cubeText" rows="9" spellcheck="false" placeholder="Mcu.CPN=STM32F103C8T6"></textarea>
          </label>
          <div class="p8Field">
            <label class="p8Field">主控 · 留空按料号自动查找
              <input id="cubeMCU" placeholder="host/U1">
            </label>
            <label class="p8Field">目标针脚 · 可选，指定有歧义的连接
              <textarea id="cubeTargets" rows="5" spellcheck="false" placeholder='{"PA9":["comm","J1","2"]}'></textarea>
            </label>
            <small>仅查复用时只读取 .ioc。接线核对使用当前工程的网表、接口声明与线束。</small>
            <label class="p8Field">重分配锁定引脚
              <input id="cubeLocks" placeholder="PB6, PA10" spellcheck="false">
            </label>
            <label class="p8Field">重分配核对范围
              <select id="cubeScope"><option value="matrix">仅芯片矩阵</option>
              <option value="hardware">芯片矩阵、当前网表与线束</option></select>
            </label>
          </div>
        </div>
      </div>
      <div id="cubeResult" aria-live="polite"></div>`;
    const source = $('cubeText'), mcu = $('cubeMCU'), targets = $('cubeTargets'), result = $('cubeResult');
    const locks = $('cubeLocks'), scope = $('cubeScope');
    locks.value = cubeLocks;
    scope.value = cubeScope;
    source.value = cubeText;
    mcu.value = cubeController;
    targets.value = cubeTargets;
    let revision = 0;
    function invalidate() {
      if (source.value !== cubeText.replace(/\r\n?/g, '\n')) cubeText = source.value;
      cubeController = mcu.value;
      cubeTargets = targets.value;
      cubeLocks = locks.value;
      cubeScope = scope.value;
      revision++;
      result.replaceChildren();
    }
    source.oninput = mcu.oninput = targets.oninput = locks.oninput = scope.onchange = invalidate;
    $('cubeFile').onchange = async event => {
      const file = event.target.files[0];
      if (!file) return;
      source.value = '';
      invalidate();
      const token = revision;
      try {
        if (file.size > 16000000) throw new Error('文件过大，请选择 400 万字符以内的 .ioc');
        const bytes = await file.arrayBuffer();
        let text;
        try {
          text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
        } catch {
          throw new Error('无法读取 UTF-8 配置，请检查文件编码。');
        }
        if (token !== revision || !source.isConnected) return;
        cubeText = text;
        source.value = text;
        invalidate();
      } catch (err) {
        if (token === revision && source.isConnected) result.textContent = err.message;
      }
    };
    async function analyze(doExport, matrixOnly = false) {
      const token = ++revision;
      result.textContent = '正在核对…';
      try {
        const response = await api('cubemx', {
          id: active().id, ioc: cubeText, matrix_only: matrixOnly, controller: mcu.value.trim() || undefined,
          targets: !matrixOnly && targets.value.trim() ? targets.value : undefined, export: doExport
        });
        if (!result.isConnected || revision !== token) return;
        const report = response.cubemx;
        const labels = {ok:'匹配', conflict:'冲突', unknown:'待核实', reserved:'系统功能'};
        const matrix = report.matrix;
        const rows = report.pins.map((p, i) => {
          const mux = matrix.pins[i];
          const options = (mux.compatible || mux.choices).join('、');
          return `<tr>
          <td>${esc(p.pin)} · ${esc(p.line ? 'L'+p.line : '—')}<br>${esc(p.signal)}${p.functions.join('') !== p.signal ? ' → ' + esc(p.functions.join('、')) : ''}<br>${esc(p.label)}</td>
          <td>${esc(mux.pad || "—")} · ${esc(options || "—")}<br>${labels[mux.status]} ${esc(mux.issues.map(issue => issue.code).join("、"))}</td>
          ${matrixOnly ? "" : `<td>${esc(p.pad || "—")} · ${esc(p.net || "—")}</td>
          <td>${p.targets.map(ep => esc(ep.join("/"))).join("<br>") || "—"}
            ${p.reached?.length ? '<br><small>实际到达 · ' + p.reached.map(ep => esc(ep.join('/'))).join('、') + '</small>' : ''}</td>`}
          <td><span class="p8Badge ${p.status}">${labels[p.status]} </span> ${esc(p.reason)}</td></tr>`;
        }).join('');
        const downloads = doExport ? response.files.map(f =>
          `<a href="${fileUrl(response,f)}" target="_blank" rel="noopener">${esc(f)}</a>`).join(' ') : '';
        const catalog = Object.entries(matrix.catalog).map(([name, pin]) => {
          const options = Object.entries(pin.signals).map(([signal, af]) =>
            esc(signal + (af.length ? ' · ' + af.join(' / ') : ''))).join('<br>');
          return `<tr><td>${esc(name)}</td><td>${esc(pin.pad)}</td><td>${options}</td></tr>`;
        });
        const controller = matrixOnly ? '仅查复用' : (report.controller?.join('/') || '待指定');
        result.innerHTML = `<div class="p8Card">
          <div class="bar"><b>${esc(report.model)} · ${esc(report.package)} · ${esc(controller)}</b>
            <div class="barActions">${report.pinmap ? '<button id="cubeUse">转入引脚一致性</button>' : ''}</div></div>
          <div class="p8Pad"><b>芯片矩阵 ${labels[matrix.status]}</b> · ${esc(matrix.device || "型号待核实")} · ST ${esc(matrix.revision.slice(0,12))}
          <p><b>${matrixOnly ? "复用审查" : "综合结果"} ${labels[report.status]}</b> · 匹配 ${report.counts.ok || 0} · 冲突 ${report.counts.conflict || 0} · 待核实 ${report.counts.unknown || 0}
          </p><p>${esc(report.note)}　虚拟资源 ${report.virtual.length} · 其他 ${esc(report.other.join('、') || '无')}</p></div>
          <div class="p8TableWrap"><table><thead><tr><th>引脚与功能</th><th>封装脚号与 AF / 重映射</th>${matrixOnly ? "" : "<th>焊盘与网络</th><th>目标候选</th>"}<th>结果与依据</th></tr></thead>
          <tbody>${rows}</tbody></table></div>
          ${catalog.length ? `<details class="p8Pad"><summary>查看封装复用表 · ${catalog.length} 个引脚条目</summary>
            <div class="p8TableWrap"><table><thead><tr><th>引脚</th><th>封装脚号</th><th>可用功能及 AF / 重映射</th></tr></thead>
            <tbody>${catalog.join('')}</tbody></table></div></details>` : ''}
          <div class="p8Downloads">${downloads}</div></div>`;
        if (report.pinmap) $('cubeUse').onclick = () => {
          pinConfig = JSON.stringify(report.pinmap, null, 2);
          pinSource = '';
          overrideSource = false;
          tab = 'pincheck';
          renderShell();
          loadTab();
        };
      } catch (err) {
        if (token === revision) result.textContent = err.message;
      }
    }
    async function repair(previewId) {
      const token = ++revision;
      result.textContent = '正在核对引脚分配…';
      try {
        const hardware = scope.value === 'hardware';
        const response = await api('muxrepair', {
          id: active().id, ioc: cubeText, hardware,
          locks: locks.value.split(/[\s,，、]+/).filter(Boolean),
          controller: hardware ? mcu.value.trim() || undefined : undefined,
          targets: hardware && targets.value.trim() ? targets.value : undefined,
          action: previewId ? 'apply' : 'preview', confirmed: Boolean(previewId), preview_id: previewId
        });
        if (!result.isConnected || token !== revision) return;
        const plan = response.muxrepair;
        const outcome = {ready:'可生成副本', unchanged:'无需重分配', blocked:'无法修复', unknown:'待核实'};
        const title = plan.applied ? '副本已生成' : outcome[plan.status];
        const endpoints = plan.wiring ? Object.entries(plan.wiring.targets).map(([pin, ep]) =>
          '<li>' + esc(pin) + ' → ' + esc(ep.join('/')) + '</li>').join('') : '';
        const changes = plan.changes.map(change => `<tr>
          <td>${esc(change.signal)} · L${change.line}</td>
          <td>${esc(change.previous)} → ${esc(change.proposed)}</td><td>${esc(change.pad)}</td>
          <td>${esc(change.old_af || '—')} → ${esc(change.new_af || '—')}</td>
          <td>${esc(change.options.join('、'))}</td></tr>`).join('');
        const downloads = plan.applied ? response.files.map(f =>
          `<a href="${fileUrl(response, f)}" download>${esc(f)}</a>`).join(' ') : '';
        result.innerHTML = `<div class="p8Card">
          <div class="bar"><b>${title} · ${esc(plan.model)}</b>
          ${plan.status === 'ready' && !plan.applied ? '<button class="primary" id="cubeApply">确认生成 .ioc 副本</button>' : ''}</div>
          <div class="p8Pad"><p>${esc(plan.reason)} · ${hardware ? '含网表和线束' : '仅芯片矩阵'}</p>
          ${endpoints ? `<div id="cubeEndpoints"><b>副本目标 · ${esc(plan.wiring.controller)}</b><ul>${endpoints}</ul></div>` : ''}
          <p>锁定引脚　${esc(plan.locked.join('、') || '无')}　移动 ${plan.moved || 0} 个引脚</p>
          ${plan.status === 'ready' ? '<p>请核对实际接线，并用 CubeMX 重新打开副本检查配置。</p>' : ''}</div>
          ${changes ? `<div class="p8TableWrap"><table><thead><tr><th>信号</th><th>引脚变化</th>
          <th>封装脚号</th><th>显式 AF</th><th>复用选项</th></tr></thead><tbody>${changes}</tbody></table></div>` : ''}
          ${downloads ? `<div class="p8Downloads">${downloads}</div>` : ''}</div>`;
        if ($('cubeApply')) $('cubeApply').onclick = () => repair(plan.preview_id);
        if (plan.applied) {
          const verify = document.createElement('button');
          verify.id = 'cubeVerify';
          verify.textContent = hardware ? '校验副本与目标并复查接线' : '校验副本并复查矩阵';
          const message = document.createElement('p');
          message.id = 'cubeVerified';
          const pad = result.querySelector('.p8Pad');
          pad.append(verify, message);
          async function readVerified(name, expected, label) {
            const file = await fetch(fileUrl(response, name), {cache:'no-store'});
            if (!file.ok) throw new Error('无法读取 ' + name);
            const bytes = await file.arrayBuffer();
            const hash = await crypto.subtle.digest('SHA-256', bytes);
            const digest = Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2,'0')).join('');
            if (digest !== expected) throw new Error(label + '摘要不一致，已停止复查，请重新生成。');
            return new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
          }
          verify.onclick = async () => {
            verify.disabled = true;
            message.textContent = '正在回读 repaired.ioc…';
            try {
              const ioc = await readVerified('repaired.ioc', plan.output_sha256, '副本');
              const request = {id:response.id, ioc, matrix_only:!hardware};
              if (hardware) {
                request.controller = plan.wiring.controller;
                request.targets = JSON.parse(await readVerified('targets.json', plan.targets_sha256, '目标文件'));
              }
              if (!verify.isConnected || token !== revision) return;
              const {cubemx} = await api('cubemx', request);
              if (cubemx.status !== 'ok') throw new Error('复查未通过，请重新导入副本查看原因。');
              const summary = hardware ? '矩阵及接线匹配 ' + cubemx.counts.ok + ' 个端点'
                                       : '矩阵匹配 ' + cubemx.pins.length + ' 个引脚';
              message.textContent = 'SHA-256 一致 · ' + summary + ' · 未核对实物接线。原始输入已保留。';
            } catch (err) {
              message.textContent = err.message;
            } finally {
              verify.disabled = false;
            }
          };
        }
      } catch (error) {
        if (revision === token) result.textContent = error.message;
      }
    }
    $('cubeRepair').onclick = () => repair();
    $('cubeMatrix').onclick = () => analyze(true, true);
    $('cubeRun').onclick = () => analyze(false);
    $('cubeExport').onclick = () => analyze(true);
  }

  function renderPincheck() {
    const body = $('p8Body');
    body.innerHTML = `
      <div class="p8Notice"><strong>固件与网表逐针核对</strong>
      <span>根据主控焊盘、板内网络与当前线束追踪信号。仅在本机解析常量声明，不运行固件。精简快照缺少主控时请导入完整网表。</span></div>
      <div class="p8Card">
        <div class="bar"><b>审查输入</b><div class="barActions">
          <button id="pinExample">载入 P8 串口示例</button>
          <button id="pinRun" class="primary">检查引脚</button>
          <button id="pinExport">检查并导出</button>
        </div></div>
        <div class="p8Pad p8Grid2 pinFields">
          <label class="p8Field">角色与目标针脚 · pinmap.json
            <input id="pinFile" type="file" accept=".json">
            <textarea id="pinMap" rows="10" placeholder="粘贴配置，或先载入串口示例修改"></textarea>
          </label>
          <div class="p8Field">
            <label><input type="checkbox" id="pinOverride"> 用下方常量替换配置内的 firmware</label>
            <input aria-label="选择常量文件" id="pinHeader" type="file" accept=".h,.hpp,.txt,.ino">
            <textarea aria-label="固件常量" id="pinCode" rows="10" placeholder="每行一条 #define、const 或 constexpr 声明"></textarea>
          </div>
        </div>
      </div>
      <div id="pinResult" aria-live="polite"></div>`;
    const map = $('pinMap'), code = $('pinCode'), toggle = $('pinOverride'), output = $('pinResult');
    map.value = pinConfig;
    code.value = pinSource;
    toggle.checked = overrideSource;
    let revision = 0;
    function dirty() {
      revision++;
      pinConfig = map.value;
      pinSource = code.value;
      overrideSource = toggle.checked;
      output.replaceChildren();
    }
    map.oninput = toggle.onchange = dirty;
    code.oninput = () => { toggle.checked = true; dirty(); };
    for (const [file, field] of [[$('pinFile'), map], [$('pinHeader'), code]]) {
      file.onchange = async () => {
        const selected = file.files[0];
        if (!selected) return;
        try {
          field.value = await selected.text();
          toggle.checked = field === code;
          dirty();
        } catch (e) { say(e.message); }
      };
    }
    $('pinExample').onclick = () => {
      map.value = JSON.stringify({bindings:[
        {role:'调试串口发送', controller:['host','U1'], symbol:'LOG_TX', target:['comm','J1','2'], direction:'out'},
        {role:'调试串口接收', controller:['host','U1'], symbol:'LOG_RX', target:['comm','J1','3'], direction:'in'}
      ]}, null, 2);
      code.value = '#define LOG_TX PA9\nconstexpr auto LOG_RX = PA10;';
      toggle.checked = true;
      dirty();
    };
    async function check(doExport) {
      const token = ++revision;
      output.textContent = '核对中…';
      try {
        const res = await api('pincheck', {id:active().id, pinmap:map.value,
          firmware:toggle.checked ? code.value : undefined, export:doExport});
        if (!output.isConnected || token !== revision) return;
        const {counts, rows} = res.pincheck;
        const labels = {ok:'匹配', conflict:'冲突', unknown:'待核实'};
        const links = doExport ? res.files.filter(f=>f.startsWith('pincheck.')).map(f=>
          `<a href="${fileUrl(res,f)}" target="_blank" rel="noopener">${esc(f)}</a>`).join(' ') : '';
        const detail = rows.map(r=>`<tr>
          <td>${esc(r.role)}<br>${esc(r.symbol)} ${r.line?'L'+r.line:''}</td>
          <td>${esc(r.resolved || '—')} · ${esc(r.controller.join('/'))}.${esc(r.pad || '?')}<br>${esc(r.net)}</td>
          <td>${r.reached.map(ep=>esc(ep.join('/'))).join('<br>') || '—'}</td>
          <td>${esc(r.target.join('/'))}<br>${esc(r.target_net)}</td>
          <td><span class="p8Badge ${r.status}">${labels[r.status]}</span>
          ${r.issues.map(i=>'<br>'+esc(i.code+' '+i.reason)).join('')}</td></tr>`).join('');
        output.innerHTML = `<div class="p8Card"><div class="bar"><b>匹配 ${counts.ok} · 冲突 ${counts.conflict} · 待核实 ${counts.unknown}</b>
          <div class="p8Downloads">${links}</div></div>
          <div class="p8TableWrap"><table><thead><tr><th>角色 / 来源</th><th>主控 / 网络</th><th>实际连通组</th><th>预期端点</th><th>核对结果</th></tr></thead>
          <tbody>${detail}</tbody></table></div></div>`;
      } catch (e) { if (token === revision) output.textContent = e.message; }
    }
    $('pinRun').onclick = () => check(false);
    $('pinExport').onclick = () => check(true);
  }

  async function loadRecognize(doExport) {
    const res = await api('recognize', {id: active().id, export: doExport});
    recData = res.recognition;
    if (doExport) recExport = res;
    renderRecognize();
  }

  function renderRecognize() {
    const r = recData;
    const c = r.counts;
    const nCls = r.overall_status === 'confirmed_match' ? 'ok' : r.overall_status === 'conflict' ? 'err' : 'warn';
    const ifaceRows = r.interfaces.map(b => `<tr>
      <td class="code"><strong>${esc(b.port)}</strong></td>
      <td class="code">${esc(b.bus)} (${esc(b.protocol)})</td>
      <td><span class="p8Badge ${b.status}">${esc(b.status_label)}</span></td>
      <td class="code">${esc(b.members.map(m => `P${m.pin}:${m.signal}(${m.net || '—'})`).join(', '))}</td>
      <td>${b.missing.length ? `<span class="p8Badge warn">缺 ${esc(b.missing.join(', '))}</span>` : '完整'}</td>
      <td>${b.conflicts.length ? esc(b.conflicts.map(x => x.reason).join('；')) : '<span class="p8Muted">无</span>'}</td>
    </tr>`).join('') || '<tr><td colspan="6" class="empty">未识别到 UART / CAN / SPI / I²C 接口候选</td></tr>';

    const pinRows = r.pins.map(p => `<tr>
      <td class="code">${esc(p.endpoint.join('/'))}</td>
      <td class="code">${esc(p.net || '—')}</td>
      <td class="code">${p.candidate ? esc(`${p.candidate.bus} ${p.candidate.signal}`) : '—'}</td>
      <td><span class="p8Badge ${p.status}">${esc(p.status_label)}</span></td>
      <td>${p.evidence.length ? `<ul class="p8List">${p.evidence.map(e => `<li><b>[${esc(e.source)}]</b> ${esc(e.detail)}</li>`).join('')}</ul>` : '<span class="p8Muted">—</span>'}</td>
      <td>${p.conflicts.length || p.homonym_notes.length ? esc([...p.conflicts.map(x => `[${x.code}] ${x.reason}`), ...p.homonym_notes].join('；')) : '<span class="p8Muted">—</span>'}</td>
      <td>${p.user_declaration ? `<span class="code">${esc(p.user_declaration.protocol + ' ' + p.user_declaration.signal)}</span><div class="p8Muted">${esc(p.declaration_relation)} · 永不自动覆盖</div>` : '<span class="p8Muted">无声明</span>'}</td>
    </tr>`).join('');

    const dl = recExport ? `<div class="p8Downloads">
      <a target="_blank" rel="noopener" href="${fileUrl(recExport, 'recognition.html')}">打开识别报告 HTML</a>
      <a target="_blank" rel="noopener" href="${fileUrl(recExport, 'recognition.csv')}">下载 recognition.csv</a>
      <a target="_blank" rel="noopener" href="${fileUrl(recExport, 'recognition.json')}">下载 recognition.json</a>
    </div>` : '';

    $('p8Body').innerHTML = `
      <div class="p8Notice ${nCls}"><strong>${esc(r.overall_label)}</strong><span>${esc(r.advisory_notice)}</span></div>
      <div class="p8Kpis">
        <div class="p8Kpi"><small>识别接口组</small><strong>${c.interfaces}</strong></div>
        <div class="p8Kpi"><small>UART / CAN / SPI / I²C</small><strong>${c.by_protocol.UART}/${c.by_protocol.CAN}/${c.by_protocol.SPI}/${c.by_protocol.I2C}</strong></div>
        <div class="p8Kpi ${c.conflict_pins ? 'err' : 'ok'}"><small>冲突针脚</small><strong>${c.conflict_pins}</strong></div>
        <div class="p8Kpi ${c.incomplete_interfaces ? 'warn' : 'ok'}"><small>缺线接口</small><strong>${c.incomplete_interfaces}</strong></div>
        <div class="p8Kpi"><small>保护人工声明</small><strong>${c.preserved_declarations}</strong></div>
      </div>
      <div class="p8Card">
        <div class="bar"><b>按板实例与连接器分组的候选接口</b>
          <div class="barActions"><button id="p8RecExport" class="primary">导出识别报告</button></div>
        </div>
        <div class="p8TableWrap"><table><thead><tr><th>板/连接器</th><th>总线</th><th>状态</th><th>针脚成员</th><th>缺失项</th><th>冲突说明</th></tr></thead><tbody>${ifaceRows}</tbody></table></div>
        ${dl}
      </div>
      <div class="p8Card">
        <div class="bar"><b>逐针多源证据与人工声明保护表</b></div>
        <div class="p8TableWrap"><table><thead><tr><th>板/位号/针</th><th>网络</th><th>候选</th><th>状态</th><th>综合依据（网络/针名/器件/接线）</th><th>冲突与同名异义</th><th>人工声明</th></tr></thead><tbody>${pinRows}</tbody></table></div>
      </div>
    `;
    $('p8RecExport').onclick = () => loadRecognize(true);
  }

  // ==================== P8.2 Datasheets & Electrical Attributes ====================
  async function loadDatasheets(doExport, parseDraft = false) {
    const token = ++dsRevision;
    const body = $('p8Body');
    const docs = parseDraft ? (dsDraft?.trim() || null) : dsCustomDocs;
    const req = {id: active().id, decisions: dsDecisions, export: doExport};
    if (docs !== null) req.datasheets = docs;
    const res = await api('datasheet', req);
    if (!body.isConnected || token !== dsRevision) return;
    if (parseDraft) {
      dsCustomDocs = docs;
      dsDraft = null;
    }
    dsData = res.datasheet;
    if (doExport) dsExport = res;
    renderDatasheets();
  }

  function renderDatasheets() {
    const r = dsData;
    const c = r.counts;
    const nCls = r.overall_status === 'verified' ? 'ok' : r.overall_status === 'conflict' ? 'err' : 'warn';
    const plan = r.write_plan;
    const blocked = plan.some(x => ['conflict', 'invalid'].includes(x.action));
    const acceptedCount = r.decision_errors.length || blocked ? 0 : plan.filter(x => x.action !== 'unchanged').length;
    const preview = plan.length ? `<section id="dsPlan" class="p8Notice ${blocked ? 'err' : 'ok'}" role="status">
      <strong>${blocked ? '整批暂停，请核实或拒绝冲突项' : acceptedCount ? '副本写入预览' : '没有可写入的变更'}</strong>
      <ul class="p8List">${plan.map(x => `<li>${esc(x.summary)}</li>`).join('')}</ul></section>` : '';

    const candRows = r.candidates.map(item => {
      const dec = dsDecisions[item.id] || item.decision || 'pending';
      const canAcc = item.eligible_for_declaration;
      const btns = `
        <div class="p8Inline">
          <button type="button" data-ds-id="${esc(item.id)}" data-ds-act="accept" ${canAcc ? '' : 'title="高风险或错误候选将被拦截"'}
            class="${dec === 'accept' || dec === 'accepted' ? 'primary' : ''}">接受</button>
          <button type="button" data-ds-id="${esc(item.id)}" data-ds-act="reject"
            class="${dec === 'reject' || dec === 'rejected' ? 'primary' : ''}">拒绝</button>
        </div>`;
      return `<tr>
        <td class="code"><strong title="${esc(item.id)}">${esc(item.label || item.id)}</strong></td>
        <td class="code"><strong>${esc(item.part_number)}</strong><div class="p8Muted">${esc(item.package)} · ${esc(item.doc_version)}</div></td>
        <td class="code">${esc(item.endpoint ? item.endpoint.join('/') : (item.board || '—'))}</td>
        <td><strong>${esc(item.parameter)}</strong><div class="p8Muted">${esc(item.rating_class)} → ${esc(item.target_field)}</div></td>
        <td class="code">${esc(item.raw_value === null ? '—' : JSON.stringify(item.raw_value))} ${esc(item.raw_unit || '')}</td>
        <td class="code">${esc(item.normalized_value === null ? '—' : JSON.stringify(item.normalized_value))} ${esc(item.normalized_unit || '')}<div class="p8Muted">${esc(item.conversion_note)}</div></td>
        <td>${esc(item.page)} / ${esc(item.table)}<div class="p8Muted">${esc(item.condition)}</div></td>
        <td><span class="p8Badge ${item.status}">${esc(item.status_label)}</span>
          <div class="p8Muted">${esc(item.decision_label)}</div>
          ${item.issues.length ? `<ul class="p8List">${item.issues.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}</td>
        <td>${btns}</td>
      </tr>`;
    }).join('') || '<tr><td colspan="9" class="empty">当前工程未关联器件资料摘录，可在下方导入结构化 JSON 摘录。</td></tr>';

    const errBanner = r.decision_errors?.length
      ? `<div class="p8Notice err">${icon('error')}<span>${esc(r.decision_errors.join('；'))}</span></div>` : '';
    const dl = dsExport ? `<div class="p8Downloads">
      <a target="_blank" rel="noopener" href="${fileUrl(dsExport, 'datasheet_extract.html')}">打开资料提取报告 HTML</a>
      <a target="_blank" rel="noopener" href="${fileUrl(dsExport, 'datasheet_extract.csv')}">下载 datasheet_extract.csv</a>
      <a target="_blank" rel="noopener" href="${fileUrl(dsExport, 'datasheet_extract.json')}">下载 datasheet_extract.json</a>
    </div>` : '';

    $('p8Body').innerHTML = `
      <div class="p8Notice ${nCls}"><strong>${esc(r.overall_label)}</strong><span>严格区分推荐工作条件与绝对最大额定值；逐项接受/拒绝，错误或高风险候选禁止写入。</span></div>
      ${errBanner}
      ${preview}
      <div class="p8Kpis">
        <div class="p8Kpi"><small>资料摘录</small><strong>${c.documents}</strong></div>
        <div class="p8Kpi ok"><small>合规候选</small><strong>${c.ready}</strong></div>
        <div class="p8Kpi warn"><small>绝对最大额定</small><strong>${c.absolute_maximum}</strong></div>
        <div class="p8Kpi ${c.conflicts ? 'err' : 'ok'}"><small>封装/矛盾冲突</small><strong>${c.conflicts}</strong></div>
        <div class="p8Kpi ${c.missing_data ? 'warn' : 'ok'}"><small>缺页缺项</small><strong>${c.missing_data}</strong></div>
        <div class="p8Kpi"><small>已接受 / 已拒绝</small><strong>${c.accepted} / ${c.rejected}</strong></div>
      </div>
      <div class="p8Card">
        <div class="bar"><b>器件电气属性候选（逐项接受或拒绝）</b>
          <div class="barActions">
            <button id="p8DsApply" class="primary" ${acceptedCount ? '' : 'disabled'}>应用已接受项到独立副本</button>
            <button id="p8DsExport">导出提取报告</button>
          </div>
        </div>
        <div class="p8TableWrap"><table><thead><tr><th>编号</th><th>料号/封装/版本</th><th>绑定端点</th><th>参数与类别</th><th>原始值</th><th>换算值</th><th>页码/表项/条件</th><th>核查与状态</th><th>人工决策</th></tr></thead><tbody>${candRows}</tbody></table></div>
        ${dl}
      </div>
      <div class="p8Card">
        <div class="bar"><b>导入或编辑自定义结构化资料摘录（JSON）</b>
          <div class="barActions"><button id="p8DsParse">重新提取核查</button></div>
        </div>
        <div class="p8Pad p8Field">
          <div id="dsDraftStatus" role="status" hidden></div>
          <textarea id="p8DsJson" rows="5" placeholder='[{"part_number":"AMS1117-3.3","package":"SOT-223","doc_version":"Rev.2024","parameters":[...]}]' spellcheck="false">${esc(dsDraft ?? dsCustomDocs ?? '')}</textarea>
        </div>
      </div>
    `;

    const draft = $('p8DsJson'), status = $('dsDraftStatus');
    function invalidateDraft() {
      dsRevision++;
      dsDraft = draft.value;
      $('dsPlan')?.remove();
      dsDecisions = {};
      dsExport = null;
      $('p8Body').querySelectorAll('[data-ds-id], #p8DsApply, #p8DsExport').forEach(btn => btn.disabled = true);
      $('p8Body').querySelector('.p8Downloads')?.remove();
      status.hidden = false;
      status.textContent = '资料已编辑，上方是上次提取结果。请重新提取并逐项确认。';
    }
    draft.oninput = invalidateDraft;
    if (dsDraft !== null) invalidateDraft();
    $('p8Body').querySelectorAll('[data-ds-id]').forEach(btn => {
      btn.onclick = async () => {
        const id = btn.dataset.dsId, act = btn.dataset.dsAct;
        dsExport = null;
        $('p8DsApply').disabled = true;
        dsDecisions[id] = act;
        await loadDatasheets(false);
        if (act === 'reject') say(`已拒绝候选 ${id.split("-").slice(0, 2).join("-")}，原工程保持不变`);
      };
    });
    $('p8DsExport').onclick = () => loadDatasheets(true);
    $('p8DsParse').onclick = async () => {
      invalidateDraft();
      const token = dsRevision + 1;
      try {
        await loadDatasheets(false, true);
        if (token === dsRevision && dsDraft === null) say('已重新解析器件资料摘录');
      } catch (e) {
        if (token === dsRevision && status.isConnected) status.textContent = e.message;
      }
    };
    $('p8DsApply').onclick = async () => {
      try {
        const req = {id: active().id, action: 'apply', decisions: dsDecisions};
        if (dsCustomDocs !== null) req.datasheets = dsCustomDocs;
        const saved = await api('datasheet', req);
        await onSaved(saved, '资料补全副本');
        say(`已应用 ${saved.applied.length} 项合规属性到独立副本，原工程未变`);
        resetCopy();
        repApplied = null;
        renderShell();
        await loadDatasheets(false);
      } catch (e) {
        say('拦截写入：' + e.message);
        await loadDatasheets(false);
      }
    };
  }

  // ==================== P8.3 Cross-Board Power Tree ====================
  async function loadPowerTree(doExport) {
    const req = {id: active().id, export: doExport};
    const res = await api('powertree', req);
    ptData = res;
    if (doExport) ptExport = res;
    if (ptDraft === null) {
      // Seed editable power_tree draft from current manifest if present
      const cur = getCurrent();
      const rawSys = cur.system ? JSON.parse(cur.system) : null;
      if (rawSys?.power_tree) ptDraft = structuredClone(rawSys.power_tree);
    }
    renderPowerTree();
  }

  function renderPowerTree() {
    const r = ptData.powertree;
    const c = r.counts;
    const nCls = r.overall_status === 'ok' ? 'ok' : r.overall_status === 'error' ? 'err' : 'warn';

    function domainEvidence(d) {
      const items = d.findings.map(f => `<li><b>[${esc(f.id || f.code)}]</b> ${esc(f.reason)} ${esc(f.action || '')}</li>`);
      if (d.upstream_finding_ids?.length) items.push(`<li>上游相关诊断 ${esc(d.upstream_finding_ids.join('、'))}</li>`);
      for (const reason of d.missing_reasons || []) {
        if (!d.findings.some(f => f.reason === reason)) items.push(`<li>${esc(reason)}</li>`);
      }
      for (const s of d.scenarios || []) items.push(`<li>条件工况（本域额定） ${esc(JSON.stringify(s))}</li>`);
      if (d.total_current_ma === null) items.push('<li>合计未定，分项仅列已知贡献</li>');
      if (items.length) return `<ul class="p8List">${items.join('')}</ul>`;
      return d.deduplicated_taps.length ? '重复引出已去重合并' : '<span class="p8Muted">正常</span>';
    }

    const domRows = r.domains.map(d => `<tr>
      <td class="code"><strong>${esc(d.id)}</strong><div class="p8Muted">${esc(d.label)}</div></td>
      <td class="code">${d.nominal_v !== null ? esc(d.nominal_v + ' V') : '未知'}</td>
      <td class="code">${d.direct_load_ma} mA</td>
      <td class="code">${d.downstream_reflected_ma} mA</td>
      <td class="code"><strong>${d.total_current_ma !== null ? esc(d.total_current_ma + ' mA') : '待定'}</strong></td>
      <td class="code">${d.supply_limit_ma !== null ? esc(d.supply_limit_ma + ' mA') : '未声明'}</td>
      <td class="code">${d.margin_ma !== null ? esc(d.margin_ma + ' mA') : '—'}</td>
      <td><span class="p8Badge ${d.status}">${esc(d.status_label)}</span></td>
      <td>${domainEvidence(d)}
        <div>${d.local_margin_ma != null ? '局部额定余量 ' + esc(d.local_margin_ma) + ' mA' : ''}
        ${d.capacity_ceiling_ma != null ? '多源乐观上界 ' + esc(d.capacity_ceiling_ma) + ' mA' : ''}</div>
        <strong>${d.supply_path === 'error' ? '供电路径存在错误，禁止据局部余量增载' : d.available_margin_ma != null ? '单支路可增载 ' + esc(d.available_margin_ma) + ' mA' : '供电路径可用余量未确认'}</strong></td>
    </tr>`).join('') || '<tr><td colspan="9" class="empty">未检测到电源域</td></tr>';

    const convRows = r.converters.map(cv => `<tr>
      <td class="code"><strong>${esc(cv.id)}</strong><div class="p8Muted">${esc(cv.part_number)} (${esc(cv.topology)})</div></td>
      <td class="code">${esc(cv.input_domain)} (${cv.vin_v ?? '?'}V) → ${esc(cv.output_domain)} (${cv.vout_v ?? '?'}V)</td>
      <td class="code">${cv.efficiency !== null ? esc((cv.efficiency * 100).toFixed(1) + '%') : '缺失'}</td>
      <td class="code">${cv.output_current_ma ?? '—'} mA</td>
      <td class="code">${cv.input_current_ma ?? '—'} mA</td>
      <td class="code">${cv.loss_mw ?? '—'} mW</td>
      <td>${esc([...new Set([cv.formula, ...cv.issues].filter(Boolean))].join('；') || '—')}</td>
    </tr>`).join('') || '<tr><td colspan="7" class="empty">当前工程未声明板内变换级（单级直供）</td></tr>';

    // Parameter live tuning controls if power_tree has sources/converters
    let tuneHtml = '';
    if (ptDraft && (ptDraft.sources?.length || ptDraft.converters?.length)) {
      const srcInputs = (ptDraft.sources || []).map((s, i) => `
        <label class="p8Field">${esc(s.id)} (${esc(s.board)}/${esc(s.net)}) 上限电流 (mA)
          <input type="number" step="10" data-pt-src="${i}" value="${esc(s.max_current_ma ?? '')}">
        </label>`).join('');
      const convInputs = (ptDraft.converters || []).map((cv, i) => `
        <label class="p8Field">${esc(cv.id)} (${esc(cv.topology)}) 效率 (0.01–1.0)
          <input type="number" step="0.01" min="0.01" max="1" data-pt-conv="${i}" value="${esc(cv.efficiency ?? '')}">
        </label>`).join('');
      tuneHtml = `<div class="p8Card">
        <div class="bar"><b>重算后用于本次分析和保存副本，退出未保存的试算将丢弃</b>
          <div class="barActions"><button id="p8PtRecalc" class="primary">重算功率预算</button></div>
        </div>
        <div class="p8Pad p8Grid2">${srcInputs}${convInputs}</div>
      </div>`;
    }

    const dl = ptExport ? `<div class="p8Downloads">
      <a target="_blank" rel="noopener" href="${fileUrl(ptExport, 'power_tree.html')}">打开电源树报告 HTML</a>
      <a target="_blank" rel="noopener" href="${fileUrl(ptExport, 'power_tree.csv')}">下载 power_tree.csv</a>
      <a target="_blank" rel="noopener" href="${fileUrl(ptExport, 'power_tree.json')}">下载 power_tree.json</a>
    </div>` : '';

    $('p8Body').innerHTML = `
      <div class="p8Notice ${nCls}"><strong>${esc(r.overall_label)}</strong><span>跨电压域按实测/声明效率折算；重复引出不重复计入；缺效率或容量显式标待核实。</span></div>
      <div class="p8Kpis">
        <div class="p8Kpi"><small>电源域</small><strong>${c.domains}</strong></div>
        <div class="p8Kpi"><small>变换级</small><strong>${c.converters}</strong></div>
        <div class="p8Kpi ${c.overloads ? 'err' : 'ok'}"><small>过载告警</small><strong>${c.overloads}</strong></div>
        <div class="p8Kpi ${c.backfeed_risks ? 'err' : 'ok'}"><small>反供风险</small><strong>${c.backfeed_risks}</strong></div>
        <div class="p8Kpi ${c.cycles ? 'err' : 'ok'}"><small>供电环路</small><strong>${c.cycles}</strong></div>
        <div class="p8Kpi ${c.unknowns ? 'warn' : 'ok'}"><small>待核实项</small><strong>${c.unknowns}</strong></div>
      </div>
      ${tuneHtml}
      <div class="p8Card">
        <div class="bar"><b>跨板电源树拓扑与分支预算</b>
          <div class="barActions"><button id="p8PtExport">导出电源树报告</button></div>
        </div>
        <div class="p8SvgWrap">${ptData.svg || ''}</div>
        <div class="p8TableWrap"><table><thead><tr><th>电源域</th><th>电压</th><th>直接负载</th><th>下游折算</th><th>总需求</th><th>供电上限</th><th>本域余量</th><th>本域状态</th><th>证据与告警</th></tr></thead><tbody>${domRows}</tbody></table></div>
        ${dl}
      </div>
      <div class="p8Card">
        <div class="bar"><b>变换级折算明细</b></div>
        <div class="p8TableWrap"><table><thead><tr><th>变换级</th><th>电压域路径</th><th>效率</th><th>输出电流</th><th>折算输入</th><th>损耗</th><th>公式与依据</th></tr></thead><tbody>${convRows}</tbody></table></div>
      </div>
    `;

    $('p8PtExport').onclick = () => loadPowerTree(true);
    if ($('p8PtRecalc')) {
      $('p8PtRecalc').onclick = async () => {
        const next = structuredClone(ptDraft);
        $('p8Body').querySelectorAll('[data-pt-src]').forEach(inp => {
          const v = inp.value.trim();
          const idx = +inp.dataset.ptSrc;
          if (v === '') delete next.sources[idx].max_current_ma;
          else next.sources[idx].max_current_ma = Number(v);
        });
        $('p8Body').querySelectorAll('[data-pt-conv]').forEach(inp => {
          const v = inp.value.trim();
          const idx = +inp.dataset.ptConv;
          if (v === '') delete next.converters[idx].efficiency;
          else next.converters[idx].efficiency = Number(v);
        });
        const previous = ptDraft, wasEdited = powerEdited;
        ptDraft = next;
        powerEdited = true;
        invalidateReports();
        try {
          await loadPowerTree(false);
          say('已按最新电源树参数重算功率预算');
        } catch (error) {
          ptDraft = previous;
          powerEdited = wasEdited;
          renderPowerTree();
          say('重算失败，已恢复上次参数。' + error.message);
        }
      };
    }
  }

  // ==================== P8.4 Intelligent Fault Diagnosis ====================
  async function loadDiagnose(doExport) {
    const req = {id: active().id, export: doExport};
    const res = await api('diagnose', req);
    diagData = res.diagnosis;
    if (doExport) diagExport = res;
    renderDiagnose();
  }

  function renderDiagnose() {
    const r = diagData;
    const c = r.counts;
    const nCls = r.overall_status === 'healthy' ? 'ok' : r.overall_status === 'fault' ? 'err' : 'warn';
    const cards = r.diagnoses.map(d => {
      const loc = d.location;
      const fixBtn = d.repair_hint !== 'manual_hardware'
        ? `<button type="button" class="primary" data-jump-repair="1">前往 P8.6 生成修复预览</button>` : '';
      return `<div class="p8DiagCard">
        <div class="p8DiagHead">
          <span class="p8Badge ${d.priority}">${esc(d.priority_label)}</span>
          <strong>${esc(d.id)} · ${esc(d.title)}</strong>
          <span class="code p8Muted">${esc(d.rule_codes.join(', '))} · 合并命中 ${d.dedup_merged_count} 条</span>
          <span class="grow"></span>${fixBtn}
        </div>
        <div class="p8LocBar">
          <span><b>板卡:</b> ${esc(loc.boards.join(', ') || '—')}</span>
          <span><b>接口:</b> ${esc(loc.ports.join(', ') || '—')}</span>
          <span><b>针脚:</b> ${esc(loc.endpoints.join(', ') || '—')}</span>
          <span><b>网络:</b> ${esc(loc.nets.join(', ') || '—')}</span>
          <span><b>线号:</b> ${esc(loc.wire_ids.join(', ') || '—')}</span>
        </div>
        <div class="p8DiagGrid">
          <div><h4>已知事实与受影响路径</h4>
            <ul class="p8List">${d.facts.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
            <div class="p8Muted" style="margin-top:6px">受影响路径：</div>
            <ul class="p8List">${(loc.affected_paths.length ? loc.affected_paths : ['—']).map(x => `<li class="code">${esc(x)}</li>`).join('')}</ul>
          </div>
          <div><h4>可能原因（${d.single_cause_asserted ? '已锁定主因' : '证据不足断言唯一原因'}）</h4>
            <div class="p8Muted">${esc(d.uncertainty_note)}</div>
            <ul class="p8List">${d.possible_causes.map(x => `<li><b>[${esc(x.likelihood)}]</b> ${esc(x.cause)}<div class="p8Muted">${esc(x.basis)}</div></li>`).join('')}</ul>
          </div>
          <div><h4>整改建议</h4><ul class="p8List">${d.recommendations.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>
          <div><h4>验证方法</h4><ul class="p8List">${d.verification_steps.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>
        </div>
      </div>`;
    }).join('') || '<div class="p8Card p8Pad">当前工程零故障、零待核实项。</div>';

    const dl = diagExport ? `<div class="p8Downloads">
      <a target="_blank" rel="noopener" href="${fileUrl(diagExport, 'diagnosis.html')}">打开诊断报告 HTML</a>
      <a target="_blank" rel="noopener" href="${fileUrl(diagExport, 'diagnosis.csv')}">下载 diagnosis.csv</a>
      <a target="_blank" rel="noopener" href="${fileUrl(diagExport, 'diagnosis.json')}">下载 diagnosis.json</a>
    </div>` : '';

    $('p8Body').innerHTML = `
      <div class="p8Notice ${nCls}"><strong>${esc(r.overall_label)}</strong><span>全部诊断基于当前工程实时重算（不复用旧缓存），无充分证据时不断言唯一原因。</span></div>
      <div class="p8Kpis">
        <div class="p8Kpi"><small>去重后诊断数</small><strong>${c.total}</strong></div>
        <div class="p8Kpi"><small>原始命中 / 去重</small><strong>${c.raw_hits} / -${c.dedup_saved}</strong></div>
        <div class="p8Kpi ${c.P0 ? 'err' : 'ok'}"><small>P0 紧急</small><strong>${c.P0}</strong></div>
        <div class="p8Kpi ${c.P1 ? 'err' : 'ok'}"><small>P1 冲突</small><strong>${c.P1}</strong></div>
        <div class="p8Kpi ${c.P2 ? 'warn' : 'ok'}"><small>P2 待核实</small><strong>${c.P2}</strong></div>
      </div>
      <div class="p8Card"><div class="bar"><b>故障诊断清单</b>
        <div class="barActions"><button id="p8DiagExport" class="primary">导出诊断报告</button></div></div>${dl}</div>
      ${cards}
    `;
    $('p8DiagExport').onclick = () => loadDiagnose(true);
    $('p8Body').querySelectorAll('[data-jump-repair]').forEach(btn => {
      btn.onclick = () => { tab = 'repair'; renderShell(); loadTab(); };
    });
  }

  // ==================== P8.5 Optional Multi-Model Assistant ====================
  async function loadAssistantInit() {
    if (!aiAdapters.length) {
      const res = await api('assistant', {id: active().id, action: 'adapters'});
      aiAdapters = res.adapters || [];
    }
    renderAssistant();
  }

  function renderAssistant() {
    const adapterOpts = aiAdapters.map(a =>
      `<option value="${esc(a.name)}" ${aiConfig.adapter === a.name ? 'selected' : ''}>${esc(a.label)}</option>`
    ).join('');

    let replyHtml = '';
    if (aiReply) {
      const res = aiReply.result;
      const fb = aiReply.fallback_used
        ? `<div class="p8Notice warn"><strong>已自动回退离线规则：</strong>${esc(aiReply.fallback_reason)}</div>` : '';
      const sec = aiReply.security_events?.length
        ? `<div class="p8Notice err"><strong>安全护栏拦截（${aiReply.security_events.length} 条）：</strong>${esc(aiReply.security_events.map(e => `${e.type}: ${e.action}`).join('；'))}</div>` : '';
      const dl = aiExport ? `<div class="p8Downloads">
        <a target="_blank" rel="noopener" href="${fileUrl(aiExport, 'assistant_reply.html')}">打开问答报告 HTML</a>
        <a target="_blank" rel="noopener" href="${fileUrl(aiExport, 'assistant_reply.json')}">下载 assistant_reply.json</a>
      </div>` : '';
      replyHtml = `
        ${fb}${sec}
        <div class="p8Card">
          <div class="bar"><b>只读问答结果</b>
            <span class="p8Badge ok">实际执行: ${esc(aiReply.actual_adapter)} (${esc(aiReply.execution_kind)})</span>
            <span class="p8Muted">改工程=否 · 执行命令=否 · 批准放行=否</span>
          </div>
          <div class="p8Pad">
            <p><strong>${esc(res.answer)}</strong></p>
            ${res.explanation_points?.length ? `<div><b>审查与证据解释</b><ul class="p8List">${res.explanation_points.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
            ${res.preview_suggestions?.length ? `<div style="margin-top:10px"><b>只读预览建议</b><ul class="p8List">${res.preview_suggestions.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
            <div class="p8Muted" style="margin-top:8px">引用对象: ${esc((res.referenced_ids || []).join(', ') || '—')}</div>
          </div>
          ${dl}
        </div>`;
    }

    $('p8Body').innerHTML = `
      <div class="p8Notice ok"><strong>只读安全护栏</strong><span>可选多模型助手默认关闭；关闭、断网或无密钥时自动走本地离线规则路径。外部内容仅作为数据，绝不执行命令、改写工程或批准放行。</span></div>
      <div class="p8Card">
        <div class="bar"><b>模型开关与适配器设置</b></div>
        <div class="p8Pad" style="display:grid;gap:12px">
          <div class="p8Inline">
            <label class="p8Check"><input type="checkbox" id="p8AiEnabled" ${aiConfig.enabled ? 'checked' : ''}>启用可选多模型开关（关闭时 100% 离线）</label>
            <label class="p8Check"><input type="checkbox" id="p8AiUpload" ${aiConfig.allow_external_upload ? 'checked' : ''}>显式授权外发脱敏摘要</label>
          </div>
          <div class="p8Grid2">
            <label class="p8Field">模型适配器<select id="p8AiAdapter">${adapterOpts}</select></label>
            <label class="p8Field">API 密钥（仅当次内存使用，不保存不入日志）<input type="password" id="p8AiKey" autocomplete="off" placeholder="留空则离线回退"></label>
            <label class="p8Field">自定义端点（可选）<input type="text" id="p8AiEndpoint" value="${esc(aiConfig.endpoint)}" placeholder="留空使用默认端点"></label>
            <label class="p8Field">模型名（可选）<input type="text" id="p8AiModel" value="${esc(aiConfig.model)}" placeholder="如 gpt-4o-mini / claude / gemini"></label>
          </div>
          <div class="p8Chips">
            <button type="button" class="p8Chip" data-ai-q="为什么当前工程存在冲突或待核实？">为什么有冲突？</button>
            <button type="button" class="p8Chip" data-ai-q="请汇总当前跨板电源树与功率预算">查看电源预算</button>
            <button type="button" class="p8Chip" data-ai-q="当前识别到哪些接口及缺失项？">查看接口识别</button>
            <button type="button" class="p8Chip" data-ai-q="请生成只读修复预览建议">生成只读修复预览</button>
          </div>
          <label class="p8Field">自然语言查询<textarea id="p8AiQuery" rows="2" placeholder="输入问题，例如：为什么主控改版不能放行？">${esc(aiReply?.query || '为什么当前工程存在冲突或待核实？')}</textarea></label>
          <label class="p8Field">附加外部数据摘录（可选，仅作为不可信数据处理）<textarea id="p8AiExt" rows="2" placeholder="可粘贴外部说明用于验证提示词注入拦截"></textarea></label>
          <div class="p8Inline">
            <button id="p8AiAsk" class="primary">发起只读问答</button>
            <button id="p8AiExport">问答并导出报告</button>
          </div>
        </div>
      </div>
      ${replyHtml}
    `;

    const submitAsk = async doExport => {
      aiConfig = {
        enabled: $('p8AiEnabled').checked,
        adapter: $('p8AiAdapter').value,
        allow_external_upload: $('p8AiUpload').checked,
        model: $('p8AiModel').value.trim(),
        endpoint: $('p8AiEndpoint').value.trim(),
        timeout_s: 10,
      };
      const res = await api('assistant', {
        id: active().id,
        query: $('p8AiQuery').value,
        external_text: $('p8AiExt').value.trim() || undefined,
        enabled: aiConfig.enabled,
        adapter: aiConfig.adapter,
        allow_external_upload: aiConfig.allow_external_upload,
        api_key: $('p8AiKey').value || undefined,
        endpoint: aiConfig.endpoint || undefined,
        model: aiConfig.model || undefined,
        export: doExport,
      });
      aiReply = res.reply;
      if (doExport) aiExport = res;
      renderAssistant();
    };
    $('p8AiAsk').onclick = () => submitAsk(false);
    $('p8AiExport').onclick = () => submitAsk(true);
    $('p8Body').querySelectorAll('[data-ai-q]').forEach(btn => {
      btn.onclick = () => { $('p8AiQuery').value = btn.dataset.aiQ; submitAsk(false); };
    });
  }

  // ==================== P8.6 Safe Engineering Auto-Repair ====================
  async function loadRepairProposals() {
    const wires = active().graph.wires || [];
    const extra = wires.filter((_, i) => repExtraLocked.has(i));
    repData = await api('repair', {
      id: active().id,
      action: 'propose',
      extra_locked: extra.length ? extra : undefined,
    });
    renderRepair();
  }

  function renderRepair() {
    const r = repData;
    const wires = active().graph.wires || [];
    const wireLocksHtml = wires.length ? `<div class="p8Pad"><div class="p8Muted" style="margin-bottom:6px">可选追加锁定配对（用于验证锁定冲突保护，默认电源与地线已自动锁定）：</div>
      <div class="p8Inline">${wires.map((w, i) => `
        <label class="p8Check"><input type="checkbox" data-rep-lock="${i}" ${repExtraLocked.has(i) ? 'checked' : ''}>
          <span class="code">W${String(i + 1).padStart(2, '0')}: ${esc(w[0].join('/'))} ↔ ${esc(w[1].join('/'))}</span></label>
      `).join('')}</div></div>` : '';

    const propRows = (r.proposals || []).map(p => `<div class="p8Proposal">
      <div>
        <div class="p8Inline">
          <span class="code"><strong>${esc(p.id)}</strong></span>
          <span class="p8Badge ${p.status}">${esc(p.status_label)}</span>
          <strong>${esc(p.title)}</strong>
        </div>
        <div class="p8Muted" style="margin-top:4px">${esc(p.reason)}</div>
      </div>
      <div><button type="button" class="${p.can_apply ? 'primary' : ''}" data-rep-prev="${esc(p.id)}">生成变更预览</button></div>
    </div>`).join('') || '<div class="p8Pad p8Muted">当前工程未检出需要自动修复的冲突项。</div>';

    let previewHtml = '';
    if (repPreview) {
      const pv = repPreview;
      const pCls = pv.can_apply ? 'ok' : 'err';
      const diff = pv.diff;
      const invHtml = pv.invalidated_records?.length
        ? `<div class="p8Notice warn"><strong>失效记录显式提示（禁止沿用旧实测通过结论）：</strong>
            <ul class="p8List">${pv.invalidated_records.map(x => `<li><b>[${esc(x.type)}]</b> ${esc(x.detail)}</li>`).join('')}</ul></div>` : '';
      const newRiskHtml = pv.introduces_new_risk
        ? `<div class="p8Notice err"><strong>已拦截：引入新风险</strong> ${esc(pv.new_risks.join('；'))}</div>` : '';
      const diffHtml = diff ? `
        <div class="p8Grid2" style="margin-top:10px">
          <div><b>导线差异</b><ul class="p8List">
            <li>保留 ${diff.wires.kept} 根 · 线材记录 ${diff.wires.wire_specs_before} → ${diff.wires.wire_specs_after}</li>
            ${diff.wires.removed.map(([a, b]) => `<li>移除：<code>${esc(a)} ↔ ${esc(b)}</code></li>`).join('')}
            ${diff.wires.added.map(([a, b]) => `<li>新增：<code>${esc(a)} ↔ ${esc(b)}</code></li>`).join('')}
          </ul></div>
          <div><b>保留项与复查对比</b><ul class="p8List">
            <li>核对锁定：${diff.locks_checked} 对（违反 ${diff.lock_violations.length} 对）</li>
            <li>保留人工声明：${diff.declarations.preserved_count} / ${diff.declarations.before_count}</li>
            <li>已消除错误：${esc(pv.resolved_risks.join('；') || '无')}</li>
            <li>残留错误：${esc(pv.remaining_risks.join('；') || '0 项')}</li>
          </ul></div>
        </div>` : `<p class="p8Muted">${esc(pv.reason)}</p>`;

      previewHtml = `<div class="p8Card" id="p8RepPreviewCard">
        <div class="bar"><b>变更预览与差异清单 · <code>${esc(pv.preview_id)}</code></b>
          <span class="p8Badge ${pv.status}">${esc(pv.status_label)}</span>
        </div>
        <div class="p8Pad">
          <div class="p8Notice ${pCls}"><strong>${esc(pv.title)}</strong><span>${esc(pv.reason)}</span></div>
          ${newRiskHtml}${invHtml}${diffHtml}
          <div class="p8Inline" style="margin-top:12px">
            <button id="p8RepCancel">取消预览（原工程不变）</button>
            <button id="p8RepApply" class="primary" ${pv.can_apply ? '' : 'disabled'}>确认应用到独立副本并复查</button>
          </div>
        </div>
      </div>`;
    }

    const appliedHtml = repApplied ? `<div class="p8Card">
      <div class="bar"><b>修复已应用到独立副本（原文件未改动）</b>
        <div class="barActions">
          ${r.can_undo ? '<button id="p8RepUndo">撤销本次修复并回滚</button>' : ''}
        </div>
      </div>
      <div class="p8Downloads">
        <a target="_blank" rel="noopener" href="${fileUrl(repApplied, 'repaired_system.json')}">下载修复后清单 repaired_system.json</a>
        <a target="_blank" rel="noopener" href="${fileUrl(repApplied, 'boards.json')}">下载配套快照 boards.json</a>
        <a target="_blank" rel="noopener" href="${fileUrl(repApplied, 'repair_report.html')}">打开修复报告 repair_report.html</a>
        <a target="_blank" rel="noopener" href="${fileUrl(repApplied, 'repair_diff.json')}">下载差异清单 repair_diff.json</a>
      </div>
    </div>` : (r.can_undo ? `<div class="p8Card"><div class="bar"><b>当前会话来自 P8.6 自动修复副本</b>
      <div class="barActions"><button id="p8RepUndo">撤销本次修复并回滚</button></div></div></div>` : '');

    $('p8Body').innerHTML = `
      <div class="p8Notice ok"><strong>副本隔离与门禁保护</strong><span>仅在独立副本上执行 建议 → 预览 → 差异 → 确认 → 应用 → 复查 → 撤销；自动拦截取消、过期预览、锁定冲突、无解、新风险与重复应用。</span></div>
      ${appliedHtml}
      <div class="p8Card">
        <div class="bar"><b>自动修复建议清单</b>
          <span class="code p8Muted">指纹: ${esc(r.base_fingerprint.slice(0, 12))}</span>
        </div>
        ${wireLocksHtml}
        <div>${propRows}</div>
      </div>
      ${previewHtml}
    `;

    $('p8Body').querySelectorAll('[data-rep-lock]').forEach(cb => {
      cb.onchange = async () => {
        const idx = +cb.dataset.repLock;
        if (cb.checked) repExtraLocked.add(idx);
        else repExtraLocked.delete(idx);
        repPreview = null;
        await loadRepairProposals();
      };
    });
    $('p8Body').querySelectorAll('[data-rep-prev]').forEach(btn => {
      btn.onclick = async () => {
        const extra = wires.filter((_, i) => repExtraLocked.has(i));
        const res = await api('repair', {
          id: active().id,
          action: 'preview',
          proposal_id: btn.dataset.repPrev,
          extra_locked: extra.length ? extra : undefined,
        });
        repPreview = res.preview;
        renderRepair();
        $('p8RepPreviewCard')?.scrollIntoView({block: 'nearest', behavior: 'smooth'});
      };
    });
    if ($('p8RepCancel')) {
      $('p8RepCancel').onclick = async () => {
        await api('repair', {id: active().id, action: 'cancel', preview_id: repPreview.preview_id});
        repPreview = null;
        renderRepair();
        say('已取消本次修复预览，原工程与当前副本未改动');
      };
    }
    if ($('p8RepApply')) {
      $('p8RepApply').onclick = async () => {
        try {
          const saved = await api('repair', {
            id: active().id,
            action: 'apply',
            preview_id: repPreview.preview_id,
            confirmed: true,
          });
          repApplied = saved;
          resetCopy();
          await onSaved(saved, 'P8 自动修复副本');
          say('已应用修复到独立副本并完成重导入复查');
          renderShell();
          await loadRepairProposals();
        } catch (e) {
          say('修复拦截：' + e.message);
        }
      };
    }
    if ($('p8RepUndo')) {
      $('p8RepUndo').onclick = async () => {
        const undone = await api('repair', {id: active().id, action: 'undo'});
        repApplied = null;
        resetCopy();
        await onUndo(undone);
        say('已撤销 P8.6 修复并恢复至修改前副本');
        renderShell();
        await loadRepairProposals();
      };
    }
  }

  renderShell();
  loadTab();
}
