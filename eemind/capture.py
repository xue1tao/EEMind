"""Capture unique projects sequentially. Never reuse a user's open session."""
from pathlib import Path

from .bridge import Bridge, locate_project
from .topology import detect


def connector_options(spec):
    """Also request non-standard designators explicitly selected in a manifest."""
    extra = {}
    for board in spec["boards"]:
        if board.get("connectors"):
            extra.setdefault(board["project"], set()).update(board["connectors"])
    return {"connectors": extra} if extra else {}


def capture(config, names, *, phase=2, connectors=None):
    targets = {name: locate_project(config, name) for name in dict.fromkeys(names)}
    if not targets:
        raise ValueError("No boards requested")
    bridge = Bridge(next(iter(targets.values()))[0], phase=phase)
    print("采集不保存设计。客户端打开工程时可能更新 .eprj3 文件。")
    bridge.probe()
    results = {}
    for name, (_, project) in targets.items():
        with bridge.isolated(project) as sid:
            result = bridge.invoke(sid, Path(__file__).with_name("read_board.js"), name=name)
            if result.get("name") != name or not result.get("pages"):
                raise RuntimeError(f"Unexpected response for {name}")
            footprints = result.pop("footprints", {})
            refs = sorted(set(detect(result["netlist"])) | set((connectors or {}).get(name, [])))
            for start in range(0, len(refs), 20):
                batch = refs[start:start + 20]
                data = bridge.invoke(sid, Path(__file__).with_name("read_geometry.js"), name=name,
                                     refs=batch, footprints={r: footprints[r] for r in batch if r in footprints})
                if data.get("name") != name or set(data.get("geometry", {})) != set(batch):
                    raise RuntimeError(f"Unexpected pad geometry response for {name}")
                result.setdefault("geometry", {}).update(data["geometry"])
                print(name, "PCB documents", data["pcbCount"], "connectors", len(batch))
            results[name] = result
        print(name, "pages", len(result["pages"]), "DRC issues", len(result["drc"]))
    return results, bridge.run
