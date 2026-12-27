"""Opt-in static DC checks for explicitly declared, ground-referenced point-to-point signals."""

OUTPUT = ("vol_max", "voh_min", "vout_max")
INPUT = ("vil_max", "vih_min", "vin_max")


def direction(fact):
    protocol, signal = fact["protocol"], fact["signal"]
    if protocol == "UART":
        return {"TX": OUTPUT, "RX": INPUT}.get(signal)
    if protocol == "GPIO":
        if signal == "IN":
            return INPUT
        if signal == "OUT" and fact.get("drive") == "push_pull":
            return OUTPUT
    if protocol == "SPI" and fact.get("spi_role"):
        controller = fact["spi_role"] == "controller"
        return OUTPUT if controller != (signal == "MISO") else INPUT
    return None


def validate_levels(item, endpoint):
    if "logic_mv" not in item:
        return
    values = item["logic_mv"]
    keys = direction(item)
    if not keys or not isinstance(values, dict) or set(keys) != set(values):
        raise ValueError(f"{endpoint} 的 logic_mv 需要明确的信号方向及完整参数 {keys or ''}")
    if any(type(v) is not int or not 0 <= v <= 2**53-1 for v in values.values()):
        raise ValueError(f"{endpoint} 的 logic_mv 必须使用非负整数毫伏")
    low, high, ceiling = (values[k] for k in keys)
    if not low < high <= ceiling:
        raise ValueError(f"{endpoint} 的 logic_mv 需满足 {keys[0]} < {keys[1]} <= {keys[2]}")


def review_levels(declared, endpoints, add):
    if not any("logic_mv" in fact for _, fact in declared):
        return None
    if len(endpoints) != 2 or len(declared) != 2:
        add("unknown", "LVL-01", "电平检查需要两个已确认的点对点端子")
        return None
    missing = ["/".join(ep) for ep, fact in declared if "logic_mv" not in fact]
    if missing:
        add("unknown", "LVL-01", "缺少电平声明：" + "、".join(missing))
        return None
    sides = {direction(fact): (ep, fact["logic_mv"]) for ep, fact in declared}
    if OUTPUT not in sides or INPUT not in sides:
        add("unknown", "LVL-01", "无法确定唯一的驱动端与接收端")
        return None
    tx, out = sides[OUTPUT]
    rx, inp = sides[INPUT]
    high = out["voh_min"] - inp["vih_min"]
    low = inp["vil_max"] - out["vol_max"]
    headroom = inp["vin_max"] - out["vout_max"]
    if high < 0:
        add("error", "LVL-02", f"高电平保证值比接收门限低 {-high} mV")
    if low < 0:
        add("error", "LVL-03", f"低电平上限比接收门限高 {-low} mV")
    if headroom < 0:
        add("error", "LVL-04", f"输出上限超出接收端允许输入上限 {-headroom} mV")
    if high == 0 or low == 0:
        add("unknown", "LVL-05", "高或低电平裕量为零，请核对实际工作条件")
    if high > 0 and low > 0 and headroom >= 0:
        add("info", "LVL-06", f"高电平裕量 {high} mV，低电平裕量 {low} mV，上限余量 {headroom} mV")
    return dict(driver=tx, receiver=rx, high_mv=high, low_mv=low, headroom_mv=headroom)
