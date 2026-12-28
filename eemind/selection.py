"""P7.8 smart connector & wire selection engine with draft procurement BOM.

Distinguishes verified, candidate, insufficient, and incompatible selections.
Same series or same pitch alone is never sufficient proof of mating compatibility.
Commercial fields (stock, unit price) are never fabricated offline.
"""
from collections import defaultdict
import json
import re

from .catalog import (
    CATALOG_VERSION,
    CONNECTOR_CATALOG,
    FAMILY_BY_ID,
    UNQUERIED_COMMERCIAL,
    WIRE_BY_AWG,
    WIRE_CATALOG,
    extract_pitch_from_footprint,
    parse_awg,
)
from .harness import wire_key
from .netlist import require_text
from .solution import write_csv

SELECTION_STATUSES = ("verified", "candidate", "insufficient", "incompatible", "direct_mate")
STATUS_LABELS = {
    "verified": "已核实",
    "candidate": "候选（待核对原厂配套表）",
    "insufficient": "资料不足",
    "incompatible": "不兼容",
    "direct_mate": "直接对插（免线端物料）",
}
SELECTION_PORT_FIELDS = {"board_part", "family_id", "housing_part", "terminal_part", "spare_terminals", "note"}
SELECTION_FIELDS = {"ports", "default_spare_terminals"}


def validate_selection(selection, port_key_fn):
    """Validate optional harness.selection structure."""
    if not isinstance(selection, dict):
        raise ValueError("harness.selection 必须是 JSON 对象")
    extra = set(selection) - SELECTION_FIELDS
    if extra:
        raise ValueError(f"harness.selection 含未知字段 {sorted(extra)}")
    out = {}
    if "default_spare_terminals" in selection and selection["default_spare_terminals"] is not None:
        spare = selection["default_spare_terminals"]
        if type(spare) is not int or not 0 <= spare <= 50:
            raise ValueError("harness.selection.default_spare_terminals 需要 0 至 50 的整数")
        out["default_spare_terminals"] = spare
    ports = selection.get("ports", {})
    if not isinstance(ports, dict):
        raise ValueError("harness.selection.ports 必须是以连接器为键的对象")
    clean_ports = {}
    for port, cfg in ports.items():
        port_key_fn(port)
        if not isinstance(cfg, dict):
            raise ValueError(f"harness.selection.ports[{port!r}] 必须是 JSON 对象")
        p_extra = set(cfg) - SELECTION_PORT_FIELDS
        if p_extra:
            raise ValueError(f"harness.selection.ports[{port!r}] 含未知字段 {sorted(p_extra)}")
        rec = {}
        for field in ("board_part", "family_id", "housing_part", "terminal_part", "note"):
            if field in cfg and cfg[field] is not None:
                text = require_text(cfg[field], f"harness.selection.ports[{port!r}].{field}")
                if len(text) > 120:
                    raise ValueError(f"harness.selection.ports[{port!r}].{field} 长度超过 120")
                rec[field] = text
        if "spare_terminals" in cfg and cfg["spare_terminals"] is not None:
            sp = cfg["spare_terminals"]
            if type(sp) is not int or not 0 <= sp <= 50:
                raise ValueError(f"harness.selection.ports[{port!r}].spare_terminals 需要 0 至 50 的整数")
            rec["spare_terminals"] = sp
        if rec:
            clean_ports[port] = rec
    if clean_ports:
        out["ports"] = dict(sorted(clean_ports.items()))
    return out


def _direct_ports(graph):
    return {p for m in (graph.get("harness") or {}).get("mates", []) for p in m["ports"]}


def _port_requirements(port, pins, wires, wire_specs, loads):
    """Collect electrical current/voltage requirements and attached wire gauges for a port."""
    board, ref = port.split("/", 1)
    wired_pins = []
    gauges = []
    max_current_ma = 0
    max_voltage_v = 0.0
    for i, (a, b) in enumerate(wires, 1):
        if (a[0], a[1]) == (board, ref) or (b[0], b[1]) == (board, ref):
            ep = a if (a[0], a[1]) == (board, ref) else b
            load = loads.get(f"W{i:02d}", {})
            max_current_ma = max(max_current_ma, load.get("load_ma", 0))
            max_voltage_v = max(max_voltage_v, load.get("voltage_v", 0))
            wired_pins.append(ep[2])
            spec = wire_specs.get(wire_key((a, b)), {})
            if spec.get("gauge"):
                gauges.append((ep[2], spec["gauge"]))
    for p in pins:
        decl = p.get("declaration")
        if not decl or decl.get("status") != "declared":
            continue
        if decl.get("load_ma") is not None:
            max_current_ma = max(max_current_ma, decl["load_ma"])
        if decl.get("max_current_ma") is not None:
            max_current_ma = max(max_current_ma, decl["max_current_ma"])
        if decl.get("range_v"):
            max_voltage_v = max(max_voltage_v, float(decl["range_v"][1]))
    return {
        "wired_count": len(wired_pins),
        "wired_pins": wired_pins,
        "gauges": gauges,
        "required_current_a": max_current_ma / 1000.0 if max_current_ma else None,
        "required_voltage_v": max_voltage_v if max_voltage_v else None,
    }


def _match_exact_board_part(board_part):
    if not board_part:
        return None
    norm = board_part.strip().upper()
    for fam in CONNECTOR_CATALOG:
        for pn, info in fam["board_parts"].items():
            if pn.upper() == norm:
                return fam, pn, info
    return None


def _match_candidates(board_part, footprint, pitch_mm, pin_count, rows):
    """Match candidate families by footprint/series keyword or pitch+pin count (never verified!)."""
    candidates = []
    text = f"{board_part or ''} {footprint or ''}".strip()
    for fam in CONNECTOR_CATALOG:
        if pin_count not in fam["pin_counts"]:
            continue
        if rows and rows not in fam["rows"]:
            continue
        reasons = []
        if text:
            for pat in fam["footprint_hints"]:
                if re.search(pat, text, re.I):
                    reasons.append(f"封装/型号文本命中系列特征 ({pat})")
                    break
        if pitch_mm is not None and abs(pitch_mm - fam["pitch_mm"]) <= 0.06:
            reasons.append(f"标称针距 {pitch_mm} mm 与 {fam['family_id']} ({fam['pitch_mm']} mm) 一致")
        if reasons:
            candidates.append((fam, reasons))
    return candidates


def _check_terminal_and_wire(fam, gauges, required_current_a, preferred_terminal=None):
    """Pick a compatible terminal & wire spec from fam, or report incompatibility."""
    terminals = fam["terminals"]
    chosen = None
    if preferred_terminal:
        for t in terminals:
            if t["part_number"].upper() == preferred_terminal.upper():
                chosen = t
                break
        if chosen is None:
            return None, None, "incompatible", [f"指定端子 {preferred_terminal} 不属于 {fam['family_id']} 官方配套端子列表"]

    parsed_gauges = []
    unparsed = []
    for pin_num, gtext in gauges:
        awg, area = parse_awg(gtext)
        if awg is None:
            unparsed.append(f"第 {pin_num} 针线径 {gtext!r} 无法映射至标准 AWG")
        else:
            parsed_gauges.append((pin_num, gtext, awg, area))

    reasons = []
    if parsed_gauges:
        awgs = [a for _, _, a, _ in parsed_gauges]
        lo, hi = min(awgs), max(awgs)  # Note: smaller AWG number = thicker wire!
        # Terminal supports [awg_max .. awg_min] in numeric AWG, e.g., 24..30 means awg_max=24 (thickest), awg_min=30 (thinnest)
        pool = [chosen] if chosen else list(terminals)
        compat = [t for t in pool if all(t["awg_max"] <= a <= t["awg_min"] for a in awgs)]
        if not compat:
            t_ref = pool[0]
            bad = [f"针 {p}({g})" for p, g, a, _ in parsed_gauges if not (t_ref["awg_max"] <= a <= t_ref["awg_min"])]
            return t_ref, None, "incompatible", [
                f"已声明线规 {', '.join(bad)} 超出端子 {t_ref['part_number']} 适用范围 (AWG {t_ref['awg_min']}–{t_ref['awg_max']})"
            ]
        chosen = compat[0]
        rec_awg = min(awgs)  # thickest declared wire
        wire = WIRE_BY_AWG.get(rec_awg)
        if unparsed:
            reasons.extend(unparsed)
        return chosen, wire, "incompatible" if unparsed else "ok", reasons

    # No explicit wire gauge declared on wires yet -> recommend catalog default wire & terminal
    if chosen is None:
        chosen = terminals[0]
    rec_awg = chosen["recommended_awg"]
    # If higher current declared, nudge to thicker wire within terminal range (still informational!)
    if required_current_a and required_current_a > 2.0 and chosen["awg_max"] < rec_awg:
        rec_awg = chosen["awg_max"]
    wire = WIRE_BY_AWG.get(rec_awg)
    if unparsed:
        reasons.extend(unparsed)
    return chosen, wire, "incompatible" if unparsed else "ok", reasons


def analyze_selection(graph):
    """Run P7.8 connector & wire selection across all active connectors in graph."""
    harness = graph.get("harness") or {}
    sel_cfg = harness.get("selection") or {}
    port_overrides = sel_cfg.get("ports") or {}
    default_spare = sel_cfg.get("default_spare_terminals", 0)
    direct = _direct_ports(graph)
    layouts = harness.get("layouts") or {}
    wire_specs = {wire_key(w["endpoints"]): w for w in harness.get("wires", [])}

    pins_by_port = defaultdict(list)
    for p in graph["pins"]:
        pins_by_port[f"{p['board']}/{p['ref']}"].append(p)

    # Order ports deterministically; include all wired ports + any port with selection overrides
    wired_ports = set()
    for a, b in graph.get("wires", []):
        wired_ports.add(f"{a[0]}/{a[1]}")
        wired_ports.add(f"{b[0]}/{b[1]}")
    active_ports = sorted(wired_ports | set(port_overrides))

    port_results = []
    bom_acc = {}

    def add_bom(part_number, item_type, manufacturer, spec_text, qty, unit, status, basis, version, trace):
        key = (item_type, part_number, status)
        row = bom_acc.get(key)
        if row is None:
            row = {
                "item_type": item_type,
                "part_number": part_number,
                "manufacturer": manufacturer,
                "spec": spec_text,
                "quantity": 0,
                "unit": unit,
                "status": status,
                "status_label": STATUS_LABELS.get(status, status),
                "basis": basis,
                "version": version,
                "stock": None,
                "unit_price": None,
                "commercial_note": UNQUERIED_COMMERCIAL,
                "references": [],
            }
            bom_acc[key] = row
        row["quantity"] = round(row["quantity"] + qty, 5) if isinstance(qty, float) else row["quantity"] + qty
        if trace not in row["references"]:
            row["references"].append(trace)

    for port in active_ports:
        pins = pins_by_port.get(port, [])
        if not pins:
            continue
        req = _port_requirements(port, pins, graph.get("wires", []), wire_specs,
                                 (harness.get("ampacity") or {}).get("wires", {}))
        override = port_overrides.get(port, {})
        sample = pins[0]
        board_part = override.get("board_part") or sample.get("supplier_part") or ""
        footprint = sample.get("footprint") or ""
        pin_count = len(pins)
        layout = layouts.get(port)
        rows = len(layout["grid"]) if layout else None
        pitch_mm = None
        if layout and layout.get("pitch_mm"):
            vals = [v for v in layout["pitch_mm"] if v is not None]
            pitch_mm = vals[0] if vals else None
        if pitch_mm is None:
            pitch_mm = extract_pitch_from_footprint(footprint)

        if port in direct:
            port_results.append({
                "port": port,
                "board_part": board_part or "未标注",
                "footprint": footprint,
                "pin_count": pin_count,
                "wired_count": req["wired_count"],
                "pitch_mm": pitch_mm,
                "status": "direct_mate",
                "status_label": STATUS_LABELS["direct_mate"],
                "family_id": None,
                "family_name": "板对板直接对插",
                "housing": None,
                "terminal": None,
                "wire": None,
                "basis": "显式直接对插声明 (harness.mates)",
                "version": CATALOG_VERSION,
                "reasons": ["该端口属于直接对插关系，无需采购线端插壳、压接端子及裁线线材"],
                "candidates": [],
                "stock": None,
                "unit_price": None,
                "commercial_note": UNQUERIED_COMMERCIAL,
            })
            continue

        spare = override.get("spare_terminals", default_spare)
        exact = _match_exact_board_part(board_part)
        forced_family = override.get("family_id")
        reasons = []
        status = "insufficient"
        chosen_fam = None
        housing_pn = None
        candidate_list = []

        if exact:
            fam, matched_pn, pinfo = exact
            if forced_family and forced_family != fam["family_id"]:
                status = "incompatible"
                chosen_fam = FAMILY_BY_ID.get(forced_family) or fam
                reasons.append(
                    f"板端型号 {matched_pn} 经核实属于 {fam['family_id']}，与指定的 {forced_family} 不兼容"
                )
            elif pinfo["pins"] != pin_count:
                status = "incompatible"
                chosen_fam = fam
                reasons.append(
                    f"板端型号 {matched_pn} 为 {pinfo['pins']} 针，但网表连接器 {port} 有 {pin_count} 针"
                )
            else:
                chosen_fam = fam
                housing_pn = override.get("housing_part") or pinfo["housing"]
                if override.get("housing_part") and override["housing_part"].upper() != pinfo["housing"].upper():
                    status = "incompatible"
                    reasons.append(
                        f"指定壳体 {override['housing_part']} 与 {matched_pn} 原厂配套壳体 {pinfo['housing']} 不一致"
                    )
                else:
                    status = "verified"
                    reasons.append(f"板端型号 {matched_pn} 精确匹配 {fam['basis']} ({fam['version']})")
        else:
            cands = _match_candidates(board_part, footprint, pitch_mm, pin_count, rows)
            if forced_family:
                if forced_family not in FAMILY_BY_ID:
                    status = "insufficient"
                    reasons.append(f"指定的连接器系列 {forced_family!r} 不在当前离线核实目录中")
                else:
                    fam = FAMILY_BY_ID[forced_family]
                    if pin_count not in fam["pin_counts"]:
                        status = "incompatible"
                        chosen_fam = fam
                        reasons.append(f"系列 {forced_family} 目录未支持 {pin_count} 针配置")
                    else:
                        chosen_fam = fam
                        housing_pn = override.get("housing_part") or fam["housing_pattern"].format(pins=pin_count)
                        status = "candidate"
                        reasons.append(
                            f"按指定系列 {forced_family} 给出候选配套；未匹配原厂板端料号，同系列/同针距不单独作为配套证明"
                        )
            elif cands:
                chosen_fam, c_reasons = cands[0]
                housing_pn = override.get("housing_part") or chosen_fam["housing_pattern"].format(pins=pin_count)
                status = "candidate"
                reasons.extend(c_reasons)
                reasons.append("同系列或同针距不能单独作为配套证明，请核对板端原厂料号与配套手册后确认")
                candidate_list = [
                    {
                        "family_id": cf["family_id"],
                        "name": cf["name"],
                        "housing": cf["housing_pattern"].format(pins=pin_count),
                        "basis": cf["basis"],
                        "version": cf["version"],
                        "reasons": cr,
                    }
                    for cf, cr in cands
                ]
            else:
                status = "insufficient"
                if board_part:
                    reasons.append(f"板端料号 {board_part!r} 未收录于当前离线核实目录，无法自动推荐配套插头")
                else:
                    reasons.append("缺少板端原厂型号与可识别封装/针距信息，请补充 board_part 后重新选型")

        terminal_rec = None
        wire_rec = None
        if chosen_fam is not None:
            if exact and status == "verified":
                expected_rows = pinfo["rows"]
                if layout:
                    cols = len(layout["grid"][0])
                    if (rows * cols != pin_count or
                            sorted((rows, cols)) != sorted((expected_rows, pin_count // expected_rows))):
                        status = "incompatible"
                        reasons.append(f"布局 {rows}×{cols} 与 {matched_pn} 的 {expected_rows} 排 {pin_count} 针不符")
                pitches = [extract_pitch_from_footprint(footprint)]
                if layout and layout.get("pitch_mm"):
                    pitches.extend(p for p, n in zip(layout["pitch_mm"], (cols, rows)) if n > 1)
                for pitch in pitches:
                    if pitch is not None and abs(pitch - fam["pitch_mm"]) > 1e-6:
                        status = "incompatible"
                        reasons.append(f"封装或布局针距 {pitch} mm 与 {matched_pn} 标称 {fam['pitch_mm']} mm 不符")
            # Check electrical current & voltage ratings against declared requirements
            if req["required_current_a"] and req["required_current_a"] > chosen_fam["rated_current_a"]:
                status = "incompatible"
                reasons.append(
                    f"端口声明电流 {req['required_current_a']} A 超出 {chosen_fam['family_id']} 额定电流 {chosen_fam['rated_current_a']} A"
                )
            if req["required_voltage_v"] and req["required_voltage_v"] > chosen_fam["rated_voltage_v"]:
                status = "incompatible"
                reasons.append(
                    f"端口声明电压 {req['required_voltage_v']} V 超出 {chosen_fam['family_id']} 额定电压 {chosen_fam['rated_voltage_v']} V"
                )
            term, wire, t_status, t_reasons = _check_terminal_and_wire(
                chosen_fam, req["gauges"], req["required_current_a"], override.get("terminal_part")
            )
            reasons.extend(t_reasons)
            if t_status == "incompatible":
                status = "incompatible"
            if term is not None:
                net_qty = 0 if term.get("integrated") else req["wired_count"]
                total_qty = 0 if term.get("integrated") else (net_qty + spare)
                terminal_rec = {
                    "part_number": term["part_number"],
                    "awg_range": f"AWG {term['awg_min']}–{term['awg_max']}",
                    "strip_mm": term["strip_mm"],
                    "crimp_basis": term["crimp_basis"],
                    "net_quantity": net_qty,
                    "spare_quantity": 0 if term.get("integrated") else spare,
                    "quantity": total_qty,
                    "integrated": bool(term.get("integrated")),
                }
            if wire is not None:
                wire_rec = {
                    "part_number": wire["part_number"],
                    "awg": wire["awg"],
                    "area_mm2": wire["area_mm2"],
                    "standard": wire["standard"],
                    "basis": wire["basis"],
                    "version": wire["version"],
                }

        housing_rec = None
        if chosen_fam is not None and housing_pn:
            housing_rec = {
                "part_number": housing_pn,
                "manufacturer": chosen_fam["manufacturer"],
                "pitch_mm": chosen_fam["pitch_mm"],
                "pin_count": pin_count,
                "rated_current_a": chosen_fam["rated_current_a"],
                "rated_voltage_v": chosen_fam["rated_voltage_v"],
                "locking": chosen_fam["locking"],
                "quantity": 1,
            }

        port_results.append({
            "port": port,
            "board_part": board_part or "未标注",
            "footprint": footprint,
            "pin_count": pin_count,
            "wired_count": req["wired_count"],
            "pitch_mm": pitch_mm,
            "required_current_a": req["required_current_a"],
            "required_voltage_v": req["required_voltage_v"],
            "status": status,
            "status_label": STATUS_LABELS[status],
            "family_id": chosen_fam["family_id"] if chosen_fam else None,
            "family_name": chosen_fam["name"] if chosen_fam else None,
            "housing": housing_rec,
            "terminal": terminal_rec,
            "wire": wire_rec,
            "basis": chosen_fam["basis"] if chosen_fam else "无离线目录依据",
            "version": chosen_fam["version"] if chosen_fam else CATALOG_VERSION,
            "reasons": reasons,
            "candidates": candidate_list,
            "stock": None,
            "unit_price": None,
            "commercial_note": UNQUERIED_COMMERCIAL,
        })

        # Add to draft procurement BOM (only for verified or candidate; flag insufficient/incompatible clearly)
        if housing_rec and status in ("verified", "candidate"):
            add_bom(
                housing_rec["part_number"],
                "插头壳体",
                chosen_fam["manufacturer"],
                f"{chosen_fam['name']} · {pin_count}P · {chosen_fam['pitch_mm']}mm · 额定 {chosen_fam['rated_current_a']}A/{int(chosen_fam['rated_voltage_v'])}V",
                1,
                "个",
                status,
                chosen_fam["basis"],
                chosen_fam["version"],
                port,
            )
            if terminal_rec and not terminal_rec["integrated"] and terminal_rec["quantity"] > 0:
                add_bom(
                    terminal_rec["part_number"],
                    "压接端子",
                    chosen_fam["manufacturer"],
                    f"适用 {terminal_rec['awg_range']} · 剥线 {terminal_rec['strip_mm']} mm（净用 {terminal_rec['net_quantity']} + 备品 {terminal_rec['spare_quantity']}）",
                    terminal_rec["quantity"],
                    "粒",
                    status,
                    terminal_rec["crimp_basis"],
                    chosen_fam["version"],
                    port,
                )

    for row in bom_acc.values():
        if row["item_type"] == "压接端子":
            net = sum(p["terminal"]["net_quantity"] for p in port_results if p["port"] in row["references"])
            row["net_quantity"] = net
            row["spare_quantity"] = row["quantity"] - net
            row["spec"] = row["spec"].split("（净用")[0] + f"（净用 {net} + 备品 {row['spare_quantity']}）"

    # Aggregate wire procurement items (skip direct-mate pairs)
    for idx, (a, b) in enumerate(graph.get("wires", []), 1):
        pa, pb = f"{a[0]}/{a[1]}", f"{b[0]}/{b[1]}"
        if pa in direct or pb in direct:
            continue
        spec = wire_specs.get(wire_key((a, b)), {})
        awg, _ = parse_awg(spec.get("gauge"))
        wire_item = WIRE_BY_AWG.get(awg) if awg else None
        length_mm = spec.get("length_mm")
        if wire_item:
            qty_m = round(length_mm / 1000.0, 5) if length_mm is not None else 0.0
            add_bom(
                wire_item["part_number"],
                "线材",
                wire_item["manufacturer"],
                f"{wire_item['awg']} AWG ({wire_item['area_mm2']} mm²) · {wire_item['stranding']} · {wire_item['insulation']}",
                qty_m if length_mm is not None else 1,
                "米" if length_mm is not None else "根（长度待填）",
                "verified" if length_mm is not None else "candidate",
                wire_item["basis"],
                wire_item["version"],
                f"W{idx:02d}",
            )

    counts = {s: sum(1 for r in port_results if r["status"] == s) for s in SELECTION_STATUSES}
    overall = (
        "incompatible" if counts["incompatible"]
        else "insufficient" if counts["insufficient"]
        else "candidate" if counts["candidate"]
        else "verified" if counts["verified"] or counts["direct_mate"]
        else "insufficient"
    )
    return {
        "catalog_version": CATALOG_VERSION,
        "commercial_notice": UNQUERIED_COMMERCIAL,
        "status": overall,
        "status_label": STATUS_LABELS.get(overall, overall),
        "counts": counts,
        "ports": port_results,
        "bom": sorted(bom_acc.values(), key=lambda x: (x["item_type"], x["part_number"], x["status"])),
    }


def selection_bom_rows(report):
    rows = [[
        "类别", "推荐型号", "厂商", "规格与适用线规", "数量", "单位",
        "核实状态", "依据", "版本", "库存", "单价", "关联端口/线号",
    ]]
    for item in report["bom"]:
        rows.append([
            item["item_type"],
            item["part_number"],
            item["manufacturer"],
            item["spec"],
            str(item["quantity"]),
            item["unit"],
            item["status_label"],
            item["basis"],
            item["version"],
            "未查询",
            "未查询",
            " / ".join(item["references"]),
        ])
    return rows


def export_selection(folder, graph):
    """Write verified selection.json and bom_draft.csv into folder."""
    report = analyze_selection(graph)
    json_path = folder / "selection.json"
    text = json.dumps(report, ensure_ascii=False, indent=2)
    json_path.write_text(text, encoding="utf8")
    if json.loads(json_path.read_text(encoding="utf8")) != report:
        raise OSError("Selection JSON verification failed")
    write_csv(folder / "bom_draft.csv", selection_bom_rows(report))
    return report
