"""Optional resistor profiles. An absent field is never a declaration of no resistor."""
from fractions import Fraction


def review_pullups(declared, add):
    if not any("pullup" in f for _, f in declared):
        return
    nets = {}
    for ep, fact in declared:
        key = (ep[0], fact["net"])
        pu = fact.get("pullup")
        if pu is None or nets.setdefault(key, pu) != pu:
            add("unknown", "I2C-08", "上拉参数缺失或同一板内网络的重复声明不一致")
            return
    if len({p["rail"] for p in nets.values()}) != 1:
        add("unknown", "I2C-08", "上拉电源域不同，请核对电平转换和供电关系")
        return
    low = max(p["window_ohm"][0] for p in nets.values())
    high = min(p["window_ohm"][1] for p in nets.values())
    conductance = sum(Fraction(1, p["ohm"]) for p in nets.values() if p["ohm"] is not None)
    if not conductance:
        add("error", "I2C-09", "所有已声明支路均未安装上拉，无法满足声明的阻值范围")
        return
    resistance = 1 / conductance
    value = f"{resistance} Ω"
    if low > high:
        add("error", "I2C-10", "各端允许的等效上拉阻值范围没有交集")
    elif resistance < low or resistance > high:
        add("error", "I2C-10", f"并联上拉 {value}，超出共同允许范围 [{low}, {high}] Ω")
    else:
        add("info", "I2C-11", f"并联上拉 {value}，在共同允许范围 [{low}, {high}] Ω 内")


def review_can(declared, graph, pins, wired, add):
    """Opt-in two-connector profile with a nominal 120 ohm termination at each end."""
    if not any("can_termination_ohm" in f for _, f in declared):
        return
    ports = {tuple(ep[:2]) for ep, _ in declared}
    if len(declared) != 2 or len(ports) != 2 or not all("can_termination_ohm" in f for _, f in declared):
        add("unknown", "CAN-02", "仅支持两个明确声明终端配置的直连端口")
        return
    pairs = []
    for group in graph["groups"]:
        ends = [tuple(e) for e in group if tuple(e) in wired]
        if len(ends) != 2 or {ep[:2] for ep in ends} != ports:
            continue
        facts = [pins[e].get("declaration") for e in ends]
        if all(f and f["status"] == "declared" and f["protocol"] == "CAN" and f["signal"] == "L"
               for f in facts):
            pairs.append(ends)
    if len(pairs) != 1:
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
