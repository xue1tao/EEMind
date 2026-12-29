"""P7.13 harness continuity testing, miswire/short verification, and acceptance records.

Generates expected continuity tables and isolation/miswire checklists from harness wires,
evaluates test records against normal, open, short, miswire, and untested cases with exact
endpoint traceability, and strictly distinguishes constructed fixtures, expected results,
and actual measured records. Untested items can never be marked PASS.
"""
from html import escape
import json
from hashlib import sha256
from math import isfinite

from .assembly import _direct_ports
from .netlist import require_text
from .solution import write_csv

DATA_ORIGINS = {
    "expected_only": "仅预期测试计划（尚未录入实测数据）",
    "constructed_demo": "构造验证数据（用于算法与流程验证，非实物实测）",
    "field_measured": "实物实测记录",
}
ITEM_VERDICT_LABELS = {
    "pass": "合格",
    "open": "断路",
    "short": "短路",
    "miswire": "错接",
    "untested": "未测",
}
OVERALL_LABELS = {
    "pass": "验收合格（全部通断与错接/短路项已实测通过）",
    "fail": "验收不合格（检出断路、短路或错接缺陷）",
    "incomplete": "未完成 · 未测不得判合格",
}
RECORD_FIELDS = {
    "data_origin", "plan_id", "operator", "instrument", "timestamp",
    "continuity_threshold_ohm", "isolation_tested", "continuity", "shorts", "miswires", "note",
}


def plan_id(graph, origin):
    """Bind records to a particular revision and ordered wire/endpoint mapping."""
    harness = graph.get("harness") or {}
    design = {k: v for k, v in harness.items() if k not in ("views", "test_records")}
    pins = sorted((p["board"], p["ref"], p["number"], p.get("net")) for p in graph["pins"])
    revision = [origin, graph["wires"], pins, design]
    if graph.get("power_tree"):
        revision.append(graph["power_tree"])
    body = json.dumps(revision, sort_keys=True, separators=(",", ":"))
    return sha256(body.encode()).hexdigest()


def _flag(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} 必须为 JSON 布尔值")
    return value


def validate_test_records(cfg):
    """Validate optional test_records JSON payload."""
    if not isinstance(cfg, dict):
        raise ValueError("test_records 必须是 JSON 对象")
    extra = set(cfg) - RECORD_FIELDS
    if extra:
        raise ValueError(f"test_records 含未知字段 {sorted(extra)}")
    out = {}
    origin = cfg.get("data_origin")
    if not isinstance(origin, str) or origin not in DATA_ORIGINS:
        raise ValueError(f"test_records.data_origin 仅允许 {sorted(DATA_ORIGINS)}")
    out["data_origin"] = origin
    for f in ("plan_id", "operator", "instrument", "timestamp", "note"):
        if f in cfg and cfg[f] not in (None, ""):
            out[f] = require_text(cfg[f], f"test_records.{f}")[:120]
    if "continuity_threshold_ohm" in cfg and cfg["continuity_threshold_ohm"] is not None:
        v = cfg["continuity_threshold_ohm"]
        if type(v) is bool or not (type(v) is int or (type(v) is float and isfinite(v))) or not 0.001 <= v <= 1000.0:
            raise ValueError("continuity_threshold_ohm 需要 (0.001, 1000] 之间的正数")
        out["continuity_threshold_ohm"] = float(v)
    if "isolation_tested" in cfg:
        out["isolation_tested"] = _flag(cfg["isolation_tested"], "isolation_tested")
    if "continuity" in cfg and cfg["continuity"] is not None:
        raw_c = cfg["continuity"]
        if not isinstance(raw_c, dict):
            raise ValueError("test_records.continuity 必须是以线号（如 W01）为键的对象")
        clean_c = {}
        for wid, item in raw_c.items():
            require_text(wid, "test_records.continuity key")
            if not isinstance(item, dict):
                raise ValueError(f"test_records.continuity[{wid!r}] 必须是 JSON 对象")
            rec = {}
            st = item.get("status", "untested")
            if st not in ("measured", "untested"):
                raise ValueError(f"continuity[{wid}].status 仅允许 'measured' 或 'untested'")
            rec["status"] = st
            if "connected" in item and item["connected"] is not None:
                rec["connected"] = _flag(item["connected"], f"{wid}.connected")
            if "resistance_ohm" in item and item["resistance_ohm"] is not None:
                rv = item["resistance_ohm"]
                if type(rv) is bool or not (type(rv) is int or (type(rv) is float and isfinite(rv))) or rv < 0:
                    raise ValueError(f"continuity[{wid}].resistance_ohm 需要非负数值")
                rec["resistance_ohm"] = float(rv)
            if "actual_b" in item and item["actual_b"] is not None:
                rec["actual_b"] = require_text(item["actual_b"], f"continuity[{wid}].actual_b")
            if "shorted_to" in item and item["shorted_to"] is not None:
                st_list = item["shorted_to"]
                if not isinstance(st_list, list) or not all(isinstance(x, str) and x.strip() for x in st_list):
                    raise ValueError(f"continuity[{wid}].shorted_to 需要端点字符串列表")
                rec["shorted_to"] = [x.strip() for x in st_list]
            if item.get("note") not in (None, ""):
                rec["note"] = require_text(item["note"], f"continuity[{wid}].note")[:160]
            clean_c[wid] = rec
        out["continuity"] = dict(sorted(clean_c.items()))
    if "shorts" in cfg and cfg["shorts"] is not None:
        raw_s = cfg["shorts"]
        if not isinstance(raw_s, list):
            raise ValueError("test_records.shorts 必须是端点对列表")
        shorts = []
        for i, pair in enumerate(raw_s):
            if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(x, str) and x.strip() for x in pair):
                raise ValueError(f"test_records.shorts[{i}] 需要两个端点字符串 [epA, epB]")
            shorts.append([pair[0].strip(), pair[1].strip()])
        out["shorts"] = shorts
    if "miswires" in cfg and cfg["miswires"] is not None:
        raw_m = cfg["miswires"]
        if not isinstance(raw_m, list):
            raise ValueError("test_records.miswires 必须是列表")
        mw = []
        for i, item in enumerate(raw_m):
            if not isinstance(item, dict):
                raise ValueError(f"test_records.miswires[{i}] 必须是 JSON 对象")
            mw.append({
                "wire_id": require_text(item.get("wire_id"), f"miswires[{i}].wire_id"),
                "actual_b": require_text(item.get("actual_b"), f"miswires[{i}].actual_b"),
                "note": item.get("note") or "",
            })
        out["miswires"] = mw
    return out


def build_test_template(graph):
    """Build a blank field-measurement record template where all checks start untested."""
    wires = graph.get("wires", [])
    return {
        "data_origin": "field_measured",
        "plan_id": plan_id(graph, "field_measured"),
        "operator": "", "instrument": "", "timestamp": "",
        "continuity_threshold_ohm": 1.0,
        "isolation_tested": False,
        "continuity": {
            f"W{i:02d}": {"status": "untested", "connected": None, "resistance_ohm": None, "note": ""}
            for i in range(1, len(wires) + 1)
        },
        "shorts": [],
        "miswires": [],
    }


def evaluate_test_plan(graph, records=None):
    """Generate expected continuity + miswire/isolation plan and evaluate test records."""
    if not graph.get("wires"):
        raise ValueError("清单中没有跨板导线，无法生成通断与错接测试表")
    raw_rec = records if records is not None else (graph.get("harness") or {}).get("test_records")
    rec = validate_test_records(raw_rec) if raw_rec else None
    data_origin = rec["data_origin"] if rec else "expected_only"
    binding = plan_id(graph, data_origin)
    stale = bool(rec and rec.get("plan_id") and rec["plan_id"] != binding)
    if stale or data_origin == "expected_only":
        rec = None
    threshold_ohm = rec.get("continuity_threshold_ohm", 1.0) if rec else 1.0
    iso_tested = bool(rec.get("isolation_tested", False)) if rec else False
    cont_map = (rec.get("continuity") or {}) if rec else {}

    pins_by_ep = {f"{p['board']}/{p['ref']}/{p['number']}": p for p in graph["pins"]}
    direct = _direct_ports(graph)

    # Index expected wire endpoints and wire_id ownership
    wire_by_id = {}
    ep_to_wire = {}
    expected_pairs = set()
    harness_eps = []
    for idx, (a, b) in enumerate(graph["wires"], 1):
        wid = f"W{idx:02d}"
        ea, eb = "/".join(a), "/".join(b)
        pa, pb = f"{a[0]}/{a[1]}", f"{b[0]}/{b[1]}"
        is_direct = pa in direct or pb in direct
        wire_by_id[wid] = {"wire_id": wid, "endpoint_a": ea, "endpoint_b": eb, "direct_mate": is_direct}
        ep_to_wire[ea] = wid
        ep_to_wire[eb] = wid
        expected_pairs.add((ea, eb) if ea <= eb else (eb, ea))
        for ep in (ea, eb):
            if ep not in harness_eps:
                harness_eps.append(ep)

    if rec:
        for wid, row in [*cont_map.items(), *((v["wire_id"], v) for v in rec.get("miswires", []))]:
            if wid not in wire_by_id:
                raise ValueError(f"未知测试线号 {wid}")
            other = row.get("actual_b")
            if other and other not in ep_to_wire:
                raise ValueError(f"未知错接端点 {other}")
            for target in row.get("shorted_to", []):
                if target not in ep_to_wire or ep_to_wire[target] == wid:
                    raise ValueError(f"无效短路端点 {target}")
        for a, b in rec.get("shorts", []):
            if a not in ep_to_wire or b not in ep_to_wire or ep_to_wire[a] == ep_to_wire[b]:
                raise ValueError(f"无效短路端点对 {a} / {b}")

    # Collect reported shorts & miswires into fast lookup maps
    short_pairs = set()
    shorts_by_ep = {}
    for pair in (rec.get("shorts") or []) if rec else []:
        e1, e2 = pair[0], pair[1]
        k = (e1, e2) if e1 <= e2 else (e2, e1)
        short_pairs.add(k)
        shorts_by_ep.setdefault(e1, []).append(e2)
        shorts_by_ep.setdefault(e2, []).append(e1)
    for wid, item in cont_map.items():
        if item.get("shorted_to") and wid in wire_by_id:
            ea = wire_by_id[wid]["endpoint_a"]
            for target in item["shorted_to"]:
                k = (ea, target) if ea <= target else (target, ea)
                short_pairs.add(k)
                shorts_by_ep.setdefault(ea, []).append(target)
                shorts_by_ep.setdefault(target, []).append(ea)

    miswire_by_wid = {}
    for mw in (rec.get("miswires") or []) if rec else []:
        miswire_by_wid[mw["wire_id"]] = mw
    for wid, item in cont_map.items():
        if item.get("actual_b") and wid in wire_by_id and item["actual_b"] != wire_by_id[wid]["endpoint_b"]:
            miswire_by_wid[wid] = {"wire_id": wid, "actual_b": item["actual_b"], "note": item.get("note", "")}

    # 1. Evaluate expected continuity checks
    continuity_results = []
    defects = []
    for idx in range(1, len(graph["wires"]) + 1):
        wid = f"W{idx:02d}"
        w = wire_by_id[wid]
        ea, eb = w["endpoint_a"], w["endpoint_b"]
        net_a = (pins_by_ep.get(ea) or {}).get("net") or "未命名"
        net_b = (pins_by_ep.get(eb) or {}).get("net") or "未命名"
        m = cont_map.get(wid)

        # Check explicit miswire or short involving this wire's endpoints first!
        mw = miswire_by_wid.get(wid)
        ep_shorts = sorted(set(shorts_by_ep.get(ea, []) + shorts_by_ep.get(eb, [])) - {ea, eb})
        res_ohm = m.get("resistance_ohm") if m else None
        note = (m.get("note") if m else "") or (mw.get("note") if mw else "")

        if mw is not None:
            verdict = "miswire"
            actual_b = mw["actual_b"]
            actual_desc = f"实测 {ea} 接至 {actual_b}（预期为 {eb}）"
            trace = f"{wid} 错接：端 A ({ea}, {net_a}) 误接至 {actual_b}（所属 {ep_to_wire.get(actual_b, '非预期端口')}），原预期端 B 为 {eb} ({net_b})"
            defects.append({"type": "miswire", "wire_id": wid, "endpoints": [ea, eb, actual_b], "detail": trace})
        elif ep_shorts:
            verdict = "short"
            actual_desc = f"实测与 {', '.join(ep_shorts)} 短路"
            trace = f"{wid} ({ea} ↔ {eb}) 短路至异常端点 {', '.join(ep_shorts)}"
            defects.append({"type": "short", "wire_id": wid, "endpoints": [ea, eb, *ep_shorts], "detail": trace})
        elif not m or m.get("status") != "measured":
            verdict = "untested"
            actual_desc = "未测（无实测记录）"
            trace = f"{wid} ({ea} ↔ {eb}) 尚未测试，不得判合格"
        else:
            connected = m.get("connected")
            if connected is False or (res_ohm is not None and res_ohm > threshold_ohm):
                verdict = "open"
                actual_desc = "断路（实测不通" + (f"，R={res_ohm} Ω > {threshold_ohm} Ω" if res_ohm is not None else "") + "）"
                trace = f"{wid} 断路：端 A ({ea}, {net_a}) 与端 B ({eb}, {net_b}) 未导通"
                defects.append({"type": "open", "wire_id": wid, "endpoints": [ea, eb], "detail": trace})
            elif res_ohm is not None and res_ohm <= threshold_ohm:
                verdict = "pass"
                actual_desc = "导通正常" + (f" (R={res_ohm} Ω ≤ {threshold_ohm} Ω)" if res_ohm is not None else "")
                trace = "符合预期连接"
            else:
                verdict = "untested"
                actual_desc = "实测阻值缺失"
                trace = f"{wid} ({ea} ↔ {eb}) 缺少有效实测结果，不得判合格"

        continuity_results.append({
            "test_id": f"T-CONT-{idx:02d}",
            "wire_id": wid,
            "endpoint_a": ea,
            "endpoint_b": eb,
            "net_a": net_a,
            "net_b": net_b,
            "direct_mate": w["direct_mate"],
            "expected": f"导通 (≤ {threshold_ohm} Ω)",
            "measured": actual_desc,
            "resistance_ohm": res_ohm,
            "verdict": verdict,
            "verdict_label": ITEM_VERDICT_LABELS[verdict],
            "trace": trace,
            "note": note,
        })

    # 2. Generate isolation / miswire check matrix (all non-connected harness endpoint pairs)
    isolation_results = []
    iso_idx = 0
    for i in range(len(harness_eps)):
        for j in range(i + 1, len(harness_eps)):
            e1, e2 = harness_eps[i], harness_eps[j]
            k = (e1, e2) if e1 <= e2 else (e2, e1)
            if k in expected_pairs:
                continue
            iso_idx += 1
            w1, w2 = ep_to_wire.get(e1, "—"), ep_to_wire.get(e2, "—")
            # Check if this pair is an observed short or miswire!
            is_short = k in short_pairs
            is_miswire = any(
                (wire_by_id[wid]["endpoint_a"] == e1 and mw["actual_b"] == e2) or
                (wire_by_id[wid]["endpoint_a"] == e2 and mw["actual_b"] == e1)
                for wid, mw in miswire_by_wid.items() if wid in wire_by_id
            )
            if is_miswire:
                v = "miswire"
                meas = "异常导通（错接）"
                tr = f"端点 {e1} ({w1}) 与 {e2} ({w2}) 不应导通，实测错接"
            elif is_short:
                v = "short"
                meas = "异常导通（短路）"
                tr = f"端点 {e1} ({w1}) 与 {e2} ({w2}) 不应导通，实测短路"
                if not any(d["type"] == "short" and set(k).issubset(set(d["endpoints"])) for d in defects):
                    defects.append({"type": "short", "wire_id": f"{w1}/{w2}", "endpoints": [e1, e2], "detail": tr})
            elif iso_tested:
                v = "pass"
                meas = "绝缘开路（实测隔离正常）"
                tr = "符合预期隔离"
            else:
                v = "untested"
                meas = "未测（未确认隔离/错接扫描）"
                tr = f"{e1} ↔ {e2} 尚未完成绝缘与错接检查"
            isolation_results.append({
                "test_id": f"T-ISO-{iso_idx:03d}",
                "endpoint_a": e1,
                "endpoint_b": e2,
                "wire_a": w1,
                "wire_b": w2,
                "expected": "开路 / 隔离（不应导通）",
                "measured": meas,
                "verdict": v,
                "verdict_label": ITEM_VERDICT_LABELS[v],
                "trace": tr,
            })

    cont_counts = {k: sum(1 for r in continuity_results if r["verdict"] == k) for k in ITEM_VERDICT_LABELS}
    iso_counts = {k: sum(1 for r in isolation_results if r["verdict"] == k) for k in ITEM_VERDICT_LABELS}
    total_fails = (
        cont_counts["open"] + cont_counts["short"] + cont_counts["miswire"]
        + iso_counts["short"] + iso_counts["miswire"]
    )
    total_untested = cont_counts["untested"] + iso_counts["untested"]

    missing_identity = data_origin == "field_measured" and not all(
        (rec or {}).get(k) for k in ("plan_id", "operator", "instrument", "timestamp")
    )
    if total_fails > 0:
        overall = "fail"
    elif total_untested > 0 or not continuity_results or missing_identity:
        overall = "incomplete"
    else:
        overall = "pass"

    label = OVERALL_LABELS[overall]
    if stale:
        label = "记录已失效 · 工程或来源发生变化，请重新测试"
    elif data_origin == "constructed_demo":
        label = {"pass": "构造验证通过", "fail": "构造验证发现缺陷", "incomplete": "构造验证未完成"}[overall] + "（非实物验收）"
    elif missing_identity and not total_fails and not total_untested:
        label = "未完成 · 请使用当前工程的实测模板并填写人员、仪表和时间"

    return {
        "plan_id": binding, "stale": stale,
        "field_accepted": data_origin == "field_measured" and overall == "pass",
        "overall_status": overall,
        "overall_label": label,
        "data_origin": data_origin,
        "data_origin_label": DATA_ORIGINS[data_origin],
        "continuity_threshold_ohm": threshold_ohm,
        "isolation_tested": iso_tested,
        "metadata": {
            "operator": (rec or {}).get("operator") or "未填写",
            "instrument": (rec or {}).get("instrument") or "未填写",
            "timestamp": (rec or {}).get("timestamp") or "未填写",
            "note": (rec or {}).get("note") or "",
        },
        "counts": {
            "continuity_total": len(continuity_results),
            "continuity": cont_counts,
            "isolation_total": len(isolation_results),
            "isolation": iso_counts,
            "defects": len(defects),
            "untested_total": total_untested,
        },
        "defects": defects,
        "continuity": continuity_results,
        "isolation": isolation_results,
    }


def _render_test_report_html(report):
    st = report["overall_status"]
    b_cls = "ok" if st == "pass" else "err" if st == "fail" else "warn"
    origin_warn = ""
    if report["data_origin"] != "field_measured":
        origin_warn = (
            f"<div class=\"origin-box\"><strong>数据性质声明：{escape(report['data_origin_label'])}</strong>"
            " · 本报告严格区分「预期测试计划」「构造验证样例」与「实物实测记录」，未经实物全项实测不得作为出货合格证。</div>"
        )
    defect_html = ""
    if report["defects"]:
        defect_html = (
            "<h2>缺陷端点追溯列表</h2><div class=\"card\"><table><thead><tr><th>缺陷类型</th><th>关联线号</th><th>涉及端点</th><th>追溯详情</th></tr></thead><tbody>"
            + "".join(
                f"<tr><td><span class=\"badge err\">{escape(ITEM_VERDICT_LABELS.get(d['type'], d['type']))}</span></td>"
                f"<td class=\"mono\">{escape(d['wire_id'])}</td>"
                f"<td class=\"mono\">{escape(', '.join(d['endpoints']))}</td>"
                f"<td>{escape(d['detail'])}</td></tr>"
                for d in report["defects"]
            )
            + "</tbody></table></div>"
        )
    cont_rows = "".join(
        f"<tr><td class=\"mono\">{escape(r['test_id'])}</td><td class=\"mono\"><strong>{escape(r['wire_id'])}</strong></td>"
        f"<td class=\"mono\">{escape(r['endpoint_a'])}<div class=\"sub\">{escape(r['net_a'])}</div></td>"
        f"<td class=\"mono\">{escape(r['endpoint_b'])}<div class=\"sub\">{escape(r['net_b'])}</div></td>"
        f"<td>{escape(r['expected'])}</td><td>{escape(r['measured'])}</td>"
        f"<td><span class=\"badge {r['verdict']}\">{escape(r['verdict_label'])}</span></td>"
        f"<td>{escape(r['trace'])}</td></tr>"
        for r in report["continuity"]
    )
    # Show all defect isolation rows + first 40 isolation rows in HTML (full matrix is in miswire_matrix.csv)
    shown_iso = [r for r in report["isolation"] if r["verdict"] != "pass"][:60] or report["isolation"][:40]
    iso_rows = "".join(
        f"<tr><td class=\"mono\">{escape(r['test_id'])}</td><td class=\"mono\">{escape(r['endpoint_a'])} ({escape(r['wire_a'])})</td>"
        f"<td class=\"mono\">{escape(r['endpoint_b'])} ({escape(r['wire_b'])})</td>"
        f"<td>{escape(r['expected'])}</td><td>{escape(r['measured'])}</td>"
        f"<td><span class=\"badge {r['verdict']}\">{escape(r['verdict_label'])}</span></td></tr>"
        for r in shown_iso
    )
    meta = report["metadata"]
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EEMind · 线束通断测试与验收报告</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6fa;color:#14283e;font:13.5px/1.6 'Segoe UI','Microsoft YaHei',sans-serif}}
main{{max-width:1120px;margin:auto;padding:24px 3% 40px}}
header{{background:#142d46;color:#fff;padding:18px 24px;border-radius:12px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:12px}}
h1{{margin:4px 0 0;font-size:22px}}h2{{font-size:16px;color:#142d46;margin:20px 0 8px}}
.banner{{margin:14px 0;padding:13px 16px;border-radius:10px;border:1px solid #cbd5e1}}
.banner.ok{{background:#e6f7f2;border-color:#99e0cd;color:#065f46}}
.banner.warn{{background:#fff7e6;border-color:#f3d28e;color:#8a4f07}}
.banner.err{{background:#fff1f2;border-color:#f6b8c0;color:#9f1239}}
.origin-box{{margin:10px 0;padding:10px 14px;border-radius:8px;background:#eef2ff;border:1px solid #c7d2fe;color:#1e3a8a;font-size:13px}}
.card{{background:#fff;border:1px solid #d5e0ec;border-radius:10px;overflow:auto;margin-bottom:14px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}th,td{{padding:8px 10px;border-bottom:1px solid #e6edf5;text-align:left;vertical-align:top}}
th{{background:#f4f7fb;color:#334e68;white-space:nowrap}}.mono{{font-family:Consolas,monospace}}.sub{{color:#5a6e84;font-size:11px}}
.badge{{display:inline-block;padding:2px 8px;border-radius:6px;font-size:11.5px;font-weight:700;white-space:nowrap}}
.badge.pass{{background:#e6f7f2;color:#066d5c}}.badge.untested{{background:#fff3d6;color:#8a4f07}}
.badge.open,.badge.short,.badge.miswire,.badge.err{{background:#ffe4e6;color:#9f1239}}
@media print{{body{{background:#fff}}main{{padding:0}}header{{background:#fff;color:#142d46;border:2px solid #142d46}}.card{{break-inside:avoid}}}}
</style>
<main>
<header>
  <div><small>EEMind / HARNESS ACCEPTANCE TEST</small><h1>线束通断与错接验收报告</h1></div>
  <div class="mono">测试员: {escape(meta['operator'])} · 仪表: {escape(meta['instrument'])} · 时间: {escape(meta['timestamp'])}</div>
</header>
<div class="banner {b_cls}"><strong>{escape(report['overall_label'])}</strong>
  <div>通断测试 {report['counts']['continuity_total']} 项（合格 {report['counts']['continuity']['pass']} / 断路 {report['counts']['continuity']['open']} / 短路 {report['counts']['continuity']['short']} / 错接 {report['counts']['continuity']['miswire']} / 未测 {report['counts']['continuity']['untested']}）· 错接/短路隔离检查 {report['counts']['isolation_total']} 项（未测 {report['counts']['isolation']['untested']}）</div>
</div>
{origin_warn}
{defect_html}
<h2>1. 逐根通断测试记录表</h2>
<div class="card"><table><thead><tr>
  <th>测试号</th><th>线号</th><th>端 A</th><th>端 B</th><th>预期结果</th><th>实测结果</th><th>判定</th><th>端点追溯</th>
</tr></thead><tbody>{cont_rows}</tbody></table></div>
<h2>2. 错接与短路隔离检查表（共 {report['counts']['isolation_total']} 组非连接端点对，完整矩阵见 miswire_matrix.csv）</h2>
<div class="card"><table><thead><tr>
  <th>检查号</th><th>端 A</th><th>端 B</th><th>预期隔离</th><th>实测结果</th><th>判定</th>
</tr></thead><tbody>{iso_rows}</tbody></table></div>
</main></html>"""


def export_test_package(folder, graph, records=None):
    """Export continuity_table.csv, miswire_matrix.csv, test_record_template.json, test_plan.json, test_report.html."""
    report = evaluate_test_plan(graph, records)
    template = build_test_template(graph)

    cont_csv = [["测试号", "线号", "端 A", "端 A 网络", "端 B", "端 B 网络", "预期结果", "实测结果", "实测阻值(Ω)", "判定", "端点追溯", "数据来源", "备注"]]
    for r in report["continuity"]:
        cont_csv.append([
            r["test_id"], r["wire_id"], r["endpoint_a"], r["net_a"], r["endpoint_b"], r["net_b"],
            r["expected"], r["measured"], "" if r["resistance_ohm"] is None else str(r["resistance_ohm"]),
            r["verdict_label"], r["trace"], report["data_origin_label"], r["note"],
        ])
    write_csv(folder / "continuity_table.csv", cont_csv)

    iso_csv = [["检查号", "端 A", "端 A 线号", "端 B", "端 B 线号", "预期状态", "实测状态", "判定", "缺陷追溯", "数据来源"]]
    for r in report["isolation"]:
        iso_csv.append([
            r["test_id"], r["endpoint_a"], r["wire_a"], r["endpoint_b"], r["wire_b"],
            r["expected"], r["measured"], r["verdict_label"], r["trace"], report["data_origin_label"],
        ])
    write_csv(folder / "miswire_matrix.csv", iso_csv)

    tpl_path = folder / "test_record_template.json"
    tpl_path.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(tpl_path.read_text(encoding="utf8")) != template:
        raise OSError("Test record template verification failed")

    plan_path = folder / "test_plan.json"
    plan_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(plan_path.read_text(encoding="utf8")) != report:
        raise OSError("Test plan JSON verification failed")

    html = _render_test_report_html(report)
    html_path = folder / "test_report.html"
    html_path.write_text(html, encoding="utf8")
    if html_path.read_text(encoding="utf8") != html:
        raise OSError("Test report HTML verification failed")
    return report
