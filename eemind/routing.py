"""P7.10 harness length estimation and spatial routing in a common coordinate system.

Transforms each PCB's local connector coordinates into a shared enclosure coordinate
system before computing wire lengths. Clearly separates path length, service margin,
estimated cut length, and manual confirmed length, and cascades updates into P7.9
ampacity / voltage-drop analysis without ever overwriting manual values.
"""
import json
from math import cos, isfinite, radians, sin, sqrt

from .ampacity import analyze_ampacity
from .harness import wire_key
from .netlist import require_text
from .solution import write_csv

ROUTING_FIELDS = {
    "coordinate_system", "metric", "reserve_fixed_mm", "reserve_pct",
    "boards", "ports", "waypoints", "pair_waypoints", "manual_lengths",
}
BOARD_POSE_FIELDS = {"x_mm", "y_mm", "z_mm", "rotation_deg", "flipped", "origin_note"}
PORT_LOCAL_FIELDS = {"local_x_mm", "local_y_mm", "local_z_mm", "source"}
WAYPOINT_FIELDS = {"id", "x_mm", "y_mm", "z_mm", "label"}

STATUS_LABELS = {
    "estimated": "已按共同坐标系估算",
    "manual_confirmed": "采用人工确认值",
    "manual_short": "人工值短于路径长度（风险）",
    "missing_placement": "缺少板卡安装位置（待确认）",
    "direct_mate": "直接对插（不裁线）",
}


def _num(val, path, lo=-1e6, hi=1e6):
    if type(val) is bool or not (type(val) is int or (type(val) is float and isfinite(val))):
        raise ValueError(f"{path} 需要有限数值")
    if not lo <= val <= hi:
        raise ValueError(f"{path} 须在 [{lo}, {hi}] 范围内")
    return float(val)


def validate_routing(cfg, port_key_fn):
    """Validate optional harness.routing structure."""
    if not isinstance(cfg, dict):
        raise ValueError("harness.routing 必须是 JSON 对象")
    extra = set(cfg) - ROUTING_FIELDS
    if extra:
        raise ValueError(f"harness.routing 含未知字段 {sorted(extra)}")
    out = {}
    if "coordinate_system" in cfg and cfg["coordinate_system"] is not None:
        out["coordinate_system"] = require_text(cfg["coordinate_system"], "harness.routing.coordinate_system")
    if "metric" in cfg and cfg["metric"] is not None:
        if cfg["metric"] not in ("manhattan", "euclidean"):
            raise ValueError("harness.routing.metric 仅允许 'manhattan'（折线直角）或 'euclidean'（欧氏直线）")
        out["metric"] = cfg["metric"]
    if "reserve_fixed_mm" in cfg and cfg["reserve_fixed_mm"] is not None:
        out["reserve_fixed_mm"] = _num(cfg["reserve_fixed_mm"], "harness.routing.reserve_fixed_mm", 0.0, 5000.0)
    if "reserve_pct" in cfg and cfg["reserve_pct"] is not None:
        out["reserve_pct"] = _num(cfg["reserve_pct"], "harness.routing.reserve_pct", 0.0, 100.0)

    if "boards" in cfg and cfg["boards"] is not None:
        raw_boards = cfg["boards"]
        if not isinstance(raw_boards, dict):
            raise ValueError("harness.routing.boards 必须是以板卡实例 ID 为键的对象")
        boards = {}
        for bid, pose in raw_boards.items():
            require_text(bid, "harness.routing.boards key")
            if not isinstance(pose, dict):
                raise ValueError(f"harness.routing.boards[{bid!r}] 必须是 JSON 对象")
            if type(pose.get("flipped", False)) is not bool:
                raise ValueError(f"harness.routing.boards[{bid}].flipped 必须为 JSON 布尔值")
            bextra = set(pose) - BOARD_POSE_FIELDS
            if bextra:
                raise ValueError(f"harness.routing.boards[{bid!r}] 含未知字段 {sorted(bextra)}")
            rec = {
                "x_mm": _num(pose.get("x_mm"), f"harness.routing.boards[{bid}].x_mm"),
                "y_mm": _num(pose.get("y_mm"), f"harness.routing.boards[{bid}].y_mm"),
                "z_mm": _num(pose.get("z_mm", 0.0), f"harness.routing.boards[{bid}].z_mm"),
                "rotation_deg": _num(pose.get("rotation_deg", 0.0), f"harness.routing.boards[{bid}].rotation_deg", -360.0, 360.0),
                "flipped": bool(pose.get("flipped", False)),
            }
            if "origin_note" in pose and pose["origin_note"] is not None:
                rec["origin_note"] = require_text(pose["origin_note"], f"harness.routing.boards[{bid}].origin_note")
            boards[bid] = rec
        if boards:
            out["boards"] = dict(sorted(boards.items()))

    if "ports" in cfg and cfg["ports"] is not None:
        raw_ports = cfg["ports"]
        if not isinstance(raw_ports, dict):
            raise ValueError("harness.routing.ports 必须是以连接器端口为键的对象")
        ports = {}
        for port, pcfg in raw_ports.items():
            port_key_fn(port)
            if not isinstance(pcfg, dict):
                raise ValueError(f"harness.routing.ports[{port!r}] 必须是 JSON 对象")
            pextra = set(pcfg) - PORT_LOCAL_FIELDS
            if pextra:
                raise ValueError(f"harness.routing.ports[{port!r}] 含未知字段 {sorted(pextra)}")
            rec = {
                "local_x_mm": _num(pcfg.get("local_x_mm"), f"harness.routing.ports[{port}].local_x_mm"),
                "local_y_mm": _num(pcfg.get("local_y_mm"), f"harness.routing.ports[{port}].local_y_mm"),
                "local_z_mm": _num(pcfg.get("local_z_mm", 0.0), f"harness.routing.ports[{port}].local_z_mm"),
            }
            if "source" in pcfg and pcfg["source"] is not None:
                rec["source"] = require_text(pcfg["source"], f"harness.routing.ports[{port}].source")
            ports[port] = rec
        if ports:
            out["ports"] = dict(sorted(ports.items()))

    if "waypoints" in cfg and cfg["waypoints"] is not None:
        raw_wps = cfg["waypoints"]
        if not isinstance(raw_wps, list):
            raise ValueError("harness.routing.waypoints 必须是路径点列表")
        wps = []
        seen_ids = set()
        for i, wp in enumerate(raw_wps):
            if not isinstance(wp, dict):
                raise ValueError(f"harness.routing.waypoints[{i}] 必须是 JSON 对象")
            wextra = set(wp) - WAYPOINT_FIELDS
            if wextra:
                raise ValueError(f"harness.routing.waypoints[{i}] 含未知字段 {sorted(wextra)}")
            wid = require_text(wp.get("id", f"WP{i + 1}"), f"harness.routing.waypoints[{i}].id")
            if wid in seen_ids:
                raise ValueError(f"路径点 ID 重复: {wid!r}")
            seen_ids.add(wid)
            rec = {
                "id": wid,
                "x_mm": _num(wp.get("x_mm"), f"harness.routing.waypoints[{i}].x_mm"),
                "y_mm": _num(wp.get("y_mm"), f"harness.routing.waypoints[{i}].y_mm"),
                "z_mm": _num(wp.get("z_mm", 0.0), f"harness.routing.waypoints[{i}].z_mm"),
            }
            if "label" in wp and wp["label"] is not None:
                rec["label"] = require_text(wp["label"], f"harness.routing.waypoints[{i}].label")
            wps.append(rec)
        if wps:
            out["waypoints"] = wps

    if "pair_waypoints" in cfg and cfg["pair_waypoints"] is not None:
        raw_pw = cfg["pair_waypoints"]
        if not isinstance(raw_pw, dict):
            raise ValueError("harness.routing.pair_waypoints 必须是对象")
        pw = {}
        for k, seq in raw_pw.items():
            require_text(k, "harness.routing.pair_waypoints key")
            if not isinstance(seq, list) or not all(isinstance(x, str) and x.strip() for x in seq):
                raise ValueError(f"harness.routing.pair_waypoints[{k!r}] 需要路径点 ID 列表")
            pw[k] = list(seq)
        if pw:
            out["pair_waypoints"] = dict(sorted(pw.items()))

    if "manual_lengths" in cfg and cfg["manual_lengths"] is not None:
        raw_ml = cfg["manual_lengths"]
        if not isinstance(raw_ml, dict):
            raise ValueError("harness.routing.manual_lengths 必须是以线号（如 W01）为键的对象")
        ml = {}
        for wid, val in raw_ml.items():
            require_text(wid, "harness.routing.manual_lengths key")
            ml[wid] = round(_num(val, f"harness.routing.manual_lengths[{wid}]", 0.01, 100000.0), 2)
        if ml:
            out["manual_lengths"] = dict(sorted(ml.items()))

    return out


def local_to_global(local_xyz, pose):
    """Transform a board-local (x, y, z) coordinate (mm) into common global coordinates (mm)."""
    lx, ly, lz = local_xyz
    if pose.get("flipped"):
        lx, lz = -lx, -lz
    theta = radians(pose.get("rotation_deg", 0.0))
    c, s = cos(theta), sin(theta)
    gx = pose["x_mm"] + lx * c - ly * s
    gy = pose["y_mm"] + lx * s + ly * c
    gz = pose.get("z_mm", 0.0) + lz
    return (round(gx, 2), round(gy, 2), round(gz, 2))


def segment_distance(p1, p2, metric):
    dx, dy, dz = abs(p2[0] - p1[0]), abs(p2[1] - p1[1]), abs(p2[2] - p1[2])
    if metric == "manhattan":
        return dx + dy + dz
    return sqrt(dx * dx + dy * dy + dz * dz)


def _port_local_coord(port, graph, port_overrides):
    """Resolve connector local coordinate on its PCB with explicit source attribution."""
    if port in port_overrides:
        o = port_overrides[port]
        return (o["local_x_mm"], o["local_y_mm"], o.get("local_z_mm", 0.0)), o.get("source") or "手工录入 PCB 局部坐标"
    cand = (graph.get("layout_candidates") or {}).get(port)
    if cand and cand.get("source") == "pcb_placed" and cand.get("pads"):
        xs = [float(p["x_mm"]) for p in cand["pads"] if p.get("x_mm") is not None]
        ys = [float(p["y_mm"]) for p in cand["pads"] if p.get("y_mm") is not None]
        if xs and ys:
            cx = round(sum(xs) / len(xs), 2)
            cy = round(sum(ys) / len(ys), 2)
            return (cx, cy, 0.0), "PCB 实采焊盘几何中心 (局部坐标)"
    return (0.0, 0.0, 0.0), "未提供连接器局部偏移（暂按板卡基准点 0,0,0）"


def analyze_routing(graph, *, include_ampacity=True):
    """Compute common-coordinate spatial routing, wire lengths, and linked P7.9 voltage drop."""
    harness = graph.get("harness") or {}
    cfg = harness.get("routing") or {}
    coord_sys = cfg.get("coordinate_system") or "系统共同坐标系 (mm)"
    metric = cfg.get("metric") or "manhattan"
    reserve_fixed_mm = float(cfg.get("reserve_fixed_mm", 30.0))
    reserve_pct = float(cfg.get("reserve_pct", 10.0))
    board_poses = cfg.get("boards") or {}
    port_overrides = cfg.get("ports") or {}
    waypoints = cfg.get("waypoints") or []
    wp_by_id = {wp["id"]: wp for wp in waypoints}
    pair_waypoints = cfg.get("pair_waypoints") or {}
    manual_lengths = cfg.get("manual_lengths") or {}

    direct_ports = {p for m in harness.get("mates", []) for p in m["ports"]}
    wire_specs = {wire_key(w["endpoints"]): w for w in harness.get("wires", [])}
    board_ids = [b["id"] for b in graph["boards"]]
    missing_boards = sorted(b for b in board_ids if b not in board_poses)

    # Resolve global coordinates for all active ports
    active_ports = sorted({
        f"{ep[0]}/{ep[1]}" for wire in graph.get("wires", []) for ep in wire
    } | set(port_overrides))
    port_coords = {}
    for port in active_ports:
        bid = port.split("/", 1)[0]
        local_xyz, local_src = _port_local_coord(port, graph, port_overrides)
        pose = board_poses.get(bid)
        if pose:
            gxyz = local_to_global(local_xyz, pose)
            port_coords[port] = {
                "port": port,
                "board": bid,
                "placed": True,
                "local_xyz_mm": list(local_xyz),
                "local_source": local_src,
                "board_pose": pose,
                "global_xyz_mm": list(gxyz),
            }
        else:
            port_coords[port] = {
                "port": port,
                "board": bid,
                "placed": False,
                "local_xyz_mm": list(local_xyz),
                "local_source": local_src,
                "board_pose": None,
                "global_xyz_mm": None,
            }

    wire_rows = []
    amp_overrides = {}
    branches = {}

    for idx, (a, b) in enumerate(graph.get("wires", []), 1):
        wid = f"W{idx:02d}"
        pa, pb = f"{a[0]}/{a[1]}", f"{b[0]}/{b[1]}"
        spec = wire_specs.get(wire_key((a, b)), {})
        # Manual confirmed length: explicit routing.manual_lengths takes precedence, then harness.wires length_mm
        manual_mm = manual_lengths.get(wid)
        manual_source = None
        if manual_mm is not None:
            manual_source = "人工确认值 (routing.manual_lengths)"
        elif spec.get("length_mm") is not None:
            manual_mm = float(spec["length_mm"])
            manual_source = "人工录入线长 (harness.wires.length_mm)"

        if pa in direct_ports or pb in direct_ports:
            wire_rows.append({
                "wire_id": wid,
                "endpoints": [list(a), list(b)],
                "pair": f"{pa} ↔ {pb}",
                "status": "direct_mate",
                "status_label": STATUS_LABELS["direct_mate"],
                "polyline_mm": [],
                "waypoint_ids": [],
                "path_mm": 0.0,
                "margin_mm": 0.0,
                "cut_mm": 0.0,
                "manual_mm": None,
                "manual_source": None,
                "effective_mm": None,
                "effective_source": "直接对插 · 不裁线",
                "delta_manual_vs_cut_mm": None,
                "notes": ["直接对插触点无需布线与裁线"],
            })
            continue

        ca, cb = port_coords[pa], port_coords[pb]
        pair_key_fwd = f"{pa}->{pb}"
        pair_key_rev = f"{pb}->{pa}"
        pair_key_undir = "|".join(sorted((pa, pb)))
        if pair_key_fwd in pair_waypoints:
            wp_ids = pair_waypoints[pair_key_fwd]
        elif pair_key_rev in pair_waypoints:
            wp_ids = list(reversed(pair_waypoints[pair_key_rev]))
        elif pair_key_undir in pair_waypoints:
            wp_ids = pair_waypoints[pair_key_undir]
        else:
            wp_ids = [wp["id"] for wp in waypoints]

        notes = []
        if not ca["placed"] or not cb["placed"]:
            unplaced = [x["board"] for x in (ca, cb) if not x["placed"]]
            notes.append(
                f"缺少板卡安装位置（{', '.join(sorted(set(unplaced)))}）：不同 PCB 的局部坐标须先转换到共同坐标系，无法估算空间路径长度"
            )
            eff = manual_mm
            eff_src = manual_source if manual_mm is not None else "缺少安装位置且无人工确认值"
            if eff is not None:
                amp_overrides[wid] = {"length_mm": eff, "length_source": eff_src}
            wire_rows.append({
                "wire_id": wid,
                "endpoints": [list(a), list(b)],
                "pair": f"{pa} ↔ {pb}",
                "status": "missing_placement",
                "status_label": STATUS_LABELS["missing_placement"],
                "polyline_mm": [],
                "waypoint_ids": [],
                "path_mm": None,
                "margin_mm": None,
                "cut_mm": None,
                "manual_mm": manual_mm,
                "manual_source": manual_source,
                "effective_mm": eff,
                "effective_source": eff_src,
                "delta_manual_vs_cut_mm": None,
                "notes": notes,
            })
            continue

        # Build global 3D polyline: global(A) -> waypoints -> global(B)
        pts = [tuple(ca["global_xyz_mm"])]
        used_wp_ids = []
        for wpid in wp_ids:
            if wpid in wp_by_id:
                wp = wp_by_id[wpid]
                pts.append((wp["x_mm"], wp["y_mm"], wp.get("z_mm", 0.0)))
                used_wp_ids.append(wpid)
            else:
                notes.append(f"忽略未定义的路径点 {wpid}")
        pts.append(tuple(cb["global_xyz_mm"]))

        path_mm = round(sum(segment_distance(pts[i], pts[i + 1], metric) for i in range(len(pts) - 1)), 2)
        margin_mm = round(reserve_fixed_mm + path_mm * (reserve_pct / 100.0), 2)
        cut_mm = round(path_mm + margin_mm, 1)

        if manual_mm is not None:
            delta = round(manual_mm - cut_mm, 2)
            if manual_mm < path_mm:
                status = "manual_short"
                notes.append(
                    f"保留人工确认值 {manual_mm} mm，但短于当前空间路径长度 {path_mm} mm（缺口 {round(path_mm - manual_mm, 2)} mm），请复核！"
                )
            else:
                status = "manual_confirmed"
                notes.append(
                    f"保留人工确认值 {manual_mm} mm（当前估算裁线长度 {cut_mm} mm，差值 {delta:+.1f} mm）"
                )
            eff = manual_mm
            eff_src = f"{manual_source}（保留，联动压降）"
        else:
            status = "estimated"
            delta = None
            eff = cut_mm
            eff_src = f"空间规划估算裁线长度（路径 {path_mm} + 预留 {margin_mm} mm）"
            notes.append(f"由共同坐标系路径 {path_mm} mm + 预留量 {margin_mm} mm 估算")

        amp_overrides[wid] = {"length_mm": eff, "length_source": eff_src}
        bkey = f"{pa} ↔ {pb}"
        if bkey not in branches:
            branches[bkey] = {
                "pair": bkey,
                "port_a": pa,
                "port_b": pb,
                "waypoint_ids": used_wp_ids,
                "polyline_mm": [list(p) for p in pts],
                "path_mm": path_mm,
                "margin_mm": margin_mm,
                "cut_mm": cut_mm,
                "wire_ids": [],
            }
        branches[bkey]["wire_ids"].append(wid)

        wire_rows.append({
            "wire_id": wid,
            "endpoints": [list(a), list(b)],
            "pair": bkey,
            "status": status,
            "status_label": STATUS_LABELS[status],
            "polyline_mm": [list(p) for p in pts],
            "waypoint_ids": used_wp_ids,
            "path_mm": path_mm,
            "margin_mm": margin_mm,
            "cut_mm": cut_mm,
            "manual_mm": manual_mm,
            "manual_source": manual_source,
            "effective_mm": eff,
            "effective_source": eff_src,
            "delta_manual_vs_cut_mm": delta,
            "notes": notes,
        })

    # Cascade calculated/active wire lengths into P7.9 ampacity & voltage drop!
    linked_ampacity = analyze_ampacity(graph, length_overrides=amp_overrides) if include_ampacity else None

    # Also compute a comparison preview using recalculated cut_mm (useful when manual_mm exists)
    cut_overrides = {
        w["wire_id"]: {"length_mm": w["cut_mm"], "length_source": "空间重算裁线长度 (cut_mm)"}
        for w in wire_rows if w["cut_mm"] is not None and w["status"] != "direct_mate"
    }
    estimated_ampacity = (
        analyze_ampacity(graph, length_overrides=cut_overrides)
        if (include_ampacity and cut_overrides) else None
    )
    est_drop_by_wid = {
        w["wire_id"]: w["voltage_drop_mv"]
        for w in (estimated_ampacity["wires"] if estimated_ampacity else [])
    }
    act_by_wid = {w["wire_id"]: w for w in (linked_ampacity["wires"] if linked_ampacity else [])}
    for w in wire_rows:
        aw = act_by_wid.get(w["wire_id"])
        if aw:
            w["linked_voltage_drop_mv"] = aw["voltage_drop_mv"]
            w["linked_voltage_drop_pct"] = aw["voltage_drop_pct"]
            w["linked_power_loss_mw"] = aw["power_loss_mw"]
            w["linked_ampacity_status"] = aw["status"]
            w["estimated_cut_drop_mv"] = est_drop_by_wid.get(w["wire_id"])

    counts = {s: sum(1 for w in wire_rows if w["status"] == s) for s in STATUS_LABELS}
    overall = (
        "manual_short" if counts["manual_short"]
        else "missing_placement" if counts["missing_placement"] or not wire_rows
        else "manual_confirmed" if counts["manual_confirmed"]
        else "estimated"
    )
    return {
        "status": overall,
        "status_label": STATUS_LABELS.get(overall, overall),
        "coordinate_system": coord_sys,
        "metric": metric,
        "metric_label": "折线直角距离 (Manhattan)" if metric == "manhattan" else "欧氏直线折线 (Euclidean)",
        "reserve_fixed_mm": reserve_fixed_mm,
        "reserve_pct": reserve_pct,
        "missing_boards": missing_boards,
        "boards": {
            bid: {
                "id": bid,
                "placed": bid in board_poses,
                "pose": board_poses.get(bid),
            }
            for bid in board_ids
        },
        "ports": port_coords,
        "waypoints": waypoints,
        "branches": list(branches.values()),
        "counts": counts,
        "wires": wire_rows,
        "linked_ampacity": linked_ampacity,
    }


def routing_length_overrides(graph):
    """Return {wire_id: {length_mm, length_source}} derived from P7.10 routing without recursing into ampacity."""
    rep = analyze_routing(graph, include_ampacity=False)
    return {
        w["wire_id"]: {"length_mm": w["effective_mm"], "length_source": w["effective_source"]}
        for w in rep["wires"]
        if w["effective_mm"] is not None and w["status"] != "direct_mate"
    }


def routing_csv_rows(report):
    rows = [[
        "线号", "连接器对", "端 A", "端 B", "路径点",
        "路径长度(mm)", "预留量(mm)", "估算裁线长度(mm)", "人工确认值(mm)",
        "生效长度(mm)", "长度来源", "联动压降(mV)", "联动压降(%)", "状态", "说明",
    ]]
    for w in report["wires"]:
        rows.append([
            w["wire_id"],
            w["pair"],
            "/".join(w["endpoints"][0]),
            "/".join(w["endpoints"][1]),
            " → ".join(w["waypoint_ids"]) if w["waypoint_ids"] else "直连",
            "" if w["path_mm"] is None else str(w["path_mm"]),
            "" if w["margin_mm"] is None else str(w["margin_mm"]),
            "" if w["cut_mm"] is None else str(w["cut_mm"]),
            "" if w["manual_mm"] is None else str(w["manual_mm"]),
            "" if w["effective_mm"] is None else str(w["effective_mm"]),
            w["effective_source"],
            "" if w.get("linked_voltage_drop_mv") is None else str(w["linked_voltage_drop_mv"]),
            "" if w.get("linked_voltage_drop_pct") is None else str(w["linked_voltage_drop_pct"]),
            w["status_label"],
            "；".join(w["notes"]),
        ])
    return rows


def export_routing(folder, graph):
    """Write verified routing.json and routing.csv into folder."""
    report = analyze_routing(graph)
    json_path = folder / "routing.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(json_path.read_text(encoding="utf8")) != report:
        raise OSError("Routing JSON verification failed")
    write_csv(folder / "routing.csv", routing_csv_rows(report))
    return report
