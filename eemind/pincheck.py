"""Read-only firmware assignments vs. board-local nets and declared wiring."""
from collections import defaultdict
from html import escape
import re

from .netlist import pins_for, require_text
from .solution import _json, write_csv

IDENT = r"[A-Za-z_][A-Za-z_0-9]*"
LABEL = {"ok": "匹配", "conflict": "冲突", "unknown": "待核实"}


def constants(text):
    """Parse isolated configuration declarations, never run a compiler or evaluate expressions."""
    if not isinstance(text, str):
        raise ValueError("firmware 需要文本")
    found = defaultdict(list)
    for line, raw in enumerate(text.splitlines(), 1):
        raw = raw.split("//", 1)[0].strip()
        if not raw:
            continue
        define = re.fullmatch(rf"#define\s+({IDENT})\s+({IDENT}|\d+)", raw)
        scalar = re.fullmatch(rf"(?:const|constexpr)\s+(?:int|uint8_t|uint16_t|auto)\s+({IDENT})\s*=\s*({IDENT}|\d+)\s*;", raw)
        array = re.fullmatch(rf"(?:const|constexpr)\s+(?:int|uint8_t|uint16_t)\s+({IDENT})\s*\[(\d*)\]\s*=\s*\{{([^}}]*)\}}\s*;", raw)
        if define or scalar:
            key, value = (define or scalar).groups()
            found[key].append((line, [value], False))
        elif array:
            key, size, body = array.groups()
            values = [v.strip() for v in body.split(",")]
            if (size and int(size) != len(values)) or not all(re.fullmatch(IDENT + r"|\d+", v) for v in values):
                raise ValueError(f"第 {line} 行数组长度或常量非法")
            found[key].append((line, values, True))
        else:
            raise ValueError(f"第 {line} 行不支持，请只提供常量声明，不能含条件编译或表达式")
    return found


def assignments(cfg, source):
    if not isinstance(cfg, dict) or set(cfg) - {"bindings", "firmware"}:
        raise ValueError("引脚配置仅接受 bindings 和 firmware")
    bindings = cfg.get("bindings")
    if not isinstance(bindings, list) or not 1 <= len(bindings) <= 1024:
        raise ValueError("bindings 需要 1 至 1024 项")
    symbols = constants(cfg.get("firmware", "") if source is None else source)
    names = set()
    for item in bindings:
        if not isinstance(item, dict) or set(item) - {"role", "controller", "target", "symbol", "pin", "direction"}:
            raise ValueError("绑定字段非法")
        role = require_text(item.get("role"), "role")
        if role in names:
            raise ValueError(f"重复角色 {role}")
        names.add(role)
        for k, size in (("controller", 2), ("target", 3)):
            v = item.get(k)
            if not isinstance(v, list) or len(v) != size or not all(isinstance(x, str) and x.strip() for x in v):
                raise ValueError(f"{role} 的 {k} 需 {size} 个字符串")
        if item.get("direction", "any") not in ("in", "out", "any"):
            raise ValueError("direction 应为 in、out 或 any")
        if ("pin" in item) == ("symbol" in item):
            raise ValueError("每项必须指定 pin 或 symbol 其中之一")
        value = line = None
        if "pin" in item:
            value = require_text(item["pin"], "pin")
        else:
            match = re.fullmatch(rf"({IDENT})(?:\[(\d+)\])?", require_text(item["symbol"], "symbol"))
            if not match:
                raise ValueError("symbol 需要常量名或数组下标")
            key, sub = match.groups()
            if len(symbols[key]) == 1:
                line, values, array = symbols[key][0]
                index = int(sub or 0)
                if array == (sub is not None) and index < len(values):
                    value = values[index]
        yield item, ("GPIO" + value if value and value.isdigit() else value), line


def check_pins(graph, snapshots, config, firmware=None):
    projects = {b["id"]: b["project"] for b in graph["boards"]}
    ports = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    group = {tuple(ep): i for i, members in enumerate(graph["groups"]) for ep in members}
    nets = {(p["board"], p["net"]): group[ep] for ep, p in ports.items() if p["net"]}
    wired = {tuple(ep) for pair in graph["wires"] for ep in pair}
    cache, owners, outputs = {}, defaultdict(list), defaultdict(list)
    rows = []

    def mark(row, status, code, reason):
        row["issues"].append(dict(code=code, reason=reason))
        if row["status"] != "conflict":
            row["status"] = status

    def component(board, ref):
        if (board, ref) not in cache:
            snap = snapshots[projects[board]]
            cache[board, ref] = pins_for(snap["netlist"], [ref])
        return cache[board, ref]

    for item, value, line in assignments(config, firmware):
        board, ref = item["controller"]
        target = tuple(item["target"])
        row = dict(**item, resolved=value, line=line, pad=None, net=None, reached=[], status="ok", issues=[])
        rows.append(row)
        if not value:
            mark(row, "unknown", "PIN-01", "固件常量缺失、重复或下标无法确定")
            continue
        if board not in projects:
            mark(row, "unknown", "PIN-02", "清单缺少板卡实例")
            continue
        try:
            pins = component(board, ref)
        except ValueError as exc:
            mark(row, "unknown", "PIN-02", f"主控证据不足 · {exc}")
            continue
        matched = []
        for p in pins:
            primary = p.name.split("/")[0].strip().upper()
            # Pico labels such as GPIO26_ADC0 still name GPIO26. Do not match arbitrary substrings.
            if value.upper() in (primary, re.sub(r"^(GPIO[0-9]+)_ADC[0-9]+$", r"\1", primary)):
                matched.append(p)
        if len(matched) != 1:
            mark(row, "unknown", "PIN-02", "未能唯一定位主控引脚，请核对快照和引脚名称")
            continue
        pin = matched[0]
        row.update(pad=pin.number, net=pin.net)
        owners[board, ref, pin.number].append(row)
        if not pin.net or pin.net.startswith("unconnected-"):
            mark(row, "unknown", "PIN-03", "主控针脚无有效网络")
            continue
        gid = nets.get((board, pin.net))
        if gid is not None:
            row["reached"] = graph["groups"][gid]
        if item.get("direction") == "out":
            outputs[("group", gid) if gid is not None else (board, pin.net)].append(row)
        if target[0] not in projects:
            mark(row, "unknown", "PIN-03", "清单缺少目标板卡实例")
            continue
        try:
            dest = next(p for p in component(*target[:2]) if p.number == target[2])
        except (ValueError, StopIteration):
            mark(row, "unknown", "PIN-03", "目标器件或针脚在快照中缺失")
            continue
        row["target_net"] = dest.net
        if not dest.net or dest.net.startswith("unconnected-"):
            mark(row, "unknown", "PIN-03", "目标针脚无有效网络")
            continue
        if target[0] == board:
            linked = pin.net == dest.net or (gid is not None and gid == nets.get((board, dest.net)))
        else:
            other = nets.get((target[0], dest.net))
            linked = gid is not None and gid == other
            if not linked and (gid is None or other is None or any(
                    not any(tuple(ep) in wired for ep in graph["groups"][i]) for i in (gid, other))):
                mark(row, "unknown", "PIN-03", "跨板路径缺少接线证据")
                continue
        if not linked:
            mark(row, "conflict", "PIN-04", "实际网络未到达预期针脚")
        if linked and item.get("direction") in ("in", "out") and any(
                (ports[tuple(ep)].get("declaration") or {}).get("protocol") == "POWER"
                and ports[tuple(ep)]["declaration"]["status"] == "declared" for ep in row["reached"]):
            mark(row, "conflict", "PIN-06", "声明的信号针脚接入已标注的电源或地线")
            continue
        if linked and item.get("direction") in ("in", "out") and target[0] == board:
            mark(row, "unknown", "PIN-06", "本板连接仅核对网络，未验证远端方向")
        if linked and target[0] != board and item.get("direction") in ("in", "out"):
            dec = ports.get(target, {}).get("declaration") or {}
            if dec.get("status") != "declared":
                mark(row, "unknown", "PIN-06", "远端方向声明缺失、已过期或存在矛盾")
                continue
            signal = dec.get("signal")
            direction = {"TX": "out", "RX": "in", "OUT": "out", "IN": "in"}.get(signal)
            if dec.get("protocol") == "POWER" or direction == item["direction"]:
                mark(row, "conflict", "PIN-06", "远端电源或信号方向与固件不兼容")
            elif not direction:
                mark(row, "unknown", "PIN-06", "缺少可核对的远端方向声明")
    for table, code, message in ((owners, "PIN-05", "同一主控针脚重复分配"),
                                 (outputs, "PIN-07", "同一网络上有多个声明为输出的角色")):
        for entries in table.values():
            if len(entries) > 1:
                for row in entries:
                    mark(row, "conflict", code, message + " · " + "、".join(r["role"] for r in entries))
    counts = {s: sum(r["status"] == s for r in rows) for s in LABEL}
    status = "conflict" if counts["conflict"] else "unknown" if counts["unknown"] else "ok"
    return dict(schema="pincheck-v1", status=status, counts=counts, rows=rows)

def export_pincheck(folder, report):
    table = [["角色", "常量", "行", "GPIO", "主控焊盘", "板内网络", "实际到达的端点", "预期端点", "结论", "原因"]]
    for row in report["rows"]:
        table.append([row["role"], row.get("symbol", ""), str(row["line"] or ""), row["resolved"] or "",
                      "/".join([*row["controller"], row["pad"] or "?"]), row["net"] or "",
                      " · ".join("/".join(ep) for ep in row["reached"]), "/".join(row["target"]),
                      LABEL[row["status"]], "；".join(i["code"] + " " + i["reason"] for i in row["issues"])])
    html_rows = []
    for i, cells in enumerate(table):
        tag = "td" if i else "th"
        html_rows.append("<tr>" + "".join(f"<{tag}>{escape(c)}</{tag}>" for c in cells) + "</tr>")
    counts = report["counts"]
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EEMind · 引脚一致性审查</title><style>
body{{background:#f1f5fa;color:#162d49;font:16px/1.6 system-ui;margin:4vw}}
header{{background:#132943;color:white;padding:20px;border-radius:16px}}h1{{margin:0;font-size:24px}}
div{{overflow:auto;margin-top:18px}}table{{width:100%;border-collapse:collapse;background:white}}
th,td{{text-align:left;padding:12px;border-bottom:1px solid #d9e3ef;min-width:4em;overflow-wrap:anywhere}}
th{{background:#dfeafa}}td:nth-last-child(1){{min-width:12em}}td:nth-child(7){{min-width:10em}}
</style><header><h1>引脚一致性 · {LABEL[report['status']]}</h1>
匹配 {counts['ok']}　冲突 {counts['conflict']}　待核实 {counts['unknown']}</header>
<p>仅核对声明范围内的引脚及连接。未验证片上复用配置、时序和实物导通。</p>
<div><table>{''.join(html_rows)}</table></div></html>"""
    folder.mkdir(parents=True, exist_ok=True)
    _json(folder / "pincheck.json", report)
    write_csv(folder / "pincheck.csv", table)
    path = folder / "pincheck.html"
    path.write_text(page, encoding="utf8")
    if path.read_text(encoding="utf8") != page:
        raise OSError("引脚审查 HTML 回读失败")
