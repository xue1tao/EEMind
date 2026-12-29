"""Read STM32CubeMX text projects without running the generator or firmware."""
from collections import Counter
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import re

from .solution import _json, write_csv

from .pincheck import check_pins
from .netlist import pins_for
from .stm32 import audit_matrix

PORT = re.compile(r"^(P[A-K](?:1[0-5]|[0-9]))(?:$|[ (/-])", re.I)
FIELDS = re.compile(r"^(.+)\.(Signal|GPIO_Label|Mode|GPIO_AF|Locked)$")
BUS = re.compile(r"(USART|UART|LPUART|I2C|SPI)([0-9]+)_(TX|RX|CTS|RTS|SCL|SDA|SCK|MISO|MOSI|NSS)")
PEER = {"TX": "RX", "RX": "TX", "RTS": "CTS", "CTS": "RTS"}
SYSTEM = ("SYS_", "RCC_", "DEBUG_")


def parse_ioc(text):
    if not isinstance(text, str) or not text.strip() or "\x00" in text:
        raise ValueError("需要非空 UTF-8 .ioc 文本")
    if len(text) > 4_000_000:
        raise ValueError("配置超过 400 万字符")
    meta, indexed, fields, seen = {}, {}, {}, set()
    peripheral_modes = {}
    shared = {}
    for line, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        raw = raw.strip()
        if not raw or raw.startswith(("#", "!")):
            continue
        key, sep, value = raw.partition("=")
        if not sep or not key.strip():
            raise ValueError(f"第 {line} 行缺少配置键或等号")
        key = key.strip().replace("\\ ", " ")
        value = value.strip().replace("\\ ", " ").replace("\\:", ":").replace("\\=", "=")
        index = re.fullmatch(r"Mcu\.Pin([0-9]+)", key)
        field = FIELDS.fullmatch(key)
        if key in ("Mcu.CPN", "Mcu.Name", "Mcu.UserName", "Mcu.Package", "Mcu.PinsNb"):
            meta[key] = value
        elif re.fullmatch(r"(?:USART|UART|LPUART|SPI|I2C)\d+\.(?:Mode|Direction)", key):
            peripheral_modes[key] = value
        elif re.fullmatch(r"SH\.[^.]+\.(?:[0-9]+|ConfNb)", key):
            _, group, slot = key.split(".")
            shared.setdefault(group, {})[slot] = value
        elif index:
            n = int(index[1])
            if n in indexed or not value:
                raise ValueError(f"第 {line} 行针脚索引重复或为空")
            indexed[n] = value
        elif field and PORT.match(field[1]):
            pin = PORT.match(field[1])[1].upper()
            key = pin + "." + field[2]
            fields.setdefault(pin, {})[field[2]] = (value, line)
        else:
            continue
        if key in seen:
            raise ValueError(f"第 {line} 行重复定义 {key}")
        seen.add(key)
    model = meta.get("Mcu.CPN") or meta.get("Mcu.UserName") or meta.get("Mcu.Name") or ""
    if not model.upper().startswith("STM32") or not indexed:
        raise ValueError("未找到 STM32 型号或 Mcu.Pin 序列")
    if sorted(indexed) != list(range(len(indexed))) or meta.get("Mcu.PinsNb", str(len(indexed))) != str(len(indexed)):
        raise ValueError("Mcu.Pin 序列不连续或与 Mcu.PinsNb 不一致")
    pins, virtual, other, used = [], [], [], set()
    for i in range(len(indexed)):
        raw = indexed[i]
        match = PORT.match(raw)
        if not match:
            if raw in used:
                raise ValueError(f"资源 {raw} 被列出多次")
            used.add(raw)
            (virtual if raw.startswith("VP_") else other).append(raw)
            continue
        pin = match[1].upper()
        if pin in used:
            raise ValueError(f"物理引脚 {pin} 被列出多次")
        used.add(pin)
        attrs = fields.get(pin, {})
        signal, lineno = attrs.get("Signal", ("", None))
        functions = [signal]
        if signal in shared or signal.startswith(("S_", "SharedAnalog_")) or signal.endswith("_group"):
            group = shared.get(signal, {})
            count = len(group) - 1
            functions = []
            if count > 0 and group.get("ConfNb") == str(count):
                functions = [group.get(str(n), "").split(",", 1)[0].strip() for n in range(count)]
                if not all(functions) or len(set(functions)) != count:
                    functions = []
        pins.append(dict(pin=pin, raw=raw, signal=signal, functions=functions, line=lineno,
                         af=attrs.get("GPIO_AF", ("",))[0],
                         label=attrs.get("GPIO_Label", ("",))[0], mode=attrs.get("Mode", ("",))[0]))
    dangling = sorted(k for k, v in fields.items() if "Signal" in v and k not in used)
    if dangling:
        raise ValueError(f"信号未列入 Mcu.Pin 序列 {dangling}")
    return dict(model=model, package=meta.get("Mcu.Package", ""), pins=pins, virtual=virtual,
                other=other, peripheral_modes=peripheral_modes)


def _controller(info, graph, snapshots, requested):
    if requested is not None and (not isinstance(requested, str) or not re.fullmatch(r"[^/]+/[^/]+", requested)):
        raise ValueError("主控格式为 板实例/位号，例如 host/U1")
    model = info["model"].upper()
    if not re.fullmatch(r"STM32[A-Z0-9]{5,22}", model):
        return None, "unknown", "型号仅给出系列范围，无法绑定具体料号"
    pattern = model[:-1] + "[A-Z0-9]" if model.endswith("X") else model
    candidates = []
    for board in graph["boards"]:
        for part in snapshots[board["project"]]["netlist"]["components"].values():
            props = part["props"]
            ref = props["Designator"]
            path = board["id"] + "/" + ref
            mpn = str(props.get("Manufacturer Part") or props.get("Value") or "").strip().upper()
            if (requested and requested == path) or (not requested and re.fullmatch(pattern, mpn)):
                candidates.append(([board["id"], ref], mpn, props))
    if len(candidates) != 1:
        return None, "unknown", f"主控候选 {len(candidates)} 个，请核实完整快照并指定板实例/位号"
    controller, part, props = candidates[0]
    if not part:
        return None, "unknown", "快照缺少主控料号"
    if not re.fullmatch(pattern, part):
        return None, "conflict", f"主控料号 {part} 与配置 {model} 不符"
    package = re.sub(r"[-_ ]", "", info["package"].upper())
    footprint = str(props.get("Package") or props.get("FootprintName") or "").upper()
    actual = re.search(r"(LQFP|TQFP|UFQFPN|UFBGA|WLCSP|QFN)[-_ ]?(\d+)", footprint)
    if actual and package and "".join(actual.groups()) != package:
        return None, "conflict", f"主控封装 {footprint} 与配置 {package} 不符"
    if package and not actual:
        return None, "unknown", "快照缺少可核对的主控封装"
    return controller, "ok", ""


def _function(row):
    """Use the resolved signal for routing, retaining the alias in the report."""
    return row["functions"][0] if len(row["functions"]) == 1 else row["signal"]


def _target(row, pins, board):
    """Choose expected endpoints from declarations only, never from the wires under test."""
    signal = _function(row).upper()
    bus = BUS.fullmatch(signal)
    direction = "any"
    selected = []
    if bus:
        protocol = "UART" if bus[1] in ("UART", "USART", "LPUART") else bus[1]
        func = "CS" if bus[3] == "NSS" else bus[3]
        peer = PEER.get(func, func)
        direction = {"TX": "out", "RX": "in"}.get(func, "any")
        if func not in {"UART": {"TX", "RX", "RTS", "CTS"}, "SPI": {"SCK", "CS", "MOSI", "MISO"},
                        "I2C": {"SCL", "SDA"}}[protocol]:
            return [], direction, "外设与信号组合不支持"
        for pin in pins:
            dec = pin.get("declaration") or {}
            if (pin["board"] != board and dec.get("status") == "declared"
                    and dec.get("protocol") == protocol and dec.get("signal") == peer):
                bus_id = pin["hint"].get("bus", "")
                if re.search(r"\d+$", bus_id) and bus_id != protocol + bus[2]:
                    continue
                selected.append(pin)
    elif signal in ("GPIO_INPUT", "GPIO_OUTPUT") and row["label"]:
        selected = [p for p in pins if p["board"] == board and p["net"] == row["label"]]
    else:
        return [], direction, "未支持的信号或缺少 GPIO 标签"
    return [[p["board"], p["ref"], p["number"]] for p in selected], direction, ""


def analyze_ioc(text, graph=None, snapshots=None, controller=None, targets=None, *, matrix_only=False):
    info = parse_ioc(text)
    matrix = audit_matrix(info)
    if matrix_only:
        for row, result in zip(info["pins"], matrix["pins"]):
            row.update(status=result["status"], targets=[], pad=result["pad"],
                       reason="；".join(i["code"] + " " + i["reason"] for i in result["issues"]))
        return dict(schema="cubemx-v1", **info, matrix=matrix, controller=None, status=matrix["status"],
                    note="；".join(i["code"] + " " + i["reason"] for i in matrix["issues"]),
                    counts=matrix["counts"], pinmap=None, check=None, matrix_only=True)
    overrides = {} if targets is None else targets
    if not isinstance(overrides, dict) or set(overrides) - {p["pin"] for p in info["pins"]}:
        raise ValueError("目标配置必须使用 .ioc 中的物理引脚名")
    for ep in overrides.values():
        if not isinstance(ep, list) or len(ep) != 3 or not all(isinstance(v, str) and v.strip() for v in ep):
            raise ValueError("目标配置需要 [板实例, 位号, 针号]")
    if graph is None:
        selected, status, note = None, "unknown", "仅解析配置，未提供硬件清单"
    else:
        selected, status, note = _controller(info, graph, snapshots, controller)
    bindings, linked = [], []
    for row in info["pins"]:
        signal = _function(row)
        row.update(status="unknown", reason=note, targets=[])
        if not signal:
            row["reason"] = "未提供 Signal 配置"
        elif signal.startswith(SYSTEM) and row["pin"] not in overrides:
            row.update(status="reserved", reason="系统功能，保留记录")
        elif selected:
            targets, direction, reason = _target(row, graph["pins"], selected[0])
            if row["pin"] in overrides:
                targets = [overrides[row["pin"]]]
                row["manual"] = True
            row["targets"] = targets
            if len(targets) != 1:
                row["reason"] = reason or f"独立目标候选 {len(targets)} 个，需人工指定"
                continue
            role = (row["label"] or signal) + " · " + row["pin"]
            bindings.append(dict(role=role, controller=selected, pin=row["pin"],
                                 target=targets[0], direction=direction))
            linked.append(row)
    # A single declared peer cannot serve two distinct controller pins.
    duplicates = Counter(tuple(b["target"]) for b in bindings)
    for binding, row in zip(bindings, linked):
        if duplicates[tuple(binding["target"])] > 1:
            row.update(status="conflict", reason="多个主控引脚指向同一目标")
    pairs = [(b, r) for b, r in zip(bindings, linked) if r["status"] != "conflict"]
    bindings = [b for b, _ in pairs]
    linked = [r for _, r in pairs]
    cfg = {"bindings": bindings}
    checked = check_pins(graph, snapshots, cfg) if bindings else None
    if checked:
        board = next(b for b in graph["boards"] if b["id"] == selected[0])
        try:
            mcu = pins_for(snapshots[board["project"]]["netlist"], [selected[1]])
        except ValueError:
            # PIN-02 from check_pins already carries the missing evidence.
            mcu = []
        names = {p.number: p.name for p in mcu}
        for row, verdict in zip(linked, checked["rows"]):
            row.update(status=verdict["status"], pad=verdict["pad"], net=verdict["net"],
                       reason="；".join(i["code"] + " " + i["reason"] for i in verdict["issues"]))
            row["reached"] = verdict["reached"]
            if row["status"] == "ok" and any(
                    p.get("declaration", {}).get("protocol") == "POWER"
                    and p.get("declaration", {}).get("status") == "declared"
                    and [p["board"], p["ref"], p["number"]] in row["reached"] for p in graph["pins"]):
                row.update(status="conflict", reason="信号接入已声明的电源或地线")
            # A pin name can list several alternate functions. A single label alone
            # cannot prove which AF is configured. Check the board's declared port.
            bus = BUS.fullmatch(_function(row).upper())
            if not bus or not verdict["net"]:
                continue
            protocol = "UART" if bus[1] in ("UART", "USART", "LPUART") else bus[1]
            func = "CS" if bus[3] == "NSS" else bus[3]
            row["pad_name"] = names[verdict["pad"]]
            target = next((p for p in graph["pins"]
                           if [p["board"], p["ref"], p["number"]] == row["targets"][0]), None)
            if target and target["board"] != selected[0]:
                peer = target.get("declaration") or {}
                if peer.get("status") == "declared" and (
                        peer["protocol"], peer["signal"]) != (protocol, PEER.get(func, func)):
                    row.update(status="conflict", reason="远端接口声明与 CubeMX 功能不符")
            for p in graph["pins"]:
                if p["board"] != selected[0] or p["net"] != verdict["net"]:
                    continue
                dec = p.get("declaration") or {}
                bus_id = p["hint"].get("bus", "")
                wrong_bus = re.search(r"\d+$", bus_id) and bus_id != protocol + bus[2]
                if dec.get("status") == "declared" and (
                        (dec["protocol"], dec["signal"]) != (protocol, func) or wrong_bus):
                    row.update(status="conflict", reason="主控侧接口声明与 CubeMX 功能不符")
                elif dec and dec.get("status") != "declared" and row["status"] == "ok":
                    row.update(status="unknown", reason="主控侧接口声明过期或矛盾")
    for row, mux in zip(info["pins"], matrix["pins"]):
        if mux["status"] == "conflict" or (mux["status"] == "unknown" and row["status"] == "ok"):
            if row["status"] != "conflict":
                row["status"] = mux["status"]
            reasons = [item["code"] + " " + item["reason"] for item in mux["issues"]]
            row["reason"] = "；".join(filter(None, [row["reason"], *reasons]))
        if row.get("pad") and mux["pad"] and row["pad"] != mux["pad"]:
            reason = f"MUX-08 网表焊盘 {row['pad']} 与封装脚号 {mux['pad']} 不符"
            row.update(status="conflict", reason="；".join(filter(None, [row["reason"], reason])))
    counts = Counter(p["status"] for p in info["pins"])
    if counts["conflict"] or matrix["status"] == "conflict":
        status = "conflict"
    elif status == "ok" and (matrix["status"] != "ok" or counts["unknown"] or info["other"] or not bindings):
        status = "unknown"
    if matrix["issues"]:
        note = "；".join(filter(None, [note, *(i["code"] + " " + i["reason"] for i in matrix["issues"])]))
    if not bindings and not note:
        note = "没有可自动映射的物理信号"
    # A valid expected mapping can expose wrong wiring, but must not hide a
    # CubeMX-specific conflict that the generic pincheck format cannot express.
    representable = all(row["status"] == verdict["status"]
                        for row, verdict in zip(linked, checked["rows"])) if checked else False
    complete = (matrix["status"] == "ok" and representable and len(bindings) == len(info["pins"]) - counts["reserved"]
                and not counts["unknown"] and not info["other"])
    return dict(schema="cubemx-v1", **info, matrix=matrix, controller=selected, status=status, note=note,
                counts=dict(counts), pinmap=cfg if complete else None, check=checked)


def read_ioc(path):
    if path.is_dir():
        files = [p for p in path.iterdir() if p.is_file() and p.suffix.lower() == ".ioc"]
        if len(files) != 1:
            raise ValueError(f"工程目录应有一份 .ioc，实际找到 {len(files)} 份")
        path = files[0]
    if path.suffix.lower() != ".ioc":
        raise ValueError("请选择 .ioc 文件或工程目录")
    return path.read_bytes().decode("utf-8")


def export_cubemx(folder, report):
    labels = {"ok": "匹配", "conflict": "冲突", "unknown": "待核实", "reserved": "系统功能"}
    matrix = report["matrix"]
    only = report.get("matrix_only", False)
    rows = [["行号", "引脚", "功能", "标签", "模式", "封装脚号", "AF / 重映射", "矩阵", "矩阵依据"]]
    if not only:
        rows[0].extend(["网表焊盘", "网络", "目标", "接线核对", "依据", "实际到达端点"])
    for pin, mux in zip(report["pins"], matrix["pins"]):
        targets = " · ".join("/".join(ep) for ep in pin["targets"])
        choices = "、".join(mux.get("compatible", mux["choices"]))
        issues = "；".join(i["code"] + " " + i["reason"] for i in mux["issues"])
        signal = pin["signal"]
        if pin["functions"] and pin["functions"] != [signal]:
            signal += " → " + "、".join(pin["functions"])
        row = [str(pin["line"] or ""), pin["raw"], signal, pin["label"], pin["mode"],
               mux["pad"] or "", choices, labels[mux["status"]], issues]
        if not only:
            row.extend([pin.get("pad") or "", pin.get("net") or "", targets, labels[pin["status"]], pin["reason"],
                        " · ".join("/".join(ep) for ep in pin.get("reached", []))])
        rows.append(row)
    table = []
    for index, row in enumerate(rows):
        tag = "th" if not index else "td"
        cells = "".join(f"<{tag}>{escape(cell)}</{tag}>" for cell in row)
        table.append(f"<tr>{cells}</tr>")
    mcu = "/".join(report["controller"] or []) or "待指定"
    link = '<a href="pinmap.json">下载引脚映射</a>' if report["pinmap"] else "映射待补全"
    catalog = []
    for name, pin in matrix["catalog"].items():
        options = []
        for signal, choices in pin["signals"].items():
            description = signal + (" · " + " / ".join(choices) if choices else "")
            options.append(escape(description))
        catalog.append(f"<tr><td>{escape(name)}</td><td>{escape(pin['pad'])}</td>"
                       f"<td>{'<br>'.join(options)}</td></tr>")
    title = "STM32 引脚复用审查" if only else "CubeMX 引脚映射"
    if only:
        mcu = matrix["device"] or "待核实"
        link = "仅核对芯片配置"
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EEMind · {title}</title>
<style>
body{{margin:4vw;background:#f1f5fa;color:#172c46;font:16px/1.6 system-ui;overflow-wrap:anywhere}}
header{{background:#112741;padding:20px;color:white;border-radius:16px}}h1{{font-size:24px;margin:0}}
a{{color:#64efcf}}summary{{cursor:pointer;font-weight:bold;margin:20px 0}}div{{overflow:auto;margin-top:20px}}table{{background:white;border-collapse:collapse;width:100%}}
td,th{{padding:12px;text-align:left;min-width:5em;border-bottom:1px solid #dbe4ee}}th{{background:#dce7f7}}
</style>
<header><h1>{title} · {labels[report["status"]]}</h1>
<p>{escape(report["model"])}　{escape(report["package"])}　{escape(mcu)}</p>
{link}　<a href="cubemx.csv">引脚表</a>　<a href="cubemx.json">核对数据</a></header>
<p>{escape(report["note"])}　物理引脚 {len(report["pins"])}　虚拟资源 {len(report["virtual"])}　其他 {len(report["other"])}</p>
<p>芯片矩阵 · {labels[matrix["status"]]}　STMicroelectronics · {matrix["revision"][:12]}　{escape(matrix["device"] or "型号待核实")}</p>
<p>{"AF 和重映射列显示数据库允许的选项。空白表示未列出编号。" if only else "目标按接口声明或人工指定生成。映射描述预期连接，审查结论依据当前网表和线束。"}</p>
<div><table>{''.join(table)}</table></div>
<details><summary>查看封装复用表 · {len(catalog)} 个引脚条目</summary>
<div><table><tr><th>引脚</th><th>封装脚号</th><th>可用功能及 AF / 重映射</th></tr>{''.join(catalog)}</table></div></details>
</html>"""
    folder.parent.mkdir(parents=True, exist_ok=True)
    if folder.exists():
        raise FileExistsError(folder)
    with TemporaryDirectory(dir=folder.parent) as temp:
        stage = Path(temp) / "report"
        stage.mkdir()
        _json(stage / "cubemx.json", report)
        write_csv(stage / "cubemx.csv", rows)
        if report["pinmap"]:
            _json(stage / "pinmap.json", report["pinmap"])
        html = stage / "cubemx.html"
        html.write_text(page, encoding="utf8")
        if html.read_text(encoding="utf8") != page:
            raise OSError("CubeMX 报告回读失败")
        stage.rename(folder)
