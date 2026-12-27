"""Portable engineering change report and CLI. Keep results independent of local paths."""
from datetime import datetime
from html import escape
import json
from .paths import output_root

from .capture import capture
from .compare import compare
from .contracts import read_constraints, read_json
from .solution import _json, export_solution, label, write_csv
from .topology import projects


STATUS = {"error": "发现冲突", "unknown": "待确认", "no_conflict": "未见冲突", "missing": "缺少端子"}
KIND = {"added": "新增", "removed": "移除", "modified": "变更"}
REASONS = {"missing": "端子缺失", "disconnected": "原配对已移除", "terminal": "端子或器件变更",
           "network": "同网支路变更", "review": "审查结论变化"}
STAGES = (("baseline", "基线版本"), ("reuse", "新版沿用旧线束"), ("target", "新版当前接线"))
TYPES = (("boards", "板卡"), ("pins", "针脚"), ("devices", "I²C 器件"))
SOURCES = {"offline": "离线快照", "eda": "客户端采集"}


def _text(value):
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _fields(row, side):
    obj = row[side]
    if not obj:
        return "—"
    fields = row["fields"] or list(obj)
    return " · ".join(f"{field}={_text(obj[field])}" for field in fields if obj.get(field) not in (None, {})) or "—"


def change_rows(data):
    for name, category in TYPES:
        for r in data[name]:
            yield [category, label(r["key"]), KIND[r["kind"]], _fields(r, "before"), _fields(r, "after")]
    for kind in ("removed", "added"):
        for a, b in data["wires"][kind]:
            yield ["导线", label(a), KIND[kind], label(b) if kind == "removed" else "—",
                   label(b) if kind == "added" else "—"]


def _table(head, rows):
    th = "".join(f"<th>{s}</th>" for s in head)
    body = "".join("<tr>" + "".join(f"<td>{escape(s)}</td>" for s in row) + "</tr>" for row in rows)
    return f"<div><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>" if body else "<p>无相关条目</p>"


def render_eco(data):
    plan, wires = data["plan"], data["wires"]
    out = ["""<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EEMind · 工程变更报告</title><style>
*{box-sizing:border-box}body{margin:0;background:#f2f5fa;color:#172a44;font:14px/1.65 'Segoe UI','Microsoft YaHei',sans-serif}
main{max-width:1120px;margin:auto;padding:32px 3%}header{background:#152944;color:white;padding:24px 28px;border-radius:14px}
header b{color:#76e5cd;letter-spacing:2px}h1{font-size:26px;margin:6px 0 12px}h2{font-size:18px;margin:26px 0 10px}
section{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-top:16px}
article,div{background:white;border:1px solid #d9e1ec;border-radius:12px;overflow:auto}
article{padding:16px 20px}article strong{display:block;font-size:20px;margin:4px 0}
.error,.missing{color:#bc3547}.unknown{color:#976100}.no_conflict{color:#007661}
table{border-collapse:collapse;width:100%;text-align:left}th{background:#e9eef7;white-space:nowrap}th,td{padding:10px 13px;border-bottom:1px solid #e6ebf4}
td{overflow-wrap:anywhere;min-width:72px}td:nth-child(2){min-width:118px}p{color:#4b617e}a{color:#254dd0}small{color:#536786}
@media(max-width:660px){section{grid-template-columns:1fr}main{padding:14px}}
@media print{body{background:white}header,header b{color:#152944}div{overflow:visible}tr{break-inside:avoid}td{font-size:11px}}
</style><main><header><b>EEMind　/　ECO</b><h1>工程变更与线束影响</h1>"""]
    out.append(f'{len(data["boards"])} 个板卡实例变化　·　{len(data["pins"])} 个针脚差异　·　'
               f'{len(wires["affected"])} 根旧导线受影响</header><section>')
    items = []
    for key, title in STAGES:
        stage = data[key]
        status = stage["status"]
        summary = (stage["reason"] if status == "missing" else
                   f'{stage["wire_count"]} 根导线　{stage["errors"]} 项冲突　{stage["unknown"]} 项待确认')
        out.append(f'<article>{title}<strong class="{status}">{STATUS[status]}</strong>{summary}</article>')
        for issue in stage.get("issues", []):
            items.append([title, issue["code"], "、".join(map(label, issue["endpoints"])), issue["reason"]])
    out.append("</section>")
    for key in ("baseline", "target"):
        names = "　".join(b["id"] + " / " + b["project"] for b in data[key]["boards"])
        out.append(f'<p>{"基线" if key == "baseline" else "新版"} · {SOURCES[data["sources"][key]]}　{escape(names)}</p>')
    if data["reuse"]["status"] == "missing":
        out.append("<p>未匹配端子　" + escape("、".join(map(label, data["reuse"]["missing"]))) + "</p>")
    out.append("<h2>改版建议</h2>")
    if plan["status"] == "solved":
        out.append(f'<p>针对新版当前接线，建议改动 {plan["changed"]} 条、新增 {plan["added"]} 条。'
                   '整图复验未见冲突。<a href="solution.html">查看求解图与锁定条件</a>　'
                   '<a href="wiring.csv">接线表</a>　<a href="solved.json">建议清单</a></p>')
        out.append(_table(["固定端", "当前对端", "建议对端"], (
            [label(m["left"]), label(m["previous"]), label(m["right"])]
            for m in plan["mapping"] if m["action"] != "keep")))
    else:
        out.append("<p>" + escape(plan["reason"]) + "</p>")
        for code, reason in plan.get("issues", {}).items():
            out.append("<p>" + escape(f"{code}　{reason}") + "</p>")
    out.append("<h2>旧线束影响</h2>")
    out.append(_table(["旧配对", "变化原因", "基线问题", "沿用旧线束时的问题"], (
        [" ↔ ".join(map(label, r["wire"])), "、".join(REASONS[k] for k in r["reasons"]),
         "、".join(r["before_codes"]) or "—", "未复验" if r["reuse_codes"] is None else "、".join(r["reuse_codes"]) or "—"]
        for r in wires["affected"])))
    out.append("<h2>审查证据</h2>")
    out.append(_table(["接线场景", "规则", "端子", "诊断"], items))
    out.append("<h2>基线与新版当前清单的差异</h2>")
    out.append(_table(["对象", "标识", "变化", "原值", "新值"], change_rows(data)))
    out.append('<p><a href="eco.json">完整变更记录</a>　<a href="changes.csv">差异表</a></p>'
               '<small>按板卡实例、连接器位号与针号对齐。建议以新版当前清单为起点，未写回工程。'
               '无导线时无法判定跨板连接。结果仅覆盖给定快照、声明和已实现的规则。</small></main></html>')
    return "".join(out)


def export_eco(folder, baseline, old_snaps, target, snaps, constraints=None, sources=("offline", "offline")):
    data = compare(baseline, old_snaps, target, snaps, constraints)
    data["sources"] = {"baseline": sources[0], "target": sources[1]}
    if data["plan"]["status"] == "solved":
        export_solution(folder, target, snaps, data["plan"])
    write_csv(folder / "changes.csv", [["对象", "标识", "变化", "原值", "新值"], *change_rows(data)])
    _json(folder / "eco.json", data)
    report = folder / "eco.html"
    page = render_eco(data)
    report.write_text(page, encoding="utf8")
    if report.read_text(encoding="utf8") != page:
        raise OSError("ECO report verification failed")
    return data


def compare_cli(args):
    old, new = read_json(args.baseline), read_json(args.system)
    old_names, new_names = projects(old), projects(new)
    constraints = read_constraints(args.constraints) if args.constraints else None
    if args.from_eda:
        if args.baseline_snapshots:
            old_snaps = read_json(args.baseline_snapshots)
            snaps, folder = capture(args.config, new_names, phase=5)
            sources = ("offline", "eda")
        else:
            snaps, folder = capture(args.config, list(dict.fromkeys(old_names + new_names)), phase=5)
            old_snaps = snaps
            sources = ("eda", "eda")
    else:
        old_snaps = read_json(args.baseline_snapshots or args.baseline.with_name("boards.json"))
        snaps = read_json(args.snapshots or args.system.with_name("boards.json"))
        sources = ("offline", "offline")
        folder = output_root() / datetime.now().strftime("eco-%Y%m%d-%H%M%S-%f")
        folder.mkdir(parents=True)
    data = export_eco(folder, old, old_snaps, new, snaps, constraints, sources)
    print("ECO:", (folder / "eco.html").resolve())
    print("Pin changes:", len(data["pins"]), "affected wires:", len(data["wires"]["affected"]))
    for key, title in STAGES:
        stage = data[key]
        print(title, stage["status"], *(f["code"] for f in stage.get("issues", [])))
    print("Proposal:", data["plan"]["status"])
    if args.strict:
        # The proposed fix is a separate artifact. Never clear the supplied design with it.
        if data["target"]["status"] == "error":
            return 2
        if data["target"]["status"] != "no_conflict" or data["reuse"]["status"] == "missing":
            return 3
    return 0
