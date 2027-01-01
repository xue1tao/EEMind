"""Offline, script-free, human-readable view of the topology JSON."""
from html import escape
from pathlib import Path
import json

from .harness import COLOR_SWATCHES, wire_key
from .trace import topology_trace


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
summary{cursor:pointer}details:target{background:#d4f6ea;scroll-margin:25vh}tr:hover{background:#edf8ff}
strong{display:inline-block;padding:3px 10px;border-radius:6px;background:#e8eef4}
.error{color:#a52521;background:#ffebe7}.unknown{color:#824709;background:#fff1d2}
.no_conflict{color:#00685d;background:#d4f6ea}header{border-bottom:2px solid #148374;padding:14px 0}
td:last-child{white-space:normal;overflow-wrap:anywhere;min-width:6em}
small{font-size:13px;color:#576b82}h1{font-size:30px}h2{letter-spacing:.03em}
@media(max-width:680px){body{padding:5%}h1{font-size:23px}th,td{padding:9px}}
@media print{body{background:white;padding:0}div{overflow:visible}th{color:#142e42}tr{break-inside:avoid}}
</style><body id="top"><header>EEMind</header><h1>多板连接清单</h1>"""]
    blocks.append(f'<p>{len(graph["boards"])} 个板卡实例，{len(pins)} 个针脚，'
                  f'{len(graph["local_nets"])} 个板内网络，{len(graph["wires"])} 根声明导线，'
                  f'{len(graph["groups"])} 个连通组。缺少网络名的针脚共 {len(graph["unresolved"])} 个。</p>')
    states = {"error":"冲突", "unknown":"待确认", "no_conflict":"未见冲突"}
    results = graph.get("review", [])
    if results:
        counts = {k:sum(row["status"] == k for row in results) for k in states}
        unit = "项" if any(row.get("kind") for row in results) else "组"
        blocks.append(" ".join(f'<strong class="{k}">{v}　{counts[k]} {unit}</strong>'
                               for k,v in states.items()))
        if not graph["wires"]:
            blocks.append("<p>未声明跨板导线，无法完成跨板电气审查。</p>")
        blocks.append("<p>按已接线端子和显式声明的设备核对。未见冲突仅限已实现规则，不代表整机可以上电。"
                      "点击组号查看组内全部针脚。</p>")
        rows = []
        traced = zip(results, topology_trace(graph))
        for row, trace in sorted(traced, key=lambda pair: list(states).index(pair[0]["status"])):
            status = row["status"]
            badge = f'<strong class="{status}">{states[status]}</strong>'
            why = "<br>".join(text(f["id"] + "　" + f["reason"] +
                                   (" · " + f["action"] if f["action"] else "")) for f in trace["checks"])
            if trace["related_groups"] and row.get("group"):
                why += "<br>同端口相关组 " + "、".join(f"G{g:02}" for g in trace["related_groups"])
            if row.get("kind") == "mating":
                ends = "直接对插 " + " ↔ ".join(map(text, row["ports"]))
                rows.append((f"镜像后 {row['rotation_deg']}°", badge, ends, why))
            elif row.get("kind") == "i2c_bus":
                ref_links = " / ".join(f'<a href="#g{g}">G{g:02}</a>' for g in row["groups"])
                ends = "I2C 总线：" + "、".join(text(d) for d in row["devices"])
                rows.append((ref_links, badge, ends, why or "已核对声明"))
            else:
                ends = "<br>".join(terminal(e)+"　"+text(pins[tuple(e)]["net"]) for e in row["endpoints"])
                rows.append((link(row["endpoints"][0]), badge, ends, why or "已核对声明"))
        blocks.append(panel("跨板检查", ["组号","结果","线束端点与网络","依据或待办"], rows))
        for row in results:
            if row.get("kind") != "mating" or not row["mapping"]:
                continue
            blocks.append(panel("直接对插 · " + " ↔ ".join(map(text, row["ports"])),
                                ["A 面格位", "A 端", "B 端应接", "清单声明"],
                                [(m["slot"], terminal(m["left"]), terminal(m["expected"]),
                                  terminal(m["declared"]) if m["declared"] else "未声明")
                                 for m in row["mapping"]]))
    else:
        blocks.append("<p>本报告没有跨板检查结果。</p>")
    rows = [(text(b["id"]), text(b["project"]), text(", ".join(b.get("pages") or [])),
             text(", ".join(b["selected"])),
             "自动候选" if b["selection"] == "automatic" else "手动指定", text(b["drc_count"]))
            for b in graph["boards"]]
    blocks.append(panel("板卡与连接器", ["实例","工程","图页","位号","来源","原理图 DRC 条目"], rows))
    if graph.get("interfaces"):
        rows = []
        for bus in graph["interfaces"]:
            members = "　".join(text(m["number"]+" "+m["signal"]) for m in bus["members"])
            notes = [label + text(", ".join(bus[k])) for k,label in
                     [("missing","未识别 "), ("duplicates","重复 ")] if bus[k]]
            rows.append((terminal([bus["board"],bus["ref"]]),text(bus["bus"]), members,
                         "<br>".join(notes) or "—"))
        blocks.append(panel("接口候选", ["实例 / 位号", "类型", "针号和信号", "名称线索"], rows))
    declared = []
    for endpoint,pin in pins.items():
        fact = pin.get("declaration")
        if not fact:
            continue
        state = {"declared":"已声明","stale":"已过期","conflict":"与名称冲突"}[fact["status"]]
        bounds = text(fact["range_v"])+" V" if "range_v" in fact else "—"
        if "logic_mv" in fact:
            bounds = "<br>".join(f"{text(k.upper())} {text(v)} mV" for k, v in fact["logic_mv"].items())
        for field, label in (("max_current_ma", "可供"), ("load_ma", "负载")):
            if field in fact:
                bounds += f"<br>{label} {text(fact[field])} mA"
        detail = fact.get("spi_role") or fact.get("drive") or ""
        if "pullup" in fact:
            pu = fact["pullup"]
            resistance = "未装" if pu["ohm"] is None else f"{pu['ohm']} Ω"
            detail = f"上拉 {resistance} · {pu['rail']} · 允许 {pu['window_ohm']} Ω"
        if "can_termination_ohm" in fact:
            r = fact["can_termination_ohm"]
            detail = "终端未装" if r is None else f"终端 {r} Ω"
        role = " ".join((fact["protocol"], fact["signal"], detail)).strip()
        declared.append((terminal(endpoint), state, text(fact["net"]), text(role),
                         bounds, text(fact["source"])))
    if declared:
        blocks.append(panel("端子声明", ["端点","状态","绑定网络","角色","电压范围与电流","来源"], declared))
    i2c_devices = graph.get("i2c_devices") or []
    if i2c_devices:
        role_names = {"target": "目标设备", "controller": "控制端", "mux": "多路复用器"}
        dev_rows = []
        for dev in i2c_devices:
            addr = (f"0x{dev['address']:02X} ({dev['address']})"
                    if dev.get("address") is not None else
                    "不适用" if dev["role"] == "controller" else "待确认")
            role = role_names.get(dev.get("role", "target"), dev.get("role"))
            if dev.get("via_mux"):
                role += f"（经 {dev['via_mux']}）"
            dev_rows.append((
                text(f"{dev['board']} / {dev['id']}"),
                text(role),
                terminal(dev["sda"]) + " " + link(dev["sda"]),
                terminal(dev["scl"]) + " " + link(dev["scl"]),
                text(addr),
                text(dev["source"]),
            ))
        blocks.append(panel("I²C 设备声明", ["实例 / 设备", "角色", "SDA 端点", "SCL 端点", "7 位地址", "来源"], dev_rows))
    wire_specs = {wire_key(w["endpoints"]): w for w in (graph.get("harness") or {}).get("wires", [])}
    if wire_specs:
        def spec_text(a, b):
            item = wire_specs.get(wire_key((a, b)))
            if not item:
                return "—"
            parts = []
            if "color" in item:
                cn = COLOR_SWATCHES.get(item["color"], (None,))[0]
                parts.append(f"{item['color']} ({cn})" if cn else item["color"])
            if "gauge" in item:
                parts.append(item["gauge"])
            if "length_mm" in item:
                parts.append(f"{item['length_mm']} mm")
            if "note" in item:
                parts.append(item["note"])
            return text(" · ".join(parts))

        rows = [(terminal(a), text(pins[tuple(a)]["net"]), terminal(b), text(pins[tuple(b)]["net"]),
                 spec_text(a, b), link(a)) for a, b in graph["wires"]]
        blocks.append(panel("跨板线束", ["端点 A", "网络 A", "端点 B", "网络 B", "装配记录（非额定依据）", "组号"], rows))
        blocks.append("<p><small>线色、线径、长度与备注仅作装配记录，不作为电气额定值或载流能力依据。</small></p>")
    else:
        rows = [(terminal(a), text(pins[tuple(a)]["net"]), terminal(b), text(pins[tuple(b)]["net"]), link(a))
                for a, b in graph["wires"]]
        blocks.append(panel("跨板线束", ["端点 A","网络 A","端点 B","网络 B","组号"], rows)
                      if rows else "<p>未声明跨板线束，各板独立。</p>")
    blocks.append("<h2>连通组</h2>")
    for i, group in enumerate(graph["groups"], 1):
        nets = dict.fromkeys((p[0], pins[tuple(p)]["net"]) for p in group)
        label = " ↔ ".join(f"{text(b)} / {text(n)}" for b,n in nets)
        detail = "<br>".join(terminal(p) for p in group)
        blocks.append(f'<details id="g{i}"><summary>G{i:02}　{label}　({len(group)} 针)</summary>{detail}</details>')
    rows = [(terminal(p), text(v.get("page")), text(v["name"]), text(v["net"]), text(v["supplier_part"]), link(p),
             {"candidate":"候选", "ambiguous":"命名冲突", "unknown":"待确认"}[v.get("hint",{}).get("status","unknown")])
            for p,v in pins.items()]
    blocks.append(panel("逐针索引", ["实例 / 位号 / 针号","图页","针名","板内网络","物料号","组号","识别"], rows))
    return "\n".join(blocks) + '<p><a href="#top">回到顶部</a></p></body></html>'


def write_report(path: Path):
    html = render(json.loads(path.read_text(encoding="utf8")))
    dest = path.with_suffix(".html")
    dest.write_text(html, encoding="utf8")
    if html != dest.read_text(encoding="utf8"):
        raise OSError("HTML export verification failed")
    return dest
