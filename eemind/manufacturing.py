"""P7.12 harness manufacturing file suite with strict release gate and read-back cross-check.

Generates procurement BOM, cut list, crimp table, wire labels, assembly SOP, and
verifies consistency across all CSV files and the P7.11 engineering drawing by reading
back every written artifact. Blocks confirmed export on conflicts or missing critical data.
"""
from collections import defaultdict
import csv
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from .catalog import UNQUERIED_COMMERCIAL, WIRE_BY_AWG, parse_awg
from .drawing import build_drawing_model, render_drawing_model, write_drawing_model
from .harness import wire_key
from .powertree import analyze_power_tree
from .routing import analyze_routing
from .selection import STATUS_LABELS as SEL_LABELS, analyze_selection
from .solution import csv_cell, write_csv

RELEASE_LABELS = {
    "confirmed": "已确认 · 允许导出生产文件",
    "blocked_conflict": "冲突拦截 · 禁止作为已确认生产文件导出",
    "blocked_incomplete": "关键资料不全 · 禁止作为已确认生产文件导出",
}


def evaluate_manufacturing(graph, views_override=None):
    """Build complete manufacturing datasets and evaluate strict production readiness."""
    if not graph.get("wires"):
        raise ValueError("清单中没有跨板导线，无法生成生产文件")
    drawing = build_drawing_model(graph, views_override)
    selection = analyze_selection(graph)
    routing = analyze_routing(graph)
    ampacity = routing["linked_ampacity"]
    sel_by_port = {p["port"]: p for p in selection["ports"]}
    route_by_wid = {w["wire_id"]: w for w in routing["wires"]}
    wire_specs = {wire_key(w["endpoints"]): w for w in (graph.get("harness") or {}).get("wires", [])}

    conflicts = []
    incomplete = []

    # Legacy harnesses without an explicit tree retain their original release criteria.
    if graph.get("power_tree"):
        for item in analyze_power_tree(graph)["findings"]:
            if item["level"] in ("error", "unknown"):
                bucket = conflicts if item["level"] == "error" else incomplete
                bucket.append(f"{item['code']} · {item['reason']}")

    for item in graph.get("datasheet_issues", []):
        bucket = incomplete if item["status"] == "missing_data" else conflicts
        bucket.append(f"{item['id']} · {'；'.join(item['issues'])}")

    # 1. Electrical & mating review gate
    if drawing["review_summary"]["errors"]:
        conflicts.append(f"电气或对插审查存在 {drawing['review_summary']['errors']} 项冲突")
    if drawing["review_summary"]["unknown"]:
        incomplete.append(f"电气或对插审查存在 {drawing['review_summary']['unknown']} 项待确认")

    # 2. Selection gate
    if selection["counts"]["incompatible"]:
        conflicts.append(f"连接器/端子选型存在 {selection['counts']['incompatible']} 项不兼容")
    if selection["counts"]["insufficient"]:
        incomplete.append(f"连接器选型存在 {selection['counts']['insufficient']} 个资料不足端口")
    if selection["counts"]["candidate"]:
        incomplete.append(f"连接器选型存在 {selection['counts']['candidate']} 个候选端口尚未核实原厂料号")

    # 3. Routing & ampacity gate
    if routing["counts"]["manual_short"]:
        conflicts.append(f"存在 {routing['counts']['manual_short']} 根导线人工确认长度短于空间路径长度")
    if ampacity["counts"]["over_limit"]:
        conflicts.append(f"载流与压降分析存在 {ampacity['counts']['over_limit']} 根导线超限")
    if ampacity["counts"]["insufficient"]:
        incomplete.append(f"载流与压降分析存在 {ampacity['counts']['insufficient']} 根导线缺少核对资料")

    # 4. Drawing / process gate
    for item in drawing["unconfirmed_items"]:
        incomplete.append(item)

    # Check cuttable wires have gauge, color, and length
    cuttable_wires = []
    direct_wires = []
    cut_rows = []
    crimp_rows = []
    label_rows = []
    wire_bom_totals = defaultdict(lambda: {"length_mm": 0.0, "count": 0, "wires": [], "wire_info": None, "gauge": ""})

    for w in drawing["wires"]:
        wid = w["wire_id"]
        rinfo = route_by_wid[wid]
        if w["direct_mate"]:
            direct_wires.append(wid)
            cut_rows.append({
                "wire_id": wid,
                "endpoint_a": w["endpoint_a"],
                "endpoint_b": w["endpoint_b"],
                "color": "",
                "gauge": "",
                "path_mm": "",
                "margin_mm": "",
                "cut_mm": "",
                "length_source": "直接对插 · 不裁线",
                "strip_a": "不适用",
                "strip_b": "不适用",
                "cut_class": "不裁线（直接对插）",
            })
            continue

        cuttable_wires.append(wid)
        if w["gauge"] == "待确认":
            incomplete.append(f"{wid} 缺少线径规格")
        if w["color"] == "待确认":
            incomplete.append(f"{wid} 缺少线色记录")
        if w["cut_length_mm"] is None:
            incomplete.append(f"{wid} 缺少裁线长度")

        cut_rows.append({
            "wire_id": wid,
            "endpoint_a": w["endpoint_a"],
            "endpoint_b": w["endpoint_b"],
            "color": w["color"],
            "gauge": w["gauge"],
            "path_mm": "" if rinfo.get("path_mm") is None else str(rinfo["path_mm"]),
            "margin_mm": "" if rinfo.get("margin_mm") is None else str(rinfo["margin_mm"]),
            "cut_mm": "" if w["cut_length_mm"] is None else str(w["cut_length_mm"]),
            "length_source": w["length_source"],
            "strip_a": w["strip_a"],
            "strip_b": w["strip_b"],
            "cut_class": "常规裁线",
        })

        # Accumulate wire procurement totals strictly from cut_list cut_length_mm!
        awg, _ = parse_awg(None if w["gauge"] == "待确认" else w["gauge"])
        wcat = WIRE_BY_AWG.get(awg) if awg else None
        pn = wcat["part_number"] if wcat else f"UNSPECIFIED-WIRE ({w['gauge']})"
        entry = wire_bom_totals[(pn, w["color"])]
        entry["count"] += 1
        entry["wires"].append(wid)
        entry["wire_info"] = wcat
        entry["gauge"] = w["gauge"]
        if w["cut_length_mm"] is not None:
            entry["length_mm"] = round(entry["length_mm"] + float(w["cut_length_mm"]), 2)

        # Two crimp rows (End A + End B)
        for side_label, ep_str, port_id, pin_num, strip_val in (
            ("A", w["endpoint_a"], w["port_a"], w["pin_a"], w["strip_a"]),
            ("B", w["endpoint_b"], w["port_b"], w["pin_b"], w["strip_b"]),
        ):
            sel_p = sel_by_port.get(port_id, {})
            term = sel_p.get("terminal") or {}
            housing = sel_p.get("housing") or {}
            crimp_rows.append({
                "wire_id": wid,
                "side": side_label,
                "endpoint": ep_str,
                "port": port_id,
                "pin": pin_num,
                "housing_part": housing.get("part_number") or "待确认",
                "terminal_part": term.get("part_number") or "待确认",
                "integrated": bool(term.get("integrated")),
                "gauge": w["gauge"],
                "strip_mm": strip_val,
                "crimp_basis": term.get("crimp_basis") or "待确认（缺少压接端子依据）",
                "status": sel_p.get("status", "insufficient"),
            })

        # Two wire labels (End A + End B)
        lbl_spec = drawing["title_block"]["label_spec"]
        label_rows.append({
            "wire_id": wid,
            "location": f"端 A ({w['endpoint_a']})",
            "text": f"{wid} | {w['endpoint_a']} → {w['endpoint_b']} | {w['net_a']}",
            "peer": w["endpoint_b"],
            "quantity": 1,
            "label_spec": lbl_spec,
        })
        label_rows.append({
            "wire_id": wid,
            "location": f"端 B ({w['endpoint_b']})",
            "text": f"{wid} | {w['endpoint_b']} → {w['endpoint_a']} | {w['net_b']}",
            "peer": w["endpoint_a"],
            "quantity": 1,
            "label_spec": lbl_spec,
        })

    # Build unified procurement BOM synced 1:1 with cut_list and crimp_table
    bom_rows = []
    # Housings & terminals from P7.8 (excluding wire items so we rebuild wires strictly from cut_list totals)
    for item in selection["bom"]:
        if item["item_type"] == "线材":
            continue
        bom_rows.append(dict(item))
    for (pn, color), info in sorted(wire_bom_totals.items()):
        wcat = info["wire_info"]
        total_m = round(info["length_mm"] / 1000.0, 5) if info["length_mm"] > 0 else 0.0
        bom_rows.append({
            "item_type": "线材",
            "color": color,
            "part_number": pn,
            "manufacturer": wcat["manufacturer"] if wcat else "待确认",
            "spec": (
                f"{wcat['awg']} AWG ({wcat['area_mm2']} mm²) · {wcat['stranding']} · 线色 {color} · 共 {info['count']} 根"
                if wcat else f"线径 {info['gauge']} · 线色 {color} · 共 {info['count']} 根（待核实标准线材）"
            ),
            "quantity": total_m if total_m > 0 else info["count"],
            "unit": "米" if total_m > 0 else "根（长度待填）",
            "total_mm": info["length_mm"],
            "status": "verified" if (wcat and total_m > 0) else "insufficient",
            "status_label": SEL_LABELS["verified"] if (wcat and total_m > 0) else SEL_LABELS["insufficient"],
            "basis": wcat["basis"] if wcat else "缺少标准线材依据",
            "version": wcat["version"] if wcat else "—",
            "stock": None,
            "unit_price": None,
            "commercial_note": UNQUERIED_COMMERCIAL,
            "references": info["wires"],
        })

    dedup_conflicts = list(dict.fromkeys(conflicts))
    dedup_incomplete = list(dict.fromkeys(incomplete))
    release_status = (
        "blocked_conflict" if dedup_conflicts
        else "blocked_incomplete" if dedup_incomplete
        else "confirmed"
    )
    return {
        "release_status": release_status,
        "release_label": RELEASE_LABELS[release_status],
        "confirmed_ready": release_status == "confirmed",
        "conflicts": dedup_conflicts,
        "incomplete": dedup_incomplete,
        "counts": {
            "total_connections": len(drawing["wires"]),
            "cuttable_wires": len(cuttable_wires),
            "direct_mate_contacts": len(direct_wires),
            "total_cut_length_mm": round(sum(info["length_mm"] for info in wire_bom_totals.values()), 2),
            "crimp_operations": sum(1 for r in crimp_rows if not r["integrated"]),
            "label_count": len(label_rows),
            "bom_items": len(bom_rows),
        },
        "drawing": drawing,
        "bom": bom_rows,
        "cut_list": cut_rows,
        "crimp_table": crimp_rows,
        "wire_labels": label_rows,
    }


def _render_sop_html(pkg, draft_mode):
    tb = pkg["drawing"]["title_block"]
    is_conf = pkg["confirmed_ready"] and not draft_mode
    b_cls = "ok" if is_conf else "err" if pkg["release_status"] == "blocked_conflict" else "warn"
    b_title = (
        "已确认生产装配工艺单（已通过审查、选型、载流压降、工艺与交叉回读核验）"
        if is_conf
        else f"草稿复核版 · {pkg['release_label']}（禁止直接下发正式投产）"
    )
    issues = [*pkg["conflicts"], *pkg["incomplete"]]
    issues_html = (
        "<ul>" + "".join(f"<li>{escape(x)}</li>" for x in issues) + "</ul>"
        if issues else ""
    )
    steps = [
        ("1. 物料核对（BOM）",
         f"对照 procurement_bom.csv 核对共 {pkg['counts']['bom_items']} 项物料（壳体、压接端子与线材），核验原厂料号、版本及批次，严禁以同针距替代件未经核实混用。"),
        ("2. 裁线与剥线（Cut List）",
         f"按 cut_list.csv 裁切 {pkg['counts']['cuttable_wires']} 根常规导线，总裁线长度 {pkg['counts']['total_cut_length_mm']} mm；长度公差：{tb['length_tolerance']}。直接对插触点（{pkg['counts']['direct_mate_contacts']} 条）不裁线。"),
        ("3. 端子压接（Crimp Table）",
         f"按 crimp_table.csv 完成 {pkg['counts']['crimp_operations']} 处端子压接，核对剥线长度与压接模具；压接检验标准：{tb['crimp_standard']}。"),
        ("4. 穿壳插针与视向核对",
         "严格按工程图（drawing.html）标明的连接器观察方向（正视插接面 / 背视进线面）及物理针号插入壳体，插针到位后轻拉回检锁舌。"),
        ("5. 护套绑扎与线号标签（Wire Labels）",
         f"护套工艺：{tb['sleeve_spec']}；按 wire_labels.csv 粘贴 {pkg['counts']['label_count']} 枚线号标签（{tb['label_spec']}）。"),
        ("6. 通断与错接测试（P7.13）",
         "装配完成后必须按通断测试表与错接检查表逐项实测并留存记录；任何未测项或异常项均不得判合格放行。"),
    ]
    bom_trs = "".join(
        f"<tr><td>{escape(b['item_type'])}</td><td class=\"mono\">{escape(b['part_number'])}</td>"
        f"<td>{escape(b['spec'])}</td><td class=\"mono\">{b['quantity']} {escape(b['unit'])}</td>"
        f"<td>{escape(b['status_label'])}</td><td>未查询</td><td>未查询</td></tr>"
        for b in pkg["bom"]
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(tb['drawing_no'])} · 线束装配工艺单</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6fa;color:#14283e;font:13.5px/1.6 'Segoe UI','Microsoft YaHei',sans-serif}}
main{{max-width:1080px;margin:auto;padding:24px 3% 40px}}
header{{background:#142d46;color:#fff;padding:18px 24px;border-radius:12px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:12px}}
h1{{margin:4px 0 0;font-size:22px}}h2{{font-size:16px;color:#142d46;margin:20px 0 8px}}
.banner{{margin:14px 0;padding:12px 16px;border-radius:10px;border:1px solid #cbd5e1}}
.banner.ok{{background:#e6f7f2;border-color:#99e0cd;color:#065f46}}
.banner.warn{{background:#fff7e6;border-color:#f3d28e;color:#8a4f07}}
.banner.err{{background:#fff1f2;border-color:#f6b8c0;color:#9f1239}}
.card{{background:#fff;border:1px solid #d5e0ec;border-radius:10px;overflow:hidden;margin-bottom:14px}}
.step{{padding:12px 16px;border-bottom:1px solid #edf2f7}}.step:last-child{{border-bottom:0}}
.step strong{{display:block;color:#16304b;margin-bottom:3px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}th,td{{padding:8px 10px;border-bottom:1px solid #e6edf5;text-align:left}}
th{{background:#f4f7fb;color:#334e68}}.mono{{font-family:Consolas,monospace}}
@media print{{body{{background:#fff}}main{{padding:0}}header{{background:#fff;color:#142d46;border:2px solid #142d46}}.card,.step{{break-inside:avoid}}}}
</style>
<main>
<header>
  <div><small>EEMind / MANUFACTURING SOP</small><h1>线束装配工艺单 · {escape(tb['title'])}</h1></div>
  <div class="mono">图号: {escape(tb['drawing_no'])} · 版本: {escape(tb['revision'])}</div>
</header>
<div class="banner {b_cls}"><strong>{escape(b_title)}</strong>{issues_html}</div>
<h2>标准装配工序</h2>
<div class="card">{''.join(f'<div class="step"><strong>{escape(t)}</strong><div>{escape(d)}</div></div>' for t, d in steps)}</div>
<h2>生产物料清单汇总（库存与单价未查询）</h2>
<div class="card"><table><thead><tr><th>类别</th><th>型号</th><th>规格</th><th>数量</th><th>状态</th><th>库存</th><th>单价</th></tr></thead>
<tbody>{bom_trs}</tbody></table></div>
</main></html>"""


def _read_csv_dicts(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def verify_manufacturing_outputs(folder, pkg):
    """Read back every exported CSV and cross-check wire IDs, endpoints, part numbers, quantities, and lengths."""
    bom_disk = _read_csv_dicts(folder / "procurement_bom.csv")
    cut_disk = _read_csv_dicts(folder / "cut_list.csv")
    crimp_disk = _read_csv_dicts(folder / "crimp_table.csv")
    label_disk = _read_csv_dicts(folder / "wire_labels.csv")
    dwg_disk = json.loads((folder / "drawing.json").read_text(encoding="utf8"))

    # Compare with the source model, not just other files in the same export.
    if dwg_disk != pkg["drawing"]:
        raise OSError("drawing.json 与工程模型不一致")
    for name, expected in (("drawing.html", render_drawing_model(pkg["drawing"])),
                           ("assembly_sop.html", _render_sop_html(pkg, not pkg["confirmed_ready"]))):
        if (folder / name).read_text(encoding="utf8") != expected:
            raise OSError(f"{name} 与工程模型不一致")
    if "verification" in pkg:
        if json.loads((folder / "manufacturing.json").read_text(encoding="utf8")) != pkg:
            raise OSError("manufacturing.json 回读不一致")
    for name, rows in _production_tables(pkg).items():
        with (folder / name).open(encoding="utf-8-sig", newline="") as handle:
            actual = list(csv.reader(handle))
        if len(actual) != len(rows):
            raise OSError(f"{name} 行数不符")
        for n, (row, expected) in enumerate(zip(actual, rows), 1):
            if row != [csv_cell(value) for value in expected]:
                raise OSError(f"{name} 第 {n} 行与工程模型不一致")

    checks = ["按源模型核对图纸、工艺单及四表全部字段通过"]
    cut_by_id = {row["wire_id"]: row for row in pkg["cut_list"]}
    registered = []
    for item in pkg["bom"]:
        if item["item_type"] == "线材":
            registered.extend(item["references"])
            total = sum(float(cut_by_id[k]["cut_mm"] or 0) for k in item["references"])
            if round(total, 2) != item["total_mm"] or any(
                cut_by_id[k]["color"] != item["color"] for k in item["references"]
            ):
                raise OSError("线材分规格长度或线色与裁线表不一致")
        elif item["item_type"] == "压接端子":
            net = sum(1 for r in pkg["crimp_table"] if r["port"] in item["references"]
                      and r["terminal_part"] == item["part_number"] and not r["integrated"])
            if net != item["net_quantity"] or net + item["spare_quantity"] != item["quantity"]:
                raise OSError("端子净用量或备品数量与压接表不一致")
    if sorted(registered) != sorted(w["wire_id"] for w in dwg_disk["wires"] if not w["direct_mate"]):
        raise OSError("线材 BOM 有重复或缺失线号")
    checks.append("线材分规格、颜色、用量及压接端子净用量与备品核对通过")

    # 1. Wire IDs & endpoints match drawing 1:1
    dwg_wires = [(w["wire_id"], w["endpoint_a"], w["endpoint_b"]) for w in dwg_disk["wires"]]
    cut_wires = [(r["线号"], r["端 A"], r["端 B"]) for r in cut_disk]
    if dwg_wires != cut_wires:
        raise OSError("回读校验失败：cut_list.csv 与 drawing.json 线号/端点不一致")
    checks.append(f"cut_list.csv 与 drawing.json 线号及端点 1:1 一致 ({len(cut_wires)} 条)")

    # 2. Direct-mate wires must never be cut
    for w, r in zip(dwg_disk["wires"], cut_disk):
        if w["direct_mate"]:
            if r["裁线长度(mm)"] != "" or "不裁线" not in r["裁线类别"]:
                raise OSError(f"回读校验失败：直接对插线 {w['wire_id']} 不应裁线")
    checks.append(f"直接对插触点不裁线核对通过 ({pkg['counts']['direct_mate_contacts']} 条)")

    # 3. Cut-list total length matches BOM wire total length
    cut_total_mm = round(sum(float(r["裁线长度(mm)"]) for r in cut_disk if r["裁线长度(mm)"]), 2)
    bom_wire_m = round(sum(float(r["数量"]) for r in bom_disk if r["类别"] == "线材" and r["单位"] == "米"), 5)
    expected_m = round(cut_total_mm / 1000.0, 5)
    if bom_wire_m != expected_m:
        raise OSError(f"回读校验失败：BOM 线材总长 {bom_wire_m} m 与裁线表总长 {expected_m} m 不一致")
    checks.append(f"回读总裁线长度一致：{cut_total_mm} mm = {bom_wire_m} m")

    # 4. Label count = 2 * cuttable wires
    cuttable_n = sum(1 for r in cut_disk if r["裁线类别"] == "常规裁线")
    if len(label_disk) != cuttable_n * 2:
        raise OSError("回读校验失败：标签数量与常规裁线数量 (2×) 不一致")
    checks.append(f"线号标签回读数量一致：{len(label_disk)} 枚 (2 × {cuttable_n} 根)")

    # 5. Crimp rows match 2 * cuttable wires
    if len(crimp_disk) != cuttable_n * 2:
        raise OSError("回读校验失败：压接表端点数与常规裁线端点数不一致")
    checks.append(f"压接表回读端点数一致：{len(crimp_disk)} 处")

    return {"passed": True, "cut_total_mm": cut_total_mm, "bom_wire_m": bom_wire_m, "checks": checks}


def _production_tables(pkg):
    release_tag = "已确认生产" if pkg["confirmed_ready"] else "草稿（禁止直接投产）"

    # 1. procurement_bom.csv
    bom_csv = [["类别", "型号", "厂商", "规格与适用线规", "数量", "单位", "核实状态", "依据", "版本", "库存", "单价", "关联端口/线号", "发布状态"]]
    for b in pkg["bom"]:
        bom_csv.append([
            b["item_type"], b["part_number"], b["manufacturer"], b["spec"],
            str(b["quantity"]), b["unit"], b["status_label"], b["basis"], b["version"],
            "未查询", "未查询", " / ".join(b["references"]), release_tag,
        ])

    # 2. cut_list.csv
    cut_csv = [["线号", "端 A", "端 B", "线色", "线径", "路径长度(mm)", "预留量(mm)", "裁线长度(mm)", "长度来源", "端 A 剥线", "端 B 剥线", "裁线类别", "发布状态"]]
    for r in pkg["cut_list"]:
        cut_csv.append([
            r["wire_id"], r["endpoint_a"], r["endpoint_b"], r["color"], r["gauge"],
            r["path_mm"], r["margin_mm"], r["cut_mm"], r["length_source"],
            r["strip_a"], r["strip_b"], r["cut_class"], release_tag,
        ])

    # 3. crimp_table.csv
    crimp_csv = [["线号", "端别", "端点", "连接器端口", "物理针号", "壳体型号", "压接端子型号", "线径", "剥线长度", "压接工艺依据", "发布状态"]]
    for r in pkg["crimp_table"]:
        crimp_csv.append([
            r["wire_id"], r["side"], r["endpoint"], r["port"], r["pin"],
            r["housing_part"], r["terminal_part"], r["gauge"], r["strip_mm"], r["crimp_basis"], release_tag,
        ])

    # 4. wire_labels.csv
    lbl_csv = [["线号", "标签位置", "打印内容", "对端去向", "数量", "标签工艺", "发布状态"]]
    for r in pkg["wire_labels"]:
        lbl_csv.append([
            r["wire_id"], r["location"], r["text"], r["peer"], str(r["quantity"]), r["label_spec"], release_tag,
        ])

    return {"procurement_bom.csv": bom_csv, "cut_list.csv": cut_csv,
            "crimp_table.csv": crimp_csv, "wire_labels.csv": lbl_csv}


def export_manufacturing(folder, graph, views_override=None, *, confirmed_only=False, force_draft=False):
    """Stage and verify all artifacts before publishing. Never overwrite an older export."""
    pkg = evaluate_manufacturing(graph, views_override)
    if confirmed_only and (force_draft or not pkg["confirmed_ready"]):
        raise ValueError(f"{pkg['release_label']}：{'；'.join(pkg['conflicts'] or pkg['incomplete'])}")
    if force_draft and pkg["confirmed_ready"]:
        pkg.update(confirmed_ready=False, release_status="draft", release_label="草稿复核版")
    if not pkg["confirmed_ready"]:
        pkg["drawing"]["draft"] = True
    folder = Path(folder)
    with TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)
        _write_package(stage, pkg)
        verify_manufacturing_outputs(stage, pkg)
        files = list(stage.iterdir())
        if any((folder / f.name).exists() for f in files):
            raise FileExistsError("生产文件已存在，请另选空目录")
        for f in sorted(files, key=lambda f: f.name == "manufacturing.json"):
            f.rename(folder / f.name)
    return pkg


def _write_package(folder, pkg):
    write_drawing_model(folder, pkg["drawing"])
    for name, rows in _production_tables(pkg).items():
        write_csv(folder / name, rows)

    # 5. assembly_sop.html
    sop_html = _render_sop_html(pkg, draft_mode=not pkg["confirmed_ready"])
    sop_path = folder / "assembly_sop.html"
    sop_path.write_text(sop_html, encoding="utf8")
    if sop_path.read_text(encoding="utf8") != sop_html:
        raise OSError("Assembly SOP HTML verification failed")

    # 6. Read-back cross-check and manufacturing.json
    verification = verify_manufacturing_outputs(folder, pkg)
    pkg["verification"] = verification
    json_path = folder / "manufacturing.json"
    json_path.write_text(json.dumps(pkg, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(json_path.read_text(encoding="utf8")) != pkg:
        raise OSError("Manufacturing JSON verification failed")
    return pkg
