"""P7.11 professional multi-branch harness engineering drawing (printable HTML + JSON).

Draws multi-branch trunk/breakout schematics with dimensions, wire IDs, connector
observation directions, terminals, strip lengths, processing notes, and title block.
Missing process bases are explicitly marked '待确认' (never fabricated).
"""
from collections import defaultdict
from html import escape
import json
import textwrap

from .assembly import VIEW_LABELS, STATUS_LABELS, _direct_ports, _faces, _merged_views, _ordered, _pin_status, _review_summary
from .harness import COLOR_SWATCHES, wire_key
from .netlist import require_text
from .routing import analyze_routing
from .selection import analyze_selection

PROCESS_FIELDS = {
    "drawing_no", "revision", "title", "author", "length_tolerance",
    "sleeve_spec", "label_spec", "crimp_standard", "strip_overrides", "notes",
}


def validate_process(cfg, port_key_fn):
    """Validate optional harness.process block for engineering drawing & manufacturing."""
    if not isinstance(cfg, dict):
        raise ValueError("harness.process 必须是 JSON 对象")
    extra = set(cfg) - PROCESS_FIELDS
    if extra:
        raise ValueError(f"harness.process 含未知字段 {sorted(extra)}")
    out = {}
    for field in ("drawing_no", "revision", "title", "author", "length_tolerance",
                  "sleeve_spec", "label_spec", "crimp_standard"):
        if field in cfg and cfg[field] is not None:
            text = require_text(cfg[field], f"harness.process.{field}")
            if len(text) > 160:
                raise ValueError(f"harness.process.{field} 长度超过 160")
            out[field] = text
    if "strip_overrides" in cfg and cfg["strip_overrides"] is not None:
        raw = cfg["strip_overrides"]
        if not isinstance(raw, dict):
            raise ValueError("harness.process.strip_overrides 必须是以连接器端口为键的对象")
        so = {}
        for port, entry in raw.items():
            port_key_fn(port)
            if isinstance(entry, str):
                so[port] = {"strip_mm": require_text(entry, f"strip_overrides[{port}]"), "source": "人工工艺声明"}
            elif isinstance(entry, dict):
                s_mm = require_text(entry.get("strip_mm"), f"strip_overrides[{port}].strip_mm")
                s_src = require_text(entry.get("source"), f"strip_overrides[{port}].source")
                so[port] = {"strip_mm": s_mm, "source": s_src}
            else:
                raise ValueError(f"harness.process.strip_overrides[{port!r}] 格式无效")
        if so:
            out["strip_overrides"] = dict(sorted(so.items()))
    if "notes" in cfg and cfg["notes"] is not None:
        raw_notes = cfg["notes"]
        if not isinstance(raw_notes, list) or not all(isinstance(n, str) and n.strip() for n in raw_notes):
            raise ValueError("harness.process.notes 必须是非空字符串列表")
        out["notes"] = [n.strip()[:240] for n in raw_notes]
    return out


def _wrap_text(text, width=22, max_lines=3):
    if not text:
        return [""]
    lines = textwrap.wrap(str(text), width=width, break_long_words=True, break_on_hyphens=True)
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + [lines[max_lines - 1][:max(1, width - 1)] + "…"]
    return lines or [str(text)]


def build_drawing_model(graph, views_override=None):
    """Assemble structured engineering drawing data consistent with review, selection, routing, and views."""
    if not graph.get("wires"):
        raise ValueError("清单中没有跨板导线，无法生成线束工程图")
    views = _merged_views(graph, views_override)
    summary = _review_summary(graph)
    selection = analyze_selection(graph)
    routing = analyze_routing(graph)
    process = (graph.get("harness") or {}).get("process") or {}
    direct = _direct_ports(graph)
    faces = _faces(graph, views)
    wire_specs = {wire_key(w["endpoints"]): w for w in (graph.get("harness") or {}).get("wires", [])}
    pin_status = _pin_status(graph)
    pins_by_ep = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    pins_by_port = defaultdict(list)
    for p in graph["pins"]:
        pins_by_port[f"{p['board']}/{p['ref']}"].append(p)

    sel_by_port = {p["port"]: p for p in selection["ports"]}
    route_by_wid = {w["wire_id"]: w for w in routing["wires"]}
    strip_overrides = process.get("strip_overrides") or {}

    unconfirmed = []
    # Check process-level bases
    tolerance = process.get("length_tolerance")
    if not tolerance:
        tolerance = "待确认（未声明长度公差依据）"
        unconfirmed.append("长度公差未声明（建议按 IPC/WHMA-A-620 补充）")
    sleeve_spec = process.get("sleeve_spec")
    if not sleeve_spec:
        sleeve_spec = "待确认（未声明护套/波纹管/扎带规范）"
        unconfirmed.append("护套/绑扎工艺未声明")
    label_spec = process.get("label_spec")
    if not label_spec:
        label_spec = "待确认（未声明线号标识规范）"
        unconfirmed.append("线号标签工艺未声明")
    crimp_std = process.get("crimp_standard")
    if not crimp_std:
        crimp_std = "待确认（未声明压接检验标准）"
        unconfirmed.append("压接检验标准未声明")

    # Build per-port drawing descriptors
    used_ports = []
    for a, b in graph["wires"]:
        for ep in (a, b):
            pid = f"{ep[0]}/{ep[1]}"
            if pid not in used_ports:
                used_ports.append(pid)

    port_records = {}
    for pid in used_ports:
        sel = sel_by_port.get(pid, {})
        is_direct = pid in direct
        view = views.get(pid, "front")
        strip_mm = "不适用（直接对插）"
        strip_basis = "直接对插免剥线"
        strip_confirmed = True
        if not is_direct:
            if pid in strip_overrides:
                strip_mm = strip_overrides[pid]["strip_mm"]
                strip_basis = strip_overrides[pid]["source"]
            elif sel.get("terminal") and sel.get("status") == "verified":
                strip_mm = f"{sel['terminal']['strip_mm']} mm"
                strip_basis = sel["terminal"]["crimp_basis"]
            elif sel.get("terminal") and sel.get("status") == "candidate":
                strip_mm = f"待确认（候选参考 {sel['terminal']['strip_mm']} mm）"
                strip_basis = f"候选参考：{sel['terminal']['crimp_basis']}（未核实板端原厂料号）"
                strip_confirmed = False
                unconfirmed.append(f"{pid} 剥线长度与压接端子仅来自候选匹配，待核实板端原厂料号")
            else:
                strip_mm = "待确认（缺少端子剥线依据）"
                strip_basis = "无已核实端子手册依据"
                strip_confirmed = False
                unconfirmed.append(f"{pid} 缺少压接端子与剥线长度工艺依据")
        ordered_pins = _ordered(pins_by_port[pid], view, faces.get(pid))
        port_records[pid] = {
            "port": pid,
            "view": view,
            "view_label": VIEW_LABELS[view],
            "direct_mate": is_direct,
            "pin_count": len(ordered_pins),
            "pin_order": [p["number"] for p in ordered_pins],
            "housing_part": (sel.get("housing") or {}).get("part_number") or ("直接对插" if is_direct else "待确认"),
            "terminal_part": (sel.get("terminal") or {}).get("part_number") or ("直接对插" if is_direct else "待确认"),
            "selection_status": sel.get("status", "insufficient"),
            "strip_mm": strip_mm,
            "strip_basis": strip_basis,
            "strip_confirmed": strip_confirmed,
            "has_layout": pid in faces,
        }

    # Build wire records & group into branches (port pairs)
    wire_records = []
    branches_map = {}
    for idx, (a, b) in enumerate(graph["wires"], 1):
        wid = f"W{idx:02d}"
        pa, pb = f"{a[0]}/{a[1]}", f"{b[0]}/{b[1]}"
        is_direct = pa in direct or pb in direct
        spec = wire_specs.get(wire_key((a, b)), {})
        rinfo = route_by_wid.get(wid, {})
        st = pin_status.get(tuple(a), {"status": "unknown", "reasons": []})["status"]

        if is_direct:
            cut_mm = None
            length_text = "直接对插 · 不裁线"
            length_confirmed = True
        else:
            cut_mm = rinfo.get("effective_mm")
            if cut_mm is not None:
                length_text = f"{cut_mm} mm"
                length_confirmed = True
            else:
                length_text = "待确认"
                length_confirmed = False
                unconfirmed.append(f"{wid} ({pa} ↔ {pb}) 缺少裁线长度")

        rec = {
            "wire_id": wid,
            "endpoint_a": "/".join(a),
            "endpoint_b": "/".join(b),
            "port_a": pa,
            "port_b": pb,
            "pin_a": a[2],
            "pin_b": b[2],
            "net_a": pins_by_ep[tuple(a)]["net"] or "未命名",
            "net_b": pins_by_ep[tuple(b)]["net"] or "未命名",
            "direct_mate": is_direct,
            "color": "" if is_direct else (spec.get("color") or "待确认"),
            "gauge": "" if is_direct else (spec.get("gauge") or "待确认"),
            "cut_length_mm": cut_mm,
            "length_text": length_text,
            "length_source": rinfo.get("effective_source", "未声明"),
            "length_confirmed": length_confirmed,
            "terminal_a": port_records[pa]["terminal_part"],
            "terminal_b": port_records[pb]["terminal_part"],
            "strip_a": port_records[pa]["strip_mm"],
            "strip_b": port_records[pb]["strip_mm"],
            "note": ("直接对插 · 不裁线" if is_direct else (spec.get("note") or "")),
            "review_status": st,
            "review_status_label": STATUS_LABELS[st],
        }
        wire_records.append(rec)

        bkey = (pa, pb) if pa <= pb else (pb, pa)
        br = branches_map.setdefault(bkey, {
            "branch_id": f"BR{len(branches_map) + 1:02d}",
            "port_a": bkey[0],
            "port_b": bkey[1],
            "direct_mate": is_direct,
            "wire_ids": [],
            "wire_lengths_mm": {},
            "path_mm": rinfo.get("path_mm"),
            "margin_mm": rinfo.get("margin_mm"),
            "cut_mm": rinfo.get("cut_mm"),
            "effective_mm": cut_mm,
            "waypoint_ids": rinfo.get("waypoint_ids") or [],
        })
        br["wire_ids"].append(wid)
        br["wire_lengths_mm"][wid] = cut_mm

    for br in branches_map.values():
        lengths = br["wire_lengths_mm"]
        br["mixed_lengths"] = len(set(lengths.values())) > 1
        if br["mixed_lengths"]:
            br["effective_mm"] = None
            br["length_label"] = " · ".join(
                f"{wid} {mm} mm" if mm is not None else f"{wid} 待确认" for wid, mm in lengths.items()
            )
        elif br["direct_mate"]:
            br["length_label"] = "直接对插 · 不裁线"
        elif br["effective_mm"] is None:
            br["length_label"] = "L = 待确认"
        else:
            br["length_label"] = f"L = {br['effective_mm']} mm"
            if br["path_mm"] is not None and br["effective_mm"] == br["cut_mm"]:
                br["length_label"] += f" (路径 {br['path_mm']} + 预留 {br['margin_mm']})"

    # Deduplicate unconfirmed items while preserving order
    dedup_unconfirmed = list(dict.fromkeys(unconfirmed))
    drawing_status = (
        "error" if summary["status"] == "error"
        else "unconfirmed" if (summary["status"] != "no_conflict" or dedup_unconfirmed)
        else "confirmed"
    )
    return {
        "title_block": {
            "drawing_no": process.get("drawing_no") or "DWG-EEMIND-DRAFT",
            "revision": process.get("revision") or "Rev. 0 (草稿)",
            "title": process.get("title") or "多板线束工程图",
            "author": process.get("author") or "待确认",
            "scale": "NTS (非等比示意)",
            "units": "mm",
            "length_tolerance": tolerance,
            "sleeve_spec": sleeve_spec,
            "label_spec": label_spec,
            "crimp_standard": crimp_std,
        },
        "review_summary": summary,
        "drawing_status": drawing_status,
        "unconfirmed_items": dedup_unconfirmed,
        "ports": port_records,
        "branches": list(branches_map.values()),
        "wires": wire_records,
        "notes": process.get("notes") or [],
    }


def _branch_schematic_svg(model):
    """Draw a clean multi-branch engineering harness diagram with trunk, breakouts, dimensions, and wrapped labels."""
    branches = model["branches"]
    if len(branches) > 4:
        return "\n".join(_branch_schematic_svg(dict(model, branches=branches[i:i+4]))
                         for i in range(0, len(branches), 4))
    ports = model["ports"]
    # Pick hub port (highest branch degree) on the left; all connected branches fan out cleanly on the right!
    degree = defaultdict(int)
    for br in branches:
        degree[br["port_a"]] += 1
        degree[br["port_b"]] += 1
    hub_port = max(degree, key=lambda p: (degree[p], -list(ports).index(p)))

    row_h = 112
    top_pad = 54
    height = max(240, top_pad + len(branches) * row_h + 44)
    W = 1040
    hub_x, hub_w = 24, 240
    junc_x = 390
    right_x, right_w = 740, 276

    out = [
        f'<svg class="dwg-svg" viewBox="0 0 {W} {height}" role="img" aria-label="多分支线束工程图尺寸示意">',
        '<defs><marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#1d4ed8"/></marker></defs>',
        '<rect x="1" y="1" width="1038" height="' + str(height - 2) + '" rx="8" fill="#ffffff" stroke="#1e3a5f" stroke-width="1.5"/>',
    ]

    # Compute Y centers for each branch
    branch_ys = [top_pad + i * row_h + 42 for i in range(len(branches))]
    trunk_y = sum(branch_ys) / len(branch_ys)

    # Draw vertical trunk bus if multiple branches share a junction
    if len(branches) > 1:
        out.append(f'<line x1="{junc_x}" y1="{branch_ys[0]:.1f}" x2="{junc_x}" y2="{branch_ys[-1]:.1f}" '
                   f'stroke="#17314a" stroke-width="6" stroke-linecap="round"/>')
        out.append(f'<circle cx="{junc_x}" cy="{trunk_y:.1f}" r="8" fill="#1d4ed8" stroke="#ffffff" stroke-width="2"/>')
        out.append(f'<text x="{junc_x}" y="{branch_ys[0] - 63:.1f}" text-anchor="middle" fill="#17314a" '
                   f'font-size="11.5" font-weight="700" font-family="Consolas,monospace">主干分支点 JNC-01 · 束线示意，非电气短接</text>')

    # Draw each branch leg + dimension line + right connector callout
    left_ports_seen = {}
    for i, br in enumerate(branches):
        y = branch_ys[i]
        pa, pb = br["port_a"], br["port_b"]
        left_p, right_p = (pa, pb) if pa == hub_port else ((pb, pa) if pb == hub_port else (pa, pb))
        left_ports_seen.setdefault(left_p, []).append(y)
        rp = ports[right_p]
        is_direct = br["direct_mate"]

        # Branch wire bundle line from junction to right connector
        stroke_col = "#0f766e" if is_direct else "#17314a"
        dash = ' stroke-dasharray="8 4"' if is_direct else ""
        out.append(f'<line x1="{junc_x}" y1="{y:.1f}" x2="{right_x}" y2="{y:.1f}" '
                   f'stroke="{stroke_col}" stroke-width="4.5"{dash}/>')
        if len(branches) > 1:
            out.append(f'<circle cx="{junc_x}" cy="{y:.1f}" r="5" fill="#ffffff" stroke="#17314a" stroke-width="2"/>')

        # Dimension arrow above branch leg
        dim_y = y - 22
        out.append(f'<line x1="{junc_x + 14}" y1="{dim_y:.1f}" x2="{right_x - 14}" y2="{dim_y:.1f}" '
                   f'stroke="#1d4ed8" stroke-width="1.2" marker-start="url(#arr)" marker-end="url(#arr)"/>')
        len_lbl = br["length_label"]
        if len(len_lbl) > 80:
            len_lbl = "多种裁线长度 · 详见逐线明细表"
        mid_x = (junc_x + right_x) / 2
        if br["mixed_lengths"] and " · " in len_lbl and len(len_lbl) > 41:
            parts = len_lbl.split(" · ")
            split = (len(parts) + 1) // 2
            lines = [" · ".join(parts[:split]), " · ".join(parts[split:])]
            if any(len(line) > 42 for line in lines):
                lines = ["多种裁线长度 · 详见逐线明细表"]
        else:
            lines = _wrap_text(len_lbl, width=41, max_lines=2)
        out.append(f'<rect x="{mid_x - 142:.1f}" y="{dim_y - 11:.1f}" width="284" height="20" rx="4" fill="#eff6ff" stroke="#bfdbfe"/>')
        for li, line in enumerate(lines):
            ly = dim_y + 3 + (li + 1 - len(lines)) * 16
            out.append(f'<text x="{mid_x:.1f}" y="{ly:.1f}" text-anchor="middle" fill="#1e40af" '
                       f'font-size="11" font-weight="700" font-family="Consolas,monospace">{escape(line)}</text>')

        # Wire IDs + branch label below branch leg
        wids = ", ".join(br["wire_ids"])
        sub_lbl = f"{br['branch_id']} · {wids}" + (f" · 经 {'→'.join(br['waypoint_ids'])}" if br.get("waypoint_ids") else "")
        for li, line in enumerate(_wrap_text(sub_lbl, width=38, max_lines=2)):
            out.append(f'<text x="{mid_x:.1f}" y="{y + 18 + li * 14:.1f}" text-anchor="middle" fill="#334155" '
                       f'font-size="11" font-family="Consolas,monospace">{escape(line)}</text>')

        # Right connector box (supports wrapped long labels!)
        box_y = y - 42
        out.append(f'<rect x="{right_x}" y="{box_y:.1f}" width="{right_w}" height="84" rx="8" fill="#f8fafc" stroke="#1e3a5f" stroke-width="1.5"/>')
        out.append(f'<rect x="{right_x}" y="{box_y:.1f}" width="{right_w}" height="24" rx="8" fill="#17314a"/>')
        out.append(f'<rect x="{right_x}" y="{box_y + 16:.1f}" width="{right_w}" height="8" fill="#17314a"/>')
        out.append(f'<text x="{right_x + 10}" y="{box_y + 16:.1f}" fill="#ffffff" font-size="12.5" font-weight="700" font-family="Consolas,monospace">{escape(_wrap_text(right_p, 20, 1)[0])}</text>')
        out.append(f'<text x="{right_x + right_w - 10}" y="{box_y + 16:.1f}" text-anchor="end" fill="#93c5fd" font-size="10.5">{escape(rp["view_label"])}</text>')
        detail_lines = _wrap_text(f"壳体: {rp['housing_part']} | 端子: {rp['terminal_part']}", width=34, max_lines=2)
        for li, dl in enumerate(detail_lines):
            out.append(f'<text x="{right_x + 10}" y="{box_y + 40 + li * 14:.1f}" fill="#1e293b" font-size="11">{escape(dl)}</text>')
        out.append(f'<text x="{right_x + 10}" y="{box_y + 72:.1f}" fill="{"#0f766e" if rp["strip_confirmed"] else "#b45309"}" '
                   f'font-size="11" font-weight="600">剥线: {escape(rp["strip_mm"][:30])}</text>')

    # Draw left hub connector(s) connected to junction
    for lp_id, positions in left_ports_seen.items():
        lp = ports[lp_id]
        ly = trunk_y if len(left_ports_seen) == 1 else positions[0]
        out.append(f'<line x1="{hub_x + hub_w}" y1="{ly:.1f}" x2="{junc_x}" y2="{ly:.1f}" stroke="#17314a" stroke-width="5"/>')
        box_y = ly - 44
        out.append(f'<rect x="{hub_x}" y="{box_y:.1f}" width="{hub_w}" height="88" rx="8" fill="#f8fafc" stroke="#1e3a5f" stroke-width="1.6"/>')
        out.append(f'<rect x="{hub_x}" y="{box_y:.1f}" width="{hub_w}" height="24" rx="8" fill="#17314a"/>')
        out.append(f'<rect x="{hub_x}" y="{box_y + 16:.1f}" width="{hub_w}" height="8" fill="#17314a"/>')
        out.append(f'<text x="{hub_x + 10}" y="{box_y + 16:.1f}" fill="#ffffff" font-size="12.5" font-weight="700" font-family="Consolas,monospace">{escape(_wrap_text(lp_id, 17, 1)[0])}</text>')
        out.append(f'<text x="{hub_x + hub_w - 10}" y="{box_y + 16:.1f}" text-anchor="end" fill="#93c5fd" font-size="10.5">{escape(lp["view_label"])}</text>')
        for li, dl in enumerate(_wrap_text(f"壳体: {lp['housing_part']} | 端子: {lp['terminal_part']}", width=29, max_lines=2)):
            out.append(f'<text x="{hub_x + 10}" y="{box_y + 42 + li * 14:.1f}" fill="#1e293b" font-size="11">{escape(dl)}</text>')
        out.append(f'<text x="{hub_x + 10}" y="{box_y + 76:.1f}" fill="{"#0f766e" if lp["strip_confirmed"] else "#b45309"}" '
                   f'font-size="11" font-weight="600">剥线: {escape(lp["strip_mm"][:26])}</text>')

    out.append("</svg>")
    return "\n".join(out)


def render_drawing(graph, views_override=None):
    """Render a standalone, print-paginated, professional HTML harness engineering drawing."""
    model = build_drawing_model(graph, views_override)
    return render_drawing_model(model), model


def render_drawing_model(model):
    tb = model["title_block"]
    st = model["drawing_status"]

    if st == "error":
        b_cls = "banner err"
        b_title = f"审查冲突（{model['review_summary']['errors']} 项）· 本图仅作排错参考，禁止下发生产"
    elif st == "unconfirmed":
        b_cls = "banner warn"
        b_title = f"工艺或审查信息待确认（{len(model['unconfirmed_items'])} 项工艺待确认）· 生产前须补齐依据"
    else:
        b_cls = "banner ok"
        b_title = "工程图各项端点、针号、视向、分支长度与工艺依据已核对（实际试产前仍须首件检验）"

    if model.get("draft"):
        b_cls = "banner warn"
        b_title = "草稿 · 禁止直接投产 · " + b_title

    wire_rows = []
    for w in model["wires"]:
        c_hex = COLOR_SWATCHES.get(w["color"], (None, None))[1]
        swatch = f'<span class="swatch" style="background:{c_hex}"></span>' if c_hex else ""
        wire_rows.append(
            f"<tr><td class=\"mono\"><strong>{escape(w['wire_id'])}</strong></td>"
            f"<td class=\"mono\">{escape(w['endpoint_a'])}<div class=\"sub\">{escape(w['net_a'])}</div></td>"
            f"<td><div class=\"mono\">{escape(w['terminal_a'])}</div><div class=\"sub\">剥线: {escape(w['strip_a'])}</div></td>"
            f"<td class=\"mono\">{escape(w['endpoint_b'])}<div class=\"sub\">{escape(w['net_b'])}</div></td>"
            f"<td><div class=\"mono\">{escape(w['terminal_b'])}</div><div class=\"sub\">剥线: {escape(w['strip_b'])}</div></td>"
            f"<td>{swatch}{escape(w['color'] or '—')}</td>"
            f"<td class=\"mono\">{escape(w['gauge'] or '—')}</td>"
            f"<td class=\"mono\"><strong>{escape(w['length_text'])}</strong><div class=\"sub\">{escape(w['length_source'])}</div></td>"
            f"<td>{escape(w['note'] or '—')}</td>"
            f"<td><span class=\"badge {w['review_status']}\">{escape(w['review_status_label'])}</span></td></tr>"
        )

    port_cards = []
    for pid, pr in model["ports"].items():
        port_cards.append(
            f"<div class=\"port-card\"><div class=\"port-head\"><strong class=\"mono\">{escape(pid)}</strong>"
            f"<span>{escape(pr['view_label'])}</span></div>"
            f"<div class=\"port-body\">"
            f"<div><b>壳体：</b><span class=\"mono\">{escape(pr['housing_part'])}</span></div>"
            f"<div><b>端子：</b><span class=\"mono\">{escape(pr['terminal_part'])}</span></div>"
            f"<div><b>剥线长度：</b><span>{escape(pr['strip_mm'])}</span></div>"
            f"<div><b>工艺依据：</b><span>{escape(pr['strip_basis'])}</span></div>"
            f"<div><b>视向针序：</b><span class=\"mono\">{escape(' → '.join(pr['pin_order']))}</span></div>"
            f"</div></div>"
        )

    unconfirmed_html = ""
    if model["unconfirmed_items"]:
        unconfirmed_html = (
            "<div class=\"unconf\"><strong>待确认工艺清单（补全依据前不得作已确认生产图）</strong><ul>"
            + "".join(f"<li>{escape(x)}</li>" for x in model["unconfirmed_items"])
            + "</ul></div>"
        )

    notes_list = [
        f"长度公差：{tb['length_tolerance']}",
        f"护套与绑扎：{tb['sleeve_spec']}",
        f"线号标识：{tb['label_spec']}",
        f"压接检验标准：{tb['crimp_standard']}",
        "物理针号以连接器本体丝印和原工程网表为准；正视（插接面）与背视（进线面）切换仅影响视图方向。",
        *model["notes"],
    ]

    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(tb['drawing_no'])} · {escape(tb['title'])}</title>
<style>
@page{{size:A4 landscape;margin:10mm}}
*{{box-sizing:border-box}}body{{margin:0;background:#eef3f8;color:#12253a;font:13px/1.55 'Segoe UI','Microsoft YaHei',sans-serif}}
main{{max-width:1180px;margin:auto;padding:22px 2.5% 36px}}
.sheet{{background:#fff;border:2px solid #16304b;border-radius:10px;padding:18px 20px;box-shadow:0 4px 18px rgba(15,35,60,.08)}}
.banner{{padding:12px 16px;border-radius:8px;margin-bottom:14px;border:1px solid #cbd5e1}}
.banner.ok{{background:#e6f7f2;border-color:#99e0cd;color:#065f46}}
.banner.warn{{background:#fff7e6;border-color:#f3d28e;color:#8a4f07}}
.banner.err{{background:#fff1f2;border-color:#f6b8c0;color:#9f1239}}
.dwg-wrap{{overflow:auto;margin:10px 0 18px}}.dwg-svg{{display:block;width:100%;min-width:780px}}
h2{{font-size:15.5px;color:#16304b;margin:18px 0 8px;padding-bottom:4px;border-bottom:1.5px solid #cbd5e1}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;table-layout:auto}}
thead{{display:table-header-group}}
th,td{{padding:7px 8px;border:1px solid #cbd5e1;vertical-align:top;overflow-wrap:anywhere}}
th{{background:#f1f5f9;color:#1e3a5f;font-weight:700;text-align:left;white-space:nowrap}}
tr{{break-inside:avoid}}
.mono{{font-family:Consolas,'SFMono-Regular',monospace}}
.sub{{color:#52667d;font-size:11px;margin-top:2px}}
.swatch{{display:inline-block;width:10px;height:10px;border-radius:50%;border:1px solid #475569;margin-right:5px;vertical-align:-1px}}
.badge{{display:inline-block;padding:1px 7px;border-radius:5px;font-size:11.5px;font-weight:700;white-space:nowrap}}
.badge.no_conflict{{background:#e6f7f2;color:#066d5c}}.badge.unknown{{background:#fff3d6;color:#8a4f07}}.badge.error{{background:#ffe4e6;color:#9f1239}}
.port-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:10px;margin-bottom:14px}}
.port-card{{border:1px solid #cbd5e1;border-radius:8px;overflow:hidden;break-inside:avoid}}
.port-head{{background:#16304b;color:#fff;padding:7px 11px;display:flex;justify-content:space-between;gap:8px;font-size:12.5px}}
.port-body{{padding:9px 11px;font-size:12px;display:grid;gap:4px}}
.unconf{{background:#fffbeb;border:1px solid #f59e0b;border-radius:8px;padding:10px 14px;margin:12px 0;color:#92400e}}
.unconf ul,.notes{{margin:6px 0 0;padding-left:18px}}
.titleblock{{margin-top:18px;border:2px solid #16304b;border-radius:6px;overflow:hidden;break-inside:avoid}}
.titleblock table{{margin:0}}.titleblock td{{border-color:#94a3b8;padding:6px 10px}}
.tb-brand{{background:#16304b;color:#fff;font-weight:700;font-size:15px;letter-spacing:1px}}
@media print{{
  body{{background:#fff}}main{{padding:0;max-width:none}}.sheet{{border:none;box-shadow:none;padding:0}}
  .dwg-wrap{{overflow:visible}}.dwg-svg{{min-width:0;break-inside:avoid}}
  .port-grid{{grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}}
  .port-card,.titleblock{{overflow-wrap:anywhere}}
  .port-head,.port-body{{font-size:11px;padding:5px 7px}}
  .wire-title{{break-before:page}}
  th,td{{padding:4px 6px}}table{{font-size:11.5px}}
  .finish{{break-inside:avoid}} .finish h2,.titleblock{{margin-top:10px}}
  .sub{{font-size:10px}}
  .swatch,.port-head,.tb-brand,.banner{{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
  h2{{break-after:avoid}}
}}
</style>
<main><div class="sheet">
<div class="{b_cls}"><strong>{escape(b_title)}</strong></div>
<h2>1. 多分支线束尺寸与端子总图</h2>
<div class="dwg-wrap">{_branch_schematic_svg(model)}</div>
{unconfirmed_html}
<h2>2. 连接器观察方向、壳体、端子与剥线工艺</h2>
<div class="port-grid">{''.join(port_cards)}</div>
<h2 class="wire-title">3. 逐根线号、端子、剥线与裁线明细表</h2>
<table><thead><tr>
  <th>线号</th><th>端 A（板/位号/针）</th><th>端 A 端子与剥线</th>
  <th>端 B（板/位号/针）</th><th>端 B 端子与剥线</th>
  <th>线色</th><th>线径</th><th>裁线长度与来源</th><th>备注</th><th>审查</th>
</tr></thead><tbody>{''.join(wire_rows)}</tbody></table>
<section class="finish"><h2>4. 加工与检验说明</h2>
<ol class="notes">{''.join(f'<li>{escape(n)}</li>' for n in notes_list)}</ol>
<div class="titleblock"><table>
  <tr><td class="tb-brand" rowspan="2">EEMind 工程图</td>
      <td><b>图号</b><div class="mono">{escape(tb['drawing_no'])}</div></td>
      <td><b>版本</b><div class="mono">{escape(tb['revision'])}</div></td>
      <td><b>比例 / 单位</b><div>{escape(tb['scale'])} · {escape(tb['units'])}</div></td>
      <td><b>编制</b><div>{escape(tb['author'])}</div></td></tr>
  <tr><td colspan="2"><b>图名</b><div>{escape(tb['title'])}</div></td>
      <td><b>分支 / 导线数</b><div class="mono">{len(model['branches'])} 分支 · {len(model['wires'])} 条连接</div></td>
      <td><b>状态</b><div>{'草稿' if model.get('draft') else '已核对' if st == 'confirmed' else '冲突禁止生产' if st == 'error' else '待确认'}</div></td></tr>
</table></div></section>
</div></main></html>"""


def export_drawing(folder, graph, views_override=None):
    """Write verified drawing.html and drawing.json into folder."""
    model = build_drawing_model(graph, views_override)
    return write_drawing_model(folder, model)


def write_drawing_model(folder, model):
    html = render_drawing_model(model)
    html_path = folder / "drawing.html"
    html_path.write_text(html, encoding="utf8")
    if html_path.read_text(encoding="utf8") != html:
        raise OSError("Drawing HTML verification failed")
    json_path = folder / "drawing.json"
    json_path.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(json_path.read_text(encoding="utf8")) != model:
        raise OSError("Drawing JSON verification failed")
    return model
