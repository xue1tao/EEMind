"""Optional harness physical metadata (view orientation, wire specs) and live revision.

Wire color, gauge, length, notes, and connector view direction are assembly records only.
They never change physical pin numbers, electrical connectivity, or review judgements.
"""
from math import isfinite

from .netlist import require_text
from .layout import check_binding, validate_layout
from .mating import validate_mates

VIEW_SIDES = {"front", "rear"}
HARNESS_FIELDS = {"views", "wires", "layouts", "mates", "selection", "ampacity", "routing", "process", "test_records"}
WIRE_SPEC_FIELDS = {"endpoints", "color", "gauge", "length_mm", "note"}
WIRE_ATTR_FIELDS = ("color", "gauge", "length_mm", "note")

# IEC 60757 standard color codes for UI presets and assembly rendering.
COLOR_SWATCHES = {
    "BK": ("黑", "#1f2937"),
    "BN": ("棕", "#7c4a21"),
    "RD": ("红", "#dc2626"),
    "OG": ("橙", "#ea580c"),
    "YE": ("黄", "#eab308"),
    "GN": ("绿", "#16a34a"),
    "BU": ("蓝", "#2563eb"),
    "VT": ("紫", "#7c3aed"),
    "GY": ("灰", "#64748b"),
    "WH": ("白", "#f8fafc"),
    "PK": ("粉", "#ec4899"),
    "TQ": ("青", "#0891b2"),
}


def wire_key(wire):
    a, b = map(tuple, wire)
    return (a, b) if a <= b else (b, a)


def _endpoint(ep, path):
    if (not isinstance(ep, list) or len(ep) != 3
            or not all(isinstance(x, str) and x.strip() for x in ep)):
        raise ValueError(f"{path} 需要三个非空字符串 [板卡实例, 连接器位号, 针号]")
    return list(ep)


def _port_key(name):
    if not isinstance(name, str) or "/" not in name:
        raise ValueError(f"harness.views 键 {name!r} 需要 '板卡实例/连接器位号' 格式")
    board, ref = name.split("/", 1)
    if not board.strip() or not ref.strip() or board != board.strip() or ref != ref.strip():
        raise ValueError(f"harness.views 键 {name!r} 含有空白或空名称")
    return board, ref


def _wire_record(item, index):
    if not isinstance(item, dict):
        raise ValueError(f"harness.wires[{index}] 必须是 JSON 对象")
    extra = set(item) - WIRE_SPEC_FIELDS
    if extra:
        raise ValueError(f"harness.wires[{index}] 含未知字段 {sorted(extra)}")
    pair = item.get("endpoints")
    if not isinstance(pair, list) or len(pair) != 2:
        raise ValueError(f"harness.wires[{index}].endpoints 需要一对端点")
    endpoints = [_endpoint(pair[0], f"harness.wires[{index}].endpoints[0]"),
                 _endpoint(pair[1], f"harness.wires[{index}].endpoints[1]")]
    if endpoints[0][0] == endpoints[1][0]:
        raise ValueError(f"harness.wires[{index}] 端点必须跨板")
    record = {"endpoints": endpoints}
    for field, limit in (("color", 40), ("gauge", 32), ("note", 160)):
        if field in item and item[field] is not None:
            text = require_text(item[field], f"harness.wires[{index}].{field}")
            if len(text) > limit:
                raise ValueError(f"harness.wires[{index}].{field} 长度不能超过 {limit} 个字符")
            record[field] = text
    if "length_mm" in item and item["length_mm"] is not None:
        value = item["length_mm"]
        if type(value) is bool or not (type(value) is int or (type(value) is float and isfinite(value))):
            raise ValueError(f"harness.wires[{index}].length_mm 需要正数（单位 mm）")
        if value < 0.01 or value > 100000:
            raise ValueError(f"harness.wires[{index}].length_mm 需在 [0.01, 100000] 范围内")
        record["length_mm"] = int(value) if type(value) is int else round(value, 2)
    if not any(field in record for field in WIRE_ATTR_FIELDS):
        raise ValueError(f"harness.wires[{index}] 至少需要填写线色、线径、长度或备注中的一项")
    return record


def validate_harness_structure(harness):
    """Validate harness syntax before snapshots are loaded (used by preflight)."""
    if not isinstance(harness, dict):
        raise ValueError("harness 必须是 JSON 对象")
    extra = set(harness) - HARNESS_FIELDS
    if extra:
        raise ValueError(f"harness 含未知字段 {sorted(extra)}，仅允许 {sorted(HARNESS_FIELDS)}")
    mates = validate_mates(harness.get("mates", []), _port_key)
    layouts = harness.get("layouts", {})
    if not isinstance(layouts, dict):
        raise ValueError("harness.layouts 必须是以连接器为键的对象")
    for port, layout in layouts.items():
        _port_key(port)
        validate_layout(layout, port)
    selection = None
    if "selection" in harness and harness["selection"] is not None:
        from .selection import validate_selection
        selection = validate_selection(harness["selection"], _port_key)
    ampacity = None
    if "ampacity" in harness and harness["ampacity"] is not None:
        from .ampacity import validate_ampacity
        ampacity = validate_ampacity(harness["ampacity"])
    routing = None
    if "routing" in harness and harness["routing"] is not None:
        from .routing import validate_routing
        routing = validate_routing(harness["routing"], _port_key)
    process = None
    if "process" in harness and harness["process"] is not None:
        from .drawing import validate_process
        process = validate_process(harness["process"], _port_key)
    test_records = None
    if "test_records" in harness and harness["test_records"] is not None:
        from .testing import validate_test_records
        test_records = validate_test_records(harness["test_records"])
    views = {}
    if "views" in harness:
        raw_views = harness["views"]
        if not isinstance(raw_views, dict):
            raise ValueError("harness.views 必须是 JSON 对象")
        for key, side in raw_views.items():
            _port_key(key)
            if not isinstance(side, str) or side not in VIEW_SIDES:
                raise ValueError(f"harness.views[{key!r}] 仅允许 'front'（插接面）或 'rear'（进线面）")
            views[key] = side
    wires = []
    if "wires" in harness:
        raw_wires = harness["wires"]
        if not isinstance(raw_wires, list):
            raise ValueError("harness.wires 必须是列表")
        seen = set()
        for i, item in enumerate(raw_wires):
            record = _wire_record(item, i)
            wk = wire_key(record["endpoints"])
            if wk in seen:
                raise ValueError(f"harness.wires 存在重复的导线记录 {record['endpoints']}")
            seen.add(wk)
            wires.append(record)
    out = {"views": views, "wires": wires, "layouts": layouts, "mates": mates}
    if selection:
        out["selection"] = selection
    if ampacity:
        out["ampacity"] = ampacity
    if routing:
        out["routing"] = routing
    if process:
        out["process"] = process
    if test_records:
        out["test_records"] = test_records
    return out


def attach_harness(pins, links, harness):
    """Bind validated harness metadata against actual connectors and declared wires."""
    parsed = validate_harness_structure(harness)
    ports = {}
    for p in pins:
        ports.setdefault((p["board"], p["ref"]), []).append(p)
    for port, layout in parsed["layouts"].items():
        check_binding(layout, port, ports.get(_port_key(port)))
    for item in parsed["mates"]:
        for port in item["ports"]:
            if _port_key(port) not in ports:
                raise ValueError(f"harness.mates 引用了未知连接器 {port!r}")
    for port_name in parsed["views"]:
        if _port_key(port_name) not in ports:
            raise ValueError(f"harness.views 引用了未知连接器 {port_name!r}")
    if parsed.get("selection"):
        for port_name in parsed["selection"].get("ports", {}):
            if _port_key(port_name) not in ports:
                raise ValueError(f"harness.selection 引用了未知连接器 {port_name!r}")
    wire_map = {wire_key(w): w for w in links}
    bound = []
    for record in parsed["wires"]:
        wk = wire_key(record["endpoints"])
        if wk not in wire_map:
            raise ValueError(f"harness.wires 引用了未在 wires 中声明的导线 {record['endpoints']}")
        bound.append({**record, "endpoints": [list(wire_map[wk][0]), list(wire_map[wk][1])]})
    result = {"views": dict(sorted(parsed["views"].items())), "wires": bound}
    if parsed["mates"]:
        result["mates"] = parsed["mates"]
    if parsed["layouts"]:
        result["layouts"] = dict(sorted(parsed["layouts"].items()))
    if parsed.get("selection"):
        result["selection"] = parsed["selection"]
    if parsed.get("ampacity"):
        result["ampacity"] = parsed["ampacity"]
    if parsed.get("routing"):
        for port_name in parsed["routing"].get("ports", {}):
            if _port_key(port_name) not in ports:
                raise ValueError(f"harness.routing.ports 引用了未知连接器 {port_name!r}")
        result["routing"] = parsed["routing"]
    if parsed.get("process"):
        for port_name in parsed["process"].get("strip_overrides", {}):
            if _port_key(port_name) not in ports:
                raise ValueError(f"harness.process.strip_overrides 引用了未知连接器 {port_name!r}")
        result["process"] = parsed["process"]
    if parsed.get("test_records"):
        result["test_records"] = parsed["test_records"]
    return result


def clean_harness(harness):
    """Drop empty harness blocks so manifests without metadata stay byte-identical."""
    if not harness:
        return None
    out = {}
    if harness.get("mates"):
        out["mates"] = harness["mates"]
    if harness.get("layouts"):
        out["layouts"] = dict(sorted(harness["layouts"].items()))
    if harness.get("views"):
        out["views"] = dict(sorted(harness["views"].items()))
    if harness.get("wires"):
        out["wires"] = harness["wires"]
    if harness.get("selection"):
        out["selection"] = harness["selection"]
    if harness.get("ampacity"):
        out["ampacity"] = harness["ampacity"]
    if harness.get("routing"):
        out["routing"] = harness["routing"]
    if harness.get("process"):
        out["process"] = harness["process"]
    if harness.get("test_records"):
        out["test_records"] = harness["test_records"]
    return out or None


def _reindex_engineering(parsed, previous, wires):
    """Keep positional overrides only for the same physical endpoint pair."""
    if not previous or previous == wires:
        return
    by_pair = {wire_key(w): f"W{i:02d}" for i, w in enumerate(wires, 1)}
    ids = {f"W{i:02d}": by_pair[wire_key(w)] for i, w in enumerate(previous, 1)
           if wire_key(w) in by_pair}
    for section, key in (("ampacity", "wires"), ("routing", "manual_lengths")):
        config = parsed.get(section, {})
        if key not in config:
            continue
        remapped = {}
        for old, entry in config[key].items():
            if old not in ids:
                continue
            if section == "ampacity" and "return_wire" in entry:
                # Never silently redirect a deleted return path to a new wire.
                entry["return_wire"] = ids.get(entry["return_wire"], "UNRESOLVED")
            remapped[ids[old]] = entry
        if remapped:
            config[key] = remapped
        else:
            config.pop(key)
    records = parsed.get("test_records")
    if records and not records.get("plan_id"):
        records["plan_id"] = "unbound-before-rewire"


def sync_harness(spec, new_wires, mapping=None, *, keep_specs=True):
    """Return a copy of spec with updated wires and harmonized harness metadata."""
    updated = dict(spec, wires=new_wires)
    if "harness" not in spec:
        return updated
    parsed = validate_harness_structure(spec["harness"])
    _reindex_engineering(parsed, spec.get("wires"), new_wires)
    if not keep_specs:
        # Used during solver search or cross-revision reuse trials.
        trimmed = clean_harness({**parsed, "wires": []})
        if trimmed:
            updated["harness"] = trimmed
        else:
            updated.pop("harness", None)
        return updated

    old_by_key = {wire_key(r["endpoints"]): r for r in parsed["wires"]}
    new_map = {wire_key(w): w for w in new_wires}
    carried = {}

    # Preserve specs on unchanged wires first.
    for wk, wire in new_map.items():
        if wk in old_by_key:
            carried[wk] = {**old_by_key[wk], "endpoints": [list(wire[0]), list(wire[1])]}

    # When the solver repins one side of an existing wire, carry the physical wire spec over.
    if mapping:
        for row in mapping:
            if row.get("action") == "move" and row.get("previous"):
                old_wk = wire_key([row["left"], row["previous"]])
                new_wk = wire_key([row["left"], row["right"]])
                if old_wk in old_by_key and new_wk in new_map and new_wk not in carried:
                    wire = new_map[new_wk]
                    carried[new_wk] = {**old_by_key[old_wk], "endpoints": [list(wire[0]), list(wire[1])]}

    ordered = [carried[wire_key(w)] for w in new_wires if wire_key(w) in carried]
    trimmed = clean_harness({**parsed, "wires": ordered})
    if trimmed:
        updated["harness"] = trimmed
    else:
        updated.pop("harness", None)
    return updated


def revise_harness(spec, snapshots, wires, harness=None):
    """Apply explicit wire and assembly-metadata edits to an isolated copy of spec."""
    from .review import review
    from .topology import build

    if not isinstance(wires, list):
        raise ValueError("wires 必须是导线列表")
    cleaned_wires = []
    for i, wire in enumerate(wires):
        if not isinstance(wire, list) or len(wire) != 2:
            raise ValueError(f"wires[{i}] 需要一对端点")
        cleaned_wires.append([_endpoint(wire[0], f"wires[{i}][0]"),
                              _endpoint(wire[1], f"wires[{i}][1]")])

    draft = dict(spec, wires=cleaned_wires)
    if harness is None:
        draft.pop("harness", None)
    else:
        parsed = validate_harness_structure(harness)
        _reindex_engineering(parsed, spec.get("wires"), cleaned_wires)
        trimmed = clean_harness(parsed)
        if trimmed:
            draft["harness"] = trimmed
        else:
            draft.pop("harness", None)

    graph = build(draft, snapshots)
    if "harness" in graph:
        trimmed = clean_harness(graph["harness"])
        if trimmed:
            draft["harness"] = trimmed
        else:
            draft.pop("harness", None)
    graph["review"] = review(graph)
    return draft, graph
