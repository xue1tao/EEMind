"""Self-contained review evidence. Only verified solutions get a reusable manifest."""
import csv
from html import escape
import json

from .contracts import read_json
from .harness import sync_harness
from .report import write_report
from .review import review
from .topology import build


ACTIONS = {"move": "换针", "keep": "保留", "add": "新增"}
STATUS = {"solved": "已求解", "unsatisfiable": "约束无解", "unknown": "待确认"}


def label(ep):
    return "/".join(ep) if ep else "—"


def _json(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf8")
    if read_json(path) != obj:
        raise OSError(f"Failed to verify {path.name}")
    return path


def _topology(output, name, spec, snapshots):
    graph = build(spec, snapshots)
    graph["review"] = review(graph)
    if name == "topology" and (not graph["review"] or any(
            r["status"] != "no_conflict" for r in graph["review"])):
        raise RuntimeError("Final review failed, refusing harness export")
    write_report(_json(output / (name + ".json"), graph))


def csv_cell(value):
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def write_csv(path, rows):
    rows = [[csv_cell(value) for value in row] for row in rows]
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        csv.writer(file).writerows(rows)
    with path.open(encoding="utf-8-sig", newline="") as file:
        if list(csv.reader(file)) != rows:
            raise OSError("CSV verification failed")


def _csv(path, mapping):
    rows = [["左端", "左端信号", "原对端", "新对端", "右端信号", "动作", "锁定"]]
    for row in mapping:
        rows.append([label(row["left"]), row["signals"][0], label(row["previous"]),
                     label(row["right"]), row["signals"][1], ACTIONS[row["action"]],
                     "是" if row["locked"] else "否"])
    write_csv(path, rows)


def _verify_mapping(result, spec):
    cfg = result["constraints"]
    rows = result["mapping"]
    pairs = [[m["left"], m["right"]] for m in rows]
    selected = cfg["left"] + cfg["right"]
    fixed = [w for w in spec.get("wires", []) if all(ep not in selected for ep in w)]
    if ([a for a, _ in pairs] != cfg["left"] or sorted(b for _, b in pairs) != sorted(cfg["right"])
            or any(p not in pairs for p in cfg.get("locked", [])) or fixed + pairs != result["wires"]):
        raise RuntimeError("Scope, lock or coverage verification failed")


def export_solution(output, spec, snapshots, result):
    _topology(output, "before", spec, snapshots)
    if result["status"] == "solved":
        _verify_mapping(result, spec)
        solved = sync_harness(spec, result["wires"], result["mapping"])
        _topology(output, "topology", solved, snapshots)
        _csv(output / "wiring.csv", result["mapping"])
        _json(output / "solved.json", solved)
    _json(output / "solution.json", result)
    page = render_solution(result)
    dest = output / "solution.html"
    dest.write_text(page, encoding="utf8")
    if dest.read_text(encoding="utf8") != page:
        raise OSError("Solution HTML verification failed")


def _diagram(result):
    rows = result["mapping"]
    right = result["constraints"]["right"]
    slots = {tuple(ep): i for i, ep in enumerate(right)}
    height = 74 + 46 * len(rows)
    output = [f'<svg viewBox="0 0 840 {height}" role="img" aria-label="求解后的逐针连接">',
              '<text x="26" y="28">固定端</text><text x="814" y="28" text-anchor="end">配接端</text>']
    for i, row in enumerate(rows):
        y1 = 64 + 46 * i
        y2 = 64 + 46 * slots[tuple(row["right"])]
        color = {"move": "#b94b19", "keep": "#48627a", "add": "#007b70"}[row["action"]]
        line = f"M314 {y1} C410 {y1} 430 {y2} 526 {y2}"
        output.append(f'<path d="{line}" stroke="white" stroke-width="9" fill="none"/>'
                      f'<path d="{line}" stroke="{color}" stroke-width="3" fill="none"/>')
        for side, x, y, align, signal in (("left", 314, y1, "start", 0), ("right", 526, y2, "end", 1)):
            name = escape(label(row[side]) + "   ·   " + row["signals"][signal])
            pos = 26 if not signal else 814
            output.append(f'<circle cx="{x}" cy="{y}" r="5" fill="{color}"/>'
                          f'<text x="{pos}" y="{y+5}" text-anchor="{align}" fill="{color}">{name}</text>')
    return "".join(output) + "</svg>"


def render_solution(result):
    summary = STATUS[result["status"]]
    parts = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>EEMind · 线束求解</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f9;color:#19344b;font:15px/1.65 "Segoe UI","Microsoft YaHei",sans-serif}
main{max-width:1040px;margin:auto;padding:32px 4%}header{background:#15334c;padding:24px 30px;border-radius:15px;color:white}
header b{letter-spacing:2px;color:#87e4d4}h1{font-size:26px;margin:9px 0}h2{font-size:18px;margin:25px 0 10px}
section{border:1px solid #dce4ec;border-radius:12px;background:white;overflow:auto}svg{display:block;min-width:700px;width:100%;font-size:15px}
table{width:100%;border-collapse:collapse;white-space:nowrap}th,td{padding:11px 15px;border-bottom:1px solid #e8edf3;text-align:left}
th{color:#38526d;background:#e6edf3}.move{background:#fff3e9;color:#9f3e12}.add{color:#006b61}
a{color:#006e66;font-weight:600;margin-right:20px}p{overflow-wrap:anywhere}small{color:#546a7e}
@media print{body{background:white}main{padding:0}header,header b{color:#17334b}section{overflow:visible}svg{min-width:0}table{font-size:12px}}
</style><main><header><b>EEMind　/　HARNESS</b>""",
             f"<h1>线束求解　·　{summary}</h1>"]
    cfg = result["constraints"]
    parts.append(f'{len(cfg["left"])} 对端子　 /　{len(cfg.get("locked", []))} 对锁定　 /　'
                 f'{result["fixed_wires"]} 条范围外导线保留</header>')
    if result["status"] == "solved":
        parts.append(f'<h2>改动 {result["changed"]} 条旧线，新增 {result["added"]} 条线</h2>')
        parts.append('<p>橙色表示换针，绿色表示新增。按物理针号核对，图中顺序不表示连接器朝向。</p>')
        parts.append("<section>" + _diagram(result) + "</section>")
        parts.append('<h2>逐针改线清单</h2><section><table><tr><th>固定端</th><th>原对端</th>'
                     '<th>新对端</th><th>动作</th><th>约束</th></tr>')
        for row in result["mapping"]:
            values = [escape(label(row[k])) for k in ("left", "previous", "right")]
            values += [ACTIONS[row["action"]], "锁定" if row["locked"] else "可调"]
            parts.append(f'<tr class="{row["action"]}">' + "".join(f"<td>{v}</td>" for v in values) + "</tr>")
        parts.append('</table></section><p><a href="topology.html">查看改后复验</a>'
                     '<a href="wiring.csv">下载接线表</a><a href="solved.json">查看新清单</a></p>')
    else:
        parts.append("<h2>" + escape(result["reason"]) + "</h2>")
        if result.get("ambiguity"):
            count = result["ambiguity"]["differing_pins"]
            parts.append(f"<p>两种等成本配对有 {count} 个固定端的去向不同。"
                         "这里只列出一处差异，可能还有其他选择。核实后在求解约束中锁定配对并重新求解。</p>")
        if result.get("lock_conflicts"):
            parts.append("<p>请核实这些针脚的用途和锁定依据。保留其余约束，确认后再求解。</p>")
        if result.get("shortage"):
            parts.append("<p>当前锁定和角色限制下无法一一配对。下列候选只按角色筛选，不能作为接线建议。</p>")
        for code, why in result.get("issues", {}).items():
            parts.append(f"<p>{escape(code)}　{escape(why)}</p>")
        for group in result.get("candidates", []):
            ends = "、".join(label(ep) for ep in group["right"]) or "无兼容端点"
            parts.append(f'<p>{escape(label(group["left"]))} → {escape(ends)}</p>')
        parts.append("<p>未生成可用线束，请复核约束与端子声明。</p>")
    parts.append('<h2>原始接线</h2><p><a href="before.html">查看原始审查</a>'
                 '<a href="solution.json">查看求解依据</a></p>')
    for f in result["before"]:
        parts.append(f'<p>{escape(f["code"])}　{escape(f["reason"])}</p>')
    parts.append("<small>仅复核清单声明与已实现的规则。装配前请核对实际针号、电平、额定值和配接方向。</small></main></html>")
    return "".join(parts)
