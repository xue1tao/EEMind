// One schematic per board instance. Read all of its pages before exporting.
const d = eda.dmt_Project;
const ui = eda.dmt_EditorControl;
const end = Date.now() + 20000;
if (!eda.sys_Environment.isClient() || !eda.sys_Environment.isHalfOfflineMode())
  throw Error("Unexpected environment");
while (true) {
  const state = await d.getReadyState();
  if (state === "ready") break;
  if (state === "failed" || Date.now() >= end) throw Error("Project state " + state);
  await new Promise(resolve => setTimeout(resolve, 150));
}
if (!await d.waitForReady(undefined, 20000)) throw Error("Project tree unavailable");
const project = await d.getCurrentProjectInfo();
if (!project?.uuid || project.friendlyName !== __CLI__.args.name) throw Error("Wrong project");
const sheets = await eda.dmt_Schematic.getAllSchematicsInfo();
if (sheets.length !== 1 || !sheets[0].page?.length)
  throw Error("Expected one schematic with at least one page");
const sheet = sheets[0];
for (const page of sheet.page) {
  const tab = await ui.openDocument(page.uuid);
  if (!tab || !await ui.waitForDocumentReady(tab, 20000)) throw Error("Page unavailable " + page.name);
}
const ready = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000});
if (ready?.ok !== true) throw Error("Topology not ready");
const netlist = JSON.parse(await eda.sch_Netlist.getNetlist("JLCEDA"));
if (netlist.projectId !== project.uuid || !netlist.components) throw Error("Netlist mismatch");
const drc = await eda.sch_Drc.check(true, false, true);
if (!Array.isArray(drc)) throw Error("Missing DRC");
return {name:project.friendlyName, schematic:sheet.name, pages:sheet.page.map(p=>p.name), netlist, drc};
