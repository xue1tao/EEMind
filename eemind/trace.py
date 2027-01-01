"""Deterministic evidence references for a single static design revision."""
from collections import defaultdict
from hashlib import sha256
import json


def reference(code, scope, reason):
    content = json.dumps([code, scope, reason], ensure_ascii=False, sort_keys=True)
    return code + "-" + sha256(content.encode()).hexdigest()[:16]


def action(code):
    return {
        "DATA": "核对网络版本和端子声明，再复查受影响接口",
        "LINK": "对照两端接口类型和针序",
        "LVL": "核对驱动输出、接收门限和输入上限",
        "I2C": "核对线序、上拉及同一有效总线的地址",
        "CAN": "按同一对端口核对 H/L 极性与终端",
        "SPI": "核对端口角色、四线映射与片选互斥",
        "GPIO": "核对方向、驱动类型和上拉",
        "UART": "核对双方收发方向和流控线",
        "PWR": "核对供电端、地线、电压范围与负载",
        "FIT": "核对连接器朝向、针序与对插面",
    }.get(code.split("-")[0], "核对声明与实际连接")


def topology_trace(graph):
    """One evidence row per review row. Related ports do not imply a valid pair."""
    pins = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    can_groups = defaultdict(set)
    for row in graph.get("review", []):
        for e in row.get("endpoints", []):
            decl = pins.get(tuple(e), {}).get("declaration") or {}
            if decl.get("protocol") == "CAN" and row.get("group"):
                can_groups[tuple(e[:2])].add(row["group"])
    evidence = []
    for row in graph.get("review", []):
        ends = sorted(row.get("endpoints", []))
        scope = ends or row.get("ports", [])
        refs, related = [], set(row.get("groups", []))
        for e in ends:
            p = pins.get(tuple(e), {})
            decl = p.get("declaration") or {}
            refs.append(dict(endpoint=e, net=p.get("net"), status=decl.get("status", "missing"),
                             source=decl.get("source"), protocol=decl.get("protocol")))
            if decl.get("protocol") == "CAN":
                related.update(can_groups[tuple(e[:2])])
        related.discard(row.get("group"))
        items = []
        for f in row["findings"]:
            code = f["code"]
            items.append(dict(id=reference(code, scope, f["reason"]), rule=code,
                              level=f["level"], reason=f["reason"],
                              action=action(code) if f["level"] != "info" else None))
        blocked = [x["id"] for x in items if x["rule"].startswith("DATA-")]
        evidence.append(dict(group=row.get("group"), related_groups=sorted(related),
                             endpoints=refs, levels=row.get("levels"), checks=items,
                             incomplete_declarations=blocked))
    return evidence


def power_trace(domains):
    """Preserve direct findings separately from upstream context, including cycles."""
    by_id = {d["id"]: d for d in domains}
    for d in domains:
        for f in d["findings"]:
            code = f["code"]
            f["id"] = reference(code, d["rails"], f["reason"])
            f["action"] = {
                "PT-OVERLOAD": "核对负载、上游容量及变换效率",
                "PT-LOAD-CONFLICT": "核对同一工作点下的负载电流、功率及单位",
                "PT-TOPOLOGY": "核对转换拓扑与输入输出方向",
                "PT-GND-SHORT": "核对电源与地的连通关系",
                "PT-CYCLE": "检查循环供电路径和独立来源",
                "PT-DUAL-SOURCE": "核对选源、均流规则和防反灌条件",
                "PT-BACKFEED": "核对电源间隔离与反向阻断",
            }.get(code, "核对电源声明、器件参数和供电路径")
    for d in domains:
        pending = list(d["upstream_domains"])
        seen = {d["id"]}
        related = set()
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            parent = by_id[key]
            related.update(f["id"] for f in parent["findings"])
            pending.extend(parent["upstream_domains"])
        d["upstream_finding_ids"] = sorted(related)
