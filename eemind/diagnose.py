"""P8.4 intelligent fault diagnosis correlating rule hits with engineering evidence.

Always recomputes freshly from the current graph/manifest/snapshots (never reads stale
caches). Localizes each issue to boards, ports, pins, nets, wire IDs, and affected paths,
deduplicates paired/overlapping hits, prioritizes by hardware/functional risk (P0/P1/P2),
and strictly separates observed facts, possible causes (never asserting a single cause
without sufficient evidence), recommendations, and verification methods.
"""
from collections import defaultdict
from html import escape
import json

from .datasheets import extract_datasheets
from .powertree import analyze_power_tree
from .recognition import recognize_interfaces
from .review import review as run_review
from .solution import write_csv

PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2}
PRIORITY_LABELS = {
    "P0": "P0 · 紧急（硬件安全/损坏风险）",
    "P1": "P1 · 高（功能失效/接错冲突）",
    "P2": "P2 · 待核实（资料不足/待确认）",
}

P0_CODES = {
    "PWR-01", "PWR-05", "PWR-08", "UART-01", "GPIO-02", "LVL-04",
    "PT-GND-SHORT", "PT-VOLTAGE-MISMATCH", "PT-VIN-RANGE", "PT-VOUT-RANGE", "PT-SOURCE-RANGE", "PT-CYCLE",
    "PT-BACKFEED", "PT-OVERLOAD", "PT-TOPOLOGY", "PT-LOAD-CONFLICT",
}
P1_CODES = {
    "LINK-01", "UART-02", "CAN-01", "I2C-01", "I2C-03", "I2C-04", "I2C-05",
    "SPI-01", "SPI-04", "SPI-05", "SPI-06", "LVL-02", "LVL-03",
    "FIT-01", "FIT-02", "FIT-03", "FIT-04", "FIT-05", "FIT-06", "FIT-07", "FIT-08", "FIT-09",
    "REC-01", "REC-02", "REC-03", "REC-04", "REC-05", "REC-06",
    "DS-COMPONENT", "DS-PACKAGE", "DS-PIN", "DS-CONTRADICTION", "DS-UNIT",
    "AMP-OVERLOAD", "RT-MANUAL-SHORT",
}

# Codes where multiple root causes remain plausible or evidence is incomplete:
# NEVER assert a single root cause!
UNCERTAIN_CODES = {
    "DATA-01", "DATA-02", "DATA-03", "UART-03", "CAN-02", "CAN-03",
    "I2C-06", "I2C-07", "I2C-08", "I2C-09", "I2C-10", "I2C-11", "I2C-12",
    "SPI-02", "SPI-03", "GPIO-01", "GPIO-03", "GPIO-04", "SCOPE-01",
    "PWR-02", "PWR-03", "PWR-04", "PWR-06", "PWR-07",
    "LVL-01", "LVL-05", "LVL-06",
    "PT-MISSING-EFFICIENCY", "PT-MISSING-CAPACITY", "PT-MISSING-LOAD",
    "PT-MISSING-VOLTAGE", "PT-UNKNOWN-BOARD", "PT-NO-SOURCE", "PT-DUAL-SOURCE", "PT-TAP-CONFLICT",
    "REC-02", "REC-03", "REC-05", "REC-INCOMPLETE", "DS-MISSING",
}


def _priority_for(codes, levels):
    cset = set(codes)
    if cset & P0_CODES:
        return "P0"
    if (cset & P1_CODES) or ("error" in levels):
        return "P1"
    return "P2"


def _index_wires(graph):
    """Build fast lookup maps between endpoints, ports, and wire IDs."""
    ep_wires = defaultdict(list)
    port_wires = defaultdict(list)
    wire_info = {}
    pins_by_ep = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}

    for idx, (a, b) in enumerate(graph.get("wires", []), 1):
        wid = f"W{idx:02d}"
        ta, tb = tuple(a), tuple(b)
        ea, eb = "/".join(a), "/".join(b)
        na = (pins_by_ep.get(ta) or {}).get("net") or "未命名"
        nb = (pins_by_ep.get(tb) or {}).get("net") or "未命名"
        path_str = f"{ea} ({na}) --[{wid}]--> {eb} ({nb})"
        info = {
            "wire_id": wid,
            "endpoints": [ea, eb],
            "ports": sorted({f"{a[0]}/{a[1]}", f"{b[0]}/{b[1]}"}),
            "boards": sorted({a[0], b[0]}),
            "nets": sorted({f"{a[0]}/{na}", f"{b[0]}/{nb}"}),
            "path": path_str,
        }
        wire_info[wid] = info
        ep_wires[ea].append(wid)
        ep_wires[eb].append(wid)
        port_wires[f"{a[0]}/{a[1]}"].append(wid)
        port_wires[f"{b[0]}/{b[1]}"].append(wid)
    return wire_info, ep_wires, port_wires, pins_by_ep


def _cause_templates(category, codes, facts):
    """Build structured possible_causes, single_cause_asserted, recommendations, verification_steps."""
    cset = set(codes)

    if category == "uart_swap":
        return (
            [
                {"cause": "主控改版或两端连接器 TX/RX 针序定义互换，沿用直通线束导致 TX↔TX、RX↔RX 接反",
                 "likelihood": "primary",
                 "basis": "同连接器对内同时观测到发送端互接（UART-01）与接收端互接（UART-02）"},
                {"cause": "若线束已按图纸装配，则可能为单侧连接器端子插针装错孔位或插接面观察方向相反",
                 "likelihood": "alternative",
                 "basis": "物理针号映射与电气收发方向不匹配"},
            ],
            False if len(cset & UNCERTAIN_CODES) else True,
            [
                "在锁定电源与地线前提下，交换一端连接器的 UART TX 与 RX 针脚（可使用 P8.6 预览并应用自动改线方案）。",
                "核对新版原理图连接器针序与装配图正视/背视方向。",
            ],
            [
                "运行 EEMind P8.6 预览或 solve 求解器复验，确认 UART-01/UART-02 全部清零且无新增冲突。",
                "实物上电前用万用表通断档核对主控 TX 针脚导通至对端 RX 针脚。",
            ],
            "rewire_pins",
        )

    if category == "power_overload":
        partial = bool(cset & {"PWR-07", "PT-MISSING-LOAD", "PT-MISSING-EFFICIENCY"})
        causes = [
            {"cause": "供电轨直接负载与下游变换级折算电流之和超过电源/变换器额定输出上限",
             "likelihood": "primary",
             "basis": "已按实际电压域与变换效率完成功率/电流预算汇总"},
            {"cause": "上游供电能力配置偏低、下游变换器效率偏低或同一供电轨挂载过多并发负载",
             "likelihood": "alternative",
             "basis": "总输入电流受下游负载、变换效率与前级余量共同决定"},
        ]
        if partial:
            causes.append({
                "cause": "部分支路尚缺少负载或效率参数，实际峰值过载幅度可能大于当前下限估计",
                "likelihood": "candidate",
                "basis": "同时存在未填参数项，总额未封顶",
            })
        return (
            causes,
            not partial,
            [
                "提升前级供电模块或变换器额定输出电流上限，或将高功耗支路拆分为独立供电轨。",
                "若为变换级折算导致的过载，可更换更高效率的同步 Buck 变换器或核查支路峰值并发系数。",
            ],
            [
                "更新电源树上限/负载参数后重跑 `eemind powertree --strict` 与 `eemind topology --strict`，核验每级余量 ≥ 0。",
                "补齐全部缺失支路负载与效率实测曲线，并在满载工况下实测温升与输出电压跌落。",
            ],
            "manual_hardware",
        )

    if category == "power_backfeed_or_dual":
        return (
            [
                {"cause": "同一电源域接入多个无防反灌阻断（OR-ing/理想二极管）的电源，压差或单侧掉电将产生反向电流",
                 "likelihood": "primary",
                 "basis": "电源树拓扑检测到多路供电节点并联且缺少 reverse_blocking / 理想二极管保护"},
                {"cause": "若实际电路板已含防反二极管或负载开关，则可能为电源树配置遗漏保护器件声明",
                 "likelihood": "alternative",
                 "basis": "网表/声明中未体现隔离或合路器件"},
            ],
            False,
            [
                "在多电源合路处增加理想二极管控制器（如 LM66200 / LTC4412）或肖特基 OR-ing 二极管，或物理断开冗余供电跨板连线。",
                "若硬件已具备防反阻断电路，请在 power_tree.protections 中补充可追溯器件型号与压降依据。",
            ],
            [
                "重跑 `eemind powertree --strict` 确认 PT-BACKFEED 清零。",
                "在单电源上电、另一电源断电条件下实测反向漏电流与断电端残留电压。",
            ],
            "manual_hardware",
        )

    if category == "power_cycle":
        return (
            [
                {"cause": "板内变换级输入/输出网络或跨板电源线形成闭合供电环路（A → B → A）",
                 "likelihood": "primary",
                 "basis": "有向电源图 DFS 检测到闭合环路"},
                {"cause": "可能是变换器输入/输出网络名填反或跨板导线将不同电压域短接",
                 "likelihood": "alternative",
                 "basis": "网络级联方向与实际拓扑不一致"},
            ],
            False,
            [
                "立即断开形成环路的跨板电源线或修正变换器输入/输出网络定义，严禁按环路拓扑上电。",
            ],
            [
                "对照原理图逐级核实变换器 VIN/VOUT 网络与线束连接，重跑 `eemind powertree --strict` 确认环路数为 0。",
            ],
            "manual_hardware",
        )

    if category == "i2c_addr_conflict":
        return (
            [
                {"cause": "同一 I²C 总线连通域上两个从设备配置了相同 7 位地址",
                 "likelihood": "primary",
                 "basis": "I2C-03 规则定位到同总线重复地址"},
                {"cause": "若两设备实际位于 I²C 复用器不同通道，则可能遗漏 via_mux 通道声明",
                 "likelihood": "alternative",
                 "basis": "当前设备清单未声明有效通道隔离"},
            ],
            False,
            [
                "修改其中一个器件的地址引脚（如 ADDR 接高/低电平）并在清单副本中更新为未冲突备用地址（可用 P8.6 预览修正）。",
                "或将两设备分离至独立 I²C 总线 / 增加 I²C 复用器（如 TCA9548A）。",
            ],
            [
                "重跑 `eemind topology --strict` 确认 I2C-03 消失。",
                "实板使用 I²C 总线扫描确认两个器件在各自预期地址独立应答 ACK。",
            ],
            "reassign_i2c_address",
        )

    if category == "mating_conflict":
        return (
            [
                {"cause": "直接对插两端连接器的插接面针位映射或键位方向镜像相反",
                 "likelihood": "primary",
                 "basis": "逐针物理格位对照发现插合后电气网络与机械针位错位"},
                {"cause": "可能为单侧封装图纸观察方向录入相反，或 PCB 顶/底层布放镜像未同步",
                 "likelihood": "alternative",
                 "basis": "需要对照实体连接器插接面图纸核实"},
            ],
            False,
            [
                "核对实体连接器插接面图纸与键位朝向；若为图纸方向写反，可通过 P8.6 预览镜像修正针位副本。",
                "若为 PCB 封装已镜像，必须修改 PCB 布局或改用转接线束，不得直接对插。",
            ],
            [
                "对照连接器 1 号针标识与极化键位，重跑 `eemind topology --strict` 核验全部格位一致。",
            ],
            "mirror_mating_layout",
        )

    if category == "signal_swap":
        return (
            [
                {"cause": "同协议信号线交叉错接（如 CAN_H/CAN_L、I²C SDA/SCL 或 SPI MOSI/MISO 接反）或跨协议混接",
                 "likelihood": "primary",
                 "basis": "同一连通组内存在互相冲突的信号角色声明"},
                {"cause": "若线束正确，则可能为某端原理图网名标注错误或端子声明录入颠倒",
                 "likelihood": "alternative",
                 "basis": "规则判定基于已绑定网名与声明角色"},
            ],
            False,
            [
                "核对两端连接器针序，在锁定电源/地线后使用 P8.6 自动修复预览或求解器重新生成合法线序。",
            ],
            [
                "应用修正后重跑 `eemind topology --strict` 与 `eemind diagnose --strict` 确认冲突消失。",
                "使用万用表通断档核验对应信号针脚直通且相邻针脚无短路。",
            ],
            "rewire_pins",
        )

    if category == "datasheet_conflict":
        return (
            [
                {"cause": "引用的器件资料封装/引脚号与板卡实际器件不符，或不同版本/表项参数存在矛盾",
                 "likelihood": "primary",
                 "basis": "P8.2 器件资料核查检出封装不匹配、引脚号不存在、单位非法或参数矛盾"},
                {"cause": "可能将绝对最大额定值误作推荐工作条件，或误用同系列不同封装的数据手册页",
                 "likelihood": "alternative",
                 "basis": "同系列器件不同封装的散热电流与引脚定义常有差异"},
            ],
            False,
            [
                "对照原厂官方数据手册完整版，核实实际贴装料号、封装、版本号及推荐工作条件表项。",
                "在 P8.2 界面拒绝错误/矛盾候选，补充准确可追溯摘录后再重新评估。",
            ],
            [
                "重跑 `eemind datasheet --strict` 核对无矛盾、无封装不符且可追溯页码表项完整。",
            ],
            "manual_hardware",
        )

    if category == "voltage_or_level":
        return (
            [
                {"cause": "供电输出电压区间超出受电端允许范围，或数字接口逻辑电平高/低门限不满足裕量要求",
                 "likelihood": "primary",
                 "basis": "电压区间或静态电平裕量计算低于安全门限"},
                {"cause": "可能缺少电平转换器、跨电压域直连（如 3.3V 与 5V），或声明电压域填错",
                 "likelihood": "alternative",
                 "basis": "需同时核对器件实际供电电压与数据手册逻辑门限条件"},
            ],
            False,
            [
                "核对两端供电轨与逻辑电平，必要时增加双向电平转换器或调整供电稳压输出范围。",
            ],
            [
                "复核两端器件手册的推荐工作电压与 VIH/VIL/VOH/VOL 条件，重跑 `eemind topology --strict`。",
            ],
            "manual_hardware",
        )

    # Default / Missing information / Ambiguous evidence -> MUST NOT assert single cause!
    return (
        [
            {"cause": "关键工程资料或端子电气声明尚未补全（如缺少角色声明、负载电流、变换效率、容量上限或器件资料页）",
             "likelihood": "candidate",
             "basis": "当前已知证据不足以得出确定性通过或单一故障结论"},
            {"cause": "原理图改版导致旧声明与当前网络名失配，或网络命名存在同名异义/缺线问题",
             "likelihood": "candidate",
             "basis": "需交叉核对最新网表、器件数据手册与人工设计意图"},
            {"cause": "若该接口为刻意留空或预留调试口，则可能无需跨板连接但应在清单中明确标注范围",
             "likelihood": "alternative",
             "basis": "系统不会将未声明信息默认推定为安全或故障"},
        ],
        False,
        [
            "按已知事实中列出的缺失项，从原理图与原厂数据手册补全端子声明、负载/效率参数或器件资料摘录。",
            "若已存在合规的 P8.2 器件资料候选，可逐项审核接受后生成声明副本并重跑审查。",
        ],
        [
            "补齐资料后重新运行 `eemind diagnose --strict`、`eemind topology --strict` 与 `eemind powertree --strict`。",
            "确认全部待核实项清零后再进入生产文件包与实测放行环节。",
        ],
        "apply_datasheet_candidates" if "DATA-01" in cset else "manual_hardware",
    )


def diagnose(graph, spec=None, snapshots=None, *, extra_docs=None):
    """Run fresh multi-source fault diagnosis without reading any stale cache."""
    # Always compute fresh P3 review (do not trust a cached graph['review'] blindly)
    fresh_review = run_review(graph)
    recog = recognize_interfaces(graph, snapshots)
    pt = analyze_power_tree(graph, spec)
    docs = list((spec or {}).get("datasheets") or [])
    if extra_docs:
        docs.extend(extra_docs)
    ds = extract_datasheets(graph, snapshots, docs) if (docs or snapshots) else None

    wire_info, ep_wires, port_wires, pins_by_ep = _index_wires(graph)
    raw_items = []

    def loc_from_endpoints(eps):
        ep_strs = sorted({"/".join(e) if isinstance(e, list) else str(e) for e in eps})
        boards = sorted({e.split("/")[0] for e in ep_strs if "/" in e})
        ports = sorted({"/".join(e.split("/")[:2]) for e in ep_strs if e.count("/") >= 2})
        nets = set()
        wids = set()
        paths = set()
        for es in ep_strs:
            parts = es.split("/")
            if len(parts) == 3:
                p = pins_by_ep.get(tuple(parts))
                if p and p.get("net"):
                    nets.add(f"{p['board']}/{p['net']}")
            for wid in ep_wires.get(es, []):
                wids.add(wid)
                paths.add(wire_info[wid]["path"])
        return {
            "boards": boards, "ports": ports, "endpoints": ep_strs,
            "nets": sorted(nets), "wire_ids": sorted(wids), "affected_paths": sorted(paths),
        }

    # 1. Harvest P3 review findings (skip pure info findings)
    for row in fresh_review:
        non_info = [f for f in row["findings"] if f["level"] != "info"]
        if not non_info:
            continue
        if row.get("kind") == "mating":
            ports = list(row.get("ports") or [])
            eps = [f"{p}/{pin['pin']}" for p in ports for pin in (row.get("mismatches") or []) if "pin" in pin]
            loc = {
                "boards": sorted({p.split("/")[0] for p in ports}),
                "ports": sorted(ports),
                "endpoints": sorted(set(eps)),
                "nets": [],
                "wire_ids": sorted({w for p in ports for w in port_wires.get(p, [])}),
                "affected_paths": [f"直接对插 {' ↔ '.join(ports)} (旋转 {row.get('rotation_deg', 0)}°)"],
            }
            for f in non_info:
                raw_items.append({
                    "source": "review",
                    "code": f["code"],
                    "level": f["level"],
                    "category": "mating_conflict",
                    "dedup_key": ("mating", tuple(sorted(ports))),
                    "fact": f"[{f['code']}] 对插 {' ↔ '.join(ports)}: {f['reason']}",
                    "loc": loc,
                })
            continue

        if row.get("kind") == "i2c_bus":
            eps = []
            for dev in graph.get("i2c_devices") or []:
                if f"{dev['board']}/{dev['id']}" in (row.get("devices") or []) or dev["id"] in (row.get("devices") or []):
                    eps.extend([dev["sda"], dev["scl"]])
            if not eps:
                for gid in row.get("groups") or []:
                    if 1 <= gid <= len(graph["groups"]):
                        eps.extend(graph["groups"][gid - 1])
            loc = loc_from_endpoints(eps)
            for f in non_info:
                cat = "i2c_addr_conflict" if f["code"] == "I2C-03" else "missing_or_unknown"
                raw_items.append({
                    "source": "review",
                    "code": f["code"],
                    "level": f["level"],
                    "category": cat,
                    "dedup_key": ("i2c_bus", cat, tuple(row.get("groups") or []), f["code"] if cat != "i2c_addr_conflict" else "I2C-03"),
                    "fact": f"[{f['code']}] I²C 总线 ({', '.join(row.get('devices') or [])}): {f['reason']}",
                    "loc": loc,
                })
            continue

        eps = row.get("endpoints") or []
        loc = loc_from_endpoints(eps)
        pair_key = tuple(sorted(loc["ports"]))
        # Determine primary rail domain key for power deduplication
        rail_nets = tuple(sorted(loc["nets"]))
        for f in non_info:
            code = f["code"]
            if code in ("UART-01", "UART-02"):
                cat, dkey = "uart_swap", ("uart_swap", pair_key)
            elif code == "PWR-08":
                cat, dkey = "power_overload", ("power_overload", rail_nets)
            elif code == "PWR-07":
                cat, dkey = "missing_or_unknown", ("power_missing", rail_nets)
            elif code == "PWR-02":
                cat, dkey = "power_backfeed_or_dual", ("power_dual", rail_nets)
            elif code in ("PWR-01", "PWR-05", "LVL-02", "LVL-03", "LVL-04"):
                cat, dkey = "voltage_or_level", ("voltage_level", tuple(loc["wire_ids"]) or rail_nets, code)
            elif code in ("CAN-01", "I2C-01", "SPI-01", "LINK-01"):
                cat, dkey = "signal_swap", ("signal_swap", pair_key, code)
            elif code == "DATA-03":
                cat, dkey = "missing_or_unknown", ("decl_conflict", tuple(loc["endpoints"]))
            else:
                cat, dkey = "missing_or_unknown", ("review", row.get("group"), code)
            raw_items.append({
                "source": "review",
                "code": code,
                "level": f["level"],
                "category": cat,
                "dedup_key": dkey,
                "fact": f"[{code}] G{row['group']:02d} ({', '.join(loc['wire_ids']) or ', '.join(loc['endpoints'])}): {f['reason']}",
                "loc": loc,
            })

    # 2. Harvest P8.3 Power Tree findings (merging cleanly with P3 PWR-* on same rail!)
    dom_by_id = {d["id"]: d for d in pt["domains"]}
    for f in pt["findings"]:
        if f["level"] == "info":
            continue
        code = f["code"]
        did = f.get("domain")
        dom = dom_by_id.get(did)
        dom_nets = tuple(sorted(f"{r['board']}/{r['net']}" for r in (dom["rails"] if dom else [])))
        dom_eps = []
        dom_wids = []
        dom_paths = []
        if dom:
            for w in dom["wires"]:
                dom_eps.extend([w["endpoint_a"], w["endpoint_b"]])
                dom_wids.append(w["wire_id"])
                dom_paths.append(f"{w['endpoint_a']} ({w['rail_a']}) --[{w['wire_id']}]--> {w['endpoint_b']} ({w['rail_b']})")
            for c in pt["converters"]:
                if c["input_domain"] == did or c["output_domain"] == did:
                    dom_paths.append(f"{c['input_domain']} --[{c['id']} {c['part_number']} {c['topology']}]--> {c['output_domain']}")
            if not dom_paths:
                dom_paths.append(f"{did}: {dom['label']}")
        loc = {
            "boards": sorted({r["board"] for r in (dom["rails"] if dom else [])}),
            "ports": sorted({"/".join(e.split("/")[:2]) for e in dom_eps if e.count("/") >= 2}),
            "endpoints": sorted(set(dom_eps)),
            "nets": list(dom_nets),
            "wire_ids": sorted(set(dom_wids)),
            "affected_paths": sorted(set(dom_paths)),
        }
        if code == "PT-OVERLOAD":
            # Check if P3 PWR-08 already covers the exact same net set to avoid duplicate cards!
            cat, dkey = "power_overload", ("power_overload", dom_nets)
        elif code in ("PT-BACKFEED", "PT-DUAL-SOURCE"):
            cat, dkey = "power_backfeed_or_dual", ("power_dual", dom_nets)
        elif code == "PT-CYCLE":
            cat, dkey = "power_cycle", ("power_cycle", tuple(sorted(f.get("cycle") or [did])))
        elif code in ("PT-VIN-RANGE", "PT-VOUT-RANGE", "PT-SOURCE-RANGE", "PT-VOLTAGE-MISMATCH", "PT-GND-SHORT", "PT-TOPOLOGY", "PT-LOAD-CONFLICT"):
            cat, dkey = "voltage_or_level", ("power_voltage", dom_nets, code)
        else:
            cat, dkey = "missing_or_unknown", ("power_missing", dom_nets)
        raw_items.append({
            "source": "powertree",
            "code": code,
            "level": f["level"],
            "category": cat,
            "dedup_key": dkey,
            "fact": f"[{code}] 电源域 {did or '—'}: {f['reason']}",
            "loc": loc,
        })

    # 3. Harvest P8.1 Interface Recognition conflicts & missing lines (deduped with P3 UART/signal swaps!)
    uart_swap_pairs = {item["dedup_key"][1] for item in raw_items if item["category"] == "uart_swap"}
    for p in recog["pins"]:
        for c in p["conflicts"]:
            code = c["code"]
            loc = loc_from_endpoints([p["endpoint"]])
            wire_ports = sorted({pt_id for wid in loc["wire_ids"] for pt_id in wire_info[wid]["ports"]})
            pair_key = tuple(wire_ports) if wire_ports else tuple(sorted(loc["ports"]))
            if code == "REC-04" and pair_key in uart_swap_pairs:
                dkey, cat = ("uart_swap", pair_key), "uart_swap"
            elif code == "REC-05":
                dkey, cat = ("decl_conflict", tuple(loc["endpoints"])), "missing_or_unknown"
            elif code == "REC-04":
                dkey, cat = ("signal_swap", pair_key, "REC-04"), "signal_swap"
            else:
                dkey, cat = ("recog_pin", tuple(loc["endpoints"]), code), "missing_or_unknown"
            raw_items.append({
                "source": "recognition",
                "code": code,
                "level": "error" if code in ("REC-01", "REC-04") else "unknown",
                "category": cat,
                "dedup_key": dkey,
                "fact": f"[{code}] {'/'.join(p['endpoint'])} ({p['net'] or '无网名'}): {c['reason']}",
                "loc": loc,
            })

    for iface in recog["interfaces"]:
        if iface["missing"]:
            eps = [[iface["board"], iface["ref"], m["pin"]] for m in iface["members"]]
            loc = loc_from_endpoints(eps)
            if not loc["affected_paths"]:
                loc["affected_paths"] = [f"{iface['port']} 识别到 {iface['bus']}，缺少 {', '.join(iface['missing'])}"]
            raw_items.append({
                "source": "recognition",
                "code": "REC-INCOMPLETE",
                "level": "unknown",
                "category": "missing_or_unknown",
                "dedup_key": ("rec_missing", iface["port"], iface["bus"]),
                "fact": f"[REC-INCOMPLETE] {iface['port']} 的 {iface['bus']} 候选接口缺少信号：{', '.join(iface['missing'])}",
                "loc": loc,
            })

    # 4. Harvest P8.2 Datasheet conflicts / missing pages (if datasheets present)
    if ds:
        for cand in ds["candidates"]:
            st = cand["status"]
            if st in ("ready", "absolute_maximum_only") or (st == "precision_limit" and not cand.get("endpoint")):
                continue
            code_map = {
                "component_mismatch": "DS-COMPONENT",
                "package_mismatch": "DS-PACKAGE",
                "pin_mismatch": "DS-PIN",
                "contradiction": "DS-CONTRADICTION",
                "invalid_unit": "DS-UNIT",
                "missing_data": "DS-MISSING",
                "precision_limit": "DS-PRECISION",
            }
            code = code_map.get(st, "DS-MISSING")
            ep = cand.get("endpoint")
            loc = loc_from_endpoints([ep]) if ep else {
                "boards": [cand["board"]] if cand.get("board") else [],
                "ports": [f"{cand['board']}/{cand['ref']}"] if cand.get("board") and cand.get("ref") else [],
                "endpoints": [], "nets": [], "wire_ids": [],
                "affected_paths": [f"器件 {cand['part_number']} ({cand['package']}) · {cand['doc_id']}"],
            }
            cat = "datasheet_conflict" if st not in ("missing_data", "precision_limit") else "missing_or_unknown"
            dkey = ("datasheet", cand["part_number"], cand["package"], code, cand["target_field"])
            raw_items.append({
                "source": "datasheet",
                "code": code,
                "level": "error" if st not in ("missing_data", "precision_limit") else "unknown",
                "category": cat,
                "dedup_key": dkey,
                "fact": f"[{code}] {cand['part_number']} ({cand['package']}): {'；'.join(cand['issues'])}",
                "loc": loc,
            })

    # 5. Group & deduplicate by dedup_key while merging power_overload/missing across overlapping net subsets
    grouped = defaultdict(list)
    for item in raw_items:
        grouped[item["dedup_key"]].append(item)

    # Merge any power_overload key whose net set is a strict subset of another power_overload key (e.g. P3 single-rail vs P8.3 domain)
    overload_keys = [k for k in list(grouped) if k[0] == "power_overload"]
    for k1 in overload_keys:
        for k2 in overload_keys:
            if k1 == k2 or k1 not in grouped or k2 not in grouped:
                continue
            s1, s2 = set(k1[1]), set(k2[1])
            if s1 and s1.issubset(s2):
                grouped[k2].extend(grouped.pop(k1))
                break

    diagnoses = []
    for dkey, items in grouped.items():
        codes = list(dict.fromkeys(i["code"] for i in items))
        levels = {i["level"] for i in items}
        sources = sorted({i["source"] for i in items})
        facts = list(dict.fromkeys(i["fact"] for i in items))
        # Choose strongest category if mixed
        cat_order = ["power_cycle", "power_backfeed_or_dual", "power_overload", "uart_swap",
                     "mating_conflict", "i2c_addr_conflict", "signal_swap", "voltage_or_level",
                     "datasheet_conflict", "missing_or_unknown"]
        category = min((i["category"] for i in items), key=lambda c: cat_order.index(c) if c in cat_order else 99)
        priority = _priority_for(codes, levels)

        boards = sorted({b for i in items for b in i["loc"]["boards"]})
        ports = sorted({p for i in items for p in i["loc"]["ports"]})
        endpoints = sorted({e for i in items for e in i["loc"]["endpoints"]})
        nets = sorted({n for i in items for n in i["loc"]["nets"]})
        wire_ids = sorted({w for i in items for w in i["loc"]["wire_ids"]})
        paths = sorted({pa for i in items for pa in i["loc"]["affected_paths"]})

        causes, single_asserted, recs, verifs, repair_hint = _cause_templates(category, codes, facts)
        if set(codes) & UNCERTAIN_CODES:
            single_asserted = False
        uncertainty_note = (
            "证据充分，主因已由确定性规则锁定；仍建议按验证步骤复核实物。"
            if single_asserted
            else "当前证据不足以断言唯一原因，已列出并列可能原因，请按验证方法逐项排查。"
        )
        title_map = {
            "uart_swap": "UART 收发线序接反冲突",
            "power_overload": "电源轨/变换级功率与电流过载",
            "power_backfeed_or_dual": "双源并联与潜在反向供电风险",
            "power_cycle": "跨板电源树闭合供电环路",
            "i2c_addr_conflict": "I²C 同总线设备地址冲突",
            "mating_conflict": "直接对插物理针位/键位错位",
            "signal_swap": "总线信号交叉或跨接口混接",
            "voltage_or_level": "电压区间越界或静态电平裕量不足",
            "datasheet_conflict": "器件资料封装/引脚不符或参数矛盾",
            "missing_or_unknown": "工程资料/声明不足（待核实项）",
        }
        diagnoses.append({
            "priority": priority,
            "priority_label": PRIORITY_LABELS[priority],
            "category": category,
            "title": title_map.get(category, "跨板电气异常"),
            "rule_codes": codes,
            "sources": sources,
            "dedup_merged_count": len(items),
            "location": {
                "boards": boards,
                "ports": ports,
                "endpoints": endpoints,
                "nets": nets,
                "wire_ids": wire_ids,
                "affected_paths": paths,
            },
            "facts": facts,
            "possible_causes": causes,
            "single_cause_asserted": single_asserted,
            "uncertainty_note": uncertainty_note,
            "recommendations": recs,
            "verification_steps": verifs,
            "repair_hint": repair_hint,
        })

    diagnoses.sort(key=lambda d: (
        PRIORITY_RANK[d["priority"]],
        -len(d["location"]["affected_paths"]),
        -len(d["location"]["endpoints"]),
        ",".join(d["rule_codes"]),
        ",".join(d["location"]["ports"]),
    ))
    for idx, d in enumerate(diagnoses, 1):
        d["id"] = f"DIAG-{idx:03d}"

    counts = {
        "total": len(diagnoses),
        "raw_hits": len(raw_items),
        "dedup_saved": max(0, len(raw_items) - len(diagnoses)),
        "P0": sum(1 for d in diagnoses if d["priority"] == "P0"),
        "P1": sum(1 for d in diagnoses if d["priority"] == "P1"),
        "P2": sum(1 for d in diagnoses if d["priority"] == "P2"),
    }
    overall_status = (
        "fault" if (counts["P0"] or counts["P1"])
        else "incomplete" if counts["P2"]
        else "healthy"
    )
    overall_label = {
        "healthy": "诊断通过（0 项故障，0 项待核实）",
        "fault": f"检出 {counts['P0'] + counts['P1']} 项故障（P0: {counts['P0']} · P1: {counts['P1']} · P2 待核实: {counts['P2']}）",
        "incomplete": f"存在 {counts['P2']} 项资料不足/待核实问题（无明确冲突，但不得误放行）",
    }[overall_status]

    return {
        "schema": "p8.4-diagnosis-v1",
        "fresh_recomputed": True,
        "overall_status": overall_status,
        "overall_label": overall_label,
        "counts": counts,
        "diagnoses": diagnoses,
    }


def render_diagnosis_html(report):
    st = report["overall_status"]
    b_cls = "ok" if st == "healthy" else "err" if st == "fault" else "warn"
    cards = []
    for d in report["diagnoses"]:
        loc = d["location"]
        p_cls = "err" if d["priority"] in ("P0", "P1") else "warn"
        facts_li = "".join(f"<li>{escape(x)}</li>" for x in d["facts"])
        causes_li = "".join(
            f"<li><strong>[{escape(c['likelihood'])}]</strong> {escape(c['cause'])}<div class=\"sub\">依据：{escape(c['basis'])}</div></li>"
            for c in d["possible_causes"]
        )
        recs_li = "".join(f"<li>{escape(x)}</li>" for x in d["recommendations"])
        ver_li = "".join(f"<li>{escape(x)}</li>" for x in d["verification_steps"])
        paths_li = "".join(f"<li class=\"mono\">{escape(x)}</li>" for x in loc["affected_paths"]) or "<li>—</li>"
        cards.append(f"""<div class="card">
          <div class="cardHead"><span class="badge {p_cls}">{escape(d['priority_label'])}</span>
            <strong>{escape(d['id'])} · {escape(d['title'])}</strong>
            <span class="mono sub">规则: {escape(', '.join(d['rule_codes']))} · 合并命中 {d['dedup_merged_count']} 条</span></div>
          <div class="locBar">
            <span><b>板卡:</b> {escape(', '.join(loc['boards']) or '—')}</span>
            <span><b>接口:</b> {escape(', '.join(loc['ports']) or '—')}</span>
            <span><b>针脚:</b> {escape(', '.join(loc['endpoints']) or '—')}</span>
            <span><b>网络:</b> {escape(', '.join(loc['nets']) or '—')}</span>
            <span><b>线号:</b> {escape(', '.join(loc['wire_ids']) or '—')}</span>
          </div>
          <div class="grid2">
            <div><h3>已知事实与受影响路径</h3><ul>{facts_li}</ul><div class="sub">受影响路径：</div><ul>{paths_li}</ul></div>
            <div><h3>可能原因（{escape('已锁定主因' if d['single_cause_asserted'] else '非唯一原因，须排查')}）</h3>
              <p class="sub">{escape(d['uncertainty_note'])}</p><ul>{causes_li}</ul></div>
            <div><h3>整改建议</h3><ul>{recs_li}</ul></div>
            <div><h3>验证方法</h3><ul>{ver_li}</ul></div>
          </div>
        </div>""")
    body = "".join(cards) or '<div class="card" style="padding:18px">当前工程未检出故障或待核实项。</div>'
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EEMind P8.4 · 智能故障诊断报告</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6fa;color:#14283e;font:13.5px/1.6 'Segoe UI','Microsoft YaHei',sans-serif}}
main{{max-width:1180px;margin:auto;padding:24px 3% 40px}}
header{{background:#142d46;color:#fff;padding:18px 24px;border-radius:12px}}
h1{{margin:4px 0 0;font-size:21px}}h3{{font-size:13.5px;color:#142d46;margin:0 0 6px}}
.banner{{margin:14px 0;padding:12px 16px;border-radius:10px;border:1px solid #cbd5e1}}
.banner.ok{{background:#e6f7f2;border-color:#99e0cd;color:#065f46}}
.banner.warn{{background:#fff7e6;border-color:#f3d28e;color:#8a4f07}}
.banner.err{{background:#fff1f2;border-color:#f6b8c0;color:#9f1239}}
.card{{background:#fff;border:1px solid #d5e0ec;border-radius:10px;overflow:hidden;margin-bottom:14px}}
.cardHead{{padding:12px 16px;background:#f4f7fb;border-bottom:1px solid #e6edf5;display:flex;gap:10px;align-items:center;flex-wrap:wrap}}
.locBar{{padding:8px 16px;background:#fafcff;border-bottom:1px solid #e6edf5;display:flex;gap:14px;flex-wrap:wrap;font-size:12.5px}}
.grid2{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px;padding:14px 16px}}
ul{{margin:4px 0 8px;padding-left:18px}}li{{margin:3px 0}}
.mono{{font-family:Consolas,monospace}}.sub{{color:#5a6e84;font-size:12px}}
.badge{{display:inline-block;padding:2px 8px;border-radius:6px;font-size:11.5px;font-weight:700}}
.badge.err{{background:#ffe4e6;color:#9f1239}}.badge.warn{{background:#fff3d6;color:#8a4f07}}
</style>
<main>
<header><small>EEMind P8.4 / INTELLIGENT FAULT DIAGNOSIS</small><h1>智能故障诊断与证据追溯报告</h1></header>
<div class="banner {b_cls}"><strong>{escape(report['overall_label'])}</strong>
  <div>原始规则命中 {report['counts']['raw_hits']} 条 → 去重聚合为 {report['counts']['total']} 项诊断（减少重复 {report['counts']['dedup_saved']} 条）· 全部基于当前工程实时重算</div>
</div>
{body}
</main></html>"""


def export_diagnosis(folder, graph, spec=None, snapshots=None, *, extra_docs=None):
    """Export diagnosis.json, diagnosis.csv, and diagnosis.html with read-back verification."""
    report = diagnose(graph, spec, snapshots, extra_docs=extra_docs)

    csv_rows = [["诊断号", "优先级", "标题", "规则码", "板卡", "接口", "针脚", "网络", "线号", "单一原因断言", "已知事实", "可能原因", "整改建议", "验证方法"]]
    for d in report["diagnoses"]:
        loc = d["location"]
        csv_rows.append([
            d["id"], d["priority"], d["title"], ", ".join(d["rule_codes"]),
            ", ".join(loc["boards"]), ", ".join(loc["ports"]), ", ".join(loc["endpoints"]),
            ", ".join(loc["nets"]), ", ".join(loc["wire_ids"]),
            "是" if d["single_cause_asserted"] else "否（多因待排查）",
            " | ".join(d["facts"]),
            " | ".join(c["cause"] for c in d["possible_causes"]),
            " | ".join(d["recommendations"]),
            " | ".join(d["verification_steps"]),
        ])
    write_csv(folder / "diagnosis.csv", csv_rows)

    json_path = folder / "diagnosis.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(json_path.read_text(encoding="utf8")) != report:
        raise OSError("Diagnosis JSON readback verification failed")

    html = render_diagnosis_html(report)
    html_path = folder / "diagnosis.html"
    html_path.write_text(html, encoding="utf8")
    if html_path.read_text(encoding="utf8") != html:
        raise OSError("Diagnosis HTML readback verification failed")
    return report
