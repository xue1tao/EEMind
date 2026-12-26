"""One record per local rail, even if it reaches several harness connectors."""


def review_power(declared, complete, add):
    rails = {}
    ambiguous = False
    for ep, fact in declared:
        key = (ep[0], fact["net"])
        previous = rails.setdefault(key, fact)
        if any(previous.get(k) != fact.get(k)
               for k in ("signal", "range_v", "max_current_ma", "load_ma")):
            add("unknown", "PWR-06", f"{ep[0]}/{fact['net']} 各引出端的电源声明不一致")
            ambiguous = True
    roles = {f["signal"] for _, f in declared}
    if "GND" in roles and len(roles) > 1:
        add("error", "PWR-01", "声明的电源轨与地线相连")
        return
    if ambiguous:
        return
    sources = [f for f in rails.values() if f["signal"] == "SOURCE"]
    sinks = [f for f in rails.values() if f["signal"] == "SINK"]
    if len(sources) > 1:
        add("unknown", "PWR-02", "多个供电端，当前模型无法判断能否并联")
    elif sinks and not sources and complete:
        add("unknown", "PWR-03", "没有声明供电端")
    if len(sources) != 1:
        return
    source = sources[0]
    supply = source.get("range_v")
    for sink in sinks:
        load = sink.get("range_v")
        if supply is None or load is None:
            add("unknown", "PWR-04", "供电端或受电端未提供电压范围")
        elif supply[0] < load[0] or supply[1] > load[1]:
            add("error", "PWR-05", f"输出范围 {supply} V 超出允许输入范围 {load} V")

    limit = source.get("max_current_ma")
    if limit is None and all("load_ma" not in s for s in sinks):
        return  # Voltage-only manifests remain usable.
    if not complete or not sinks or limit is None or any("load_ma" not in s for s in sinks):
        add("unknown", "PWR-07", "电流预算缺少可供电流、负载或端子声明")
        return
    total = sum(s["load_ma"] for s in sinks)
    if total > limit:
        add("error", "PWR-08", f"{len(sinks)} 路合计 {total} mA 超出可供 {limit} mA，缺口 {total-limit} mA")
    else:
        add("info", "PWR-09", f"{len(sinks)} 路合计 {total} mA，可供 {limit} mA，余量 {limit-total} mA")
