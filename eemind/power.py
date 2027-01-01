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
    short = "GND" in roles and len(roles) > 1
    if short:
        add("error", "PWR-01", "声明的电源轨与地线相连")
    if ambiguous:
        return
    sources = [f for f in rails.values() if f["signal"] == "SOURCE"]
    sinks = [f for f in rails.values() if f["signal"] == "SINK"]
    if len(sources) > 1:
        add("unknown", "PWR-02", "多个供电端，当前模型无法判断能否并联")
    elif sinks and not sources and complete:
        add("unknown", "PWR-03", "没有声明供电端")
    if len(sources) != 1:
        if complete and sources and all("max_current_ma" in s for s in sources):
            ceiling = sum(s["max_current_ma"] for s in sources)
            known = sum(s.get("load_ma", 0) for s in sinks)
            if known > ceiling:
                add("error", "PWR-08", f"已知负载 {known} mA 超出全部额定上界之和 {ceiling} mA")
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
    known = [s for s in sinks if "load_ma" in s]
    missing = len(sinks) - len(known)
    if limit is None and not known:
        return  # Voltage-only manifests remain usable.
    if short and (not complete or not sinks or limit is None):
        return
    if not complete or not sinks or limit is None:
        add("unknown", "PWR-07", "电流预算缺少可供电流、负载或端子声明")
        return
    total = sum(s["load_ma"] for s in known)
    if missing:
        add("unknown", "PWR-07", "电流预算缺少可供电流、负载或端子声明")
        if total > limit:
            add("error", "PWR-08",
                f"已知 {len(known)} 路负载合计 {total} mA 超出可供 {limit} mA，"
                f"至少超出 {total-limit} mA（另有 {missing} 路未提供负载，总额未确定）")
        return
    if total > limit:
        add("error", "PWR-08", f"{len(sinks)} 路合计 {total} mA 超出可供 {limit} mA，缺口 {total-limit} mA")
    elif not short:
        add("info", "PWR-09", f"{len(sinks)} 路合计 {total} mA，可供 {limit} mA，余量 {limit-total} mA")
