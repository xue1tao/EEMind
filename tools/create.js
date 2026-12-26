// Operate only on a new, empty half-offline window.
const {name, root} = __CLI__.args;
const d = eda.dmt_Project;
if (!eda.sys_Environment.isHalfOfflineMode()) throw Error("Wrong mode");
const paths = await eda.sys_FileSystem.getProjectsPaths();
if (paths[0].replaceAll("\\","/").toLowerCase() !== root.toLowerCase())
  throw Error("Unexpected project root");
const id = await d.createProject(name, name, undefined, undefined, undefined, undefined, "eprj3");
if (!id) throw Error("Creation failed");
return {id, name};
