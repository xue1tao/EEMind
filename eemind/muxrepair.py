"""Minimum-change STM32 pin reassignment with independent CubeMX replay."""
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re

from .cubemx import PORT, analyze_ioc, parse_ioc
from .stm32 import audit_matrix
from .solution import _json

MOVABLE = re.compile(r"(?:USART|UART|LPUART|SPI|I2C|TIM|CAN|FDCAN|ADC)\d*_\w+")
RESERVED = {"PA13", "PA14"}
F1_JTAG = {"PA15", "PB3", "PB4"}
MAX_NODES = 100000


@dataclass(frozen=True)
class Choice:
    name: str
    pad: str
    af: str
    remaps: tuple


def _attributes(text):
    """Keep every pin-local key, including settings that the matrix does not interpret."""
    attrs = {}
    for line in text.lstrip("\ufeff").splitlines():
        key, sep, value = line.partition("=")
        if not sep or key.lstrip().startswith(("#", "!")):
            continue
        normalized = key.strip().replace("\\ ", " ")
        match = PORT.match(normalized.split(".", 1)[0])
        if not match or "." not in normalized:
            continue
        name, field = normalized.split(".", 1)
        pin = match[1].upper()
        attrs.setdefault(pin, []).append((name, field, value.strip()))
    return attrs


def _options(pin, original, catalog, protected, locked):
    """Enumerate package-supported choices, keeping explicitly locked AF values."""
    current = pin["pin"]
    signal = pin["functions"][0].upper() if len(pin["functions"]) == 1 else ""
    if current in locked or not MOVABLE.fullmatch(signal):
        if original["status"] == "conflict" and any(
                i["code"] in ("MUX-02", "MUX-03", "MUX-04") for i in original["issues"]):
            return []
        options = tuple(original["choices"])
        return [Choice(pin["raw"], original["pad"], pin["af"], options)]
    choices = []
    for name, entry in catalog.items():
        if signal not in entry["signals"]:
            continue
        logical = name.split(" ")[0]
        if logical in protected and logical != current:
            continue
        if "[" in name and name != pin["raw"]:
            continue
        values = entry["signals"][signal]
        af = pin["af"]
        if af:
            matches = [v for v in values if v == af.upper() or (
                v.startswith("GPIO_AF") and re.fullmatch(r"(?:GPIO_)?AF" + v.split("_")[1][2:], af.upper()))]
            if matches:
                values = matches
            elif len(values) == 1:
                af = values[0]
            else:
                continue
        if af and af in values:
            values = [af]
        if logical == current and entry["pad"] == original["pad"]:
            name = pin["raw"]
        choices.append(Choice(name, entry["pad"], af, tuple(values)))
    return sorted(choices, key=lambda c: (c.name != pin["raw"], c.af != pin["af"], c.name))


def _rewrite(text, pins, choices):
    """Rewrite keys and indexed pin values in a single pass, including swaps."""
    changes = {pin["pin"]: choice for pin, choice in zip(pins, choices)
               if pin["raw"] != choice.name or pin["af"] != choice.af}
    output = []
    for line in text.splitlines(keepends=True):
        key, sep, value = line.partition("=")
        clean = key.lstrip("\ufeff").strip().replace("\\ ", " ")
        if sep and re.fullmatch(r"Mcu\.Pin\d+", clean):
            match = PORT.match(value.strip())
            if match and match[1].upper() in changes:
                choice = changes[match[1].upper()]
                value = value.replace(value.strip(), choice.name, 1)
        elif sep and "." in clean:
            match = PORT.match(clean.split(".", 1)[0])
            if match and match[1].upper() in changes:
                choice = changes[match[1].upper()]
                prefix = key.lstrip("\ufeff").split(".", 1)[0]
                key = key.replace(prefix.strip(), choice.name.replace(" ", "\\ "), 1)
                if clean.endswith(".GPIO_AF"):
                    value = value.replace(value.strip(), choice.af, 1)
        output.append(key + sep + value)
    return "".join(output)


def _search(pins, options, accept, max_nodes):
    """Branch and bound. A search cap never turns a partial result into a repair."""
    order = sorted(range(len(pins)), key=lambda i: (len(options[i]), i))
    assigned = [None] * len(pins)
    best = None
    visits = 0

    def visit(index, occupied, names, remaps, moved, changed_af):
        nonlocal visits, best
        visits += 1
        if visits > max_nodes:
            raise OverflowError("搜索达到上限，未证明最少改动")
        if best and (moved, changed_af) > best[0][:2]:
            return
        if index == len(order):
            # Prefer the default F1 route when equally small changes are possible.
            rank = (moved, changed_af, sum(not min(x).endswith("0") for x in remaps.values()),
                    tuple(c.name for c in assigned))
            if (not best or rank < best[0]) and accept(assigned):
                best = (rank, assigned.copy())
            return
        i = order[index]
        pin = pins[i]
        for choice in options[i]:
            logical = choice.name.split(" ")[0]
            if choice.pad in occupied or logical in names:
                continue
            next_remaps = remaps
            if choice.remaps and "_REMAP" in choice.remaps[0]:
                group = choice.remaps[0].split("_REMAP")[0]
                allowed = set(choice.remaps)
                if group in remaps:
                    allowed &= remaps[group]
                if not allowed:
                    continue
                next_remaps = dict(remaps)
                next_remaps[group] = allowed
            assigned[i] = choice
            visit(index + 1, occupied | {choice.pad}, names | {logical}, next_remaps,
                  moved + (choice.name != pin["raw"]), changed_af + (choice.af != pin["af"]))

    visit(0, set(), set(), {}, 0, 0)
    return (best[1] if best else None), visits


def preview(text, locks=(), *, graph=None, snapshots=None, controller=None, targets=None, max_nodes=MAX_NODES):
    """Return public evidence and a private candidate, never edit the input project."""
    info = parse_ioc(text)
    pins = info["pins"]
    matrix = audit_matrix(info)
    if not isinstance(locks, (tuple, list)) or not all(isinstance(p, str) for p in locks):
        raise ValueError("锁定引脚需为字符串列表")
    requested = {p.strip().upper() for p in locks}
    if not all(re.fullmatch(r"P[A-K](?:1[0-5]|[0-9])", p) for p in requested):
        raise ValueError("锁定引脚格式错误")
    attrs = _attributes(text)
    configured = {p["pin"] for p in pins}
    locked = set(requested)
    protected = RESERVED | (F1_JTAG if info["package"] == "LQFP48" else set())
    for pin in pins:
        name = pin["pin"]
        fields = attrs.get(name, [])
        if any(key == "Locked" and value.lower() not in ("false", "0") for _, key, value in fields):
            locked.add(name)
        if name in protected or len(pin["functions"]) != 1 or not MOVABLE.fullmatch(pin["functions"][0].upper()):
            locked.add(name)
    report = dict(schema="muxrepair-v1", model=info["model"], package=info["package"],
                  scope="hardware" if graph is not None else "matrix", revision=matrix["revision"],
                  locked=sorted(locked), before=matrix["counts"], changes=[], status="blocked",
                  input_sha256=sha256(text.encode()).hexdigest(), nodes=0)

    def stop(reason, status="blocked"):
        report.update(reason=reason, status=status)
        return report, None

    if not matrix["device"] or matrix["issues"] or matrix["counts"].get("unknown"):
        return stop("型号、封装或外设配置待核实，请先补全证据", "unknown")
    if requested - {k.split(" ")[0] for k in matrix["catalog"]}:
        raise ValueError("锁定引脚不属于当前封装")
    if matrix["status"] == "ok":
        if graph is not None:
            result = analyze_ioc(text, graph, snapshots, controller, targets)
            if result["status"] != "ok":
                return stop("芯片复用已通过，接线或硬件证据仍需核对",
                            "blocked" if result["status"] == "conflict" else "unknown")
        return stop("复用矩阵已通过", "unchanged")
    signals = Counter(fn.upper() for p in pins for fn in p["functions"] if MOVABLE.fullmatch(fn.upper()))
    if any(count > 1 for count in signals.values()):
        return stop("同一外设信号重复分配，移动引脚无法消除重复")
    if any(i["code"] == "MUX-07" for row in matrix["pins"] for i in row["issues"]):
        return stop("外设模式与信号方向矛盾，需先核实外设设置")
    if any(not p["signal"] or any(name != p["raw"] and name != p["pin"]
                                   for name, _, _ in attrs.get(p["pin"], [])) for p in pins):
        return stop("引脚名称或属性归属不明确", "unknown")
    protected |= locked | (attrs.keys() - configured)
    options = [_options(pin, original, matrix["catalog"], protected, locked)
               for pin, original in zip(pins, matrix["pins"])]
    if any(not opts for opts in options):
        return stop("锁定引脚或封装功能限制导致无可用配置")
    if graph is not None:
        original = analyze_ioc(text, graph, snapshots, controller, targets)
        if original["controller"] is None:
            return stop("无法核实主控实例或料号", "unknown")
        expected = {p["pin"]: p["targets"][0] for p in original["pins"] if len(p["targets"]) == 1}
        if any(p["status"] != "reserved" and p["pin"] not in expected for p in original["pins"]):
            return stop("部分信号缺少唯一目标，需补充端点", "unknown")

    def moved_targets(choices):
        return {PORT.match(c.name)[1].upper(): expected[p["pin"]] for p, c in zip(pins, choices)
                if p["pin"] in expected}

    def verify(choices):
        candidate = _rewrite(text, pins, choices)
        parsed = parse_ioc(candidate)
        for old, new, option in zip(pins, parsed["pins"], choices):
            if new["raw"] != option.name or new["af"] != option.af:
                return False
            if any(old[key] != new[key] for key in ("signal", "functions", "label", "mode")):
                return False
        if audit_matrix(parsed)["status"] != "ok":
            return False
        if graph is None:
            return True
        return analyze_ioc(candidate, graph, snapshots, controller, moved_targets(choices))["status"] == "ok"

    try:
        choices, visits = _search(pins, options, verify, max_nodes)
    except OverflowError as error:
        return stop(str(error), "unknown")
    report["nodes"] = visits
    if choices is None:
        return stop("在当前锁定、复用与接线约束下无可行方案")
    candidate = _rewrite(text, pins, choices)
    after = audit_matrix(parse_ioc(candidate))
    for old, new, choice in zip(pins, after["pins"], choices):
        if old["raw"] != choice.name or old["af"] != choice.af:
            report["changes"].append(dict(signal=old["signal"], line=old["line"],
                                          previous=old["raw"], proposed=choice.name,
                                          old_af=old["af"], new_af=choice.af, pad=new["pad"],
                                          options=new.get("compatible", new["choices"])))
    report.update(status="ready", reason="已通过复用复查" if graph is None else "已通过复用与接线复查",
                  moved=sum(c["previous"] != c["proposed"] for c in report["changes"]),
                  after=after["counts"], output_sha256=sha256(candidate.encode()).hexdigest())
    if graph is not None:
        report["wiring"] = dict(controller="/".join(original["controller"]), targets=moved_targets(choices))
    body = json.dumps([report, graph, snapshots, controller, targets], sort_keys=True, ensure_ascii=False)
    report["preview_id"] = sha256(body.encode()).hexdigest()
    return report, candidate

def export_repair(folder, report, candidate, *, apply=False, confirmed=False, preview_id=None,
                  graph=None, snapshots=None):
    """Publish a complete report directory only after validating the requested copy."""
    if type(apply) is not bool or type(confirmed) is not bool:
        raise ValueError("应用及确认必须为 JSON 布尔值")
    if apply:
        if not confirmed or not candidate or report["status"] != "ready":
            raise ValueError("需要可应用的预览和明确确认")
        if not preview_id or preview_id != report.get("preview_id"):
            raise ValueError("预览已过期，请重新生成")
        if sha256(candidate.encode()).hexdigest() != report["output_sha256"]:
            raise ValueError("副本与预览不一致")
    if folder.exists():
        raise FileExistsError(folder)
    folder.parent.mkdir(parents=True, exist_ok=True)
    record = dict(report, applied=apply)
    with TemporaryDirectory(dir=folder.parent) as temp:
        stage = Path(temp) / "report"
        stage.mkdir()
        if apply:
            path = stage / "repaired.ioc"
            path.write_bytes(candidate.encode("utf8"))
            saved = path.read_bytes()
            if sha256(saved).hexdigest() != record["output_sha256"]:
                raise OSError("副本校验失败")
            verified = audit_matrix(parse_ioc(saved.decode("utf8")))
            if verified["status"] != "ok" or verified["counts"] != record["after"]:
                raise ValueError("副本重导入失败")
            if record["scope"] == "hardware":
                if graph is None or snapshots is None:
                    raise ValueError("缺少副本复查所需的网表和接线")
                wiring = record["wiring"]
                mapping = _json(stage / "targets.json", wiring["targets"])
                record["targets_sha256"] = sha256(mapping.read_bytes()).hexdigest()
                replay = analyze_ioc(saved.decode("utf8"), graph, snapshots,
                                     wiring["controller"], wiring["targets"])
                if replay["status"] != "ok" or not replay["pinmap"]:
                    raise ValueError("副本网表与接线复查未通过")
                record["wiring_replay"] = dict(status="ok", counts=replay["counts"],
                                                bindings=replay["pinmap"]["bindings"])
        _json(stage / "muxrepair.json", record)
        rows = []
        for change in record["changes"]:
            columns = [change["signal"], change["previous"], change["proposed"], change["pad"],
                       change["old_af"] or "—", change["new_af"] or "—", "、".join(change["options"])]
            rows.append("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in columns) + "</tr>")
        scope = "网表与接线" if record["scope"] == "hardware" else "芯片矩阵"
        title = "修复副本" if apply else "修复预览"
        link = '<a href="repaired.ioc" download>下载副本</a>' if apply else ""
        if "wiring_replay" in record:
            link += '　<a href="targets.json" download>下载移动后的目标映射</a>'
            scope += f" · 落盘复查匹配 {len(record['wiring_replay']['bindings'])} 个端点"
        page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>STM32 · {title}</title>
<style>
body{{font:16px/1.6 system-ui;background:#f1f5fa;color:#16304d;margin:5vw;overflow-wrap:anywhere}}
header{{background:#112741;color:white;border-radius:16px;padding:18px}}h1{{font-size:24px}}
a{{color:#64efcf}}div{{overflow:auto}}table{{background:white;border-collapse:collapse;width:100%}}
td,th{{padding:12px;text-align:left;border-bottom:1px solid #cddce9;min-width:5em}}
</style><header><h1>STM32 · {title}</h1><p>{escape(record["model"])}　{scope}　{escape(record["reason"])}</p>
<a href="muxrepair.json">审查数据</a>　{link}</header>
<p>锁定引脚　{escape("、".join(record["locked"]) or "无")}　移动 {record.get("moved", 0)} 个引脚</p>
<div><table><tr><th>信号</th><th>原引脚</th><th>新引脚</th><th>封装脚号</th>
<th>原 AF</th><th>新 AF</th><th>复用选项</th></tr>{''.join(rows)}</table></div>
<p>预览编号　{escape(record.get("preview_id", "—"))}</p>
<p>移动引脚后请核对实际连接，并在 CubeMX 中重新打开副本检查配置。</p></html>"""
        html = stage / "muxrepair.html"
        html.write_text(page, encoding="utf8")
        if html.read_text(encoding="utf8") != page:
            raise OSError("修复报告回读失败")
        stage.rename(folder)
    return record
