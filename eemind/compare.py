"""Compare declared systems by stable board/ref/pin IDs, independent of group numbers."""
from .harness import sync_harness
from .topology import build
from .review import review
from .solver import solve


def _pins(graph):
    result = {}
    for pin in graph["pins"]:
        data = {k: pin[k] for k in ("net", "name", "page", "supplier_part", "footprint")}
        data["declaration"] = {k: v for k, v in pin.get("declaration", {}).items() if k != "source"}
        result[(pin["board"], pin["ref"], pin["number"])] = data
    return result


def _devices(graph):
    return {(d["board"], d["id"]): {k: v for k, v in d.items() if k not in ("board", "id", "source")}
            for d in graph.get("i2c_devices", [])}


def _boards(graph):
    return {(b["id"],): {k: b[k] for k in ("project", "schematic", "pages", "selected", "drc_count")}
            for b in graph["boards"]}


def _changes(a, b):
    for key in sorted(a.keys() | b.keys()):
        if a.get(key) == b.get(key):
            continue
        old, new = a.get(key), b.get(key)
        kind = "added" if old is None else "removed" if new is None else "modified"
        fields = []
        if kind == "modified":
            fields = [k for k in dict.fromkeys([*old, *new])
                      if k not in old or k not in new or old[k] != new[k]]
        yield dict(key=list(key), kind=kind, fields=fields, before=old, after=new)


def _wire_set(graph):
    return {tuple(sorted((tuple(a), tuple(b)))) for a, b in graph["wires"]}


def _summarize(graph):
    rows = review(graph)
    errors = sum(r["status"] == "error" for r in rows)
    unknown = sum(r["status"] == "unknown" for r in rows)
    issues = []
    for row in rows:
        groups = row["groups"] if "groups" in row else [row["group"]]
        for f in row["findings"]:
            if f["level"] != "info":
                issues.append(dict(f, endpoints=sorted(row["endpoints"]), groups=groups))
    state = "error" if errors else "unknown" if unknown or not graph["wires"] else "no_conflict"
    return dict(status=state, errors=errors, unknown=unknown, checks=len(rows),
                issues=issues, wire_count=len(graph["wires"]),
                boards=[{"id": b["id"], "project": b["project"]} for b in graph["boards"]])


def _key(issue):
    return issue["level"], issue["code"], tuple(map(tuple, issue["endpoints"]))


def _delta(before, after):
    # Do not equate a changed group index or new diagnostic wording with a new fault.
    a, b = {_key(i): i for i in before["issues"]}, {_key(i): i for i in after["issues"]}
    return {"introduced": [b[k] for k in sorted(b.keys() - a.keys())],
            "absent": [a[k] for k in sorted(a.keys() - b.keys())],
            "persistent": [b[k] for k in sorted(a.keys() & b.keys())]}


def _impact(graph, summary, changed):
    groups = {tuple(ep): i for i, group in enumerate(graph["groups"], 1) for ep in group}
    touched = {groups[e] for e in changed if e in groups}
    codes = {}
    for issue in summary["issues"]:
        for gid in issue["groups"]:
            codes.setdefault(gid, set()).add(issue["code"])
    return {ep: (gid in touched, codes.get(gid, set())) for ep, gid in groups.items()}


def power_locks(graph):
    """Default constraint for the CLI and interactive harness views."""
    power = {(p["board"], p["ref"], p["number"]) for p in graph["pins"]
             if p.get("declaration", {}).get("protocol") == "POWER"}
    return [wire for wire in graph["wires"] if any(tuple(ep) in power for ep in wire)]


def _auto_scope(graph):
    # A single pair of connectors is unambiguous. Never choose one branch of a tree.
    wires = graph["wires"]
    if not wires or len(wires) > 64:
        return None
    first = wires[0][0][:2]
    pairs = [(a, b) if a[:2] == first else (b, a) for a, b in wires]
    if any(a[:2] != first or b[:2] != pairs[0][1][:2] for a, b in pairs):
        return None
    locked = [[a, b] if a[:2] == first else [b, a] for a, b in power_locks(graph)]
    return {"left": [a for a, _ in pairs], "right": [b for _, b in pairs], "locked": locked}


def _plan(spec, snapshots, graph, current, constraints):
    if current["status"] == "no_conflict" and constraints is None:
        return dict(status="unchanged", reason="当前接线在已执行的规则内未见冲突，无需自动改线。")
    if constraints is None:
        constraints = _auto_scope(graph)
        if not constraints:
            return dict(status="unknown", reason="请指定单对连接器的求解范围和锁定端子。")
    result = solve(spec, snapshots, constraints)
    if result["status"] == "solved":
        check = _summarize(build(sync_harness(spec, result["wires"], result["mapping"]), snapshots))
        if check["status"] != "no_conflict":
            raise RuntimeError("ECO proposal failed final review")
        result["verified"] = check
    return result


def compare(baseline, old_snapshots, target, snapshots, constraints=None):
    """Each revision must be valid on its own. Replay the original harness separately."""
    if constraints is not None and not isinstance(constraints, dict):
        raise ValueError("Expected constraints JSON object")
    old, new = build(baseline, old_snapshots), build(target, snapshots)
    a, b = _pins(old), _pins(new)
    pins = list(_changes(a, b))
    devices = list(_changes(_devices(old), _devices(new)))
    changed = {tuple(p["key"]) for p in pins}
    for device in devices:
        for record in (device["before"], device["after"]):
            if record:
                changed.update(tuple(record[k]) for k in ("sda", "scl"))
    original, current = _summarize(old), _summarize(new)
    previous, actual = _wire_set(old), _wire_set(new)
    missing = sorted({ep for wire in previous for ep in wire if ep not in b})
    if missing:
        replay = dict(status="missing", missing=[list(ep) for ep in missing],
                      reason="新版范围中缺少旧线束端子，无法完整复验，未推断同名替代端子。")
        reuse_net = {}
    else:
        trial = build(sync_harness(target, old["wires"], keep_specs=False), snapshots)
        replay = _summarize(trial)
        replay["delta"] = _delta(original, replay)
        reuse_net = _impact(trial, replay, changed)
    old_net = _impact(old, original, changed)
    new_net = _impact(new, current, changed)
    affected = []
    for wire in sorted(previous):
        before_touch, before_codes = old_net[wire[0]]
        reuse_touch, reuse_codes = reuse_net.get(wire[0], (False, set()))
        now_touch = any(new_net.get(ep, (False, None))[0] for ep in wire)
        reasons = []
        if any(ep not in b for ep in wire):
            reasons.append("missing")
        if wire not in actual:
            reasons.append("disconnected")
        if any(ep in changed for ep in wire):
            reasons.append("terminal")
        elif before_touch or reuse_touch or now_touch:
            reasons.append("network")
        if not missing and before_codes != reuse_codes:
            reasons.append("review")
        if reasons:
            affected.append(dict(wire=list(map(list, wire)), reasons=reasons,
                                 before_codes=sorted(before_codes), reuse_codes=None if missing else sorted(reuse_codes)))
    return dict(schema=1, baseline=original, reuse=replay, target=current,
                boards=list(_changes(_boards(old), _boards(new))), pins=pins, devices=devices,
                wires={"affected": affected, "removed": [list(map(list, w)) for w in sorted(previous-actual)],
                       "added": [list(map(list, w)) for w in sorted(actual-previous)]},
                delta=_delta(original, current),
                plan=_plan(target, snapshots, new, current, constraints))
