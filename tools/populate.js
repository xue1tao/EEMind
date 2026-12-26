// Populate only the project created by this run.
const {id,name,mapping} = __CLI__.args;
const d = eda.dmt_Project;
const deadline = Date.now() + 30000;
let project, sch;
while (Date.now() < deadline) {
  if (await d.getReadyState() === "ready" && await d.waitForReady(undefined, 5000)) {
    project = await d.getCurrentProjectInfo();
    [sch] = await eda.dmt_Schematic.getAllSchematicsInfo();
    if (sch?.page?.length) break;
  }
  await new Promise(resolve => setTimeout(resolve, 200));
}
if (!sch?.page?.length) throw Error("Default schematic not ready");
const projectId = project.uuid;
if (!eda.sys_Environment.isHalfOfflineMode() || !projectId || projectId !== id || project.friendlyName !== name)
  throw Error("Unexpected project");
const page = sch.page[0];
const doc = {projectId,schematicName:sch.name,pageName:page.name};
const ui = eda.dmt_EditorControl;
const tab = await ui.openDocument(page.uuid);
if (!tab || !await ui.waitForDocumentReady(tab, 30000)) throw Error("Tab not ready");
function must(r) {
  if (r?.ok !== true) throw Error(JSON.stringify(r));
  return r.value;
}
try {
  must(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000}));
  if ((await eda.sch_PrimitiveComponent.getAll("part",false)).length)
    throw Error("Expected empty page");
  const parts = eda.sch_SourcePrimitiveComponent;
  const selected = (await eda.lib_Device.search("C124378",undefined,undefined,2,10,1))
    .find(p => p.supplierId === "C124378" && p.name === "B-2100S04P-A110");
  if (!selected) throw Error("Missing C124378");
  const shape = await eda.lib_Symbol.getGeometry(selected.symbol.uuid,selected.symbol.libraryUuid);
  if (shape.pins.length !== 4 || shape.pins.some(p => p.side !== "left") ||
      shape.fullBBox.maxX - shape.fullBBox.minX > 100) throw Error("Unexpected symbol");
  for (const designator of ["J1","J2"]) {
    const old = await parts.get({...doc,designator});
    if (old.ok || old.error?.code !== "PRIMITIVE_NOT_FOUND") throw Error("Check existing " + designator);
  }
  const ends = [];
  for (const [designator,x,mirror] of [["J1",430,true],["J2",730,false]]) {
    const {primitiveId} = must(await parts.add({...doc,designator,x,y:425,mirror,
      libraryUuid:selected.libraryUuid,name:selected.name}));
    const pins = must(await eda.sch_SourcePin.getGeometry({...doc,primitiveId}));
    ends.push(pins);
  }
  const wires=[];
  for (const [pin,net] of Object.entries(mapping)) {
    const [a,b]=ends.map(pins=>pins.find(p=>p.pinNumber===pin));
    if (!a||!b||a.side!=="right"||b.side!=="left"||a.y!==b.y||a.x>=b.x)
      throw Error("Check geometry for pin "+pin);
    wires.push({net,line:[a.x,a.y,b.x,b.y]});
  }
  const written=[];
  for (const wire of wires) {
    const w=must(await eda.sch_SourcePrimitiveWire.add({...doc,...wire}));
    if (w.net!==wire.net) throw Error("Unexpected net "+JSON.stringify(w));
    written.push(w);
  }
  const persisted=must(await eda.sch_SourceDocument.waitForPersistReady({projectId}));
  must(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000}));
  const drc=await eda.sch_Drc.check(true,false,true);
  return {written,persisted,drc};
} finally {
  must(await eda.sch_SourceDocument.waitForPersistReady({projectId}));
}
