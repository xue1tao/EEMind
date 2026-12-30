// Keep original JSON text intact, including duplicate keys for the Python parser.
const $ = id => document.getElementById(id);

export function openImport({api,dialog,close,readFile,select,example}) {
  let sample=null, revision=0, timer, pending=Promise.resolve();
  dialog('导入工程',`<div id="importPane">
    <div class="importFiles">
      <button id="openReplay">打开复现文件 · 离线重算</button>
      <label>系统清单 · JSON<input type="file" accept=".json" id="system"></label>
      <div class="draftTools">
        <button id="editDraft">编辑或粘贴清单</button>
        <button id="useSample">载入示例副本</button>
        <button id="useLayout">双排缺针示例</button>
        <button id="usePCB">PCB 实采示例</button>
        <button id="useMating">防误插示例</button>
        <button id="useP7E2E">P7 全流程示例</button>
        <button id="useP8E2E">P8 全流程示例</button>
        <button id="useP8Normal">P8 正常案例</button>
        <button id="useP8Conflict">P8 冲突案例</button>
        <button id="useP8Incomplete">P8 缺资料案例</button>
      </div>
      <label>数据来源<select id="mode"><option value="offline">离线网表快照</option><option value="eda">嘉立创客户端</option></select></label>
      <label id="snapField">网表快照 · boards.json<input type="file" accept=".json" id="snap">
        <small id="builtIn" hidden>已配套内置网表快照，可另选文件替换。</small></label>
      <label>求解约束 · 可选<input type="file" accept=".json" id="config"></label>
      <small>文件只在本机处理。编辑副本不会改写源文件。</small>
    </div>
    <div id="draftPane" hidden>
      <div class="draftTools"><b>清单副本</b><button id="saveDraft">下载 JSON</button></div>
      <textarea id="draft" aria-label="系统清单编辑器" spellcheck="false" wrap="off"
        placeholder="在此粘贴系统清单，或载入示例副本"></textarea>
      <small>可直接修改 JSON。导入时核对快照，电气冲突在审查表中显示。</small>
    </div>
  </div><div id="draftStatus" role="status" hidden></div>`,'导入并审查',async()=>{
    clearTimeout(timer);
    const version=revision;
    await pending;
    if(!live() || version!==revision)return;
    status.hidden=true;
    const data=await inputs(true);
    let check;
    try{check=await api('preflight',data);}
    catch(e){
      if(!live() || version!==revision)return;
      locate(e.message);
      throw e;
    }
    if(!live() || version!==revision) return;
    const item={custom:true,...data,name:filename(),tag:'我的工程',projects:check.projects};
    close();
    select(item,data.source);
  });

  const pane=$('importPane'), draft=$('draft'), status=$('draftStatus');
  const live=()=>pane.isConnected && $('modal').open;
  const filename=()=>($('system').files[0]?.name||sample?.name||'自定义清单').replace(/\.json$/i,'');
  function show(text,error=false){
    $('formError').hidden=true;
    status.hidden=false;
    status.textContent=text;
    status.classList.toggle('invalid',error);
  }
  function locate(message){
    if($('draftPane').hidden)return;
    const field=message.match(/字段 '([^']+)' 拼写有误/)?.[1];
    if(!field)return;
    const token=JSON.stringify(field);
    const pos=draft.value.indexOf(token);
    if(pos<0)return;
    draft.focus();
    draft.setSelectionRange(pos+1,pos+token.length-1);
    const line=draft.value.slice(0,pos).split('\n').length-1;
    draft.scrollTop=Math.max(0,line*parseFloat(getComputedStyle(draft).lineHeight)-draft.clientHeight/2);
  }
  async function inputs(full){
    const system=$('draftPane').hidden?await readFile('system'):draft.value;
    if(!system.trim())throw new Error('请先填写系统清单。');
    const source=$('mode').value;
    const result={system,source};
    const cfg=await readFile('config',false);
    if(cfg!==null)result.constraints=cfg;
    if(full && source==='offline'){
      const snap=await readFile('snap',false)??sample?.snapshots;
      if(!snap)throw new Error('请选择与清单对应的网表快照 boards.json。');
      result.snapshots=snap;
    }
    return result;
  }
  function queueCheck(){
    clearTimeout(timer);
    const version=++revision;
    $('formError').hidden=true;
    $('useSample').hidden=!!(draft.value || $('system').files.length || $('snap').files.length);
    $('useLayout').hidden=$('useSample').hidden || !!$('config').files.length;
    $('usePCB').hidden=$('useLayout').hidden;
    $('useMating').hidden=$('useLayout').hidden;
    $('useP7E2E').hidden=$('useLayout').hidden;
    $('useP8E2E').hidden=$('useLayout').hidden;
    $('useP8Normal').hidden=$('useLayout').hidden;
    $('useP8Conflict').hidden=$('useLayout').hidden;
    $('useP8Incomplete').hidden=$('useLayout').hidden;
    if(!draft.value && !$('system').files.length){status.hidden=true;return;}
    show('正在检查清单结构…');
    timer=setTimeout(()=>{
      pending=pending.then(async()=>{
        if(!live() || revision!==version)return;
        try{
          const data=await inputs(!!$('config').files.length && !!($('snap').files.length || sample?.snapshots));
          const info=await api('preflight',data);
          if(live() && revision===version)
            show(`结构有效　${info.projects.length} 块板 · ${info.wires} 根导线 · ${info.declarations} 条端子声明 · ${info.devices} 个 I²C 设备${!data.constraints?'':!JSON.parse(data.constraints).replay?' · 旧版或手写约束，未绑定来源':data.snapshots?' · 清单和网表摘要一致':' · 网表待核对'}`);
        }catch(e){if(live() && revision===version)show(e.message,true);}
      });
    },300);
  }
  function edit(text){
    $('draftPane').hidden=false;
    $('editDraft').hidden=true;
    draft.value=text;
    draft.focus();
    queueCheck();
  }
  $('openReplay').onclick=()=>{
    clearTimeout(timer);
    ++revision;
    dialog('打开复现文件',`<p>选择工作台导出的 eemind-replay.json。只使用文件内的原清单和快照，不连接嘉立创客户端。</p>
      <label>复现文件<input type="file" accept=".json" id="replayFile"></label>
      <p>导入后点击「求解线束」，对照本次结果与导出时的结果。</p>`,'校验并导入',async()=>{
      const field=$('replayFile'), file=field.files[0];
      const data=await api('replay',{file:await readFile('replayFile')});
      if(!field.isConnected || !$('modal').open || file!==field.files[0])return;
      close();
      select({...data,custom:true,source:'offline',name:file.name.replace(/\.json$/i,''),tag:'离线复现'},'offline');
    });
  };
  $('editDraft').onclick=async()=>{
    try{
      const text=await readFile('system',false);
      if(live())edit(text??'');
    }catch(e){show(e.message,true);}
  };
  $('useSample').onclick=()=>loadExample(example);
  $('useLayout').onclick=()=>loadExample('debug-layout');
  $('usePCB').onclick=()=>loadExample('pcb-layout');
  $('useMating').onclick=()=>loadExample('mating-layout');
  $('useP7E2E').onclick=()=>loadExample('p7-e2e-harness');
  $('useP8E2E').onclick=()=>loadExample('p8-e2e-workbench');
  $('useP8Normal').onclick=()=>loadExample('p8-normal');
  $('useP8Conflict').onclick=()=>loadExample('p8-conflict');
  $('useP8Incomplete').onclick=()=>loadExample('p8-incomplete');
  async function loadExample(id){
    const version=++revision;
    try{
      const data=await api('template',{case:id});
      if(!live() || version!==revision)return;
      const titles={'debug-layout':'双排调试口 · 缺针示例','pcb-layout':'PCB 实采 · 模拟线束',
        'mating-layout':'防误插 · 镜像错位示例','p7-e2e-harness':'P7 全流程 · 三板线束示例',
        'p8-e2e-workbench':'P8 全流程 · 智能审查与修复示例','p8-normal':'P8 正常路径示例',
        'p8-conflict':'P8 冲突拦截示例','p8-incomplete':'P8 缺资料待确认示例'};
      sample={...data,name:titles[id] || id+'-副本'};
      $('builtIn').hidden=false;
      $('mode').value='offline';
      $('snapField').hidden=false;
      edit(sample.system);
    }catch(e){show(e.message,true);}
  }
  $('system').onchange=async()=>{
    clearTimeout(timer);
    const version=++revision;
    sample=null;
    $('builtIn').hidden=true;
    if($('draftPane').hidden){queueCheck();return;}
    const file=$('system').files[0];
    if(!file){queueCheck();return;}
    try{
      const text=await readFile('system');
      if(live() && version===revision)edit(text);
    }catch(e){
      if(live() && version===revision){
        $('system').value='';
        show(e.message+' 已保留原清单内容。',true);
      }
    }
  };
  $('mode').onchange=()=>{$('snapField').hidden=$('mode').value==='eda';queueCheck();};
  $('snap').onchange=$('config').onchange=draft.oninput=queueCheck;
  $('saveDraft').onclick=async()=>{
    const version=revision, text=draft.value;
    clearTimeout(timer);
    try{
      await pending;
      await api('preflight',{system:text});
      if(!live() || revision!==version)return;
      const link=document.createElement('a');
      link.href=URL.createObjectURL(new Blob([text],{type:'application/json'}));
      link.download=filename()+'.json';
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),2000);
      show('已下载清单副本。快照和约束需单独保留。');
    }catch(e){if(live() && revision===version){show(e.message,true);locate(e.message);}}
  };
}
