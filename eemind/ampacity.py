"""P7.9 wire ampacity, voltage drop, and power loss engineering analysis.

Distinguishes one-way vs round-trip (return-path) lengths and explicitly cites
ampacity standard tables, ambient temperature, and bundling derating factors.
Never infers safe current from wire color or raw AWG text alone.
"""
import json
from math import isfinite, sqrt

from .catalog import WIRE_BY_AWG, parse_awg
from .harness import wire_key
from .netlist import require_text
from .solution import write_csv

# IEC 60228 / ASTM B258 annealed copper resistivity at 20°C (ohm·mm²/m) and tempco (1/K).
CU_RHO_20_OHM_MM2_PER_M = 0.017241
CU_ALPHA_20_PER_K = 0.00393

STATUS_LABELS = {
    "normal": "正常（未超限）",
    "over_limit": "超限",
    "insufficient": "缺资料（待确认）",
    "direct_mate": "直接对插（无线缆压降）",
}

# Cited ampacity reference tables. Keyed by AWG integer -> base ampacity (A) at ref_ambient_c.
AMPACITY_TABLES = {
    "chassis_open_air_30c": {
        "id": "chassis_open_air_30c",
        "name": "机箱单根自由空气载流基准 (PVC 80°C)",
        "source": "MIL-W-5088L / Handbook of Electronic Tables (铜导线自由空气, 30°C 环境, ΔT=50°C)",
        "ref_ambient_c": 30.0,
        "max_temp_c": 80.0,
        "already_bundled": False,
        "limits_a": {
            30: 0.86, 28: 1.4, 26: 2.2, 24: 3.5, 22: 5.0,
            20: 7.5, 18: 10.0, 16: 13.0, 14: 17.0, 12: 23.0,
        },
    },
    "harness_bundled_40c": {
        "id": "harness_bundled_40c",
        "name": "成束线束降额载流基准 (PVC 80°C, 7–15 根成束)",
        "source": "SAE AS50881 / MIL-W-5088L 成束线束降额参考 (铜导线, 40°C 环境, 80°C 绝缘)",
        "ref_ambient_c": 40.0,
        "max_temp_c": 80.0,
        "already_bundled": True,
        "limits_a": {
            30: 0.52, 28: 0.85, 26: 1.3, 24: 2.1, 22: 3.0,
            20: 4.5, 18: 6.0, 16: 8.0, 14: 10.5, 12: 14.0,
        },
    },
    "iec_60364_cu_70c": {
        "id": "iec_60364_cu_70c",
        "name": "IEC 60364-5-52 封闭线槽铜线参考 (PVC 70°C)",
        "source": "IEC 60364-5-52 Table B.52.2 保守参考 (铜导线, 30°C 环境, 70°C 绝缘)",
        "ref_ambient_c": 30.0,
        "max_temp_c": 70.0,
        "already_bundled": False,
        "limits_a": {
            20: 6.0, 18: 9.0, 16: 13.5, 14: 17.5, 12: 24.0,
        },
    },
    "ul758_105c_silicone": {
        "id": "ul758_105c_silicone",
        "name": "高温线载流基准 (105°C PVC / 硅胶线, 40°C 环境)",
        "source": "UL 758 105°C 耐温导线自由空气保守参考 (40°C 环境)",
        "ref_ambient_c": 40.0,
        "max_temp_c": 105.0,
        "already_bundled": False,
        "limits_a": {
            26: 2.6, 24: 4.2, 22: 6.2, 20: 9.0, 18: 13.0,
            16: 18.0, 14: 24.0, 12: 32.0,
        },
    },
}

AMPACITY_FIELDS = {
    "table", "ambient_c", "bundle_count", "path_mode", "max_drop_pct", "max_drop_v",
    "conductor_temp_c", "wires",
}
AMPACITY_WIRE_FIELDS = {"wire_id", "load_ma", "voltage_v", "path_mode", "return_wire", "source"}


def _num(val, path, lo, hi):
    if type(val) is bool or not (type(val) is int or (type(val) is float and isfinite(val))):
        raise ValueError(f"{path} 需要有限数值")
    if not lo <= val <= hi:
        raise ValueError(f"{path} 须在 [{lo}, {hi}] 范围内")
    return float(val)


def validate_ampacity(cfg):
    """Validate optional harness.ampacity block."""
    if not isinstance(cfg, dict):
        raise ValueError("harness.ampacity 必须是 JSON 对象")
    extra = set(cfg) - AMPACITY_FIELDS
    if extra:
        raise ValueError(f"harness.ampacity 含未知字段 {sorted(extra)}")
    out = {}
    if "table" in cfg and cfg["table"] is not None:
        tid = require_text(cfg["table"], "harness.ampacity.table")
        if tid not in AMPACITY_TABLES:
            raise ValueError(f"未知的载流标准表 {tid!r}，可选: {sorted(AMPACITY_TABLES)}")
        out["table"] = tid
    if "ambient_c" in cfg and cfg["ambient_c"] is not None:
        out["ambient_c"] = _num(cfg["ambient_c"], "harness.ampacity.ambient_c", -40.0, 150.0)
    if "conductor_temp_c" in cfg and cfg["conductor_temp_c"] is not None:
        out["conductor_temp_c"] = _num(cfg["conductor_temp_c"], "harness.ampacity.conductor_temp_c", -40.0, 200.0)
    if "bundle_count" in cfg and cfg["bundle_count"] is not None:
        bc = cfg["bundle_count"]
        if type(bc) is not int or not 1 <= bc <= 100:
            raise ValueError("harness.ampacity.bundle_count 需要 1 至 100 的整数")
        out["bundle_count"] = bc
    if "path_mode" in cfg and cfg["path_mode"] is not None:
        pm = cfg["path_mode"]
        if pm not in ("round_trip", "one_way"):
            raise ValueError("harness.ampacity.path_mode 仅允许 'round_trip'（回路）或 'one_way'（单程）")
        out["path_mode"] = pm
    if "max_drop_pct" in cfg and cfg["max_drop_pct"] is not None:
        out["max_drop_pct"] = _num(cfg["max_drop_pct"], "harness.ampacity.max_drop_pct", 0.1, 50.0)
    if "max_drop_v" in cfg and cfg["max_drop_v"] is not None:
        out["max_drop_v"] = _num(cfg["max_drop_v"], "harness.ampacity.max_drop_v", 0.001, 100.0)
    if "wires" in cfg and cfg["wires"] is not None:
        raw_wires = cfg["wires"]
        if not isinstance(raw_wires, dict):
            raise ValueError("harness.ampacity.wires 必须是以线号（如 W01）为键的对象")
        clean_w = {}
        for wid, wcfg in raw_wires.items():
            require_text(wid, "harness.ampacity.wires key")
            if not isinstance(wcfg, dict):
                raise ValueError(f"harness.ampacity.wires[{wid!r}] 必须是 JSON 对象")
            wextra = set(wcfg) - AMPACITY_WIRE_FIELDS
            if wextra:
                raise ValueError(f"harness.ampacity.wires[{wid!r}] 含未知字段 {sorted(wextra)}")
            rec = {}
            if "load_ma" in wcfg and wcfg["load_ma"] is not None:
                rec["load_ma"] = _num(wcfg["load_ma"], f"harness.ampacity.wires[{wid}].load_ma", 0.0, 200000.0)
            if "voltage_v" in wcfg and wcfg["voltage_v"] is not None:
                rec["voltage_v"] = _num(wcfg["voltage_v"], f"harness.ampacity.wires[{wid}].voltage_v", 0.1, 1000.0)
            if "path_mode" in wcfg and wcfg["path_mode"] is not None:
                if wcfg["path_mode"] not in ("round_trip", "one_way"):
                    raise ValueError(f"harness.ampacity.wires[{wid}].path_mode 仅允许 round_trip 或 one_way")
                rec["path_mode"] = wcfg["path_mode"]
            if "return_wire" in wcfg and wcfg["return_wire"] is not None:
                rec["return_wire"] = require_text(wcfg["return_wire"], f"harness.ampacity.wires[{wid}].return_wire")
            if "source" in wcfg and wcfg["source"] is not None:
                rec["source"] = require_text(wcfg["source"], f"harness.ampacity.wires[{wid}].source")
            if rec:
                clean_w[wid] = rec
        if clean_w:
            out["wires"] = dict(sorted(clean_w.items()))
    return out


def bundle_derating_factor(bundle_count, already_bundled):
    if already_bundled or bundle_count <= 1:
        return 1.0
    if bundle_count == 2:
        return 0.80
    if bundle_count == 3:
        return 0.70
    if bundle_count <= 6:
        return 0.65
    if bundle_count <= 9:
        return 0.57
    if bundle_count <= 15:
        return 0.50
    return 0.45


def temp_derating_factor(ambient_c, ref_ambient_c, max_temp_c):
    if ambient_c >= max_temp_c:
        return 0.0
    if ambient_c <= ref_ambient_c:
        return 1.0
    return sqrt((max_temp_c - ambient_c) / (max_temp_c - ref_ambient_c))


def _wire_electrical_context(a, b, pins_by_ep):
    """Extract declared load current (mA), nominal voltage (V), and signal role from connected endpoints."""
    pa, pb = pins_by_ep[tuple(a)], pins_by_ep[tuple(b)]
    load_ma = None
    voltage_v = None
    ground_pins = 0
    is_power = False
    sources = []
    for p in (pa, pb):
        d = p.get("declaration")
        if not d or d.get("status") != "declared":
            continue
        if d["protocol"] == "POWER":
            is_power = True
            if d["signal"] == "GND":
                ground_pins += 1
            if d.get("load_ma") is not None:
                load_ma = max(load_ma or 0.0, float(d["load_ma"]))
                sources.append(f"{p['board']}/{p['ref']}/{p['number']} 声明负载 {d['load_ma']} mA ({d['source']})")
            if d.get("range_v"):
                v_nom = (float(d["range_v"][0]) + float(d["range_v"][1])) / 2.0
                voltage_v = v_nom if voltage_v is None else min(voltage_v, v_nom)
    return {
        "load_ma": load_ma,
        "voltage_v": round(voltage_v, 3) if voltage_v is not None else None,
        "is_gnd": ground_pins == 2,
        "is_power": is_power,
        "sources": sources,
    }


def analyze_ampacity(graph, length_overrides=None):
    """Analyze ampacity, voltage drop, and power loss for all wires in graph.

    length_overrides: optional dict {wire_id: {"length_mm": float, "length_source": str}}
                      supplied by P7.10 spatial routing to cascade length updates.
    """
    harness = graph.get("harness") or {}
    cfg = harness.get("ampacity") or {}
    table_id = cfg.get("table")
    table = AMPACITY_TABLES.get(table_id) if table_id else None
    ambient_c = float(cfg.get("ambient_c", table["ref_ambient_c"] if table else 25.0))
    conductor_temp_c = float(cfg.get("conductor_temp_c", ambient_c))
    bundle_count = int(cfg.get("bundle_count", max(1, len(graph.get("wires", [])))))
    default_path_mode = cfg.get("path_mode", "round_trip")
    max_drop_pct = float(cfg.get("max_drop_pct", 5.0))
    max_drop_v = cfg.get("max_drop_v")
    wire_overrides = cfg.get("wires") or {}
    if length_overrides is None and harness.get("routing"):
        from .routing import routing_length_overrides
        length_overrides = routing_length_overrides(graph)
    length_overrides = length_overrides or {}

    pins_by_ep = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    wire_specs = {wire_key(w["endpoints"]): w for w in harness.get("wires", [])}
    direct_ports = {p for m in harness.get("mates", []) for p in m["ports"]}

    rho_t = CU_RHO_20_OHM_MM2_PER_M * (1.0 + CU_ALPHA_20_PER_K * (conductor_temp_c - 20.0))

    # Pre-index all wires by wire_id so return_wire lookups can reference actual return conductor geometry.
    wire_index = {}
    gnd_by_pair = {}
    for idx, (a, b) in enumerate(graph.get("wires", []), 1):
        wid = f"W{idx:02d}"
        spec = wire_specs.get(wire_key((a, b)), {})
        lo = length_overrides.get(wid)
        one_way_mm = lo["length_mm"] if (lo and lo.get("length_mm") is not None) else spec.get("length_mm")
        len_src = lo.get("length_source") if (lo and lo.get("length_mm") is not None) else (
            "线束记录 length_mm" if spec.get("length_mm") is not None else None
        )
        awg, area_mm2 = parse_awg(spec.get("gauge"))
        ctx = _wire_electrical_context(a, b, pins_by_ep)
        wire_index[wid] = {
            "wire_id": wid,
            "a": a,
            "b": b,
            "spec": spec,
            "one_way_mm": float(one_way_mm) if one_way_mm is not None else None,
            "length_source": len_src,
            "awg": awg,
            "area_mm2": area_mm2,
            "ctx": ctx,
        }
        if ctx["is_gnd"]:
            pair_key = tuple(sorted((f"{a[0]}/{a[1]}", f"{b[0]}/{b[1]}")))
            gnd_by_pair.setdefault(pair_key, []).append(wid)

    # A shared ground must carry the sum of the assigned supply currents.
    return_loads = {}
    for wid, info in wire_index.items():
        cfg = wire_overrides.get(wid, {})
        ctx = info["ctx"]
        if cfg.get("path_mode", default_path_mode) != "round_trip" or ctx["is_gnd"]:
            continue
        pair = tuple(sorted("/".join(info[k][:2]) for k in ("a", "b")))
        valid = gnd_by_pair.get(pair, [])
        chosen = cfg.get("return_wire") or (valid[0] if valid else None)
        if chosen in valid:
            load = cfg.get("load_ma", ctx.get("load_ma")) or 0
            return_loads[chosen] = return_loads.get(chosen, 0) + load

    results = []
    for idx in range(1, len(graph.get("wires", [])) + 1):
        wid = f"W{idx:02d}"
        info = wire_index[wid]
        a, b = info["a"], info["b"]
        pa, pb = f"{a[0]}/{a[1]}", f"{b[0]}/{b[1]}"
        spec = info["spec"]
        wov = wire_overrides.get(wid, {})

        if pa in direct_ports or pb in direct_ports:
            results.append({
                "wire_id": wid,
                "endpoints": [list(a), list(b)],
                "net_a": pins_by_ep[tuple(a)]["net"] or "",
                "net_b": pins_by_ep[tuple(b)]["net"] or "",
                "status": "direct_mate",
                "status_label": STATUS_LABELS["direct_mate"],
                "gauge": "—",
                "awg": None,
                "area_mm2": None,
                "path_mode": "one_way",
                "path_mode_label": "直接对插",
                "one_way_mm": None,
                "effective_length_mm": None,
                "length_source": "直接对插 · 不裁线",
                "current_a": None,
                "voltage_v": None,
                "ampacity_limit_a": None,
                "ampacity_source": "不适用（板对板直接对插触点）",
                "resistance_ohm": None,
                "voltage_drop_v": None,
                "voltage_drop_mv": None,
                "voltage_drop_pct": None,
                "power_loss_w": None,
                "power_loss_mw": None,
                "reasons": ["直接对插触点无导线压降，触点额定电流请核对连接器手册"],
                "missing": [],
            })
            continue

        path_mode = wov.get("path_mode") or default_path_mode
        load_ma = wov.get("load_ma") if wov.get("load_ma") is not None else info["ctx"]["load_ma"]
        voltage_v = wov.get("voltage_v") if wov.get("voltage_v") is not None else info["ctx"]["voltage_v"]
        if wid in return_loads and return_loads[wid] > 0:
            load_ma = max(load_ma or 0, return_loads[wid])
        current_a = load_ma / 1000.0 if load_ma is not None else None
        awg, area_mm2 = info["awg"], info["area_mm2"]
        one_way_mm = info["one_way_mm"]

        missing = []
        reasons = []
        if wid in return_loads:
            reasons.append(f"关联回流合计 {return_loads[wid]} mA，与本线声明负载取较大值")
        over_limit = False

        explicit_return = wov.get("return_wire")
        invalid_return = explicit_return and (
            path_mode != "round_trip" or explicit_return == wid or
            explicit_return not in gnd_by_pair.get(tuple(sorted((pa, pb))), [])
        )
        if invalid_return:
            missing.append(f"回流线 {explicit_return} 无效，须为同支路另一根两端已声明的地线")
        if area_mm2 is None:
            missing.append("缺少有效导体截面积/线规（请填写如 22 AWG 或 0.5 mm²）")
        if one_way_mm is None:
            missing.append("缺少导线单程长度（mm）")
        if current_a is None:
            missing.append("缺少有依据的负载电流（mA），不凭线色或线规推定电流")

        # Ampacity limit calculation (strictly requires explicit cited table!)
        ampacity_limit_a = None
        ampacity_source = "未指定载流标准表（不凭线色或线规推定安全电流）"
        k_t = None
        k_b = None
        if table is None:
            missing.append("未选择载流限值标准表（不凭线色或线规推定安全电流）")
        elif awg is None:
            missing.append("线规未映射到标准表 AWG 档位，无法查表核对载流限值")
        elif awg not in table["limits_a"]:
            missing.append(f"所选标准表 {table['id']} 未收录 {awg} AWG 载流限值")
        else:
            base_a = table["limits_a"][awg]
            k_t = round(temp_derating_factor(ambient_c, table["ref_ambient_c"], table["max_temp_c"]), 3)
            k_b = round(bundle_derating_factor(bundle_count, table["already_bundled"]), 3)
            ampacity_limit_a = round(base_a * k_t * k_b, 3)
            ampacity_source = (
                f"{table['source']} · 基准 {base_a} A × 温度系数 {k_t} (环境 {ambient_c}°C) "
                f"× 成束系数 {k_b} ({bundle_count} 根)"
            )
            if k_t == 0.0:
                over_limit = True
                reasons.append(f"环境温度 {ambient_c}°C 达到或超过导线绝缘上限 {table['max_temp_c']}°C")

        # Effective path length & resistance (distinguishing one-way vs round-trip return path!)
        effective_length_mm = None
        resistance_ohm = None
        return_note = ""
        if invalid_return:
            return_note = f"回流线 {explicit_return} 无法核实，暂不计算回路压降"
        elif path_mode == "round_trip":
            ret_wid = wov.get("return_wire")
            if not ret_wid and not info["ctx"]["is_gnd"]:
                pair_key = tuple(sorted((pa, pb)))
                gnds = gnd_by_pair.get(pair_key, [])
                if gnds:
                    ret_wid = gnds[0]
            if ret_wid and ret_wid in wire_index and ret_wid != wid:
                rinfo = wire_index[ret_wid]
                if one_way_mm is not None and rinfo["one_way_mm"] is not None:
                    effective_length_mm = round(one_way_mm + rinfo["one_way_mm"], 2)
                if (one_way_mm is not None and area_mm2 is not None
                        and rinfo["one_way_mm"] is not None and rinfo["area_mm2"] is not None):
                    r_fwd = rho_t * (one_way_mm / 1000.0) / area_mm2
                    r_ret = rho_t * (rinfo["one_way_mm"] / 1000.0) / rinfo["area_mm2"]
                    resistance_ohm = round(r_fwd + r_ret, 6)
                    return_note = (
                        f"回路（去程 {wid} {one_way_mm}mm/{area_mm2}mm² + "
                        f"回流 {ret_wid} {rinfo['one_way_mm']}mm/{rinfo['area_mm2']}mm²）"
                    )
                else:
                    missing.append(f"回流线 {ret_wid} 长度或截面积不足，估算不可放行")
                    return_note = f"回路（关联回流线 {ret_wid}，但回流线长度或线径不全）"
                    if one_way_mm is not None and area_mm2 is not None:
                        effective_length_mm = round(one_way_mm * 2.0, 2)
                        resistance_ohm = round(2.0 * rho_t * (one_way_mm / 1000.0) / area_mm2, 6)
                        return_note += "，暂按等径对称回流 (2×单程) 估算"
            else:
                if one_way_mm is not None:
                    effective_length_mm = round(one_way_mm * 2.0, 2)
                if one_way_mm is not None and area_mm2 is not None:
                    resistance_ohm = round(2.0 * rho_t * (one_way_mm / 1000.0) / area_mm2, 6)
                return_note = "回路（等径对称回流，回路长度 = 2 × 单程长度）"
        else:
            if one_way_mm is not None:
                effective_length_mm = round(one_way_mm, 2)
            if one_way_mm is not None and area_mm2 is not None:
                resistance_ohm = round(rho_t * (one_way_mm / 1000.0) / area_mm2, 6)
            return_note = "单程（仅计算本导线单程压降，未计回流路径）"

        # Voltage drop & power loss
        voltage_drop_v = None
        voltage_drop_mv = None
        voltage_drop_pct = None
        power_loss_w = None
        power_loss_mw = None
        if resistance_ohm is not None and current_a is not None:
            voltage_drop_v = round(current_a * resistance_ohm, 5)
            voltage_drop_mv = round(voltage_drop_v * 1000.0, 2)
            power_loss_w = round((current_a ** 2) * resistance_ohm, 5)
            power_loss_mw = round(power_loss_w * 1000.0, 2)
            if voltage_v is not None and voltage_v > 0:
                voltage_drop_pct = round((voltage_drop_v / voltage_v) * 100.0, 3)

        # Limit evaluations
        if current_a is not None and ampacity_limit_a is not None:
            if current_a > ampacity_limit_a:
                over_limit = True
                reasons.append(
                    f"工作电流 {current_a} A 超出降额载流限值 {ampacity_limit_a} A"
                )
            else:
                margin_pct = round((1.0 - current_a / ampacity_limit_a) * 100.0, 1) if ampacity_limit_a > 0 else 0.0
                reasons.append(f"载流裕量充足：{current_a} A ≤ {ampacity_limit_a} A（余量 {margin_pct}%）")

        if voltage_drop_pct is not None:
            if voltage_drop_pct > max_drop_pct:
                over_limit = True
                reasons.append(
                    f"压降比例 {voltage_drop_pct}% ({voltage_drop_mv} mV / {voltage_v} V) 超出限值 {max_drop_pct}%"
                )
            else:
                reasons.append(f"压降比例 {voltage_drop_pct}% ({voltage_drop_mv} mV) 满足 ≤ {max_drop_pct}% 限值")
        elif voltage_drop_v is not None and max_drop_v is not None:
            if voltage_drop_v > max_drop_v:
                over_limit = True
                reasons.append(f"绝对压降 {voltage_drop_v} V 超出限值 {max_drop_v} V")

        if max_drop_v is not None and voltage_drop_v is not None and voltage_drop_v > max_drop_v:
            if not any("绝对压降" in r for r in reasons):
                over_limit = True
                reasons.append(f"绝对压降 {voltage_drop_v} V 超出限值 {max_drop_v} V")

        if over_limit:
            status = "over_limit"
        elif missing:
            status = "insufficient"
            reasons.extend(missing)
        else:
            status = "normal"

        results.append({
            "wire_id": wid,
            "endpoints": [list(a), list(b)],
            "net_a": pins_by_ep[tuple(a)]["net"] or "",
            "net_b": pins_by_ep[tuple(b)]["net"] or "",
            "status": status,
            "status_label": STATUS_LABELS[status],
            "gauge": spec.get("gauge") or "未填写",
            "color": spec.get("color") or "",
            "awg": awg,
            "area_mm2": area_mm2,
            "path_mode": path_mode,
            "path_mode_label": return_note,
            "one_way_mm": one_way_mm,
            "effective_length_mm": effective_length_mm,
            "length_source": info["length_source"] or "未填写",
            "current_a": current_a,
            "voltage_v": voltage_v,
            "ampacity_limit_a": ampacity_limit_a,
            "ampacity_source": ampacity_source,
            "temp_factor": k_t,
            "bundle_factor": k_b,
            "resistance_ohm": resistance_ohm,
            "voltage_drop_v": voltage_drop_v,
            "voltage_drop_mv": voltage_drop_mv,
            "voltage_drop_pct": voltage_drop_pct,
            "power_loss_w": power_loss_w,
            "power_loss_mw": power_loss_mw,
            "reasons": reasons,
            "missing": missing,
        })

    counts = {s: sum(1 for r in results if r["status"] == s) for s in STATUS_LABELS}
    overall = (
        "over_limit" if counts["over_limit"]
        else "insufficient" if counts["insufficient"] or not results
        else "normal"
    )
    return {
        "status": overall,
        "status_label": STATUS_LABELS.get(overall, overall),
        "conditions": {
            "table_id": table_id,
            "table_name": table["name"] if table else "未选择（不推定安全电流）",
            "table_source": table["source"] if table else "未指定载流标准表",
            "ambient_c": ambient_c,
            "conductor_temp_c": conductor_temp_c,
            "copper_rho_ohm_mm2_per_m": round(rho_t, 6),
            "copper_rho_basis": "IEC 60228 / ASTM B258 退火铜 (ρ20=0.017241 Ω·mm²/m, α=0.00393/K)",
            "bundle_count": bundle_count,
            "default_path_mode": default_path_mode,
            "max_drop_pct": max_drop_pct,
            "max_drop_v": max_drop_v,
        },
        "counts": counts,
        "wires": results,
        "tables": [
            {**t, "limits_a": {str(k): v for k, v in t["limits_a"].items()}}
            for t in AMPACITY_TABLES.values()
        ],
    }


def ampacity_csv_rows(report):
    rows = [[
        "线号", "端 A", "端 B", "线径", "截面积(mm²)", "路径模式",
        "单程长度(mm)", "计算长度(mm)", "长度来源",
        "工作电流(A)", "标称电压(V)", "降额载流限值(A)",
        "有效电阻(Ω)", "压降(mV)", "压降(%)", "损耗(mW)",
        "结论", "限值来源与说明",
    ]]
    for w in report["wires"]:
        rows.append([
            w["wire_id"],
            "/".join(w["endpoints"][0]),
            "/".join(w["endpoints"][1]),
            w["gauge"],
            "" if w["area_mm2"] is None else str(w["area_mm2"]),
            w["path_mode_label"],
            "" if w["one_way_mm"] is None else str(w["one_way_mm"]),
            "" if w["effective_length_mm"] is None else str(w["effective_length_mm"]),
            w["length_source"],
            "" if w["current_a"] is None else str(w["current_a"]),
            "" if w["voltage_v"] is None else str(w["voltage_v"]),
            "" if w["ampacity_limit_a"] is None else str(w["ampacity_limit_a"]),
            "" if w["resistance_ohm"] is None else str(w["resistance_ohm"]),
            "" if w["voltage_drop_mv"] is None else str(w["voltage_drop_mv"]),
            "" if w["voltage_drop_pct"] is None else str(w["voltage_drop_pct"]),
            "" if w["power_loss_mw"] is None else str(w["power_loss_mw"]),
            w["status_label"],
            f"{w['ampacity_source']}；" + "；".join(w["reasons"]),
        ])
    return rows


def export_ampacity(folder, graph, length_overrides=None):
    """Write verified ampacity.json and ampacity.csv into folder."""
    report = analyze_ampacity(graph, length_overrides=length_overrides)
    json_path = folder / "ampacity.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(json_path.read_text(encoding="utf8")) != report:
        raise OSError("Ampacity JSON verification failed")
    write_csv(folder / "ampacity.csv", ampacity_csv_rows(report))
    return report
