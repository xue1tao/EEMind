// Async body for lceda-pro invoke. No schematic mutations.
const d = eda.dmt_Project;
const ui = eda.dmt_EditorControl;
function checked(result) {
  if (result?.ok !== true) throw Error(JSON.stringify(result));
  return result.value;
}
if (!eda.sys_Environment.isClient() || !eda.sys_Environment.isHalfOfflineMode())
  throw Error("Expected desktop half-offline session");
// A CLI window can be alive before a project is attached to it.
const deadline = Date.now() + 15000;
while (true) {
  const state = await d.getReadyState();
  if (state === "ready") break;
  if (state === "failed" || Date.now() > deadline)
    throw Error("Project state: " + state + " / " + await d.getReadyState(__CLI__.args.path));
  await new Promise(resolve => setTimeout(resolve, 150));
}
if (!await d.waitForReady(undefined, 20000)) throw Error("Project tree not ready");
const project = await d.getCurrentProjectInfo();
if (project?.friendlyName !== "EEMind-Main") throw Error("Wrong project");
const sheets = await eda.dmt_Schematic.getAllSchematicsInfo();
const sch = sheets.find(s => s.name === "Schematic1");
const page = sch?.page.find(p => p.name === "P1");
if (!page) throw Error("No Schematic1/P1");
const tab = await ui.openDocument(page.uuid);
if (!tab || !await ui.waitForDocumentReady(tab, 30000)) throw Error("Tab not ready");
const doc = {projectId: project.uuid, schematicName: sch.name, pageName: page.name};
checked(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000}));
const netlist = JSON.parse(await eda.sch_Netlist.getNetlist("JLCEDA"));
if (!netlist.projectId || netlist.projectId !== project.uuid) throw Error("Wrong netlist");
const source = {};
for (const designator of ["J1","J2"]) {
  const part = checked(await eda.sch_SourcePrimitiveComponent.get({...doc, designator}));
  if (part.designator !== designator) throw Error("Unexpected component");
  const pins = checked(await eda.sch_SourcePin.getGeometry({...doc, primitiveId:part.primitiveId}));
  source[designator] = {mirror:part.mirror, pins};
}
const drc = await eda.sch_Drc.check(true, false, true);
if (!Array.isArray(drc)) throw Error("Invalid DRC response");
return {source, netlist, drc, doc};
