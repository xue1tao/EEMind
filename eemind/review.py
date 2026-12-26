"""Limited cross-board checks, based on explicit roles, never on hints alone."""
from .i2c import review_i2c_devices
from .digital import spi_ports, review_spi, review_gpio


def review(graph):
    pins = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    wired = {tuple(e) for pair in graph["wires"] for e in pair}
    ports = spi_ports(pins, wired, graph["groups"])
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
        elif protocols == {"UART"}:
            if roles.count("TX") > 1:
                add("error", "UART-01", "多个 TX 接入同一网络，请核对收发线序")
            if len(facts) == len(endpoints):
                if set(roles) == {"RX"}:
                    add("error", "UART-02", "该组只有 RX，缺少发送端")
                elif sorted(roles) not in (["RX", "TX"], ["CTS", "RTS"]) and roles.count("TX") <= 1:
                    add("unknown", "UART-03", "超出点对点 UART 收发配对检查范围")
        elif protocols == {"CAN"}:
            if set(roles) == {"H", "L"}:
                add("error", "CAN-01", "CAN_H 和 CAN_L 接在同一连通组")
        elif protocols == {"I2C"}:
            sda = ["/".join(e) for e, f in declared if f["signal"] == "SDA"]
            scl = ["/".join(e) for e, f in declared if f["signal"] == "SCL"]
            if sda and scl:
                add("error", "I2C-01",
                    f"I2C 的 SDA 与 SCL 接在同一连通组（SDA: {', '.join(sda)}；SCL: {', '.join(scl)}），请核对线序")
            elif len(facts) == len(endpoints):
                signal = roles[0]
                if group_id in i2c_device_groups:
                    add("info", "I2C-02",
                        f"仅确认同类 I2C ({signal}) 线序未交叉；上拉电阻未检查（设备地址另见 I2C 总线项）")
                else:
                    add("info", "I2C-02",
                        f"仅确认同类 I2C ({signal}) 线序未交叉；设备地址冲突与上拉电阻未检查")
        elif protocols == {"SPI"}:
            review_spi(declared, ports, len(facts) == len(endpoints), add)
        elif protocols == {"GPIO"}:
            review_gpio(declared, len(facts) == len(endpoints), add)
        elif protocols == {"POWER"}:
            sources = [f for f in facts if f["signal"] == "SOURCE"]
            sinks = [f for f in facts if f["signal"] == "SINK"]
            if "GND" in roles and (sources or sinks):
                add("error", "PWR-01", "声明的电源轨与地线相连")
            if len(sources) > 1:
                add("unknown", "PWR-02", "多个供电端，当前模型无法判断能否并联")
            if sinks and not sources and len(facts) == len(endpoints):
                add("unknown", "PWR-03", "没有声明供电端")
            if len(sources) == 1 and sinks:
                supply = sources[0].get("range_v")
                for sink in sinks:
                    load = sink.get("range_v")
                    if supply is None or load is None:
                        add("unknown", "PWR-04", "供电端或受电端未提供电压范围")
                    elif supply[0] < load[0] or supply[1] > load[1]:
                        add("error", "PWR-05", f"输出范围 {supply} V 超出允许输入范围 {load} V")
        elif protocols:
            add("unknown", "SCOPE-01", "当前版本尚未审查该接口类型")
        status = ("error" if any(f["level"] == "error" for f in findings) else
                  "unknown" if any(f["level"] == "unknown" for f in findings) else
                  "no_conflict")
        rows.append({"group": group_id, "endpoints": endpoints, "status": status, "findings": findings})
    rows.extend(review_i2c_devices(graph, rows))
    return rows
