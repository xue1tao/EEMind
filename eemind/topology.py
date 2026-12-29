"""Electrical graph. Board-local nets never join by name across instances."""
from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict
import re

from .netlist import pins_for, require_text
from .interfaces import annotate
from .contracts import attach, attach_i2c_devices
from .harness import attach_harness, validate_harness_structure
from .pad_geometry import recognize_board

def _normalize_manifest_key(key):
    return re.sub(r"[\s_-]+", "", key.replace("²", "2").lower())


def _reserved_keys(*fields):
    # Generate a finite set of common spelling mistakes, not arbitrary fuzzy matches.
    keys = {}
    for field in fields:
        normal = _normalize_manifest_key(field)
        for word in (normal, normal.removesuffix("s")):
            keys[word] = field
            for i in range(len(word) - 1):
                keys[word[:i] + word[i:i + 2][::-1] + word[i + 2:]] = field
    return keys


_MANIFEST = _reserved_keys("boards", "wires", "declarations", "i2c_devices", "harness", "datasheets", "power_tree")
_BOARD = _reserved_keys("connectors")


def _check_keys(obj, reserved, path):
    for key in obj:
        if isinstance(key, str):
            expected = reserved.get(_normalize_manifest_key(key))
            if expected and key != expected:
                hint = "请合并内容并只保留" if expected in obj else "请改为"
                raise ValueError(f"{path} 字段 {key!r} 拼写有误，{hint} {expected!r}")


def validate_manifest(spec):
    if not isinstance(spec, dict):
        raise ValueError("Expected system manifest JSON object")
    _check_keys(spec, _MANIFEST, "系统清单")
    for field, message in (
        ("wires", "Invalid wire list"),
        ("declarations", "Expected declarations list"),
        ("i2c_devices", "Expected i2c_devices list"),
    ):
        if field in spec and not isinstance(spec[field], list):
            raise ValueError(message)
    if "harness" in spec:
        validate_harness_structure(spec["harness"])
    if "datasheets" in spec:
        from .datasheets import validate_datasheets_spec
        validate_datasheets_spec(spec["datasheets"])
    if "power_tree" in spec:
        from .powertree import validate_power_tree
        validate_power_tree(spec["power_tree"])


def check_id(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", require_text(value, "board ID")):
        raise ValueError("Use letters, digits, _ or - for instance IDs")
    return value


def projects(spec):
    validate_manifest(spec)
    boards = spec.get("boards")
    if not isinstance(boards, list) or not boards:
        raise ValueError("Expected boards list")
    ids = set()
    names = []
    for i, board in enumerate(boards):
        if not isinstance(board, dict):
            raise ValueError("Invalid board")
        _check_keys(board, _BOARD, f"boards[{i}]")
        if "connectors" in board:
            refs = board["connectors"]
            if (not isinstance(refs, list) or not refs or
                    not all(isinstance(r, str) and r.strip() for r in refs) or len(set(refs)) != len(refs)):
                raise ValueError(f"boards[{i}].connectors 需要非空且不重复的连接器位号列表")
        key = check_id(board.get("id"))
        if key in ids:
            raise ValueError(f"Duplicate board ID {key}")
        ids.add(key)
        name = require_text(board.get("project"), "project")
        if name in (".", "..") or any(c in name for c in "/\\:"):
            raise ValueError("Expected a project name, not a path")
        names.append(name)
    return names


def detect(data):
    """A designator or footprint is evidence for a candidate, never a signal role."""
    if not isinstance(data, dict) or not isinstance(data.get("components"), dict):
        raise ValueError("Missing components")
    result = {}
    for component in data["components"].values():
        props = component.get("props") if isinstance(component, dict) else None
        if not isinstance(props, dict):
            raise ValueError("Missing component props")
        ref = require_text(props.get("Designator"), "Designator")
        footprint = props.get("FootprintName") or ""
        if not isinstance(footprint, str):
            raise ValueError(f"Invalid footprint for {ref}")
        reasons = []
        if re.fullmatch(r"(J|CN|P|CON|HDR|X)[0-9]+[A-Z]?", ref, re.I):
            reasons.append("designator")
        if re.match(r"^(HDR|CONN?|USB|RJ45|FPC|TERMINAL|SOCKET)[-_]", footprint, re.I):
            reasons.append("footprint")
        if reasons:
            result[ref] = reasons
    return result


def page_index(snap, data, refs):
    """Refuse a partial capture instead of treating missing pages as empty."""
    pages = snap.get("pages") or []
    by_page = snap.get("pageRefs")
    if by_page is None and len(pages) < 2:
        return {ref: pages[0] if pages else None for ref in refs}
    if not isinstance(by_page, dict) or set(by_page) != set(pages):
        raise ValueError(f"{snap['name']}: missing or unexpected pageRefs")
    index = {}
    for page, parts in by_page.items():
        if not isinstance(parts, list):
            raise ValueError(f"Invalid part list on {page}")
        for ref in parts:
            require_text(ref, "page designator")
            if ref in index:
                raise ValueError(f"Ambiguous designator {ref} on {index[ref]} and {page}")
            index[ref] = page
    net_refs = [item["props"]["Designator"] for item in data["components"].values()]
    if len(net_refs) != len(set(net_refs)) or set(net_refs) != set(index):
        raise ValueError(f"{snap['name']}: page/netlist mismatch, "
                         f"missing from netlist {sorted(index.keys() - set(net_refs))}, "
                         f"missing from pages {sorted(set(net_refs) - index.keys())}")
    return index


def _drc_count(snap):
    if isinstance(snap.get("drc"), list):
        return len(snap["drc"])
    count = snap.get("drc_count")
    if count is not None and (type(count) is not int or count < 0):
        raise ValueError(f"Invalid drc_count in {snap['name']}")
    return count


def build(spec, snapshots):
    projects(spec)
    if not isinstance(snapshots, dict):
        raise ValueError("Expected snapshots keyed by project")
    nodes = {}
    nets = defaultdict(list)
    records = []
    for board in spec["boards"]:
        key, name = board["id"], board["project"]
        snap = snapshots.get(name)
        if not isinstance(snap, dict) or snap.get("name") != name:
            raise ValueError(f"Missing or mismatched snapshot: {name}")
        sheet = require_text(snap.get("schematic"), "schematic")
        pages = snap.get("pages")
        if pages is not None and (not isinstance(pages, list) or not pages
                or not all(isinstance(p, str) and p.strip() for p in pages)
                or len(set(pages)) != len(pages)):
            raise ValueError(f"Invalid or duplicate page names in {name}")
        data = snap.get("netlist")
        candidates = detect(data)
        refs = board.get("connectors", sorted(candidates))
        if not isinstance(refs, list) or not refs or not all(isinstance(r, str) for r in refs):
            raise ValueError(f"Select at least one connector for {key}. "
                             f"未识别到候选，请在 connectors 中指定位号，或在 prepare 时使用 --connector {key}=位号")
        page_of = page_index(snap, data, refs)
        try:
            pins = pins_for(data, refs)
        except ValueError as exc:
            raise ValueError(f"{key}/{name}/{sheet}: {exc}") from exc
        records.append({"id": key, "project": name, "schematic": sheet,
                        "pages": snap.get("pages"), "drc_count": _drc_count(snap),
                        "candidates": candidates, "selected": sorted(refs),
                        "selection": "manual" if "connectors" in board else "automatic"})
        for p in pins:
            endpoint = (key, p.ref, p.number)
            nodes[endpoint] = {**asdict(p), "page": page_of[p.ref]}
            if p.net is not None:
                nets[(key, sheet, p.net)].append(endpoint)

    # Union by physical connectivity. Isolated unconnected pins start as singletons.
    parent = {p: p for p in nodes}

    def find(p):
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    def join(a, b):
        parent[find(b)] = find(a)

    for group in nets.values():
        for p in group[1:]:
            join(group[0], p)

    links = spec.get("wires", [])
    if not isinstance(links, list):
        raise ValueError("Invalid wire list")
    occupied = set()
    for wire in links:
        if not isinstance(wire, list) or len(wire) != 2:
            raise ValueError("Expected a wire with two endpoints")
        for endpoint in wire:
            if (not isinstance(endpoint, list) or len(endpoint) != 3
                    or not all(isinstance(x, str) for x in endpoint)
                    or tuple(endpoint) not in nodes):
                raise ValueError(f"Unknown endpoint {endpoint}")
            if tuple(endpoint) in occupied:
                raise ValueError(f"Terminal already occupied: {endpoint}")
            occupied.add(tuple(endpoint))
        a, b = map(tuple, wire)
        if a[0] == b[0]:
            raise ValueError("Harness wires must cross boards")
        join(a, b)

    groups = defaultdict(list)
    for p in sorted(nodes):
        groups[find(p)].append(list(p))
    pins = [{"board": p[0], **nodes[p]} for p in sorted(nodes)]
    interfaces = annotate(pins)
    attach(pins, spec.get("declarations", []))
    i2c_devices = attach_i2c_devices(pins, spec.get("i2c_devices", []),
                                     board_ids={b["id"] for b in spec["boards"]})
    result = {"schema": 2, "boards": records, "interfaces": interfaces, "pins": pins,
              "local_nets": [{"board": key, "schematic": sheet, "net": net,
                              "pins": [list(p) for p in sorted(pins)]}
                             for (key, sheet, net), pins in sorted(nets.items())],
              "wires": links, "groups": sorted(groups.values()),
              "unresolved": [list(p) for p in sorted(nodes) if nodes[p]["net"] is None]}
    if spec.get("datasheets"):
        from .datasheets import extract_datasheets
        # Only explicit documents participate in production checks. Library suggestions
        # may vary between the original and a compact copy with unrelated ICs omitted.
        report = extract_datasheets(result, snapshots, spec["datasheets"], include_builtin=False)
        result["datasheet_issues"] = [
            {"id": c["id"], "status": c["status"], "issues": c["issues"]}
            for c in report["candidates"] if c["status"] not in ("ready", "absolute_maximum_only")
        ]
        result["datasheet_refs"] = [
            [doc.get("board") or doc["endpoint"][0], doc["ref"]]
            for doc in spec["datasheets"] if doc.get("ref") and (doc.get("board") or doc.get("endpoint"))
        ]
    if "power_tree" in spec:
        result["power_tree"] = deepcopy(spec["power_tree"])
    if i2c_devices:
        result["i2c_devices"] = i2c_devices
    if "harness" in spec:
        result["harness"] = attach_harness(pins, links, spec["harness"])
    for board in records:
        candidates = recognize_board(snapshots[board["project"]], pins, board["id"])
        if candidates:
            result.setdefault("layout_candidates", {}).update(candidates)
    return result
