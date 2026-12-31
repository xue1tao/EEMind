"""Optional resistor profiles. An absent field is never a declaration of no resistor."""
from fractions import Fraction
from collections import Counter


def review_pullups(declared, add, complete=True):
    if not any("pullup" in f for _, f in declared):
        return
    nets, excluded = {}, set()
    for ep, fact in declared:
        key = (ep[0], fact["net"])
        pu = fact.get("pullup")
        if pu is None or nets.setdefault(key, pu) != pu:
            excluded.add(key)
    for key in excluded:
        nets.pop(key, None)
    if excluded or not complete:
        complete = False
        add("unknown", "I2C-08", "上拉参数缺失、线序异常或同一网络声明不一致，仅检查已知支路")
    if not nets:
        return
    if len({p["rail"] for p in nets.values()}) != 1:
        add("unknown", "I2C-08", "上拉电源域不同，请核对电平转换和供电关系")
        return
    low = max(p["window_ohm"][0] for p in nets.values())
    high = min(p["window_ohm"][1] for p in nets.values())
    conductance = sum(Fraction(1, p["ohm"]) for p in nets.values() if p["ohm"] is not None)
    if low > high:
        add("error", "I2C-10", "各端允许的等效上拉阻值范围没有交集")
    if not complete:
        if conductance and 1 / conductance < low <= high:
            add("error", "I2C-10", f"仅已知支路的并联上拉已低至 {1 / conductance} Ω，低于下限 {low} Ω")
        return
    if not conductance:
        add("error", "I2C-09", "所有已声明支路均未安装上拉，无法满足声明的阻值范围")
        return
    resistance = 1 / conductance
    value = f"{resistance} Ω"
    if low > high:
        return
    if resistance < low or resistance > high:
        add("error", "I2C-10", f"并联上拉 {value}，超出共同允许范围 [{low}, {high}] Ω")
    else:
        add("info", "I2C-11", f"并联上拉 {value}，在共同允许范围 [{low}, {high}] Ω 内")


def can_profiles(pins, wired, groups):
    # A terminal profile remains active even when its CAN_H wire is omitted.
    enabled = {ep[:2] for ep, pin in pins.items()
               if "can_termination_ohm" in pin.get("declaration", {})}
    counts = Counter()
    if enabled:
        for group in groups:
            ends = [tuple(e) for e in group if tuple(e) in wired]
            if len(ends) != 2:
                continue
            facts = [pins[e].get("declaration") for e in ends]
            if (all(f and f["status"] == "declared" and f["protocol"] == "CAN" for f in facts)
                    and facts[0]["signal"] == facts[1]["signal"]):
                counts[frozenset(ep[:2] for ep in ends), facts[0]["signal"]] += 1
    return enabled, counts


def review_can(declared, profiles, add):
    """Opt-in two-connector profile with a nominal 120 ohm termination at each end."""
    enabled, counts = profiles
    ports = frozenset(tuple(ep[:2]) for ep, _ in declared)
    if not ports.intersection(enabled):
        return
    if counts[ports, "H"] != 1:
        add("unknown", "CAN-02", "本组未见 H/L 混接，但未找到唯一、同端口配对的 CAN_H 连通组，无法核对终端")
        return
    if declared[0][1]["signal"] == "L":
        return  # The matching high group reports the termination result once.
    if len(declared) != 2 or len(ports) != 2 or not all("can_termination_ohm" in f for _, f in declared):
        add("unknown", "CAN-02", "仅支持两个明确声明终端配置的直连端口")
        return
    if counts[ports, "L"] != 1:
        add("unknown", "CAN-02", "未找到唯一、同端口配对的 CAN_L 连通组，无法核对终端")
        return
    bad = []
    for ep, fact in declared:
        r = fact["can_termination_ohm"]
        if r != 120:
            bad.append("/".join(ep) + (" 未装" if r is None else f" {r} Ω"))
    if bad:
        add("error", "CAN-03", "不符合双端各 120 Ω 的标称配置：" + "、".join(bad))
    else:
        add("info", "CAN-04", "直连两端均声明 120 Ω，标称并联 60 Ω，未验证实际位置或线缆阻抗")
