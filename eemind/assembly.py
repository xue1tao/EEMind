"""Self-contained, print-ready harness assembly drawing (HTML) and cut-list (CSV).

Connector view direction changes visual ordering only; physical pin numbers and
connectivity never change. Wire color, gauge, length, and notes are assembly records
and never override or imply electrical ratings or pass/fail status.
"""
from collections import defaultdict
from html import escape
import re

from .harness import COLOR_SWATCHES, validate_harness_structure, wire_key
from .layout import face
from .solution import write_csv


VIEW_LABELS = {
    "front": "正视 · 插接面",
    "rear": "背视 · 进线面",
}
STATUS_LABELS = {
    "error": "冲突",
    "unknown": "待确认",
    "no_conflict": "未见冲突",
}
STATUS_RANK = {"no_conflict": 0, "unknown": 1, "error": 2}
STATUS_COLORS = {"no_conflict": "#0c8b78", "unknown": "#b97008", "error": "#c82d39"}


def _pin_sort_key(number):
    return [(0, int(part)) if part.isdecimal() else (1, part.lower())
            for part in re.split(r"(\d+)", str(number))]


def _port_id(ep):
    return f"{ep[0]}/{ep[1]}"


def _direct_ports(graph):
    return {p for mate in graph.get("harness", {}).get("mates", []) for p in mate["ports"]}


def _record(a, b, specs, direct_ports):
    spec = specs.get(wire_key((a, b)), {})
    if _port_id(a) in direct_ports or _port_id(b) in direct_ports:
        return {"note": "直接对插 · 不裁线" + (" · " + spec["note"] if spec.get("note") else "")}
    return spec


def _ep_label(ep):
    return "/".join(ep)


def _role_text(pin):
    fact = pin.get("declaration")
    if not fact:
        return "未声明"
    parts = [fact["protocol"], fact["signal"]]
    if fact.get("spi_role"):
        parts.append(fact["spi_role"])
    if fact.get("drive"):
        parts.append(fact["drive"])
    state = {"declared": "", "stale": "（网名已变）", "conflict": "（与名称冲突）"}[fact["status"]]
    return " ".join(parts) + state


def _color_display(code):
    if not code:
        return "—"
    entry = COLOR_SWATCHES.get(code)
    return f"{code}（{entry[0]}）" if entry else code


def _merged_views(graph, views_override=None):
    views = dict((graph.get("harness") or {}).get("views", {}))
    if views_override:
        parsed = validate_harness_structure({"views": views_override})["views"]
        ports = {f"{p['board']}/{p['ref']}" for p in graph["pins"]}
        for port in parsed:
            if port not in ports:
                raise ValueError(f"观察方向引用了未知连接器 {port!r}")
        views.update(parsed)
    return views


def _pin_status(graph):
    """Map each endpoint tuple to its worst review status and finding summaries."""
    by_pin = {}
    for row in graph.get("review", []):
        group_ids = row.get("groups") or [row["group"]]
        status = row["status"]
        reasons = [f"{f['code']} {f['reason']}" for f in row["findings"] if f["level"] != "info"]
        affected = ([row["endpoints"]] if row.get("kind") == "mating" else
                    [graph["groups"][gid - 1] for gid in group_ids])
        for group in affected:
            for ep in group:
                k = tuple(ep)
                prev = by_pin.get(k)
                if prev is None or STATUS_RANK[status] > STATUS_RANK[prev["status"]]:
                    by_pin[k] = {"status": status, "reasons": list(reasons)}
                elif status == prev["status"]:
                    for r in reasons:
                        if r not in prev["reasons"]:
                            prev["reasons"].append(r)
    return by_pin


def _review_summary(graph):
    rows = graph.get("review", [])
    errors = sum(r["status"] == "error" for r in rows)
    unknown = sum(r["status"] == "unknown" for r in rows)
    ok = sum(r["status"] == "no_conflict" for r in rows)
    if not graph.get("wires"):
        status = "empty"
    elif errors:
        status = "error"
    elif unknown or not rows:
        status = "unknown"
    else:
        status = "no_conflict"
    issues = []
    for row in rows:
        if row["status"] == "no_conflict":
            continue
        for f in row["findings"]:
            if f["level"] != "info":
                issues.append({"level": f["level"], "code": f["code"], "reason": f["reason"]})
    return {"status": status, "errors": errors, "unknown": unknown, "no_conflict": ok, "issues": issues}


def _connector_pairs(wires):
    groups = {}
    for idx, wire in enumerate(wires, 1):
        a, b = wire
        pa, pb = _port_id(a), _port_id(b)
        direct, rev = (pa, pb), (pb, pa)
        if direct in groups:
            groups[direct].append((idx, a, b))
        elif rev in groups:
            groups[rev].append((idx, b, a))
        else:
            groups[direct] = [(idx, a, b)]
    return list(groups.items())


def _faces(graph, views):
    return {port: face(layout, views.get(port, "front"))
            for port, layout in graph.get("harness", {}).get("layouts", {}).items()}


def _ordered(pins, view, geometry):
    if geometry:
        pos = geometry["positions"]
        return sorted(pins, key=lambda p: (pos[p["number"]]["row"], pos[p["number"]]["col"]))
    return sorted(pins, key=lambda p: _pin_sort_key(p["number"]), reverse=view == "rear")


def _face_card(port, view, layout, geometry, wire_numbers):
    grid = geometry["grid"]
    edge = {"left": "左", "right": "右", "top": "上", "bottom": "下"}.get(geometry["edge"], "未标注")
    summary = [f"{len(grid)} 行 × {len(grid[0])} 列", f"键位 {edge}"]
    if "pitch_mm" in layout:
        dx, dy = layout["pitch_mm"]
        summary.append(f"列距 {dx or '—'} / 行距 {dy or '—'} mm")
    if layout.get("source"):
        summary.append(escape(layout["source"]))
    out = [f'<div class="card face-card"><div class="card-head"><strong>{escape(port)} · '
           f'{VIEW_LABELS[view]}</strong><span>{" · ".join(summary)}</span></div>']
    board, ref = port.split("/", 1)
    # Split wide parts into labelled column bands rather than clipping printed pins.
    for start in range(0, len(grid[0]), 8):
        cols = range(start, min(start + 8, len(grid[0])))
        out.append('<table class="face-grid"><thead><tr><th>↑</th>')
        out.extend(f'<th>C{x+1}</th>' for x in cols)
        out.append('</tr></thead><tbody>')
        for y, row in enumerate(grid, 1):
            out.append(f'<tr><th>R{y}</th>')
            for x in cols:
                num = row[x]
                if num is None:
                    out.append('<td class="vacant">× 缺位</td>')
                    continue
                idx = wire_numbers.get((board, ref, num))
                wire = f"W{idx:02d}" if idx else "未接"
                marker = ' class="first"' if num == "1" else ""
                out.append(f'<td{marker} data-slot="R{y}C{x+1}"><b>{escape(num)}</b><small>{wire}</small></td>')
            out.append('</tr>')
        out.append('</tbody></table>')
    return "".join(out) + "</div>"


def _pair_svg(pair_key, entries, pins_by_port, boards_by_id, wire_specs, pin_status, views, all_wire_peer, faces):
    left_port, right_port = pair_key
    left_view = views.get(left_port, "front")
    right_view = views.get(right_port, "front")

    left_pins = _ordered(pins_by_port[left_port], left_view, faces.get(left_port))
    right_pins = _ordered(pins_by_port[right_port], right_view, faces.get(right_port))
    rows = max(len(left_pins), len(right_pins), 1)
    row_h = 44
    top_y = 122
    height = top_y + rows * row_h + 30

    left_y = {(p["board"], p["ref"], p["number"]): top_y + i * row_h for i, p in enumerate(left_pins)}
    right_y = {(p["board"], p["ref"], p["number"]): top_y + i * row_h for i, p in enumerate(right_pins)}
    pair_ends = {tuple(a) for _, a, _ in entries} | {tuple(b) for _, _, b in entries}

    out = [f'<svg class="asm-svg" viewBox="0 0 980 {height}" role="img" '
           f'aria-label="{escape(left_port)} 与 {escape(right_port)} 线束装配图">']

    def draw_housing(x, port, view, pin_list, side):
        board_id, ref = port.split("/", 1)
        board = boards_by_id[board_id]
        box_h = height - 40
        is_rear = view == "rear"
        badge_bg = "#fff2d8" if is_rear else "#e5f6f2"
        badge_fg = "#8b4b00" if is_rear else "#0a6b5e"
        terminal_x = x if side else x + 292
        pin1_idx = next((i for i, p in enumerate(pin_list) if p["number"] == "1"), None)
        out.append(f'<rect x="{x}" y="18" width="292" height="{box_h}" rx="12" '
                   f'fill="#fbfcfe" stroke="#9fb2c7" stroke-width="1.5"/>')
        out.append(f'<rect x="{x}" y="18" width="292" height="74" rx="12" fill="#17314a"/>')
        out.append(f'<rect x="{x}" y="76" width="292" height="16" fill="#17314a"/>')
        out.append(f'<text x="{x+16}" y="44" fill="#ffffff" font-size="16" font-weight="700">'
                   f'{escape(board_id)} / {escape(ref)}</text>')
        out.append(f'<text x="{x+16}" y="65" fill="#bdd0e4" font-size="12">'
                   f'{escape(board["project"])}</text>')
        out.append(f'<rect x="{x+164}" y="28" width="114" height="24" rx="12" fill="{badge_bg}"/>')
        out.append(f'<text x="{x+221}" y="44" text-anchor="middle" fill="{badge_fg}" '
                   f'font-size="11.5" font-weight="700">{VIEW_LABELS[view]}</text>')
        out.append(f'<text x="{x+278}" y="78" text-anchor="end" fill="#8fb3d1" font-size="11">'
                   f'{"针序镜像 · 物理针号不变" if is_rear else "标准针序 · 物理针号"}</text>')
        if pin1_idx is not None:
            py1 = top_y + pin1_idx * row_h
            mx = x + 286 if side else x + 6
            out.append(f'<circle cx="{mx}" cy="{py1}" r="4.5" fill="#d97706">'
                       f'<title>Pin 1 定位标记</title></circle>')
        for i, p in enumerate(pin_list):
            ep = (p["board"], p["ref"], p["number"])
            py = top_y + i * row_h
            in_pair = ep in pair_ends
            other_peer = all_wire_peer.get(ep)
            external = (other_peer is not None) and not in_pair
            st = pin_status.get(ep, {}).get("status", "unknown") if in_pair else None
            dot_stroke = STATUS_COLORS[st] if st else "#b7c4d3"
            row_fill = "#ffffff" if in_pair else "#f4f7fa"
            out.append(f'<rect x="{x+8}" y="{py-16}" width="276" height="32" rx="6" fill="{row_fill}" '
                       f'stroke="{"#d9e3ee" if in_pair else "#edf1f5"}"/>')
            num_x = x + (16 if side else 240)
            out.append(f'<rect x="{num_x}" y="{py-11}" width="36" height="22" rx="5" '
                       f'fill="{"#1e3a5f" if in_pair else "#dde6f0"}"/>')
            out.append(f'<text x="{num_x+18}" y="{py+4}" text-anchor="middle" '
                       f'fill="{"#ffffff" if in_pair else "#54677c"}" font-size="13" font-weight="700" '
                       f'font-family="Consolas,monospace">{escape(p["number"])}</text>')
            net_text = p["net"] or "未命名"
            if external:
                sub = f"接至 {_ep_label(other_peer)}"
            elif not in_pair:
                sub = "空脚 / 未连"
            else:
                sub = _role_text(p)
            text_x = x + (60 if side else 230)
            anchor = "start" if side else "end"
            out.append(f'<text x="{text_x}" y="{py-1}" text-anchor="{anchor}" '
                       f'fill="{"#172b42" if in_pair else "#6b7d92"}" font-size="12.5" font-weight="600" '
                       f'font-family="Consolas,monospace">{escape(net_text[:22])}</text>')
            out.append(f'<text x="{text_x}" y="{py+12}" text-anchor="{anchor}" '
                       f'fill="{"#4d647d" if in_pair else "#8999ab"}" font-size="10.5">{escape(sub[:24])}</text>')
            out.append(f'<circle cx="{terminal_x}" cy="{py}" r="5" fill="#ffffff" '
                       f'stroke="{dot_stroke}" stroke-width="2.5"/>')

    # Draw wires first, then collision-free spec pills on top.
    wire_svg = []
    pill_items = []
    for idx, a, b in entries:
        y1 = left_y[tuple(a)]
        y2 = right_y[tuple(b)]
        spec = wire_specs.get(wire_key((a, b)), {})
        st = pin_status.get(tuple(a), {"status": "unknown", "reasons": []})["status"]
        st_color = STATUS_COLORS[st]
        swatch_hex = COLOR_SWATCHES.get(spec.get("color", ""), (None, None))[1]
        stroke = swatch_hex or st_color
        # White/yellow wires need a dark outline for visibility on light paper background.
        halo = "#334155" if spec.get("color") in ("WH", "YE") else "#ffffff"
        d = f"M310 {y1} H376 C468 {y1} 512 {y2} 604 {y2} H670"
        dash = ' stroke-dasharray="7 4"' if st != "no_conflict" else ""
        wire_svg.append(f'<path d="{d}" fill="none" stroke="{halo}" stroke-width="7.5" stroke-linecap="round"/>')
        wire_svg.append(f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="3.2"{dash} stroke-linecap="round"/>')

        parts = [f"W{idx:02d}"]
        if spec.get("color"):
            parts.append(spec["color"])
        if spec.get("gauge"):
            parts.append(spec["gauge"])
        if spec.get("length_mm") is not None:
            parts.append(f"{spec['length_mm']}mm")
        tag = " · ".join(parts)
        pill_items.append({
            "x": 456.0,
            "y": y1 + 0.156 * (y2 - y1),
            "tag": tag,
            "st": st,
            "st_color": st_color,
            "swatch_hex": swatch_hex,
        })

    pill_items.sort(key=lambda it: it["y"])
    for i in range(1, len(pill_items)):
        if pill_items[i]["y"] - pill_items[i - 1]["y"] < 26:
            pill_items[i]["y"] = pill_items[i - 1]["y"] + 26
    for it in pill_items:
        mid_x, mid_y, tag = it["x"], it["y"], it["tag"]
        st, st_color, swatch_hex = it["st"], it["st_color"], it["swatch_hex"]
        pill_w = max(62, min(192, len(tag) * 7 + 30))
        wire_svg.append(f'<rect x="{mid_x - pill_w/2:.1f}" y="{mid_y - 11:.1f}" width="{pill_w}" height="22" '
                        f'rx="11" fill="#ffffff" stroke="{st_color}" stroke-width="1.4"/>')
        if swatch_hex:
            wire_svg.append(f'<circle cx="{mid_x - pill_w/2 + 11:.1f}" cy="{mid_y:.1f}" r="4.5" '
                            f'fill="{swatch_hex}" stroke="#64748b" stroke-width="0.8"/>')
            tx = mid_x + 4
        else:
            tx = mid_x - 3
        wire_svg.append(f'<text x="{tx:.1f}" y="{mid_y + 4:.1f}" text-anchor="middle" fill="#172c44" '
                        f'font-size="11" font-weight="600" font-family="Consolas,monospace">{escape(tag)}</text>')
        if st != "no_conflict":
            mark = "!" if st == "error" else "?"
            wire_svg.append(f'<circle cx="{mid_x + pill_w/2 - 2:.1f}" cy="{mid_y - 8:.1f}" r="7.5" fill="{st_color}"/>')
            wire_svg.append(f'<text x="{mid_x + pill_w/2 - 2:.1f}" y="{mid_y - 4.5:.1f}" text-anchor="middle" '
                            f'fill="#ffffff" font-size="10" font-weight="700">{mark}</text>')

    draw_housing(18, left_port, left_view, left_pins, False)
    draw_housing(670, right_port, right_view, right_pins, True)
    out.extend(wire_svg)
    out.append("</svg>")
    return "\n".join(out)


def render_assembly(graph, views_override=None):
    """Render a standalone, script-free, printable HTML harness assembly drawing."""
    if not graph.get("wires"):
        raise ValueError("清单中没有跨板导线，无法生成线束装配图")
    views = _merged_views(graph, views_override)
    summary = _review_summary(graph)
    pins_by_ep = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    pins_by_port = defaultdict(list)
    for p in graph["pins"]:
        pins_by_port[f"{p['board']}/{p['ref']}"].append(p)
    boards_by_id = {b["id"]: b for b in graph["boards"]}
    wire_specs = {wire_key(w["endpoints"]): w for w in (graph.get("harness") or {}).get("wires", [])}
    pin_status = _pin_status(graph)
    all_wire_peer = {}
    wire_num_by_ep = {}
    for idx, (a, b) in enumerate(graph["wires"], 1):
        all_wire_peer[tuple(a)] = b
        all_wire_peer[tuple(b)] = a
        wire_num_by_ep[tuple(a)] = idx
        wire_num_by_ep[tuple(b)] = idx

    pairs = _connector_pairs(graph["wires"])
    direct = _direct_ports(graph)
    wire_specs = {wire_key(w): _record(*w, wire_specs, direct) for w in graph["wires"]}
    used_ports = []
    for pa, pb in (k for k, _ in pairs):
        for p in (pa, pb):
            if p not in used_ports:
                used_ports.append(p)

    if summary["status"] == "error":
        banner_cls = "banner error"
        banner_title = f"存在审查冲突（{summary['errors']} 项）· 禁止按此图直接装配"
        banner_note = "以下线束图仅用于定位与排错，不能作为可上电装配依据。"
    elif summary["status"] == "unknown":
        banner_cls = "banner unknown"
        banner_title = f"审查待确认（{summary['unknown']} 项）· 信息不足，装配前须补全声明"
        banner_note = "请核实原理图、配接关系与器件规格后再装配。"
    else:
        banner_cls = "banner ok"
        banner_title = f"已实现规则未见冲突（{summary['no_conflict']} 项已核对）"
        banner_note = "仅覆盖已声明参数与已实现规则；实际压接与上电前仍须核对实物防呆朝向与器件额定值。"

    issues_html = ""
    if summary["issues"]:
        items = "".join(f"<li><code>{escape(it['code'])}</code> {escape(it['reason'])}</li>"
                        for it in summary["issues"])
        issues_html = f'<ul class="issues">{items}</ul>'

    faces = _faces(graph, views)
    layouts = graph.get("harness", {}).get("layouts", {})
    mate_html = ""
    for mate in graph.get("harness", {}).get("mates", []):
        pa, pb = map(escape, mate["ports"])
        source = escape(mate.get("source", "未标注"))
        mate_html += (f'<p><b>直接对插 · 不裁线</b>　{pa} ↔ {pb} · 以 {pa} 为准，'
                      f'将 {pb} 的插接面左右镜像后顺时针转 {mate["rotation_deg"]}°。依据：{source}</p>')
    face_html = ""
    if faces:
        cards = []
        for port in used_ports:
            if port in faces:
                cards.append(_face_card(port, views.get(port, "front"), layouts[port],
                                        faces[port], wire_num_by_ep))
            else:
                cards.append(f'<p>{escape(port)} 未声明布局，仅显示逻辑针序。</p>')
        face_html = ('<h2>连接器物理针位</h2><p>按清单声明，非等比。保持顶边朝上，背视左右镜像。'
                     '× 表示缺位，未接表示存在针脚但没有跨板导线。下方接线图为逐行展开示意。</p>'
                     + ''.join(cards))
    diagrams_html = []
    for pair_key, entries in pairs:
        pa, pb = pair_key
        diagrams_html.append(
            f'<div class="card pair-card"><div class="card-head"><strong>{escape(pa)} ↔ {escape(pb)}</strong>'
            f'<span>{len(entries)} 条连接 · 左端 {VIEW_LABELS[views.get(pa, "front")]} · '
            f'右端 {VIEW_LABELS[views.get(pb, "front")]}</span></div>'
            f'<div class="svg-wrap">'
            + _pair_svg(pair_key, entries, pins_by_port, boards_by_id, wire_specs, pin_status, views, all_wire_peer, faces)
            + '</div></div>'
        )

    # Cut-list rows
    wire_rows = []
    spec_groups = defaultdict(lambda: {"count": 0, "length_sum": 0.0, "length_known": 0})
    for idx, (a, b) in enumerate(graph["wires"], 1):
        pa, pb = pins_by_ep[tuple(a)], pins_by_ep[tuple(b)]
        spec = wire_specs[wire_key((a, b))]
        st_info = pin_status.get(tuple(a), {"status": "unknown", "reasons": []})
        st = st_info["status"]
        color_code = spec.get("color", "")
        swatch_hex = COLOR_SWATCHES.get(color_code, (None, None))[1]
        swatch = (f'<span class="swatch" style="background:{swatch_hex}"></span>' if swatch_hex else "")
        color_cell = swatch + escape(_color_display(color_code))
        gauge_cell = escape(spec.get("gauge", "—"))
        len_val = spec.get("length_mm")
        len_cell = escape(f"{len_val} mm") if len_val is not None else "—"
        note_cell = escape(spec.get("note", "—"))
        status_cell = f'<span class="badge {st}">{STATUS_LABELS[st]}</span>'
        wire_rows.append(
            f"<tr><td class=\"mono\">W{idx:02d}</td>"
            f"<td class=\"mono\">{escape(_ep_label(a))}</td>"
            f"<td><span class=\"mono\">{escape(pa['net'] or '未命名')}</span><br><small>{escape(_role_text(pa))}</small></td>"
            f"<td class=\"mono\">{escape(_ep_label(b))}</td>"
            f"<td><span class=\"mono\">{escape(pb['net'] or '未命名')}</span><br><small>{escape(_role_text(pb))}</small></td>"
            f"<td>{color_cell}</td><td>{gauge_cell}</td><td class=\"mono\">{len_cell}</td>"
            f"<td>{note_cell}</td><td>{status_cell}</td></tr>"
        )
        if color_code or spec.get("gauge") or len_val is not None:
            gkey = (color_code or "未指定", spec.get("gauge") or "未指定")
            spec_groups[gkey]["count"] += 1
            if len_val is not None:
                spec_groups[gkey]["length_sum"] += float(len_val)
                spec_groups[gkey]["length_known"] += 1

    bom_html = ""
    if spec_groups:
        bom_rows = []
        for (color_code, gauge), info in sorted(spec_groups.items()):
            swatch_hex = COLOR_SWATCHES.get(color_code, (None, None))[1]
            swatch = (f'<span class="swatch" style="background:{swatch_hex}"></span>' if swatch_hex else "")
            if info["length_known"] == 0:
                total_len = "未填写长度"
            elif info["length_known"] == info["count"]:
                val = info["length_sum"]
                total_len = f"{int(val) if val.is_integer() else round(val, 2)} mm"
            else:
                val = info["length_sum"]
                num = int(val) if val.is_integer() else round(val, 2)
                total_len = f"{num} mm（{info['length_known']}/{info['count']} 根已填）"
            bom_rows.append(
                f"<tr><td>{swatch}{escape(_color_display(color_code) if color_code != '未指定' else '未指定')}</td>"
                f"<td>{escape(gauge)}</td><td class=\"mono\">{info['count']} 根</td>"
                f"<td class=\"mono\">{escape(total_len)}</td></tr>"
            )
        bom_html = (
            '<h2>线材规格汇总（装配参考 · 非载流能力依据）</h2>'
            '<div class="card"><table><thead><tr><th>线色</th><th>线径</th><th>根数</th><th>已填总长度</th></tr></thead>'
            f'<tbody>{"".join(bom_rows)}</tbody></table></div>'
        )

    # Per-connector pinout tables ordered by chosen viewing direction
    port_cards = []
    for port in used_ports:
        view = views.get(port, "front")
        board_id, ref = port.split("/", 1)
        board = boards_by_id[board_id]
        items = _ordered(pins_by_port[port], view, faces.get(port))
        sample_pin = items[0]
        meta = " · ".join(filter(None, [
            board["project"],
            f"图页 {sample_pin['page']}" if sample_pin.get("page") else None,
            sample_pin.get("footprint") or None,
            sample_pin.get("supplier_part") or None,
        ]))
        prows = []
        for p in items:
            ep = (p["board"], p["ref"], p["number"])
            peer = all_wire_peer.get(ep)
            if peer:
                wnum = wire_num_by_ep[ep]
                spec = wire_specs.get(wire_key((ep, peer)), {})
                detail = " / ".join(filter(None, [f"W{wnum:02d}", spec.get("color"), spec.get("gauge")]))
                dest = f"{_ep_label(peer)}（{detail}）"
            else:
                dest = "空脚 / 未连"
            prows.append(
                f"<tr><td class=\"mono\">{escape(p['number'])}</td>"
                f"<td class=\"mono\">{escape(p['net'] or '未命名')}</td>"
                f"<td>{escape(_role_text(p))}</td><td class=\"mono\">{escape(dest)}</td></tr>"
            )
        port_cards.append(
            f'<div class="card"><div class="card-head"><strong>{escape(port)} · {VIEW_LABELS[view]}</strong>'
            f'<span>{escape(meta)}</span></div>'
            f'<table><thead><tr><th>物理针号</th><th>板内网络</th><th>声明角色</th><th>对端与线号</th></tr></thead>'
            f'<tbody>{"".join(prows)}</tbody></table></div>'
        )

    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EEMind · 线束装配图</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6fa;color:#172b42;font:14px/1.6 'Segoe UI','Microsoft YaHei',sans-serif}}
main{{max-width:1120px;margin:auto;padding:28px 3% 44px}}
header{{background:#142d46;color:#fff;padding:22px 26px;border-radius:14px;display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap}}
header b{{color:#78e6d0;letter-spacing:2px;font-size:12px}}h1{{margin:4px 0 0;font-size:25px}}
header .meta{{color:#c4d6e8;font-size:13px}}
.banner{{margin:18px 0;padding:15px 20px;border-radius:12px;border:1px solid #d5e0ec}}
.banner strong{{display:block;font-size:16px;margin-bottom:4px}}
.banner.error{{background:#fff1f2;border-color:#f6b8c0;color:#9f1f2b}}
.banner.unknown{{background:#fff7e6;border-color:#f3d28e;color:#824906}}
.banner.ok{{background:#e7f8f3;border-color:#a8e2d3;color:#086657}}
.issues{{margin:8px 0 0;padding-left:20px;font-size:13px}}
.note-box{{background:#eef3fa;border-left:4px solid #315cef;padding:10px 14px;border-radius:8px;font-size:13px;color:#354c68;margin:14px 0}}
h2{{font-size:18px;margin:26px 0 10px;color:#17324d}}
.card{{background:#fff;border:1px solid #d8e2ec;border-radius:12px;overflow:auto;margin-bottom:14px}}
.card-head{{padding:12px 18px;background:#f7f9fc;border-bottom:1px solid #e4ebf2;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:13px;color:#4a6078}}
.card-head strong{{color:#152c44;font-size:14.5px}}
.svg-wrap{{padding:12px;overflow:auto}}.asm-svg{{display:block;min-width:760px;width:100%}}
table{{width:100%;border-collapse:collapse;text-align:left;font-size:13px}}
th,td{{padding:9px 12px;border-bottom:1px solid #edf1f5;vertical-align:top}}
th{{background:#f4f7fb;color:#4b6078;white-space:nowrap;font-weight:600}}
.mono,code{{font-family:Consolas,'SFMono-Regular',monospace}}
.swatch{{display:inline-block;width:11px;height:11px;border-radius:50%;border:1px solid #64748b;margin-right:6px;vertical-align:-1px}}
.badge{{display:inline-block;padding:2px 8px;border-radius:6px;font-size:12px;font-weight:600;white-space:nowrap}}
.badge.no_conflict{{background:#e6f7f2;color:#076d5d}}.badge.unknown{{background:#fff2d6;color:#8c5206}}.badge.error{{background:#ffebee;color:#b22330}}
.port-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}}
.face-grid{{width:auto;max-width:100%;margin:10px auto;overflow-wrap:anywhere}}
.face-grid td,.face-grid th{{text-align:center;padding:4px 8px;border:1px solid #cad6e3}}
.face-grid td{{width:70px;color:#14365b}}.face-grid b{{font:700 15px Consolas,monospace}}
.face-grid small{{display:block;color:#346373}}.face-grid .vacant{{color:#65768b;background:#eef2f6}}
.face-grid .first{{outline:2px solid #d97706;outline-offset:-2px}}
footer{{margin-top:22px;color:#5d7086;font-size:12.5px}}
@media(max-width:820px){{.port-grid{{grid-template-columns:1fr}}}}
@media print{{
  body{{background:#fff}}main{{padding:0}}header{{background:#fff;color:#142d46;border:2px solid #142d46}}
  header b,header .meta{{color:#3b5268}}.card{{break-inside:avoid;overflow:visible}}.asm-svg{{min-width:0}}
  main{{overflow-wrap:anywhere}}.port-grid{{display:block}}.svg-wrap{{overflow:visible}}
  h2{{break-after:avoid}}tr{{break-inside:avoid}}
  table{{font-size:12px}}th,td{{padding:6px 4px;white-space:normal}}
  .badge{{white-space:normal}}.swatch{{print-color-adjust:exact}}
}}
</style>
<main>
<header>
  <div><b>EEMind / ASSEMBLY</b><h1>多板线束装配图</h1></div>
  <div class="meta">{len(graph['boards'])} 块板卡 · {len(used_ports)} 个在用连接器 · {len(graph['wires'])} 条跨板连接</div>
</header>
<div class="{banner_cls}"><strong>{escape(banner_title)}</strong><div>{escape(banner_note)}</div>{issues_html}</div>
<div class="note-box">装配边界说明：观察方向切换仅改变图示排布，不改变物理针号与接线；线色、线径、长度与备注仅作装配记录，不作为载流能力、耐压或器件额定值依据。</div>
{mate_html}{face_html}
<h2>连接器装配示意</h2>
{''.join(diagrams_html)}
<h2>逐根接线与裁线清单</h2>
<div class="card"><table><thead><tr>
  <th>线号</th><th>端 A</th><th>端 A 网络与角色</th><th>端 B</th><th>端 B 网络与角色</th>
  <th>线色</th><th>线径</th><th>长度</th><th>备注</th><th>审查状态</th>
</tr></thead><tbody>{''.join(wire_rows)}</tbody></table></div>
{bom_html}
<h2>各连接器针脚表（按所选观察方向排列）</h2>
<div class="port-grid">{''.join(port_cards)}</div>
<footer>EEMind 离线装配图 · 物理针号以连接器本体丝印和原工程网表为准。可使用浏览器「打印 / 另存为 PDF」输出纸质装配作业指导单。</footer>
</main></html>"""


def assembly_csv_rows(graph, views_override=None):
    if not graph.get("wires"):
        raise ValueError("清单中没有跨板导线，无法生成线束裁线表")
    views = _merged_views(graph, views_override)
    pins_by_ep = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    wire_specs = {wire_key(w["endpoints"]): w for w in (graph.get("harness") or {}).get("wires", [])}
    pin_status = _pin_status(graph)
    direct = _direct_ports(graph)
    rows = [["线号", "端 A", "端 A 网络", "端 A 角色", "端 A 视角",
             "端 B", "端 B 网络", "端 B 角色", "端 B 视角",
             "线色", "线径", "长度(mm)", "备注", "审查状态", "审查说明"]]
    faces = _faces(graph, views)
    if faces:
        for side in ("A", "B"):
            rows[0].extend(f"端 {side} {field}" for field in ("行", "列", "X(mm)", "Y(mm)", "键位"))
    for idx, (a, b) in enumerate(graph["wires"], 1):
        pa, pb = pins_by_ep[tuple(a)], pins_by_ep[tuple(b)]
        spec = _record(a, b, wire_specs, direct)
        st = pin_status.get(tuple(a), {"status": "unknown", "reasons": []})
        rows.append([
            f"W{idx:02d}",
            _ep_label(a), pa["net"] or "", _role_text(pa), VIEW_LABELS[views.get(_port_id(a), "front")],
            _ep_label(b), pb["net"] or "", _role_text(pb), VIEW_LABELS[views.get(_port_id(b), "front")],
            spec.get("color", ""), spec.get("gauge", ""),
            "" if spec.get("length_mm") is None else str(spec["length_mm"]),
            spec.get("note", ""),
            STATUS_LABELS[st["status"]],
            "；".join(st["reasons"]),
        ])
        if faces:
            for ep in (a, b):
                geometry = faces.get(_port_id(ep))
                if not geometry:
                    rows[-1].extend([""] * 5)
                    continue
                pos = geometry["positions"][ep[2]]
                rows[-1].extend([str(pos["row"]), str(pos["col"]), str(pos.get("x_mm", "")),
                                 str(pos.get("y_mm", "")), geometry["edge"] or ""])
    return rows


def export_assembly(folder, graph, views_override=None):
    """Write verified assembly.html and harness.csv into folder."""
    html = render_assembly(graph, views_override)
    html_path = folder / "assembly.html"
    html_path.write_text(html, encoding="utf8")
    if html_path.read_text(encoding="utf8") != html:
        raise OSError("Assembly HTML verification failed")
    csv_path = folder / "harness.csv"
    write_csv(csv_path, assembly_csv_rows(graph, views_override))
    return _review_summary(graph)
