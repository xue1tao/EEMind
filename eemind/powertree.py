"""P8.3 cross-board multi-stage power tree analysis.

Tracks primary sources, voltage converters (buck/boost/buck-boost/LDO/switch),
cross-board wire paths, and deduplicated per-rail loads. Computes cross-voltage
reflected current & power budgets, detects overload, repeated-tap deduplication,
dual sources, possible backfeed paths, supply cycles, and missing efficiency/capacity/load
data (marking unverified items explicitly without assuming 100% efficiency).
"""
from collections import defaultdict
from html import escape
import json
from fractions import Fraction
from math import isfinite

from .netlist import require_text
from .solution import write_csv
from .trace import power_trace

TOPOLOGIES = {"buck", "boost", "buck_boost", "ldo", "load_switch", "ideal_diode"}
PROTECTION_TYPES = {"oring_diode", "ideal_diode", "load_switch"}

POWER_TREE_FIELDS = {"sources", "converters", "loads", "protections", "notes", "scenarios"}
SOURCE_FIELDS = {"id", "board", "net", "voltage_v", "range_v", "max_current_ma", "max_power_mw", "reverse_blocking", "source"}
CONVERTER_FIELDS = {
    "id", "board", "part_number", "topology", "input_net", "output_net",
    "vin_v", "vin_range_v", "vout_v", "vout_range_v", "efficiency", "iq_ma",
    "max_current_ma", "max_power_mw", "reverse_blocking", "source",
}
LOAD_FIELDS = {"id", "board", "net", "load_ma", "load_mw", "voltage_v", "range_v", "backfeed_capable", "source"}
PROTECTION_FIELDS = {"id", "board", "net", "type", "forward_drop_v", "blocks_backfeed", "source"}

STATUS_LABELS = {
    "ok": "正常（预算充足）",
    "error": "异常（过载 / 环路 / 反供 / 电压越界）",
    "unknown": "待核实（缺效率 / 缺容量 / 缺负载 / 资料不足）",
}


def _num(val, path, lo=None, hi=None):
    if type(val) is bool or not (type(val) is int or (type(val) is float and isfinite(val))):
        raise ValueError(f"{path} 需要有限数值")
    fv = float(val)
    if lo is not None and fv < lo:
        raise ValueError(f"{path} 不能小于 {lo}")
    if hi is not None and fv > hi:
        raise ValueError(f"{path} 不能大于 {hi}")
    return fv


def _range_v(val, path):
    if not isinstance(val, list) or len(val) != 2:
        raise ValueError(f"{path} 需要 [min_v, max_v]")
    lo = _num(val[0], f"{path}[0]", 0.0)
    hi = _num(val[1], f"{path}[1]", 0.0)
    if lo > hi:
        raise ValueError(f"{path} 下限不能大于上限")
    return [lo, hi]


def validate_power_tree(cfg):
    """Validate optional top-level `power_tree` manifest block."""
    if not isinstance(cfg, dict):
        raise ValueError("power_tree 必须是 JSON 对象")
    extra = set(cfg) - POWER_TREE_FIELDS
    if extra:
        raise ValueError(f"power_tree 含未知字段 {sorted(extra)}")
    out = {"sources": [], "converters": [], "loads": [], "protections": []}

    for field in out:
        if field in cfg and not isinstance(cfg[field], list):
            raise ValueError(f"power_tree.{field} 必须为列表")
    seen_ids = set()
    for i, item in enumerate(cfg.get("sources") or []):
        if not isinstance(item, dict) or set(item) - SOURCE_FIELDS:
            raise ValueError(f"power_tree.sources[{i}] 字段非法")
        sid = require_text(item.get("id"), f"power_tree.sources[{i}].id")
        if sid in seen_ids:
            raise ValueError(f"power_tree 存在重复节点 ID {sid}")
        seen_ids.add(sid)
        rec = {
            "id": sid,
            "board": require_text(item.get("board"), f"sources[{i}].board"),
            "net": require_text(item.get("net"), f"sources[{i}].net"),
            "source": item.get("source") or "用户电源树声明",
        }
        if item.get("voltage_v") is not None:
            rec["voltage_v"] = _num(item["voltage_v"], f"sources[{i}].voltage_v", 0.001, 1000.0)
        if item.get("range_v") is not None:
            rec["range_v"] = _range_v(item["range_v"], f"sources[{i}].range_v")
        if item.get("max_current_ma") is not None:
            rec["max_current_ma"] = _num(item["max_current_ma"], f"sources[{i}].max_current_ma", 0.001, 1e7)
        if item.get("max_power_mw") is not None:
            rec["max_power_mw"] = _num(item["max_power_mw"], f"sources[{i}].max_power_mw", 0.001, 1e9)
        if "reverse_blocking" in item:
            if type(item["reverse_blocking"]) is not bool:
                raise ValueError(f"sources[{i}].reverse_blocking 必须为布尔值")
            rec["reverse_blocking"] = item["reverse_blocking"]
        else:
            rec["reverse_blocking"] = False
        out["sources"].append(rec)

    for i, item in enumerate(cfg.get("converters") or []):
        if not isinstance(item, dict) or set(item) - CONVERTER_FIELDS:
            raise ValueError(f"power_tree.converters[{i}] 字段非法")
        cid = require_text(item.get("id"), f"power_tree.converters[{i}].id")
        if cid in seen_ids:
            raise ValueError(f"power_tree 存在重复节点 ID {cid}")
        seen_ids.add(cid)
        topo = require_text(item.get("topology"), f"converters[{i}].topology")
        if topo not in TOPOLOGIES:
            raise ValueError(f"converters[{i}].topology 仅允许 {sorted(TOPOLOGIES)}")
        rec = {
            "id": cid,
            "board": require_text(item.get("board"), f"converters[{i}].board"),
            "part_number": str(item.get("part_number") or "未注明型号"),
            "topology": topo,
            "input_net": require_text(item.get("input_net"), f"converters[{i}].input_net"),
            "output_net": require_text(item.get("output_net"), f"converters[{i}].output_net"),
            "source": item.get("source") or "用户电源树声明",
        }
        for f, lo, hi in (("vin_v", 0.001, 1000.0), ("vout_v", 0.001, 1000.0),
                          ("max_current_ma", 0.001, 1e7), ("max_power_mw", 0.001, 1e9),
                          ("iq_ma", 0.0, 1e5)):
            if item.get(f) is not None:
                rec[f] = _num(item[f], f"converters[{i}].{f}", lo, hi)
        if item.get("efficiency") is not None:
            eff = _num(item["efficiency"], f"converters[{i}].efficiency", 0.01, 1.0)
            rec["efficiency"] = eff
        if item.get("vin_range_v") is not None:
            rec["vin_range_v"] = _range_v(item["vin_range_v"], f"converters[{i}].vin_range_v")
        if item.get("vout_range_v") is not None:
            rec["vout_range_v"] = _range_v(item["vout_range_v"], f"converters[{i}].vout_range_v")
        if "reverse_blocking" in item:
            if type(item["reverse_blocking"]) is not bool:
                raise ValueError(f"converters[{i}].reverse_blocking 必须为布尔值")
            rec["reverse_blocking"] = item["reverse_blocking"]
        else:
            rec["reverse_blocking"] = topo == "ideal_diode"
        out["converters"].append(rec)

    for i, item in enumerate(cfg.get("loads") or []):
        if not isinstance(item, dict) or set(item) - LOAD_FIELDS:
            raise ValueError(f"power_tree.loads[{i}] 字段非法")
        lid = require_text(item.get("id"), f"power_tree.loads[{i}].id")
        if lid in seen_ids:
            raise ValueError(f"power_tree 存在重复节点 ID {lid}")
        seen_ids.add(lid)
        rec = {
            "id": lid,
            "board": require_text(item.get("board"), f"loads[{i}].board"),
            "net": require_text(item.get("net"), f"loads[{i}].net"),
            "source": item.get("source") or "用户电源树声明",
        }
        if item.get("load_ma") is not None:
            rec["load_ma"] = _num(item["load_ma"], f"loads[{i}].load_ma", 0.0, 1e7)
        if item.get("load_mw") is not None:
            rec["load_mw"] = _num(item["load_mw"], f"loads[{i}].load_mw", 0.0, 1e9)
        if item.get("voltage_v") is not None:
            rec["voltage_v"] = _num(item["voltage_v"], f"loads[{i}].voltage_v", 0.001, 1000.0)
        if item.get("range_v") is not None:
            rec["range_v"] = _range_v(item["range_v"], f"loads[{i}].range_v")
        if "backfeed_capable" in item:
            if type(item["backfeed_capable"]) is not bool:
                raise ValueError(f"loads[{i}].backfeed_capable 必须为布尔值")
            rec["backfeed_capable"] = item["backfeed_capable"]
        else:
            rec["backfeed_capable"] = False
        out["loads"].append(rec)

    for i, item in enumerate(cfg.get("protections") or []):
        if not isinstance(item, dict) or set(item) - PROTECTION_FIELDS:
            raise ValueError(f"power_tree.protections[{i}] 字段非法")
        ptype = require_text(item.get("type"), f"protections[{i}].type")
        if ptype not in PROTECTION_TYPES:
            raise ValueError(f"protections[{i}].type 仅允许 {sorted(PROTECTION_TYPES)}")
        blocks = item.get("blocks_backfeed", True)
        if type(blocks) is not bool:
            raise ValueError(f"protections[{i}].blocks_backfeed 必须为布尔值")
        out["protections"].append({
            "id": item.get("id") or f"PROT-{i+1}",
            "board": require_text(item.get("board"), f"protections[{i}].board"),
            "net": require_text(item.get("net"), f"protections[{i}].net"),
            "type": ptype,
            "forward_drop_v": _num(item.get("forward_drop_v", 0.0), f"protections[{i}].forward_drop_v", 0.0, 5.0),
            "blocks_backfeed": blocks,
            "source": item.get("source") or "用户防反保护声明",
        })
    if "notes" in cfg and cfg["notes"] is not None:
        if not isinstance(cfg["notes"], list) or not all(isinstance(n, str) for n in cfg["notes"]):
            raise ValueError("power_tree.notes 必须是字符串列表")
        out["notes"] = list(cfg["notes"])
    scenarios = cfg.get("scenarios", [])
    if not isinstance(scenarios, list):
        raise ValueError("power_tree.scenarios 需要数组")
    names = set()
    for item in scenarios:
        if not isinstance(item, dict) or set(item) != {"name", "shares_ppm", "voltage_v"}:
            raise ValueError("工况需要 name、shares_ppm、voltage_v")
        name = require_text(item["name"], "scenarios.name")
        shares = item["shares_ppm"]
        if (name in names or not isinstance(shares, dict) or not shares or
                any(type(n) is not int or n < 0 for n in shares.values()) or sum(shares.values()) != 1000000):
            raise ValueError("工况名称须唯一，分配比例须为合计 1000000 的非负整数")
        names.add(name)
        _num(item["voltage_v"], "scenarios.voltage_v", 0.001, 1000)
    if scenarios:
        out["scenarios"] = scenarios
    return out


def _exact(value):
    """Use the decimal representation of parsed inputs throughout the current budget."""
    return Fraction(str(value)) if value is not None else None


def _input_current(load, vin, vout, iq, efficiency):
    """None here denotes a linear stage. Callers exclude unknown switching efficiencies."""
    if efficiency is None:
        return load + _exact(iq)
    return _exact(vout) * load / (_exact(vin) * _exact(efficiency)) + _exact(iq)


def _display(value, digits=4):
    """Round only for display, keeping small nonzero margins visible."""
    rounded = round(float(value), digits)
    return rounded if rounded or not value else float(value)


def _nominal_v(range_v=None, voltage_v=None):
    if voltage_v is not None:
        return float(voltage_v)
    # A receiving window or a midpoint does not establish an operating point.
    if range_v and range_v[0] == range_v[1] and range_v[0] > 0:
        return float(range_v[0])
    return None


def analyze_power_tree(graph, spec=None, power_tree_override=None):
    """Build and evaluate the complete cross-board, multi-stage power tree."""
    raw_pt = power_tree_override if power_tree_override is not None else (spec if spec is not None else graph).get("power_tree")
    pt = validate_power_tree(raw_pt) if raw_pt is not None else {"sources": [], "converters": [], "loads": [], "protections": []}

    pins_by_ep = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    wire_list = graph.get("wires", [])

    # Union-find over (board, net) rails joined by cross-board POWER wires (excluding pure GND rails).
    rail_keys = set()
    rail_sources = defaultdict(list)       # (board, net) -> list of source dicts
    rail_sinks = defaultdict(list)         # (board, net) -> list of sink dicts
    rail_taps = defaultdict(list)          # (board, net) -> list of endpoints
    ground_rails = set()
    cross_edges = []
    tap_conflicts = set()
    board_ids = {board["id"] for board in graph["boards"]}

    # 1. Gather board-local POWER declarations (deduplicating repeated taps on same (board, net)!)
    decl_by_rail = {}
    for p in graph["pins"]:
        ep = (p["board"], p["ref"], p["number"])
        decl = p.get("declaration")
        if not decl or decl.get("status") != "declared" or decl.get("protocol") != "POWER":
            continue
        rkey = (p["board"], decl["net"])
        sig = decl["signal"]
        if sig == "GND":
            ground_rails.add(rkey)
            continue
        rail_keys.add(rkey)
        rail_taps[rkey].append("/".join(ep))
        prev = decl_by_rail.get(rkey)
        if prev is None:
            decl_by_rail[rkey] = decl
        else:
            if any(prev.get(k) != decl.get(k) for k in ("signal", "range_v", "max_current_ma", "load_ma")):
                tap_conflicts.add(rkey)

    # Never select an arbitrary rating from inconsistent pins on the same rail.
    for key in tap_conflicts:
        del decl_by_rail[key]

    # Explicit board-local sources/converters in power_tree supersede connector-pin SOURCE declarations
    # on the SAME (board, net), since a connector SOURCE pin simply exports that board's regulated rail.
    explicit_feed_rails = (
        {(s["board"], s["net"]) for s in pt["sources"]}
        | {(c["board"], c["output_net"]) for c in pt["converters"]}
    )

    for rkey, decl in sorted(decl_by_rail.items()):
        taps = sorted(set(rail_taps[rkey]))
        if decl["signal"] == "SOURCE":
            if rkey in explicit_feed_rails:
                continue
            rail_sources[rkey].append({
                "id": f"DECL-SRC:{rkey[0]}/{rkey[1]}",
                "origin": "declaration",
                "board": rkey[0],
                "net": rkey[1],
                "voltage_v": _nominal_v(decl.get("range_v")),
                "range_v": decl.get("range_v"),
                "max_current_ma": float(decl["max_current_ma"]) if "max_current_ma" in decl else None,
                "max_power_mw": None,
                "reverse_blocking": False,
                "taps": taps,
                "source": decl["source"],
            })
        elif decl["signal"] == "SINK":
            rail_sinks[rkey].append({
                "id": f"DECL-LOAD:{rkey[0]}/{rkey[1]}",
                "origin": "declaration",
                "board": rkey[0],
                "net": rkey[1],
                "load_ma": float(decl["load_ma"]) if "load_ma" in decl else None,
                "load_mw": None,
                "voltage_v": None,
                "range_v": decl.get("range_v"),
                "backfeed_capable": False,
                "taps": taps,
                "source": decl["source"],
            })

    # 2. Register explicit power_tree sources, converters, loads, protections
    for s in pt["sources"]:
        rkey = (s["board"], s["net"])
        rail_keys.add(rkey)
        rail_sources[rkey].append({
            **s,
            "origin": "power_tree",
            "voltage_v": _nominal_v(s.get("range_v"), s.get("voltage_v")),
            "taps": sorted(set(rail_taps.get(rkey, []))),
        })

    for c in pt["converters"]:
        rail_keys.add((c["board"], c["input_net"]))
        rail_keys.add((c["board"], c["output_net"]))

    for ld in pt["loads"]:
        rkey = (ld["board"], ld["net"])
        rail_keys.add(rkey)
        rail_sinks[rkey].append({
            **ld,
            "origin": "power_tree",
            "voltage_v": ld.get("voltage_v"),
            "taps": sorted(set(rail_taps.get(rkey, []))),
        })

    protections_by_rail = defaultdict(list)
    for pr in pt["protections"]:
        rkey = (pr["board"], pr["net"])
        rail_keys.add(rkey)
        protections_by_rail[rkey].append(pr)

    # 3. Union rails connected by cross-board harness wires
    parent = {rk: rk for rk in rail_keys}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    rail_gnd_conflict = ground_rails & rail_keys
    for idx, (ep_a, ep_b) in enumerate(wire_list, 1):
        wid = f"W{idx:02d}"
        pa = pins_by_ep.get(tuple(ep_a))
        pb = pins_by_ep.get(tuple(ep_b))
        if not pa or not pb or not pa.get("net") or not pb.get("net"):
            continue
        rka = (pa["board"], pa["net"])
        rkb = (pb["board"], pb["net"])
        # Detect GND short onto a tracked power rail
        if rka in ground_rails or rkb in ground_rails:
            rail_gnd_conflict.update({rka, rkb} & rail_keys)
            continue
        if rka in rail_keys and rkb in rail_keys:
            union(rka, rkb)
            cross_edges.append({
                "wire_id": wid,
                "endpoint_a": "/".join(ep_a),
                "endpoint_b": "/".join(ep_b),
                "rail_a": f"{rka[0]}/{rka[1]}",
                "rail_b": f"{rkb[0]}/{rkb[1]}",
            })

    # Group rails into domains
    domain_members = defaultdict(list)
    for rk in sorted(rail_keys):
        domain_members[find(rk)].append(rk)

    dom_id_map = {}
    domains = {}
    for d_idx, root in enumerate(sorted(domain_members), 1):
        did = f"RAIL-{d_idx:02d}"
        members = domain_members[root]
        for rk in members:
            dom_id_map[rk] = did
        srcs = [s for rk in members for s in rail_sources.get(rk, [])]
        sinks = [s for rk in members for s in rail_sinks.get(rk, [])]
        prots = [pr for rk in members for pr in protections_by_rail.get(rk, [])]
        dedup_taps = [
            {"rail": f"{rk[0]}/{rk[1]}", "taps": sorted(set(rail_taps[rk]))}
            for rk in members if len(set(rail_taps[rk])) > 1
        ]
        # Attach cross-board wires belonging to this domain
        member_labels = {f"{rk[0]}/{rk[1]}" for rk in members}
        dom_wires = [e for e in cross_edges if e["rail_a"] in member_labels or e["rail_b"] in member_labels]
        domains[did] = {
            "id": did,
            "label": " ↔ ".join(f"{b}/{n}" for b, n in members),
            "rails": [{"board": b, "net": n} for b, n in members],
            "sources": srcs,
            "loads": sinks,
            "protections": prots,
            "wires": dom_wires,
            "deduplicated_taps": dedup_taps,
            "tap_conflict": any(rk in tap_conflicts for rk in members),
            "gnd_short": any(rk in rail_gnd_conflict for rk in members),
            "incoming_converters": [],
            "outgoing_converters": [],
        }

    # Register converters as directed edges between domains
    converters = []
    for c in pt["converters"]:
        in_did = dom_id_map[(c["board"], c["input_net"])]
        out_did = dom_id_map[(c["board"], c["output_net"])]
        entry = {
            **c,
            "input_domain": in_did,
            "output_domain": out_did,
        }
        converters.append(entry)
        domains[in_did]["outgoing_converters"].append(entry)
        domains[out_did]["incoming_converters"].append(entry)

    findings = []

    def add_finding(level, code, domain_id, reason, **extra):
        findings.append({"level": level, "code": code, "domain": domain_id, "reason": reason, **extra})

    def outside(value, bounds):
        return value is not None and bounds is not None and not bounds[0] <= value <= bounds[1]

    for did, dom in domains.items():
        for rail in dom["rails"]:
            board, net = rail["board"], rail["net"]
            if board not in board_ids:
                add_finding("unknown", "PT-UNKNOWN-BOARD", did,
                            f"{board}/{net} 引用未知板卡，请核实供电路径")
            if (board, net) in tap_conflicts:
                add_finding("unknown", "PT-TAP-CONFLICT", did,
                            f"{board}/{net} 多个引出端电源声明不一致，未采用冲突值",
                            rail=f"{board}/{net}")

        # Keep a common operating point only if every feed supports it.
        feeds = [(src.get("voltage_v"), src.get("range_v")) for src in dom["sources"]]
        feeds.extend((_nominal_v(c.get("vout_range_v"), c.get("vout_v")), c.get("vout_range_v")) for c in dom["incoming_converters"])
        dom["shared"] = len(feeds) > 1
        voltages = {v for v, _ in feeds}
        ambiguous = len(voltages) > 1 or (dom["shared"] and None in voltages)
        nominal = None if ambiguous else next(iter(voltages), None)
        dom["ambiguous_voltage"] = ambiguous
        dom["nominal_v"] = nominal
        windows = [bounds or ([v, v] if v is not None else None) for v, bounds in feeds]
        if dom["shared"]:
            dom["supply_range_v"] = windows[0] if all(w == windows[0] for w in windows) else None
        else:
            dom["supply_range_v"] = (windows and windows[0]) or (
                [nominal, nominal] if nominal is not None else None)
        dom["windows"] = windows
        if ambiguous:
            add_finding("unknown", "PT-MISSING-VOLTAGE", did,
                        f"{did} 无唯一工作电压，不能确定总功率或按单一电压折算")
        for src in dom["sources"]:
            if outside(src.get("voltage_v"), src.get("range_v")):
                add_finding("error", "PT-SOURCE-RANGE", did,
                            f"电源 {src['id']} 标称值 {src['voltage_v']} V 超出供电范围 {src['range_v']} V")

    # 4. Detect cycles in directed converter graph (DFS 3-color)
    color = {did: 0 for did in domains}
    cycle_nodes = set()
    cycles = []
    stack = []
    finished = []

    def dfs(u):
        color[u] = 1
        stack.append(u)
        for conv in domains[u]["outgoing_converters"]:
            v = conv["output_domain"]
            if color[v] == 1:
                idx = stack.index(v)
                cyc = stack[idx:] + [v]
                cycles.append({"domains": cyc, "converter": conv["id"]})
                cycle_nodes.update(cyc)
                add_finding(
                    "error", "PT-CYCLE", u,
                    f"检测到供电环路：{' → '.join(cyc)}（经变换级 {conv['id']} {conv['board']}:{conv['input_net']}→{conv['output_net']}），禁止按此拓扑上电",
                    cycle=cyc, converter=conv["id"],
                )
            elif color[v] == 0:
                dfs(v)
        stack.pop()
        color[u] = 2
        finished.append(u)

    for did in sorted(domains):
        if color[did] == 0:
            dfs(did)

    # A back edge gives a witness, but a second path into a finished vertex
    # can belong to the same cycle. Finish the SCC pass on reversed edges.
    seen = set()
    for root in reversed(finished):
        if root in seen:
            continue
        component = set()
        pending = [root]
        while pending:
            u = pending.pop()
            if u in seen:
                continue
            seen.add(u)
            component.add(u)
            pending.extend(c["input_domain"] for c in domains[u]["incoming_converters"])
        if len(component) > 1:
            cycle_nodes.update(component)
    witnessed = {f["domain"] for f in findings if f["code"] == "PT-CYCLE"}
    for did in sorted(cycle_nodes - witnessed):
        add_finding("error", "PT-CYCLE", did, f"{did} 位于供电环路内，无法确定稳态预算")

    # 5. Topological reverse evaluation (bottom-up: leaves -> upstream sources)
    eval_cache = {}
    conv_results = {}
    invalid_outputs = set()

    def eval_domain(did, visiting=None):
        if did in eval_cache:
            return eval_cache[did]
        dom = domains[did]
        visiting = set(visiting or ())
        in_cycle = did in cycle_nodes or did in visiting
        visiting.add(did)
        dom_v = dom["nominal_v"]
        direct_ma = Fraction(0)
        direct_mw = 0.0
        missing_reasons = [f["reason"] for f in findings
                           if f.get("domain") == did and f["level"] == "unknown"]
        if dom["shared"]:
            missing_reasons.append("多路供电的电流分配未确定")
        if not dom_v and any(feed.get("max_power_mw") is not None
                             for feed in dom["sources"] + dom["incoming_converters"]):
            missing_reasons.append("缺少核对功率上限的电压")
        incomplete_load = in_cycle or dom["tap_conflict"]
        if in_cycle:
            missing_reasons.append("供电环路仅保留本域直载和环外支路下限")

        # Direct loads (already deduplicated per (board, net) for declarations!)
        load_breakdown = []
        for ld in dom["loads"]:
            lma = _exact(ld.get("load_ma"))
            lmw = ld.get("load_mw")
            lv = dom_v
            if lma is not None and lmw is not None and not lv:
                # The ratio may disprove consistency but cannot select a supply.
                windows = dom["windows"]
                impossible = (not lma and bool(lmw)) or (
                    lma and windows and all(w and not _exact(w[0]) * lma <= _exact(lmw)
                                            <= _exact(w[1]) * lma for w in windows))
                msg = (f"负载 {ld['id']} 双量声明与电压窗口矛盾" if impossible else
                       f"负载 {ld['id']} 无唯一工作电压，双量声明待核实")
                add_finding("error" if impossible else "unknown",
                            "PT-LOAD-CONFLICT" if impossible else "PT-MISSING-VOLTAGE",
                            did, msg, load_id=ld["id"])
                incomplete_load = True
                missing_reasons.append(msg)
                lma = lmw = None
            elif lma is not None and lmw is not None and lv and lma * _exact(lv) != _exact(lmw):
                msg = (f"负载 {ld['id']} 在 {lv} V 下声明 {_display(lma)} mA 对应 "
                       f"{_display(lma * _exact(lv))} mW，与声明 {lmw} mW 矛盾，两项均不计入确定需求")
                add_finding("error", "PT-LOAD-CONFLICT", did, msg, load_id=ld["id"])
                incomplete_load = True
                missing_reasons.append(msg)
                load_breakdown.append(dict(id=ld["id"], board=ld["board"], net=ld["net"],
                                           load_ma=None, load_mw=None, taps=ld.get("taps", []),
                                           source=ld.get("source", "")))
                continue
            if lma is None and lmw is not None and lv:
                lma = _exact(lmw) / _exact(lv)
            elif lmw is None and lma is not None and lv:
                lmw = float(lma * _exact(lv))
            if lma is None and ld.get("load_ma") is None:
                incomplete_load = True
                if lmw is not None:
                    code = "PT-MISSING-VOLTAGE"
                    detail = f"已声明 {lmw} mW，缺少唯一工作电压，无法换算电流"
                else:
                    code = "PT-MISSING-LOAD"
                    detail = "缺少电流或功率数值，总额待核实"
                msg = f"{did} ({dom['label']}) 分支负载 {ld['id']} {detail}"
                missing_reasons.append(msg)
                add_finding("unknown", code, did, msg, load_id=ld["id"])
            elif lma is not None:
                direct_ma += lma
                if lmw is not None:
                    direct_mw += lmw
            # Voltage range check against supply
            if ld.get("range_v") and dom["shared"] and not dom["supply_range_v"]:
                bounds = ld["range_v"]
                if all(w and (w[1] < bounds[0] or w[0] > bounds[1]) for w in dom["windows"]):
                    add_finding("error", "PT-VOLTAGE-MISMATCH", did,
                                f"{did} 所有供电窗口均在负载 {ld['id']} 允许范围 {bounds} V 之外",
                                load_id=ld["id"])
            if ld.get("range_v") and dom.get("supply_range_v"):
                sr = dom["supply_range_v"]
                lr = ld["range_v"]
                if sr[0] < lr[0] or sr[1] > lr[1]:
                    add_finding("error", "PT-VOLTAGE-MISMATCH", did,
                                f"{did} 供电范围 {sr} V 超出负载 {ld['id']} 允许输入范围 {lr} V",
                                load_id=ld["id"])
            load_breakdown.append({
                "id": ld["id"], "board": ld["board"], "net": ld["net"],
                "load_ma": _display(lma, 4) if lma is not None else None,
                "load_mw": round(lmw, 3) if lmw is not None else None,
                "taps": ld.get("taps", []),
                "source": ld.get("source", ""),
            })

        # Outgoing converters (propagate downstream load back to this domain!)
        downstream_ma = Fraction(0)
        downstream_mw = 0.0
        branch_conv_summaries = []

        for conv in dom["outgoing_converters"]:
            out_did = conv["output_domain"]
            out_dom = domains[out_did]
            # Cut feedback before reflection, retaining independent local loads.
            if in_cycle and out_did in cycle_nodes:
                continue
            child = eval_domain(out_did, visiting)
            # A shared domain's demand cannot be charged in full to each converter.
            child_ma = None if out_dom["shared"] or child["in_cycle"] else child["total_current_ma"]
            child_missing = child["has_missing_data"]

            vin = conv.get("vin_v") if conv.get("vin_v") is not None else dom_v
            vout = conv.get("vout_v") if conv.get("vout_v") is not None else out_dom["nominal_v"]
            iq = float(conv.get("iq_ma", 0.0))
            eff = conv.get("efficiency")
            topo = conv["topology"]
            c_issues = []

            # Do not use a contradictory operating point to reduce the upstream budget.
            for value, bounds, label, code, domain in (
                (vin, dom.get("supply_range_v"), "上游供电", "PT-VIN-RANGE", did),
                (vin, conv.get("vin_range_v"), "输入", "PT-VIN-RANGE", did),
                (vout, conv.get("vout_range_v"), "输出", "PT-VOUT-RANGE", out_did),
            ):
                if outside(value, bounds):
                    msg = f"变换级 {conv['id']} 标称值 {value} V 超出{label}范围 {bounds} V"
                    c_issues.append(msg)
                    add_finding("error", code, domain, msg, converter=conv["id"])

            # Check input voltage range
            if conv.get("vin_range_v") and dom.get("supply_range_v"):
                sr = dom["supply_range_v"]
                vr = conv["vin_range_v"]
                if sr[0] < vr[0] or sr[1] > vr[1]:
                    msg = f"变换级 {conv['id']} ({conv['part_number']}) 输入供电 {sr} V 超出允许范围 {vr} V"
                    c_issues.append(msg)
                    add_finding("error", "PT-VIN-RANGE", did, msg, converter=conv["id"])

            if vin is not None and vout is not None:
                step_up = topo in ("buck", "ldo", "load_switch", "ideal_diode") and vin < vout
                step_down = topo == "boost" and vin > vout
                if step_up or step_down:
                    msg = (f"{topo.upper()} {conv['id']} 输入电压 {vin} V "
                           f"{'低于' if step_up else '高于'}输出电压 {vout} V，声明拓扑不支持该转换方向")
                    c_issues.append(msg)
                    add_finding("error", "PT-TOPOLOGY", did, msg, converter=conv["id"],
                                output_domain=out_did, topology=topo, vin_v=vin, vout_v=vout)

            voltage_invalid = bool(c_issues)
            if voltage_invalid:
                invalid_outputs.add(out_did)

            # Check converter output capacity
            cap_ma = _exact(conv.get("max_current_ma"))
            cap_mw = conv.get("max_power_mw")
            if cap_ma is None and cap_mw is None:
                msg = f"变换级 {conv['id']} ({conv['part_number']}) 缺少最大输出电流/功率容量，待核实"
                c_issues.append(msg)
                # This rating constrains the output, not a known input draw.
                add_finding("unknown", "PT-MISSING-CAPACITY", out_did, msg, converter=conv["id"])
            elif child_ma is not None:
                if cap_ma is not None and child_ma > cap_ma:
                    gap = child_ma - cap_ma
                    suffix = "（下游另有未填项，至少超出）" if child_missing else ""
                    msg = f"变换级 {conv['id']} ({conv['part_number']}) 输出负载 {_display(child_ma, 2)} mA 超出上限 {float(cap_ma)} mA，超出 {_display(gap, 2)} mA{suffix}"
                    c_issues.append(msg)
                    add_finding("error", "PT-OVERLOAD", out_did, msg, converter=conv["id"])
                if cap_mw is not None and vout is not None and child_ma * _exact(vout) > _exact(cap_mw):
                    p_out = child_ma * _exact(vout)
                    msg = f"变换级 {conv['id']} ({conv['part_number']}) 输出功率 {_display(p_out, 1)} mW 超出上限 {cap_mw} mW，超出 {_display(p_out - _exact(cap_mw))} mW"
                    c_issues.append(msg)
                    add_finding("error", "PT-OVERLOAD", out_did, msg, converter=conv["id"])

            # Reflect current & power onto upstream domain
            in_ma = None
            in_mw = None
            out_mw = None
            loss_mw = None
            eff_used = eff
            formula = ""
            scenario = None

            linear = topo in ("ldo", "load_switch", "ideal_diode")
            unknown_efficiency = not linear and eff is None
            if unknown_efficiency:
                msg = f"开关变换级 {conv['id']} ({conv['part_number']}, {topo}) 缺少效率参数，禁止按 100% 估算"
                c_issues.append(msg)
                missing_reasons.append(msg)
                add_finding("unknown", "PT-MISSING-EFFICIENCY", did, msg, converter=conv["id"])

            if out_dom["shared"]:
                msg = f"变换级 {conv['id']} 输出域有多个供电端，无法分配负载"
                c_issues.append(msg)
                missing_reasons.append(msg)
            elif dom["ambiguous_voltage"]:
                msg = f"变换级 {conv['id']} 上游工作电压未定，无法确认实际输入电流"
                c_issues.append(msg)
                missing_reasons.append(msg)
                # A declared scenario is not a selected supply or a sharing rule.
                if (not voltage_invalid and not child_missing and child_ma is not None
                        and not dom["gnd_short"] and not out_dom["gnd_short"]
                        and not any(f["level"] == "error" and f["domain"] == out_did for f in findings)
                        and not unknown_efficiency and conv.get("vin_v") and vout
                        and any(w and w[0] <= vin <= w[1] for w in dom["windows"])):
                    estimate = _input_current(child_ma, vin, vout, iq, None if linear else eff)
                    scenario = {
                        "vin_v": vin, "vout_v": vout, "input_current_ma": _display(estimate),
                        "assumption": "按声明输入工作点，来源及分配未确认",
                        "candidate_feeds": sorted(
                            f["id"] for f, window in zip(dom["sources"] + dom["incoming_converters"],
                                                         dom["windows"])
                            if window and window[0] <= vin <= window[1]),
                    }
                    formula = (f"条件估算：{conv['id']} 按声明输入 {vin} V、输出 {vout} V，"
                               f"输入电流 {_display(estimate)} mA，未计入实际供电分配")
                    missing_reasons.append(formula)
            elif voltage_invalid:
                missing_reasons.append(f"变换级 {conv['id']} 电压矛盾，无法折算上游电流")
            elif child_ma is None:
                missing_reasons.append(f"变换级 {conv['id']} 下游负载未确定")
            elif vin is None or vout is None:
                msg = f"变换级 {conv['id']} ({conv['part_number']}) 缺少输入或输出标称电压，无法进行跨电压域换算"
                c_issues.append(msg)
                missing_reasons.append(msg)
                add_finding("unknown", "PT-MISSING-VOLTAGE", did, msg, converter=conv["id"])
            elif linear:
                in_ma = _input_current(child_ma, vin, vout, iq, None)
                out_mw = _exact(vout) * child_ma
                in_mw = _exact(vin) * in_ma
                loss_mw = in_mw - out_mw
                eff_used = round(float(out_mw / in_mw), 4) if in_mw > 0 else 0.0
                formula = f"I_in = I_out({_display(child_ma, 2)}mA) + Iq({iq}mA) = {_display(in_ma, 2)} mA (LDO/线性级)"
            elif not unknown_efficiency:
                out_mw = _exact(vout) * child_ma
                in_ma = _input_current(child_ma, vin, vout, iq, eff)
                in_mw = _exact(vin) * in_ma
                loss_mw = in_mw - out_mw
                formula = (
                    f"I_in = ({vout}V × {_display(child_ma, 2)}mA) / ({eff} × {vin}V)"
                    + (f" + {iq}mA" if iq else "")
                    + f" = {_display(in_ma, 2)} mA"
                )
            if in_ma is None or child.get("incomplete_load"):
                incomplete_load = True
            if in_ma is not None:
                downstream_ma += in_ma
                if in_mw is not None:
                    downstream_mw += in_mw
            elif not voltage_invalid and not child["in_cycle"]:
                # Declared active-stage Iq is per device, independent of load sharing.
                transfer = linear and child_ma is not None and not dom["ambiguous_voltage"]
                bound = _exact(iq) + (child_ma if transfer else 0)
                downstream_ma += bound
                if bound:
                    msg = (f"变换级 {conv['id']} 仅计已知贡献 {_display(bound)} mA"
                           f"（含静态电流 {iq} mA），完整输入电流未定")
                    c_issues.append(msg)
                    missing_reasons.append(msg)
            if child_missing:
                missing_reasons.append(f"下游 {out_did} 存在待核实数据")

            if child.get("incomplete_load"):
                # Keep known lower bounds internally, never export them as complete stage currents.
                child_ma = in_ma = out_mw = in_mw = loss_mw = None
                formula = "下游总需求未定，仅按已知贡献检查过载"
                c_issues.append(formula)
                if topo in ("ldo", "load_switch", "ideal_diode"):
                    eff_used = None
            conv_summary = {
                "id": conv["id"],
                "board": conv["board"],
                "part_number": conv["part_number"],
                "topology": topo,
                "input_domain": did,
                "output_domain": out_did,
                "input_net": conv["input_net"],
                "output_net": conv["output_net"],
                "vin_v": vin,
                "vout_v": vout,
                "efficiency": eff_used,
                "efficiency_declared": eff,
                "iq_ma": iq,
                "max_current_ma": conv.get("max_current_ma"),
                "output_current_ma": _display(child_ma, 4) if child_ma is not None else None,
                "output_power_mw": round(float(out_mw), 2) if out_mw is not None else None,
                "input_current_ma": _display(in_ma, 4) if in_ma is not None else None,
                "input_power_mw": round(float(in_mw), 2) if in_mw is not None else None,
                "loss_mw": round(float(loss_mw), 2) if loss_mw is not None else None,
                "formula": formula,
                "conditional_estimate": scenario,
                "reverse_blocking": conv["reverse_blocking"],
                "issues": c_issues,
                "source": conv["source"],
            }
            conv_results[conv["id"]] = conv_summary
            branch_conv_summaries.append(conv_summary)

        total_ma = direct_ma + downstream_ma
        total_mw = direct_mw + downstream_mw if dom_v is not None else None

        if incomplete_load:
            missing_reasons.append(f"{did} 需求下限 {_display(total_ma)} mA，完整需求未定")
        has_missing = bool(missing_reasons)
        res = {
            "domain_id": did,
            "in_cycle": in_cycle,
            "direct_load_ma": direct_ma,
            "direct_load_mw": direct_mw,
            "downstream_reflected_ma": downstream_ma,
            "downstream_reflected_mw": downstream_mw,
            "total_current_ma": total_ma,
            "total_power_mw": total_mw,
            "incomplete_load": incomplete_load,
            "has_missing_data": has_missing,
            "missing_reasons": list(dict.fromkeys(missing_reasons)),
            "load_breakdown": load_breakdown,
            "converter_branches": branch_conv_summaries,
        }
        eval_cache[did] = res
        visiting.discard(did)
        return res

    for did in sorted(domains):
        eval_domain(did)

    def current_limit(feed, voltage):
        current = _exact(feed.get("max_current_ma"))
        power = feed.get("max_power_mw")
        if power is None or not voltage:
            return current
        power_limit = _exact(power) / _exact(voltage)
        return min(current, power_limit) if current is not None else power_limit

    # Propagate supply-path uncertainty forward independently of reverse
    # demand accumulation. Keep local errors and avoid poisoning siblings.
    blocked = cycle_nodes | invalid_outputs
    for did, dom in domains.items():
        if dom["gnd_short"] or not (dom["sources"] or dom["incoming_converters"]):
            blocked.add(did)
    blocked.update(f["domain"] for f in findings if f["code"] == "PT-SOURCE-RANGE")
    pending = sorted(blocked)
    while pending:
        u = pending.pop()
        for edge in domains[u]["outgoing_converters"]:
            v = edge["output_domain"]
            if v not in blocked:
                blocked.add(v)
                pending.append(v)
    for did in sorted(blocked - cycle_nodes):
        dom = domains[did]
        if dom["incoming_converters"]:
            ev = eval_cache[did]
            ev["has_missing_data"] = True
            ev["missing_reasons"].append("上游供电路径未确认，局部需求不能证明负载可供电")

    # 6. Check per-domain supply capacity, dual sources, backfeed evidence, and GND short
    domain_reports = []
    local_room = {}
    for did in sorted(domains):
        dom = domains[did]
        ev = eval_cache[did]
        feeds = []
        for s in dom["sources"]:
            feeds.append({
                "kind": "source", "id": s["id"], "board": s["board"], "net": s["net"],
                "voltage_v": s.get("voltage_v"), "range_v": s.get("range_v"),
                "max_current_ma": s.get("max_current_ma"), "max_power_mw": s.get("max_power_mw"),
                "reverse_blocking": bool(s.get("reverse_blocking", False)),
                "source": s.get("source", ""),
            })
        for c in dom["incoming_converters"]:
            feeds.append({
                "kind": "converter", "id": c["id"], "board": c["board"], "net": c["output_net"],
                "voltage_v": _nominal_v(c.get("vout_range_v"), c.get("vout_v")),
                "range_v": c.get("vout_range_v"),
                "max_current_ma": c.get("max_current_ma"), "max_power_mw": c.get("max_power_mw"),
                "reverse_blocking": bool(c.get("reverse_blocking", False)),
                "source": c.get("source", ""),
            })

        if dom["gnd_short"]:
            add_finding("error", "PT-GND-SHORT", did,
                        f"{did} ({dom['label']}) 与地线（GND）直接短接")

        has_backfeed_prot = any(pr["blocks_backfeed"] for pr in dom["protections"])
        backfeed_evidence = []

        # An optimistic ceiling can disprove feasibility, never prove sharing.
        # Power-only ratings need a strictly positive lower voltage bound.
        ceiling = None
        if len(feeds) > 1 and not ev["in_cycle"]:
            limits = [current_limit(f, window[0] if window else None)
                      for f, window in zip(feeds, dom["windows"])]
            if None not in limits:
                ceiling = sum(limits)
                minimum = ev["total_current_ma"]
                if minimum is not None and minimum > ceiling:
                    add_finding("error", "PT-OVERLOAD", did,
                                f"{did} 已知需求 {_display(minimum)} mA 超出所有供电端额定上界之和 "
                                f"{_display(ceiling)} mA，至少超出 {_display(minimum - ceiling)} mA",
                                feeds=sorted(f["id"] for f in feeds),
                                required_ma=_display(minimum), limit_ma=_display(ceiling),
                                overload_ma=_display(minimum - ceiling))

        # A power ceiling remains testable when no unique operating voltage
        # exists. Use direct power-only loads once; never infer sharing.
        if feeds and not dom["nominal_v"] and not ev["in_cycle"]:
            minimum_mw = sum(_exact(ld["load_mw"]) for ld in dom["loads"]
                        if ld.get("load_ma") is None and ld.get("load_mw") is not None)
            upper = []
            for feed, window in zip(feeds, dom["windows"]):
                limits = []
                if feed.get("max_power_mw") is not None:
                    limits.append(_exact(feed["max_power_mw"]))
                if window and window[1] > 0 and feed.get("max_current_ma") is not None:
                    limits.append(_exact(window[1]) * _exact(feed["max_current_ma"]))
                if not limits:
                    break
                upper.append(min(limits))
            if len(upper) == len(feeds) and minimum_mw > sum(upper):
                add_finding("error", "PT-OVERLOAD", did,
                            f"{did} 已知直接负载至少 {_display(minimum_mw)} mW，超出额定功率上界之和 "
                            f"{_display(sum(upper))} mW，至少超出 {_display(minimum_mw - sum(upper))} mW",
                            feeds=sorted(f["id"] for f in feeds))

            # For one bounded source, intersect both rating constraints in V.
            # A nonempty intersection alone cannot confirm an operating point.
            if len(feeds) == 1 and dom["supply_range_v"]:
                low, high = map(_exact, dom["supply_range_v"])
                ma = ev["total_current_ma"]
                imax = _exact(feeds[0].get("max_current_ma"))
                pmax = _exact(feeds[0].get("max_power_mw"))
                if ma and pmax is not None:
                    high = min(high, (pmax - minimum_mw) / ma)
                if minimum_mw and imax is not None:
                    if imax > ma:
                        low = max(low, minimum_mw / (imax - ma))
                    else:
                        high = -1
                if high < low and not any(f["domain"] == did and f["code"] == "PT-OVERLOAD"
                                          for f in findings):
                    add_finding("error", "PT-OVERLOAD", did,
                                f"{did} 电压窗口内无工作点可同时满足电流和功率额度"
                                f"（已知需求至少 {_display(ma)} mA 加 {_display(minimum_mw)} mW）")

        # Dual / multi-source & backfeed analysis
        if len(feeds) > 1:
            unblocked = [f for f in feeds if not f["reverse_blocking"] and not has_backfeed_prot]
            vs = [f["voltage_v"] for f in feeds if f["voltage_v"] is not None]
            v_diff = round(max(vs) - min(vs), 4) if len(vs) >= 2 else None
            feed_names = ", ".join(f"{f['id']}({f['voltage_v'] or '?'}V)" for f in feeds)
            if unblocked:
                bf_msg = (
                    f"{did} ({dom['label']}) 接入 {len(feeds)} 个电源 [{feed_names}] 且缺少防反灌保护（OR-ing/理想二极管）"
                    + (f"，电压差 {v_diff} V" if v_diff is not None else "")
                    + "，高电压端或单侧掉电时可能向无阻断端反向供电"
                )
                backfeed_evidence.append(bf_msg)
                add_finding("error", "PT-BACKFEED", did, bf_msg, feeds=[f["id"] for f in feeds], voltage_diff_v=v_diff)
                add_finding("unknown", "PT-DUAL-SOURCE", did,
                            f"{did} 存在双源/多源并联 [{feed_names}]，当前无法确认均流分配",
                            feeds=[f["id"] for f in feeds])
            else:
                add_finding("unknown", "PT-DUAL-SOURCE", did,
                            f"{did} 多源并联 [{feed_names}]，已声明防反灌保护，均流分配仍待核实，请核对单源容量与压降",
                            feeds=[f["id"] for f in feeds])
        elif len(feeds) == 0 and (dom["loads"] or dom["outgoing_converters"]):
            add_finding("unknown", "PT-NO-SOURCE", did,
                        f"{did} ({dom['label']}) 存在负载或下游变换级，但未声明上游供电来源"
                        + ("，电压线索仅取自下游声明，不能作为供电工作点"
                           if any(c.get("vin_v") is not None for c in dom["outgoing_converters"])
                           or any(ld.get("voltage_v") is not None for ld in dom["loads"]) else ""))

        # Check backfeed_capable downstream load connected to non-blocking feed
        bf_loads = [ld for ld in dom["loads"] if ld.get("backfeed_capable")]
        if bf_loads and feeds and not has_backfeed_prot:
            unblocked_feeds = [f for f in feeds if not f["reverse_blocking"]]
            if unblocked_feeds:
                msg = (
                    f"{did} ({dom['label']}) 存在可反供外部节点 [{', '.join(l['id'] for l in bf_loads)}]，"
                    f"可能向未具备防反阻断的上游 [{', '.join(f['id'] for f in unblocked_feeds)}] 反向供电"
                )
                backfeed_evidence.append(msg)
                add_finding("error", "PT-BACKFEED", did, msg)

        # Supply capacity budget check (single primary source or single incoming converter)
        primary_sources = [f for f in feeds if f["kind"] == "source"]
        supply_limit_ma = None
        margin_ma = None
        if len(feeds) == 1 and feeds[0]["kind"] == "converter" and not ev["in_cycle"]:
            conv_feed = feeds[0]
            supply_limit_ma = current_limit(conv_feed, dom["nominal_v"])
            if conv_feed["max_power_mw"] is not None and not dom["nominal_v"]:
                add_finding("unknown", "PT-MISSING-VOLTAGE", did,
                            f"变换级 {conv_feed['id']} 缺少输出电压，无法核实功率上限")
            if supply_limit_ma is not None and ev["total_current_ma"] is not None:
                margin_ma = _display(supply_limit_ma - ev["total_current_ma"], 4)
        elif len(feeds) == 1 and primary_sources and not ev["in_cycle"]:
            src = primary_sources[0]
            supply_limit_ma = current_limit(src, dom["nominal_v"])
            if src.get("max_power_mw") is not None and not dom["nominal_v"]:
                add_finding("unknown", "PT-MISSING-VOLTAGE", did,
                            f"电源 {src['id']} 缺少电压，无法核实功率上限")
            if supply_limit_ma is None:
                if ev["total_current_ma"] and ev["total_current_ma"] > 0:
                    add_finding("unknown", "PT-MISSING-CAPACITY", did,
                                f"电源 {src['id']} ({dom['label']}) 未提供最大可供电流/功率容量，无法校验余量")
            elif ev["total_current_ma"] is not None:
                # Exact unrounded comparison so 310.0001 > 310 always triggers overload!
                if ev["total_current_ma"] > supply_limit_ma:
                    gap = ev["total_current_ma"] - supply_limit_ma
                    suffix = "（另有未确定项，至少超出）" if ev["has_missing_data"] else ""
                    add_finding(
                        "error", "PT-OVERLOAD", did,
                        f"{did} ({dom['label']}) 总电流需求 {_display(ev['total_current_ma'], 2)} mA "
                        f"（直接负载 {_display(ev['direct_load_ma'], 2)} mA + 下游折算 {_display(ev['downstream_reflected_ma'], 2)} mA）"
                        f"超出电源 {src['id']} 上限 {_display(supply_limit_ma, 2)} mA，超出 {_display(gap, 2)} mA{suffix}",
                        required_ma=_display(ev["total_current_ma"], 4),
                        limit_ma=_display(supply_limit_ma, 4),
                        overload_ma=_display(gap, 4),
                    )
                    margin_ma = -_display(gap, 4)
                else:
                    margin_ma = _display(supply_limit_ma - ev["total_current_ma"], 4)

        dom_findings = [f for f in findings if f.get("domain") == did]
        dom_status = (
            "error" if any(f["level"] == "error" for f in dom_findings)
            else "unknown" if (any(f["level"] == "unknown" for f in dom_findings) or ev["has_missing_data"])
            else "ok"
        )
        if dom_status == "unknown" and not ev["has_missing_data"]:
            ev["has_missing_data"] = True
            ev["missing_reasons"] = [f["reason"] for f in dom_findings]
        if dom_status != "ok" and margin_ma is not None and margin_ma >= 0:
            margin_ma = None
        # Partial sums prove lower-bound overloads but are not total demand.
        complete = not ev.get("incomplete_load")
        rating_complete = dom["nominal_v"] or not any(f["max_power_mw"] for f in feeds)
        if complete and rating_complete and supply_limit_ma is not None and ev["total_current_ma"] is not None:
            local_room[did] = supply_limit_ma - ev["total_current_ma"]
        domain_reports.append({
            "local_margin_ma": _display(local_room[did]) if did in local_room else None,
            "capacity_ceiling_ma": _display(ceiling) if ceiling is not None else None,
            "demand_lower_bound_ma": (_display(ev["total_current_ma"])
                                      if ev["total_current_ma"] is not None else None),
            "id": did,
            "label": dom["label"],
            "status": dom_status,
            "status_label": STATUS_LABELS[dom_status],
            "nominal_v": dom["nominal_v"],
            "supply_range_v": dom["supply_range_v"],
            "rails": dom["rails"],
            "wires": dom["wires"],
            "deduplicated_taps": dom["deduplicated_taps"],
            "feeds": feeds,
            "protections": dom["protections"],
            "loads": ev.get("load_breakdown", []),
            "direct_load_ma": _display(ev["direct_load_ma"], 4),
            "downstream_reflected_ma": _display(ev["downstream_reflected_ma"], 4),
            "total_current_ma": _display(ev["total_current_ma"], 4) if complete and ev["total_current_ma"] is not None else None,
            "total_power_mw": round(ev["total_power_mw"], 2) if complete and ev["total_power_mw"] is not None else None,
            "supply_limit_ma": _display(supply_limit_ma, 4) if supply_limit_ma is not None else None,
            "margin_ma": margin_ma,
            "in_cycle": ev["in_cycle"],
            "has_missing_data": ev["has_missing_data"],
            "missing_reasons": ev["missing_reasons"],
            "backfeed_evidence": backfeed_evidence,
            "findings": dom_findings,
        })

    # These alternatives check local ratings only. An inactive feed is assumed
    # isolated, never inferred from a reverse-blocking flag.
    for scenario in pt.get("scenarios", []):
        shares = scenario["shares_ppm"]
        matches = [d for d in domain_reports if len(d["feeds"]) == len(shares)
                   and {f["id"] for f in d["feeds"]} == set(shares)]
        if len(matches) != 1:
            raise ValueError("工况须列出同一电源域的全部唯一供电端，未启用端填零")
        d = matches[0]
        voltage = scenario["voltage_v"]
        ev = eval_cache[d["id"]]
        known = ev["total_current_ma"] if voltage == d["nominal_v"] and not d["in_cycle"] else None
        # At a different operating voltage, reuse only directly declared loads.
        if known is None and not domains[d["id"]]["outgoing_converters"] and not d["in_cycle"]:
            loads = domains[d["id"]]["loads"]
            if all((x.get("load_ma") is not None) != (x.get("load_mw") is not None) for x in loads):
                known = sum((_exact(x["load_ma"]) if x.get("load_ma") is not None else
                             _exact(x["load_mw"]) / _exact(voltage)) for x in loads)
        if any(f["code"] == "PT-LOAD-CONFLICT" for f in d["findings"]):
            known = None
        result = dict(name=scenario["name"], voltage_v=voltage, shares_ppm=shares, allocations=[])
        for f, window in zip(d["feeds"], domains[d["id"]]["windows"]):
            share = shares[f["id"]]
            if not share:
                continue
            need = None if known is None else known * Fraction(share, 1000000)
            cap = current_limit(f, voltage)
            invalid = outside(voltage, window) or (cap is not None and need is not None and need > cap)
            uncertain = (not window or cap is None or need is None or ev.get("incomplete_load")
                         or domains[d["id"]]["tap_conflict"])
            result["allocations"].append(dict(
                feed=f["id"], required_lower_ma=_display(need) if need is not None else None,
                limit_ma=_display(cap) if cap is not None else None,
                rating="exceeded" if invalid else "unknown" if uncertain else "within"))
        d.setdefault("scenarios", []).append(result)

    # Evaluate the incremental headroom of ONE additional load with all other
    # loads fixed. Sibling headrooms compete for the same upstream budget.
    reports = {d["id"]: d for d in domain_reports}
    available = {}
    # Cyclic domains already have local errors. Visit the remaining DAG from
    # source to load. An alternative feed prevents proving all paths failed.
    # Input-range and direction faults are reported on the input domain,
    # but invalidate only that edge. A simultaneous source overload still
    # affects every branch supplied from it.
    edge_faults = {"PT-VIN-RANGE", "PT-TOPOLOGY"}
    bad_edges = {f["converter"] for f in findings
                 if f["level"] == "error" and f["code"] in edge_faults}
    failed = {did for did, d in reports.items()
              if any(f["level"] == "error" and f["code"] not in edge_faults
                     for f in d["findings"])}
    for did in reversed(finished):
        d = reports[did]
        dom = domains[did]
        room = local_room.get(did)
        if d["status"] != "ok" or did in blocked or len(d["feeds"]) != 1:
            room = None
        parents = sorted({c["input_domain"] for c in dom["incoming_converters"]})
        if parents and not dom["sources"] and all(
                c["input_domain"] in failed or c["id"] in bad_edges
                for c in dom["incoming_converters"]):
            failed.add(did)
        if room is not None and parents:
            c = conv_results.get(dom["incoming_converters"][0]["id"])
            upstream = available.get(parents[0])
            if upstream is None or not c or c["input_current_ma"] is None:
                room = None
            else:
                if c["topology"] in ("buck", "boost", "buck_boost"):
                    upstream *= _exact(c["vin_v"]) * _exact(c["efficiency_declared"]) / _exact(c["vout_v"])
                room = min(room, upstream)
        available[did] = room
        d["available_margin_ma"] = _display(room) if room is not None else None
        d["supply_path"] = ("confirmed" if room is not None else
                            "error" if did in failed or d["status"] == "error" else "unconfirmed")
        d["upstream_domains"] = parents

    power_trace(domain_reports)
    err_n = sum(1 for f in findings if f["level"] == "error")
    unk_n = sum(1 for f in findings if f["level"] == "unknown")
    overall = (
        "error" if err_n
        else "unknown" if (unk_n or not domain_reports or any(d["has_missing_data"] for d in domain_reports))
        else "ok"
    )

    return {
        "schema": "p14.7-powertree-v2",
        "overall_status": overall,
        "overall_label": STATUS_LABELS[overall],
        "counts": {
            "domains": len(domain_reports),
            "converters": len(converters),
            "cross_board_wires": len(cross_edges),
            "errors": err_n,
            "unknowns": unk_n,
            "cycles": len(cycles),
            "overloads": sum(1 for f in findings if f["code"] == "PT-OVERLOAD"),
            "backfeed_risks": sum(1 for f in findings if f["code"] == "PT-BACKFEED"),
            "dual_sources": sum(1 for f in findings if f["code"] == "PT-DUAL-SOURCE"),
            "deduplicated_rails": sum(len(d["deduplicated_taps"]) for d in domain_reports),
        },
        "cycles": cycles,
        "domains": domain_reports,
        "converters": [conv_results[c["id"]] for c in converters if c["id"] in conv_results],
        "findings": findings,
    }


def render_power_tree_svg(report):
    """Render an inline SVG block diagram of the cross-board power tree."""
    doms = report["domains"]
    convs = report["converters"]
    if not doms:
        return '<svg viewBox="0 0 600 100"><text x="20" y="55" fill="#64748b">未检测到电源树节点</text></svg>'

    # Assign column depth (BFS from root domains with no incoming converters)
    in_deg = {d["id"]: 0 for d in doms}
    children = defaultdict(list)
    for c in convs:
        if c["output_domain"] in in_deg:
            in_deg[c["output_domain"]] += 1
        children[c["input_domain"]].append(c["output_domain"])

    depth = {}
    queue = [d["id"] for d in doms if in_deg[d["id"]] == 0] or [doms[0]["id"]]
    for r in queue:
        depth[r] = 0
    idx = 0
    while idx < len(queue):
        u = queue[idx]
        idx += 1
        for v in children.get(u, []):
            if v not in depth:
                depth[v] = depth[u] + 1
                queue.append(v)
    for d in doms:
        depth.setdefault(d["id"], 0)

    by_col = defaultdict(list)
    for d in doms:
        by_col[depth[d["id"]]].append(d)

    col_w, row_h = 390, 134
    max_col = max(by_col) if by_col else 0
    max_rows = max(len(v) for v in by_col.values()) if by_col else 1
    width = max(760, (max_col + 1) * col_w + 40)
    height = max(170, max_rows * row_h + 50)

    pos = {}
    parts = [f'<svg class="ptSvg" viewBox="0 0 {width} {height}" role="img" aria-label="跨板电源树拓扑图">']
    parts.append('<defs><marker id="ptArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 1L8 5L0 9z" fill="#64748b"/></marker></defs>')

    for col, items in sorted(by_col.items()):
        for r_i, d in enumerate(items):
            x = 24 + col * col_w
            y = 26 + r_i * row_h
            pos[d["id"]] = (x, y)

    # Edges (converters)
    edge_labels = []
    for c in convs:
        if c["input_domain"] not in pos or c["output_domain"] not in pos:
            continue
        x1, y1 = pos[c["input_domain"]]
        x2, y2 = pos[c["output_domain"]]
        sx, sy = x1 + 216, y1 + 46
        ex, ey = x2, y2 + 46
        mx = (sx + ex) / 2
        my = (sy + ey) / 2
        stroke = "#dc2626" if c["issues"] else "#2563eb"
        parts.append(f'<path d="M{sx} {sy} C{mx} {sy} {mx} {ey} {ex} {ey}" fill="none" stroke="{stroke}" stroke-width="2.4" marker-end="url(#ptArr)"/>')
        eff_txt = f"η={round(c['efficiency']*100,1)}%" if c["efficiency"] is not None else "η=缺"
        lbl = f"{c['id']} ({c['topology']}) {eff_txt}"
        edge_labels.append((mx, my, stroke, lbl))

    # Domain boxes
    colors = {
        "ok": ("#e6f7f2", "#0f766e"),
        "error": ("#fff1f2", "#be123c"),
        "unknown": ("#fff7e6", "#b45309"),
    }
    for d in doms:
        x, y = pos[d["id"]]
        bg, bd = colors.get(d["status"], ("#f8fafc", "#475569"))
        vtxt = f"{d['nominal_v']} V" if d["nominal_v"] is not None else "电压未知"
        itxt = f"总计 {d['total_current_ma']} mA" if d["total_current_ma"] is not None else "电流待定"
        ltxt = f"上限 {d['supply_limit_ma']} mA" if d["supply_limit_ma"] is not None else "上限未声明"
        parts.append(f'<rect x="{x}" y="{y}" width="216" height="92" rx="10" fill="{bg}" stroke="{bd}" stroke-width="2"/>')
        parts.append(f'<text x="{x+10}" y="{y+20}" font-size="12" font-weight="700" fill="{bd}" font-family="Consolas,monospace">{escape(d["id"])} · {escape(vtxt)}</text>')
        parts.append(f'<text x="{x+10}" y="{y+39}" font-size="11" fill="#1e293b">{escape(d["label"][:28])}</text>')
        parts.append(f'<text x="{x+10}" y="{y+58}" font-size="11" fill="#334155" font-family="Consolas,monospace">{escape(itxt)} / {escape(ltxt)}</text>')
        parts.append(f'<text x="{x+10}" y="{y+77}" font-size="10.5" fill="#475569">直接 {d["direct_load_ma"]} mA · 下游折算 {d["downstream_reflected_ma"]} mA</text>')

    # Draw converter labels on top layer with crisp pill background for readability in both light & dark themes
    for mx, my, stroke, lbl in edge_labels:
        pw = max(112, len(lbl) * 6.8 + 16)
        parts.append(f'<rect x="{mx - pw/2:.1f}" y="{my - 26:.1f}" width="{pw:.1f}" height="20" rx="6" fill="#ffffff" stroke="{stroke}" stroke-width="1.2"/>')
        parts.append(f'<text x="{mx}" y="{my - 12:.1f}" text-anchor="middle" font-size="11" font-weight="600" fill="{stroke}" font-family="Consolas,monospace">{escape(lbl)}</text>')

    parts.append("</svg>")
    return "".join(parts)


def _domain_evidence(domain):
    reasons = [f"[{f['id']}] {f['reason']} · {f['action']}" if "id" in f else f["reason"]
               for f in domain["findings"]]
    if domain.get("upstream_finding_ids"):
        reasons.append("上游相关诊断 " + "、".join(domain["upstream_finding_ids"]))
    if "supply_path" in domain:
        for key, title in (("local_margin_ma", "局部额定余量"), ("capacity_ceiling_ma", "多源乐观上界")):
            if domain[key] is not None:
                reasons.append(f"{title} {domain[key]} mA")
        room = domain["available_margin_ma"]
        if domain["supply_path"] == "error":
            reasons.append("供电路径存在错误，禁止据局部余量增载")
        else:
            reasons.append(f"单支路可增载 {room} mA" if room is not None else "供电路径可用余量未确认")
    if domain["total_current_ma"] is None and domain["has_missing_data"]:
        reasons.append("合计未定，分项仅列已知贡献")
    for case in domain.get("scenarios", []):
        reasons.append(f"条件工况 {case['name']}（仅本域额定检查）" +
                       json.dumps(case, ensure_ascii=False, sort_keys=True))
    return list(dict.fromkeys(reasons + domain["missing_reasons"]))


def render_power_tree_html(report):
    st = report["overall_status"]
    b_cls = "ok" if st == "ok" else "err" if st == "error" else "warn"
    dom_rows = "".join(
        f"<tr><td class=\"mono\"><strong>{escape(d['id'])}</strong><div class=\"sub\">{escape(d['label'])}</div></td>"
        f"<td class=\"mono\">{escape(str(d['nominal_v']) + ' V' if d['nominal_v'] is not None else '未知')}</td>"
        f"<td class=\"mono\">{d['direct_load_ma']} mA</td>"
        f"<td class=\"mono\">{d['downstream_reflected_ma']} mA</td>"
        f"<td class=\"mono\"><strong>{escape(str(d['total_current_ma']) + ' mA' if d['total_current_ma'] is not None else '未定')}</strong></td>"
        f"<td class=\"mono\">{escape(str(d['supply_limit_ma']) + ' mA' if d['supply_limit_ma'] is not None else '未声明')}</td>"
        f"<td class=\"mono\">{escape(str(d['margin_ma']) + ' mA' if d['margin_ma'] is not None else '—')}</td>"
        f"<td><span class=\"badge {d['status']}\">{escape(d['status_label'])}</span></td>"
        f"<td>{escape('。'.join(_domain_evidence(d)) or ('重复引出已合并' if d['deduplicated_taps'] else '正常'))}</td></tr>"
        for d in report["domains"]
    )
    conv_rows = "".join(
        f"<tr><td class=\"mono\"><strong>{escape(c['id'])}</strong><div class=\"sub\">{escape(c['part_number'])} ({escape(c['topology'])})</div></td>"
        f"<td class=\"mono\">{escape(c['input_domain'])} ({escape(str(c['vin_v'] or '?'))}V) → {escape(c['output_domain'])} ({escape(str(c['vout_v'] or '?'))}V)</td>"
        f"<td class=\"mono\">{escape(str(round(c['efficiency']*100, 1)) + '%' if c['efficiency'] is not None else '缺失')}</td>"
        f"<td class=\"mono\">{escape(str(c['output_current_ma']) if c['output_current_ma'] is not None else '—')} mA</td>"
        f"<td class=\"mono\">{escape(str(c['input_current_ma']) if c['input_current_ma'] is not None else '—')} mA</td>"
        f"<td class=\"mono\">{escape(str(c['loss_mw']) if c['loss_mw'] is not None else '—')} mW</td>"
        f"<td>{escape('；'.join(dict.fromkeys(filter(None, [c['formula'], *c['issues']]))) or '—')}</td></tr>"
        for c in report["converters"]
    ) or '<tr><td colspan="7">当前工程未声明板内变换级（单级直供）</td></tr>'

    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EEMind P8.3 · 跨板电源树与功率预算报告</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6fa;color:#14283e;font:13.5px/1.6 'Segoe UI','Microsoft YaHei',sans-serif}}
main{{max-width:1200px;margin:auto;padding:24px 3% 40px}}
header{{background:#142d46;color:#fff;padding:18px 24px;border-radius:12px}}
h1{{margin:4px 0 0;font-size:21px}}h2{{font-size:16px;color:#142d46;margin:20px 0 8px}}
.banner{{margin:14px 0;padding:12px 16px;border-radius:10px;border:1px solid #cbd5e1}}
.banner.ok{{background:#e6f7f2;border-color:#99e0cd;color:#065f46}}
.banner.warn{{background:#fff7e6;border-color:#f3d28e;color:#8a4f07}}
.banner.err{{background:#fff1f2;border-color:#f6b8c0;color:#9f1239}}
.card{{background:#fff;border:1px solid #d5e0ec;border-radius:10px;overflow:auto;margin-bottom:14px;padding:0}}
.svgBox{{padding:14px;background:#f8fafc;overflow:auto}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}th,td{{padding:8px 10px;border-bottom:1px solid #e6edf5;text-align:left;vertical-align:top}}
th{{background:#f4f7fb;color:#334e68;white-space:nowrap}}.mono{{font-family:Consolas,monospace}}.sub{{color:#5a6e84;font-size:11px}}
.badge{{display:inline-block;padding:2px 8px;border-radius:6px;font-size:11.5px;font-weight:700;white-space:nowrap}}
.badge.ok{{background:#e6f7f2;color:#066d5c}}.badge.unknown{{background:#fff3d6;color:#8a4f07}}.badge.error{{background:#ffe4e6;color:#9f1239}}
</style>
<main>
<header><small>EEMind P8.3 / CROSS-BOARD POWER TREE</small><h1>跨板电源树与多级功率预算报告</h1></header>
<div class="banner {b_cls}"><strong>{escape(report['overall_label'])}</strong>
  <div>电源域 {report['counts']['domains']} 个 · 变换级 {report['counts']['converters']} 个 · 跨板电源线 {report['counts']['cross_board_wires']} 根 · 过载 {report['counts']['overloads']} · 反供风险 {report['counts']['backfeed_risks']} · 环路 {report['counts']['cycles']} · 待核实 {report['counts']['unknowns']}</div>
</div>
<h2>1. 跨板电源树拓扑图</h2>
<div class="card svgBox">{render_power_tree_svg(report)}</div>
<h2>2. 电源域预算汇总</h2>
<div class="card"><table><thead><tr><th>电源域</th><th>标称电压</th><th>直接负载</th><th>下游折算</th><th>总电流需求</th><th>供电上限</th><th>本域余量</th><th>本域状态</th><th>证据与告警</th></tr></thead><tbody>{dom_rows}</tbody></table></div>
<h2>3. 变换级跨电压域折算明细</h2>
<div class="card"><table><thead><tr><th>变换级</th><th>电压域路径</th><th>效率</th><th>输出电流</th><th>折算输入电流</th><th>损耗</th><th>计算依据</th></tr></thead><tbody>{conv_rows}</tbody></table></div>
</main></html>"""


def _legacy_report(report):
    """Keep the closed v1 interchange format. HTML and CSV retain full explanations."""
    from copy import deepcopy
    legacy = deepcopy(report)
    legacy["schema"] = "p8.3-powertree-v1"
    for d in legacy["domains"]:
        for key in ("local_margin_ma", "capacity_ceiling_ma", "demand_lower_bound_ma",
                    "available_margin_ma", "supply_path", "upstream_domains", "scenarios", "upstream_finding_ids"):
            d.pop(key, None)
    for c in legacy["converters"]:
        c.pop("conditional_estimate", None)
    for f in legacy["findings"]:
        f.pop("id", None)
        f.pop("action", None)
        if f["code"] == "PT-TOPOLOGY":
            for key in ("output_domain", "topology", "vin_v", "vout_v"):
                f.pop(key, None)
    return legacy


def export_power_tree(folder, graph, spec=None, power_tree_override=None, *, extended=False):
    """Export power_tree.json, power_tree.csv, and power_tree.html with read-back check."""
    report = analyze_power_tree(graph, spec, power_tree_override)

    csv_rows = [["电源域", "节点路径", "标称电压(V)", "直接负载(mA)", "下游折算(mA)", "总需求(mA)", "总功率(mW)", "上限(mA)", "余量(mA)", "状态", "问题与证据"]]
    for d in report["domains"]:
        csv_rows.append([
            d["id"], d["label"],
            "" if d["nominal_v"] is None else str(d["nominal_v"]),
            str(d["direct_load_ma"]), str(d["downstream_reflected_ma"]),
            "" if d["total_current_ma"] is None else str(d["total_current_ma"]),
            "" if d["total_power_mw"] is None else str(d["total_power_mw"]),
            "" if d["supply_limit_ma"] is None else str(d["supply_limit_ma"]),
            "" if d["margin_ma"] is None else str(d["margin_ma"]),
            d["status_label"],
            " | ".join(_domain_evidence(d)),
        ])
    write_csv(folder / "power_tree.csv", csv_rows)

    json_path = folder / "power_tree.json"
    payload = report if extended else _legacy_report(report)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(json_path.read_text(encoding="utf8")) != payload:
        raise OSError("Power tree JSON verification failed")

    html = render_power_tree_html(report)
    html_path = folder / "power_tree.html"
    html_path.write_text(html, encoding="utf8")
    if html_path.read_text(encoding="utf8") != html:
        raise OSError("Power tree HTML verification failed")
    return report
