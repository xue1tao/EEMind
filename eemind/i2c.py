"""I2C device 7-bit address conflict checks based on actual SDA/SCL connectivity groups."""
from collections import defaultdict


def _fmt_addr(address):
    return f"0x{address:02X} ({address})"


def _dev_label(dev):
    return f"{dev['board']}/{dev['id']}"


def review_i2c_devices(graph, group_rows):
    devices = graph.get("i2c_devices") or []
    if not devices:
        return []

    pins = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    group_of = {tuple(ep): gid for gid, group in enumerate(graph["groups"], 1) for ep in group}
    wired = {tuple(e) for pair in graph["wires"] for e in pair}
    wired_groups = {group_of[e] for e in wired}
    error_groups = {r["group"] for r in group_rows
                    if any(f["code"] in ("LINK-01", "I2C-01") for f in r["findings"])}

    by_bus = defaultdict(list)
    by_sda = defaultdict(list)
    by_scl = defaultdict(list)

    for dev in devices:
        label = _dev_label(dev)
        sda_ep = tuple(dev["sda"])
        scl_ep = tuple(dev["scl"])
        sda_gid = group_of[sda_ep]
        scl_gid = group_of[scl_ep]

        pin_issues = []
        for expected, ep in (("SDA", sda_ep), ("SCL", scl_ep)):
            fact = pins[ep].get("declaration")
            ep_label = "/".join(ep)
            if not fact:
                pin_issues.append(("unknown", "I2C-04",
                                   f"{label} 的 {expected} 端点 {ep_label} 缺少端子声明"))
            elif fact["status"] == "stale":
                pin_issues.append(("unknown", "I2C-04",
                                   f"{label} 的 {expected} 端点 {ep_label} 端子声明已过期，请核对改版"))
            elif fact["status"] != "declared":
                pin_issues.append(("unknown", "I2C-04",
                                   f"{label} 的 {expected} 端点 {ep_label} 信号名称与端子声明冲突"))
            elif fact["protocol"] != "I2C" or fact["signal"] != expected:
                pin_issues.append((
                    "unknown", "I2C-04",
                    f"{label} 的 {expected} 端点 {ep_label} 端子声明为 {fact['protocol']} {fact['signal']}，与 I2C {expected} 不符",
                ))

        addr_issue = None
        addr = dev.get("address")
        if dev["role"] == "target":
            if addr is None:
                addr_issue = ("unknown", "I2C-06", f"{label} 缺少 7 位目标地址")
            elif addr < 0x08 or addr > 0x77:
                addr_issue = (
                    "unknown", "I2C-06",
                    f"{label} 地址 {_fmt_addr(addr)} 属于 I2C 保留地址段（0x00-0x07 或 0x78-0x7F），暂不按常规 7 位目标地址判定",
                )

        sda_wired = sda_gid in wired_groups
        scl_wired = scl_gid in wired_groups
        info = {
            "dev": dev,
            "label": label,
            "sda_gid": sda_gid,
            "scl_gid": scl_gid,
            "pins_valid": not pin_issues,
            "pin_issues": pin_issues,
            "addr_issue": addr_issue,
            "sda_wired": sda_wired,
            "scl_wired": scl_wired,
            "one_wire_only": sda_gid != scl_gid and (sda_wired != scl_wired),
        }
        by_bus[(sda_gid, scl_gid)].append(info)
        if sda_gid != scl_gid:
            by_sda[sda_gid].append(info)
            by_scl[scl_gid].append(info)

    rows = []
    for (sda_gid, scl_gid), members in sorted(by_bus.items()):
        findings = []

        def add(level, code, reason):
            findings.append({"level": level, "code": code, "reason": reason})

        if sda_gid == scl_gid:
            for item in members:
                if not item["pins_valid"]:
                    continue
                dev = item["dev"]
                add("error", "I2C-01",
                    f"{item['label']} 的 SDA（{'/'.join(dev['sda'])}）与 SCL（{'/'.join(dev['scl'])}）位于同一连通组 G{sda_gid:02}")

        for item in members:
            for issue in item["pin_issues"]:
                add(*issue)

        bus_wiring_error = sda_gid in error_groups or scl_gid in error_groups
        if sda_gid != scl_gid and bus_wiring_error:
            add("unknown", "I2C-05",
                f"总线 SDA G{sda_gid:02} / SCL G{scl_gid:02} 所在连通组存在线序或接口冲突，无法判定目标地址冲突")

            # A swapped pair can split the intended bus into opposite group
            # orders. Compare declarations only, never assert actual visibility.
            reverse = by_bus.get((scl_gid, sda_gid), [])
            candidates = defaultdict(set)
            for item in members + reverse:
                dev = item["dev"]
                if (item["pins_valid"] and dev["role"] == "target" and
                        not dev.get("via_mux") and item["addr_issue"] is None):
                    candidates[dev["address"]].add(item["label"])
            for addr, names in sorted(candidates.items()):
                if len(names) > 1 and (not reverse or sda_gid < scl_gid):
                    add("unknown", "I2C-12", f"若修复后同属一条总线，{'、'.join(sorted(names))} "
                        f"声明地址相同 {_fmt_addr(addr)}，需复查；当前连通性未确认")

        one_wire_members = [m for m in members if m["one_wire_only"]]
        if one_wire_members:
            sample = one_wire_members[0]
            wired_line = f"SDA G{sda_gid:02}" if sample["sda_wired"] else f"SCL G{scl_gid:02}"
            unwired_line = f"SCL G{scl_gid:02}" if sample["sda_wired"] else f"SDA G{sda_gid:02}"
            names = "、".join(m["label"] for m in one_wire_members)
            add("unknown", "I2C-05",
                f"{names} 仅跨板连通单根 I2C 线（已连 {wired_line}，未连 {unwired_line}），无法判定完整跨板总线地址冲突")
        elif sda_gid != scl_gid:
            shared_sda_only = [m["label"] for m in by_sda[sda_gid] if m["scl_gid"] != scl_gid]
            shared_scl_only = [m["label"] for m in by_scl[scl_gid] if m["sda_gid"] != sda_gid]
            names = "、".join(m["label"] for m in members)
            if shared_sda_only:
                add("unknown", "I2C-05",
                    f"{names} 与 {'、'.join(shared_sda_only)} 仅共用 SDA G{sda_gid:02} 而 SCL 连通组不同，无法判定地址冲突")
            if shared_scl_only:
                add("unknown", "I2C-05",
                    f"{names} 与 {'、'.join(shared_scl_only)} 仅共用 SCL G{scl_gid:02} 而 SDA 连通组不同，无法判定地址冲突")

        mux_devices = [m["label"] for m in members if m["dev"]["role"] == "mux"]
        if mux_devices:
            add("unknown", "I2C-07",
                f"总线包含多路复用器（{'、'.join(mux_devices)}），当前静态模型无法判定通道切换隔离与下游地址拓扑")
        for item in members:
            via = item["dev"].get("via_mux")
            if via:
                add("unknown", "I2C-07",
                    f"{item['label']} 声明经由多路复用器 {via}，当前静态模型无法判定通道隔离与地址拓扑")

        # A mux makes its downstream channels uncertain, not the direct targets.
        by_addr = defaultdict(list)
        for item in members:
            if item["addr_issue"]:
                add(*item["addr_issue"])
            dev = item["dev"]
            if (dev["role"] == "target"
                    and item["pins_valid"]
                    and sda_gid != scl_gid
                    and not bus_wiring_error
                    and not dev.get("via_mux")
                    and item["addr_issue"] is None):
                by_addr[dev["address"]].append(item)

        for addr, holders in sorted(by_addr.items()):
            if len(holders) > 1:
                names = "、".join(
                    f"{h['label']}（{'/'.join(h['dev']['sda'])}, {'/'.join(h['dev']['scl'])}）"
                    for h in holders
                )
                add("error", "I2C-03",
                    f"同一 I2C 总线（SDA: G{sda_gid:02}，SCL: G{scl_gid:02}）存在 7 位目标地址冲突 {_fmt_addr(addr)}：{names}")

        if not findings:
            addrs = [_fmt_addr(a) for a in sorted(by_addr)]
            if addrs:
                add("info", "I2C-02",
                    f"同总线已声明目标设备 7 位地址未见冲突（{', '.join(addrs)}）；未检查 10 位地址与动态寻址，上拉见各线说明")
            else:
                add("unknown", "I2C-06", "仅声明了控制端，缺少可核对地址的目标设备")

        status = ("error" if any(f["level"] == "error" for f in findings) else
                  "unknown" if any(f["level"] == "unknown" for f in findings) else
                  "no_conflict")

        endpoints = []
        seen_ep = set()
        for item in members:
            for ep in (item["dev"]["sda"], item["dev"]["scl"]):
                key = tuple(ep)
                if key not in seen_ep:
                    seen_ep.add(key)
                    endpoints.append(ep)

        rows.append({
            "kind": "i2c_bus",
            "groups": [sda_gid] if sda_gid == scl_gid else [sda_gid, scl_gid],
            "devices": [m["label"] for m in members],
            "endpoints": endpoints,
            "status": status,
            "findings": findings,
        })
    return rows
