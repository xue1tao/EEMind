"""Limited cross-board checks, based on explicit roles, never on hints alone."""
from .i2c import review_i2c_devices
from .digital import spi_ports, review_spi, review_gpio
from .power import review_power
from .levels import review_levels
from .mating import review_mates
from .resistors import can_profiles, review_can, review_pullups


def review(graph):
    pins = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    wired = {tuple(e) for pair in graph["wires"] for e in pair}
    ports = spi_ports(pins, wired, graph["groups"])
    can = can_profiles(pins, wired, graph["groups"])
    i2c_device_endpoints = {
        tuple(ep)
        for dev in graph.get("i2c_devices") or []
        for ep in (dev["sda"], dev["scl"])
    }
    i2c_device_groups = {
        gid for gid, group in enumerate(graph["groups"], 1)
        if any(tuple(ep) in i2c_device_endpoints for ep in group)
    }
    rows = []
    for group_id, group in enumerate(graph["groups"], 1):
        endpoints = [e for e in group if tuple(e) in wired]
        if not endpoints:
            continue
        findings = []

        def add(level, code, reason):
            findings.append({"level": level, "code": code, "reason": reason})

        facts = []
        declared = []
        for endpoint in endpoints:
            fact = pins[tuple(endpoint)].get("declaration")
            label = "/".join(endpoint)
            if not fact:
                add("unknown", "DATA-01", f"{label} 缺少端子声明")
            elif fact["status"] == "stale":
                add("unknown", "DATA-02", f"{label} 实际网络与声明不一致，请核对改版")
            elif fact["status"] != "declared":
                add("unknown", "DATA-03", f"{label} 信号名称与声明冲突")
            else:
                facts.append(fact)
                declared.append((endpoint, fact))
        protocols = {f["protocol"] for f in facts}
        roles = [f["signal"] for f in facts]
        if len(protocols) > 1:
            add("error", "LINK-01", "同一连通组混接不同接口类型，请核对引脚映射")
            # A mixed connector still has verifiable subsets. Never infer a
            # missing peer from a partial set or issue a pass on that basis.
            for protocol in sorted(protocols):
                subset = [(ep, f) for ep, f in declared if f["protocol"] == protocol]
                signals = {f["signal"] for _, f in subset}
                if protocol == "GPIO":
                    review_gpio(subset, False, add)
                elif protocol == "POWER":
                    review_power(subset, False, add)
                elif protocol == "UART":
                    drivers = {(e[0], f["net"]) for e, f in subset if f["signal"] == "TX"}
                    if len(drivers) > 1:
                        add("error", "UART-01", "混接组中多个独立 TX 输出相连")
                elif protocol == "CAN" and signals == {"H", "L"}:
                    add("error", "CAN-01", "混接组中 CAN_H 和 CAN_L 相连")
                elif protocol == "I2C":
                    if signals == {"SDA", "SCL"}:
                        add("error", "I2C-01", "混接组中 SDA 和 SCL 相连")
                    review_pullups(subset, add, complete=False)
                elif protocol == "SPI":
                    review_spi(subset, ports, False, add)
        elif protocols == {"UART"}:
            # J1 and J2 can break out the same physical UART net.
            by_net = {}
            for ep, fact in declared:
                by_net.setdefault((ep[0], fact["net"]), set()).add(fact["signal"])
            roles = [next(iter(signals)) for signals in by_net.values() if len(signals) == 1]
            consistent = len(roles) == len(by_net)
            if not consistent:
                add("unknown", "UART-03", "同一板内网络的 UART 角色声明不一致")
            if roles.count("TX") > 1:
                add("error", "UART-01", "多个 TX 接入同一网络，请核对收发线序")
            if consistent and len(facts) == len(endpoints):
                if set(roles) == {"RX"}:
                    add("error", "UART-02", "该组只有 RX，缺少发送端")
                elif sorted(roles) not in (["RX", "TX"], ["CTS", "RTS"]) and roles.count("TX") <= 1:
                    add("unknown", "UART-03", "超出点对点 UART 收发配对检查范围")
        elif protocols == {"CAN"}:
            if set(roles) == {"H", "L"}:
                add("error", "CAN-01", "CAN_H 和 CAN_L 接在同一连通组")
            elif len(facts) == len(endpoints):
                review_can(declared, can, add)
        elif protocols == {"I2C"}:
            sda = ["/".join(e) for e, f in declared if f["signal"] == "SDA"]
            scl = ["/".join(e) for e, f in declared if f["signal"] == "SCL"]
            if sda and scl:
                add("error", "I2C-01",
                    f"I2C 的 SDA 与 SCL 接在同一连通组（SDA: {', '.join(sda)}；SCL: {', '.join(scl)}），请核对线序")
            elif len(facts) == len(endpoints):
                signal = roles[0]
                addr = "设备地址另见 I2C 总线项" if group_id in i2c_device_groups else "设备地址冲突未检查"
                pullup = "上拉另列" if any("pullup" in f for f in facts) else "上拉电阻未检查"
                add("info", "I2C-02", f"仅确认同类 I2C ({signal}) 线序未交叉；{addr}；{pullup}")
            review_pullups(declared, add, complete=len(facts) == len(endpoints) and not (sda and scl))
        elif protocols == {"SPI"}:
            review_spi(declared, ports, len(facts) == len(endpoints), add)
        elif protocols == {"GPIO"}:
            review_gpio(declared, len(facts) == len(endpoints), add)
        elif protocols == {"POWER"}:
            review_power(declared, len(facts) == len(endpoints), add)
        elif protocols:
            add("unknown", "SCOPE-01", "当前版本尚未审查该接口类型")
        if len(facts) < len(endpoints):
            checks = {"UART": "收发配对", "GPIO": "驱动方向", "I2C": "线序与上拉",
                      "SPI": "端口角色与完整性", "CAN": "极性与终端", "POWER": "供电角色与预算"}
            scope = "、".join(checks[p] for p in sorted(protocols) if p in checks)
            for finding in findings:
                if finding["code"] in {"DATA-01", "DATA-02", "DATA-03"}:
                    finding["reason"] += f"，{scope or '接口检查'}无法完整核实"
        levels = None
        if any(f["level"] == "error" for f in findings):
            # Preserve independently provable limits, without issuing a
            # compatibility verdict for a connection with wiring errors.
            def independent(level, code, reason):
                if code in ("LVL-02", "LVL-03"):
                    add("unknown", code, f"若按声明方向传输数字信号，{reason}；接线异常，逻辑功能未确认")
                elif level == "error":
                    add(level, code, reason)
            before = len(findings)
            margins = review_levels(declared, endpoints, independent)
            if len(findings) > before:
                levels = margins
        else:
            levels = review_levels(declared, endpoints, add)
        status = ("error" if any(f["level"] == "error" for f in findings) else
                  "unknown" if any(f["level"] == "unknown" for f in findings) else
                  "no_conflict")
        rows.append({"group": group_id, "endpoints": endpoints, "status": status, "findings": findings})
        if levels:
            rows[-1]["levels"] = levels
    rows.extend(review_i2c_devices(graph, rows))
    rows.extend(review_mates(graph))
    return rows
