"""STM32 package and peripheral checks independent of the connected boards."""
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
import re

from .contracts import read_json


@lru_cache(maxsize=1)
def database():
    return read_json(Path(__file__).with_name("data") / "stm32.json")


def _device(model):
    name = model.upper()
    for ref, device in database()["devices"].items():
        if name == ref.upper() or any(re.fullmatch(stem + r"[A-Z0-9]", name) for stem in device["models"]):
            return ref, device
    return None, None


def _signal(value):
    name = value.upper()
    if name in ("GPIO_INPUT", "GPIO_OUTPUT", "GPIO_ANALOG", "GPIO_EVENTOUT") or re.fullmatch(
            r"GPIO_EXTI(?:[0-9]|1[0-5])", name):
        return "GPIO"
    return name


def _issue(row, code, reason, status="conflict"):
    row["issues"].append(dict(code=code, reason=reason))
    if row["status"] != "conflict":
        row["status"] = status


def _check_pin(pin, device):
    name, raw = pin["pin"], pin["raw"]
    functions = pin["functions"]
    row = dict(pin=name, signal=pin["signal"], functions=functions, line=pin["line"], pad=None, choices=[],
               status="ok", issues=[])
    if device is None:
        _issue(row, "MUX-01", "缺少对应型号的引脚矩阵", "unknown")
        return row
    key = raw if "[" in raw else name
    entry = device["pins"].get(key)
    if not entry and "[" not in raw:
        variants = [v for k, v in device["pins"].items() if k.split(" ")[0] == name]
        if len(variants) == 1:
            entry = variants[0]
    if not entry:
        _issue(row, "MUX-02", "该封装没有此引脚或对应的重映射变体")
        return row
    row["pad"] = entry["pad"]
    if not functions or not all(functions):
        _issue(row, "MUX-03", "缺少外设信号或共享信号定义不完整", "unknown")
        return row
    if len(functions) > 1 and not (pin["signal"] == "SharedAnalog_" + name
                                   and all(re.fullmatch(r"(?:ADC\d+_IN\d+|DAC\d+_OUT\d+)", f)
                                           for f in functions)):
        _issue(row, "MUX-03", "共享功能的组合需人工确认", "unknown")
        return row
    for function in functions:
        signal = _signal(function)
        if device["package"] == "LQFP48":
            signal = {"SYS_SWDIO": "SYS_JTMS-SWDIO", "SYS_SWCLK": "SYS_JTCK-SWCLK"}.get(signal, signal)
        if signal not in entry["signals"]:
            candidates = [k for k, item in device["pins"].items() if signal in item["signals"]]
            row["candidates"] = candidates
            message = f"{name} 不支持 {function}"
            if candidates:
                message += "，封装可选引脚 " + "、".join(candidates)
            _issue(row, "MUX-03", message)
            return row
    choices = entry["signals"][signal] if len(functions) == 1 else []
    row["choices"] = list(choices)
    exti = re.fullmatch(r"GPIO_EXTI(\d+)", functions[0].upper())
    if exti and exti[1] != name[2:]:
        _issue(row, "MUX-04", f"{name} 对应 EXTI{name[2:]}，配置为 EXTI{exti[1]}")
    if pin["af"]:
        value = pin["af"].upper()
        number = re.fullmatch(r"(?:GPIO_)?AF(\d+)|(\d+)", value)
        if not choices:
            _issue(row, "MUX-04", "矩阵未提供此功能的 AF 编号", "unknown")
        elif value not in choices and not (number and any(
                c.startswith("GPIO_AF" + (number[1] or number[2]) + "_") for c in choices)):
            _issue(row, "MUX-04", f"配置 {pin['af']} 与允许的 {'、'.join(choices)} 不符")
        elif value in choices:
            row["choices"] = [value]
    return row


def _check_shared(rows):
    pads, signals, remaps, exti = (defaultdict(list) for _ in range(4))
    for row in rows:
        if row["pad"]:
            pads[row["pad"]].append(row)
        for function in row["functions"]:
            fn = function.upper()
            if re.fullmatch(r"(?:USART|UART|LPUART|SPI|I2C|TIM|CAN|FDCAN|ADC|DAC)\d*_\w+", fn):
                signals[fn].append(row)
            if re.fullmatch(r"GPIO_EXTI\d+", fn):
                exti[fn].append(row)
        choices = row["choices"]
        if choices and "_REMAP" in choices[0]:
            remaps[choices[0].split("_REMAP")[0]].append(row)
    for group, name in ((pads, "物理焊盘"), (signals, "外设信号"), (exti, "中断线")):
        for key, members in group.items():
            if len(members) > 1:
                pins = "、".join(p["pin"] for p in members)
                for row in members:
                    _issue(row, "MUX-05", f"{pins} 同时占用{name} {key}")
    for peripheral, members in remaps.items():
        compatible = set.intersection(*(set(row["choices"]) for row in members))
        if not compatible:
            detail = "、".join(p["pin"] + " " + "/".join(p["choices"]) for p in members)
            for row in members:
                _issue(row, "MUX-06", f"{peripheral} 无共同重映射方案 · {detail}")
        else:
            for row in members:
                row["compatible"] = sorted(compatible)


def _check_modes(rows, modes):
    groups = defaultdict(list)
    for row in rows:
        if len(row["functions"]) != 1:
            continue
        bus = re.fullmatch(r"((?:USART|LPUART|UART|I2C|SPI)\d+)_(\w+)", row["functions"][0].upper())
        if bus:
            groups[bus[1]].append(row)
    for name, members in groups.items():
        mode = modes.get(name + ".Mode", "")
        direction = modes.get(name + ".Direction", "")
        roles = {r["functions"][0].upper().split("_", 1)[1] for r in members}
        required = set()
        if mode in ("MODE_TX_RX", "UART_MODE_TX_RX", "USART_MODE_TX_RX"):
            required = {"TX", "RX"}
        elif name.startswith("SPI") and direction == "SPI_DIRECTION_2LINES":
            required = {"SCK", "MISO", "MOSI"}
        elif name.startswith("I2C") and roles & {"SCL", "SDA"}:
            required = {"SCL", "SDA"}
        missing = required - roles
        if missing:
            for row in members:
                _issue(row, "MUX-07", f"{name} 缺少 {'、'.join(sorted(missing))}，请核对外设模式", "unknown")
        if mode in ("MODE_TX", "UART_MODE_TX", "MODE_RX", "UART_MODE_RX", "USART_MODE_RX", "USART_MODE_TX"):
            for row in members:
                if row["functions"][0].upper().endswith("_RX" if mode.endswith("_TX") else "_TX"):
                    _issue(row, "MUX-07", f"{name} 的 {mode} 与 {row['signal']} 矛盾")


def audit_matrix(info):
    ref, device = _device(info["model"])
    rows = [_check_pin(pin, device) for pin in info["pins"]]
    _check_shared(rows)
    _check_modes(rows, info["peripheral_modes"])
    issues = []
    active = {fn.upper().split("_")[0] for r in rows for fn in r["functions"]}
    for key, value in info["peripheral_modes"].items():
        if key.endswith(".Mode") and value in ("MODE_TX_RX", "UART_MODE_TX_RX", "USART_MODE_TX_RX"):
            name = key.split(".")[0]
            if name not in active:
                issues.append(dict(code="MUX-07", reason=f"{name} 需要 TX 和 RX，但未配置引脚"))
    if not device:
        issues.append(dict(code="MUX-01", reason="型号暂未收录"))
    elif info["package"] and info["package"].upper() != device["package"]:
        issues.append(dict(code="MUX-02", reason=f"配置封装与 {device['package']} 不符"))
    elif not info["package"]:
        issues.append(dict(code="MUX-01", reason="缺少封装信息"))
    if not rows or info["other"]:
        issues.append(dict(code="MUX-01", reason="无物理引脚或含未识别的引脚"))
    counts = Counter(row["status"] for row in rows)
    if counts["conflict"] or any(item["code"] == "MUX-02" for item in issues):
        status = "conflict"
    elif counts["unknown"] or issues:
        status = "unknown"
    else:
        status = "ok"
    return dict(status=status, counts=dict(counts), pins=rows, issues=issues, device=ref,
                catalog=device["pins"] if device else {},
                revision=database()["revision"], source=database()["source"])
