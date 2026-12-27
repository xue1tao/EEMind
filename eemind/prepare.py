"""Prepare editable inputs from board captures without inventing a harness."""
from collections import defaultdict
from datetime import datetime

from .contracts import read_json
from .paths import output_root
from .solution import _json, write_csv
from .topology import build, projects


def _pair(value, label):
    key, sep, item = value.partition("=")
    if not sep or not key.strip() or not item.strip() or key != key.strip() or item != item.strip():
        raise ValueError(f"Expected {label}, got {value!r}")
    return key, item


def draft(projects_arg, connectors):
    boards = []
    for value in projects_arg:
        key, name = _pair(value, "ID=PROJECT")
        boards.append({"id": key, "project": name})
    spec = {"boards": boards, "wires": []}
    projects(spec)
    index = {b["id"]: b for b in boards}
    for value in connectors:
        key, ref = _pair(value, "ID=REF")
        if key not in index:
            raise ValueError(f"Unknown board ID {key} in --connector")
        index[key].setdefault("connectors", []).append(ref)
    projects(spec)
    return spec


def _compact_snapshot(snapshot, record, selected):
    # Re-key parts so editor IDs, extra properties and DRC details stay local.
    parts = {}
    for item in snapshot["netlist"]["components"].values():
        props = item["props"]
        ref = props["Designator"]
        if ref not in selected:
            continue
        keep = {"Designator": ref}
        for field in ("FootprintName", "Supplier Part"):
            if field in props:
                value = props[field]
                if value is not None and not isinstance(value, str):
                    raise ValueError(f"Invalid {field} for {ref}")
                keep[field] = value
        parts[ref] = {"props": keep, "pinInfoMap": {
            slot: {field: pin[field] for field in ("number", "name", "net")}
            for slot, pin in item["pinInfoMap"].items()}}
    out = {"name": record["project"], "schematic": record["schematic"],
           "pages": record["pages"], "drc_count": record["drc_count"],
           "netlist": {"version": "2.0.0", "components": parts}}
    if snapshot.get("pageRefs") is not None:
        out["pageRefs"] = {page: [r for r in refs if r in selected]
                           for page, refs in snapshot["pageRefs"].items()}
    return out


def _inventory(graph):
    rows = [["板卡 ID", "工程", "原理图", "图页", "位号", "针号", "针名", "网络",
             "物料号", "封装", "选择依据", "DRC 条数"]]
    boards = {b["id"]: b for b in graph["boards"]}
    for pin in graph["pins"]:
        board = boards[pin["board"]]
        source = "手动指定" if board["selection"] == "manual" else "自动候选，需核实"
        rows.append([board["id"], board["project"], board["schematic"], pin["page"] or "",
                     pin["ref"], pin["number"], pin["name"], pin["net"] or "",
                     pin["supplier_part"] or "", pin["footprint"] or "", source,
                     str(board["drc_count"]) if board["drc_count"] is not None else "未知"])
    return rows


def export_draft(spec, snapshots):
    # Validate complete captures first. Filtering must never hide a missing page.
    original = build(spec, snapshots)
    selected = defaultdict(set)
    for board in original["boards"]:
        selected[board["project"]].update(board["selected"])
    compact = {}
    for board in original["boards"]:
        name = board["project"]
        if name not in compact:
            compact[name] = _compact_snapshot(snapshots[name], board, selected[name])

    folder = output_root() / datetime.now().strftime("prepare-%Y%m%d-%H%M%S-%f")
    folder.mkdir(parents=True)
    system = _json(folder / "system.json", spec)
    boards = _json(folder / "boards.json", compact)
    replay = build(read_json(system), read_json(boards))
    if replay["pins"] != original["pins"] or replay["groups"] != original["groups"]:
        raise OSError("Connector replay differs from capture")
    write_csv(folder / "connectors.csv", _inventory(replay))
    return folder, replay
