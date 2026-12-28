// Read-only. Only address the project already opened by our own isolated session.
const {name, refs, footprints} = __CLI__.args;
const d = eda.dmt_Project, ui = eda.dmt_EditorControl;
if (!eda.sys_Environment.isClient() || !eda.sys_Environment.isHalfOfflineMode())
  throw Error("Unexpected environment");
if (!await d.waitForReady(undefined,20000)) throw Error("Project tree unavailable");
const project = await d.getCurrentProjectInfo();
if (!project?.uuid || project.friendlyName !== name) throw Error("Wrong project");
if (!Array.isArray(refs) || refs.length > 20) throw Error("Invalid connector batch");
const wanted = new Set(refs), matches = new Map(), library = new Map();
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
if (!Array.isArray(pcbs)) throw Error("Missing PCB list");
for (const pcb of pcbs) {
  const tab = await ui.openDocument(pcb.uuid);
  if (!tab || !await ui.waitForDocumentReady(tab,20000)) throw Error("PCB not ready");
  if (!await ui.activateDocument(tab)) throw Error("Cannot activate target PCB");
  const parts = await eda.pcb_PrimitiveComponent.getAll();
  if (!Array.isArray(parts)) throw Error("Missing PCB components");
  for (const part of parts) {
    const ref = part.getState_Designator();
    if (!wanted.has(ref)) continue;
    if (matches.has(ref)) {
      matches.set(ref,{source:'unavailable',reason:'ambiguous_component'});
      continue;
    }
    const id = part.getState_PrimitiveId(), layer = part.getState_Layer();
    const fp = part.getState_Footprint();
    const pins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id);
    if (!Array.isArray(pins) || pins.some(p=>p.getState_ParentComponentPrimitiveId()!==id))
      throw Error("Invalid pad association");
    matches.set(ref,{source:'pcb', pcb:pcb.name, side:layer===1?'top':layer===2?'bottom':'unknown',
      rotation_deg:part.getState_Rotation(), footprint:fp?.name, supplier_part:part.getState_SupplierId(),
      pads:pins.map(p=>({number:p.getState_PadNumber(),x_mil:p.getState_X(),y_mil:p.getState_Y()}))});
  }
}
const result = Object.create(null);
for (const ref of refs) {
  if (matches.has(ref)) {
    result[ref] = matches.get(ref);
    continue;
  }
  const fp = footprints[ref];
  if (fp?.uuid && !library.has(fp.uuid))
    library.set(fp.uuid,await eda.lib_Footprint.getGeometry(fp.uuid,'project'));
  const geom = fp?.uuid && library.get(fp.uuid);
  if (!geom || geom.uuid!==fp.uuid || !Array.isArray(geom.pads)) {
    result[ref] = {source:'unavailable',reason:'missing_geometry'};
    continue;
  }
  result[ref] = {source:'library',footprint:fp.name,
    pads:geom.pads.map(p=>({number:p.padNumber,x_mil:p.x,y_mil:p.y}))};
}
return {name,pcbCount:pcbs.length,geometry:result};
