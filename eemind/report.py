"""Offline, script-free, human-readable view of the topology JSON."""
from html import escape
from pathlib import Path
import json


def render(graph):
    def text(value):
        return escape(str(value)) if value is not None else "待确认"

    pins = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    groups = {tuple(endpoint): i for i, group in enumerate(graph["groups"], 1) for endpoint in group}

    def terminal(endpoint):
        return text(" / ".join(endpoint))

    def link(endpoint):
        group = groups[tuple(endpoint)]
        return f'<a href="#g{group}">G{group:02}</a>'

    def panel(title, headings, rows):
        head = "".join(f"<th>{h}</th>" for h in headings)
        body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows)
        return f"<h2>{title}</h2><div><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"

    blocks = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EEMind 多板连接清单</title><style>
*{box-sizing:border-box}body{margin:auto;max-width:1080px;padding:32px 5%;background:#f5f8fb;
font:15px/1.65 'Segoe UI','Microsoft YaHei',sans-serif;color:#162d45}
header{font-weight:700;letter-spacing:2px;color:#006b62}h1{margin:10px 0 0}h2{font-size:19px;margin:32px 0 10px}
p{color:#516377}div{overflow:auto;background:white;border:1px solid #dce5ea;border-radius:9px}
table{width:100%;border-collapse:collapse;text-align:left;white-space:nowrap}
th,td{padding:9px 14px;border-bottom:1px solid #edf1f5}th{background:#17354f;color:white}
a{color:#006f64;font-weight:bold}details{padding:10px 16px;background:white;border-bottom:1px solid #dce5ea}
summary{cursor:pointer}details:target{background:#d4f6ea;scroll-margin:38vh}tr:hover{background:#edf8ff}
@media print{body{background:white;padding:0}div{overflow:visible}th{color:#142e42}tr{break-inside:avoid}}
</style><body id="top"><header>EEMind</header><h1>多板连接清单</h1>"""]
    blocks.append(f'<p>{len(graph["boards"])} 个板卡实例，{len(pins)} 个针脚，'
                  f'{len(graph["local_nets"])} 个板内网络，{len(graph["wires"])} 根声明导线，'
                  f'{len(graph["groups"])} 个连通组。缺少网络名的针脚共 {len(graph["unresolved"])} 个。</p>')
    blocks.append("<p>点击组号可定位连接路径。线束来自输入清单，电压、电流和通信方向尚未审查。</p>")
    rows = [(text(b["id"]), text(b["project"]), text(", ".join(b["selected"])),
             "自动候选" if b["selection"] == "automatic" else "手动指定", text(b["drc_count"]))
            for b in graph["boards"]]
    blocks.append(panel("板卡与连接器", ["实例","工程","位号","来源","原理图 DRC 条目"], rows))
    rows = [(terminal(a), text(pins[tuple(a)]["net"]), terminal(b), text(pins[tuple(b)]["net"]), link(a))
            for a,b in graph["wires"]]
    blocks.append(panel("跨板线束", ["端点 A","网络 A","端点 B","网络 B","组号"], rows)
                  if rows else "<p>未声明跨板线束，各板独立。</p>")
    blocks.append("<h2>连通组</h2>")
    for i, group in enumerate(graph["groups"], 1):
        nets = dict.fromkeys((p[0], pins[tuple(p)]["net"]) for p in group)
        label = " ↔ ".join(f"{text(b)} / {text(n)}" for b,n in nets)
        detail = "<br>".join(terminal(p) for p in group)
        blocks.append(f'<details id="g{i}"><summary>G{i:02}　{label}　({len(group)} 针)</summary>{detail}</details>')
    rows = [(terminal(p), text(v["name"]), text(v["net"]), text(v["supplier_part"]), link(p))
            for p,v in pins.items()]
    blocks.append(panel("逐针索引", ["实例 / 位号 / 针号","针名","板内网络","物料号","组号"], rows))
    return "\n".join(blocks) + '<p><a href="#top">回到顶部</a></p></body></html>'


def write_report(path: Path):
    html = render(json.loads(path.read_text(encoding="utf8")))
    dest = path.with_suffix(".html")
    dest.write_text(html, encoding="utf8")
    if html != dest.read_text(encoding="utf8"):
        raise OSError("HTML export verification failed")
    return dest
