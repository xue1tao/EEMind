"""P8.1 intelligent interface recognition combining net names, component info, and wiring.

Recognizes UART, CAN, SPI, and I2C candidates per board instance, connector designator,
pin number, and local net, reporting evidence chains, inter-evidence conflicts, missing
lines, and declaration discrepancies. Candidates are strictly advisory and never
overwrite user declarations automatically.
"""
from collections import defaultdict
from html import escape
import json
import re

from .interfaces import identify as _legacy_identify
from .solution import write_csv

TARGET_PROTOCOLS = ("UART", "CAN", "SPI", "I2C")

REQUIRED_SIGNALS = {
    "UART": ("TX", "RX"),
    "CAN": ("H", "L"),
    "I2C": ("SDA", "SCL"),
    "SPI": ("SCK", "MOSI", "MISO", "CS"),
}

STATUS_LABELS = {
    "confirmed_match": "已匹配人工声明",
    "candidate": "候选（待人工确认）",
    "conflict": "存在冲突（禁止覆盖声明）",
    "incomplete": "接口缺线（待补全）",
    "ambiguous": "证据歧义（待人工核对）",
    "unknown": "未识别",
}

# Known false-positive / homonym net labels that must not be misclassified as bus lines.
_HOMONYM_RULES = (
    (re.compile(r"^(?:UART\d*_?)?(?:TX|RX)D?_?(?:LED|IND|PWR|EN|ENABLE|ACT|STAT|TEST)$"),
     "指示灯/使能/测试网络名，并非 UART 数据收发线"),
    (re.compile(r"^(?:CS|SS)_?(?:SENSE|SHUNT|AMP|ADC|MON|IMON|CURR|CURRENT|ISENSE|OUT|IN)$"),
     "电流采样（Current Sense）命名陷阱，并非 SPI 片选线"),
    (re.compile(r"^I_?SENSE(?:_\w+)?$"), "电流采样网络，并非串行总线信号"),
    (re.compile(r"^CAN\d*_?(?:TX|RX|TXD|RXD)$"),
     "CAN 控制器逻辑侧 TX/RX，并非差分总线 CAN_H / CAN_L"),
    (re.compile(r"^CAN\d*_?(?:EN|STB|STANDBY|SHDN|SILENT|MODE|RS|S|FAULT|ERR)$"),
     "CAN 收发器控制/状态引脚，并非差分总线 CAN_H / CAN_L"),
    (re.compile(r"^(?:I2C\d*_?)?(?:SDA|SCL)_?(?:EN|PG|PWR|TEST|LED|PU|INT)$"),
     "含使能/电源/测试后缀的同名异义网络，并非纯 I²C 信号线"),
    (re.compile(r"^(?:SWCLK|SWDIO|MCLK|PCLK|HCLK|SYSCLK|REFCLK|CLK_?OUT|CLK_?IN|EXT_?CLK|OSCIN|OSCOUT)$"),
     "调试或系统时钟信号，并非 SPI/I²C 总线时钟"),
    (re.compile(r"^(?:CTX|CRX|GNDSENSE|VCC_?EN|VDD_?EN|PWR_?EN)$"),
     "控制或采样同名异义标签"),
)

# Known component part-number / value keywords providing board-internal device evidence.
_COMPONENT_HINTS = (
    # CAN transceivers
    (re.compile(r"\b(?:TJA105\d\w*|TJA104\d\w*|SN65HVD23\d\w*|TCAN10\d\d\w*|MCP2551\w*|MCP256[12]\w*|ISO1042\w*|SIT105\d\w*)\b", re.I),
     "CAN", "CAN 收发器芯片"),
    # UART bridges / transceivers
    (re.compile(r"\b(?:CP210\d\w*|CH340\w*|CH343\w*|FT232\w*|PL2303\w*|MAX3232\w*|SP3232\w*)\b", re.I),
     "UART", "UART 桥接/电平转换芯片"),
    # I2C sensors / expanders / EEPROM / power monitors
    (re.compile(r"\b(?:BMP280\w*|BME280\w*|SHT3\d\w*|SHT4\d\w*|MPU6050\w*|ICM20\d\d\w*|INA219\w*|INA226\w*|TCA9548\w*|PCA9548\w*|PCF8574\w*|AT24C\d+\w*|ADS1115\w*|SSD1306\w*)\b", re.I),
     "I2C", "I²C 外设器件"),
    # SPI flash / controllers / motor drivers / ADC
    (re.compile(r"\b(?:W25Q\d+\w*|GD25Q\d+\w*|MCP2515\w*|DRV8301\w*|DRV8323\w*|MAX31855\w*|MAX31865\w*|ADXL345\w*|NRF24L01\w*|W5500\w*|BMI088\w*)\b", re.I),
     "SPI", "SPI 外设器件"),
)

# Non-bus component hints that contradict serial bus claims (homonym guard).
_NON_BUS_COMPONENTS = (
    (re.compile(r"\b(?:INA240\w*|INA199\w*|INA18[01]\w*|LM358\w*|OPA\d+\w*|SHUNT\w*)\b", re.I), "模拟/电流采样器件"),
    (re.compile(r"\b(?:LED\w*|WS2812\w*)\b", re.I), "指示灯/LED 器件"),
)

# Component pin name -> (protocol, signal) when component itself indicates a bus family.
_IC_PIN_SIGNALS = {
    "CAN": {
        "CANH": "H", "CAN_H": "H", "BUS_H": "H", "H": "H", "CANP": "H", "CAN+": "H",
        "CANL": "L", "CAN_L": "L", "BUS_L": "L", "L": "L", "CANN": "L", "CAN-": "L",
    },
    "UART": {
        "TX": "TX", "TXD": "TX", "UTX": "TX", "T1OUT": "TX", "T2OUT": "TX",
        "RX": "RX", "RXD": "RX", "URX": "RX", "R1IN": "RX", "R2IN": "RX",
        "CTS": "CTS", "NCTS": "CTS", "RTS": "RTS", "NRTS": "RTS",
    },
    "I2C": {
        "SDA": "SDA", "SDI/SDA": "SDA", "DATA": "SDA",
        "SCL": "SCL", "SCK/SCL": "SCL", "SCLK": "SCL", "CLK": "SCL",
    },
    "SPI": {
        "MOSI": "MOSI", "COPI": "MOSI", "SDI": "MOSI", "DI": "MOSI", "SI": "MOSI", "DIN": "MOSI",
        "MISO": "MISO", "CIPO": "MISO", "SDO": "MISO", "DO": "MISO", "SO": "MISO", "DOUT": "MISO",
        "SCK": "SCK", "SCLK": "SCK", "CLK": "SCK",
        "CS": "CS", "NCS": "CS", "CSN": "CS", "CS#": "CS", "/CS": "CS", "SS": "CS", "NSS": "CS",
    },
}


def _clean_token(label):
    if not label or not isinstance(label, str):
        return ""
    return re.sub(r"[\s\-]+", "_", label.strip().upper()).strip("_")


def check_homonym(label):
    """Return explanation if label matches a known homonym / false-positive trap, else None."""
    norm = _clean_token(label)
    if not norm:
        return None
    for pat, reason in _HOMONYM_RULES:
        if pat.fullmatch(norm):
            return reason
    return None


def parse_signal_label(label, *, allow_weak_alias=False):
    """Parse a net or pin label into a structured signal hint or None.

    Returns dict(protocol, bus_index, signal, strength, alias_note) or None.
    strength is 'strong' (explicit protocol/unambiguous token) or 'weak' (needs context).
    """
    if not label or not isinstance(label, str):
        return None
    raw = label.strip()
    if check_homonym(raw):
        return None
    norm = _clean_token(raw)
    if not norm or norm.isdigit():
        return None

    # Check POWER / GPIO first via legacy matcher to avoid confusing power/GPIO nets.
    legacy = _legacy_identify(raw)
    if legacy and legacy[0] in ("POWER", "GPIO"):
        return {
            "protocol": legacy[0], "bus_index": legacy[1], "signal": legacy[2],
            "strength": "strong", "alias_note": None,
        }

    # 1. Explicit CAN differential labels (CAN_H, CAN1H, CAN1_P, CAN_PLUS, CAN_L, CAN1L, CAN_N, CAN_MINUS)
    m = re.fullmatch(r"CAN_?(\d*)_?(H|L|HI|LO|HIGH|LOW|P|N|PLUS|MINUS)", norm)
    if m:
        idx, suf = m.groups()
        sig = "H" if suf in ("H", "HI", "HIGH", "P", "PLUS") else "L"
        note = None if suf in ("H", "L") else f"CAN 别名 {suf} → CAN_{sig}"
        return {"protocol": "CAN", "bus_index": idx, "signal": sig, "strength": "strong", "alias_note": note}

    # 2. Explicit I2C / TWI labels
    m = re.fullmatch(r"(?:(?:I2C|IIC|TWI)_?(\d*)_?)?(SDA|SCL)", norm)
    if m:
        idx, sig = m.groups()
        note = "TWI/IIC 别名" if norm.startswith(("TWI", "IIC")) else None
        return {"protocol": "I2C", "bus_index": idx or "", "signal": sig, "strength": "strong", "alias_note": note}
    m = re.fullmatch(r"(?:I2C|IIC|TWI)_?(\d*)_?(DATA|CLK|CLOCK)", norm)
    if m:
        idx, suf = m.groups()
        sig = "SDA" if suf == "DATA" else "SCL"
        return {"protocol": "I2C", "bus_index": idx or "", "signal": sig,
                "strength": "strong", "alias_note": f"I2C 别名 {suf} → {sig}"}

    # 3. Explicit SPI labels (including COPI/CIPO/SCLK/NSS/CSN/nCS/CS0)
    m = re.fullmatch(r"(?:SPI_?(\d*)_?)?(MOSI|MISO|COPI|CIPO|SCK|SCLK)", norm)
    if m:
        idx, suf = m.groups()
        alias_map = {"COPI": "MOSI", "CIPO": "MISO", "SCLK": "SCK"}
        sig = alias_map.get(suf, suf)
        note = f"SPI 别名 {suf} → {sig}" if suf in alias_map else None
        return {"protocol": "SPI", "bus_index": idx or "", "signal": sig, "strength": "strong", "alias_note": note}
    m = re.fullmatch(r"SPI_?(\d*)_?(CS|NCS|CSN|CS_?N|SS|NSS|SS_?N|SDO|SDI|CLK|CE)\d*", norm)
    if m:
        idx, suf = m.groups()
        suf_clean = suf.replace("_", "")
        if suf_clean == "SDO":
            sig = "MOSI"
        elif suf_clean == "SDI":
            sig = "MISO"
        elif suf_clean == "CLK":
            sig = "SCK"
        else:
            sig = "CS"
        note = f"SPI 别名 {suf} → {sig}" if suf != sig else None
        return {"protocol": "SPI", "bus_index": idx or "", "signal": sig, "strength": "strong", "alias_note": note}
    if norm in ("NSS", "CSN", "NCS", "CS_N", "SS_N"):
        return {"protocol": "SPI", "bus_index": "", "signal": "CS",
                "strength": "strong", "alias_note": f"SPI 别名 {norm} → CS"}

    # 4. Explicit UART / USART / SER / DBG / TTL labels
    m = re.fullmatch(r"(?:(?:USART|UART|SER|SERIAL|DBG|DEBUG|TTL|COM)_?(\d*)_?)?(TX|TXD|UTX|RX|RXD|URX|CTS|NCTS|RTS|NRTS)", norm)
    if m:
        idx, suf = m.groups()
        amap = {"TXD": "TX", "UTX": "TX", "RXD": "RX", "URX": "RX", "NCTS": "CTS", "NRTS": "RTS"}
        sig = amap.get(suf, suf)
        note = f"UART 别名 {suf} → {sig}" if suf in amap else None
        return {"protocol": "UART", "bus_index": idx or "", "signal": sig, "strength": "strong", "alias_note": note}

    # 5. Weak aliases (bare CS / SS / CLK / SDO / SDI / DOUT / DIN): only accepted with context
    if allow_weak_alias:
        if re.fullmatch(r"(?:CS|SS)\d*", norm):
            return {"protocol": "SPI", "bus_index": "", "signal": "CS",
                    "strength": "weak", "alias_note": f"弱别名 {norm}（需结合同端口或器件上下文确认）"}
        if norm in ("SDO", "SDI"):
            sig = "MOSI" if norm == "SDO" else "MISO"
            return {"protocol": "SPI", "bus_index": "", "signal": sig,
                    "strength": "weak", "alias_note": f"弱别名 {norm} → {sig}（需结合上下文确认）"}
        if norm == "CLK":
            return {"protocol": "AMBIGUOUS_CLK", "bus_index": "", "signal": "CLK",
                    "strength": "weak", "alias_note": "通用时钟名称 CLK，可能属于 SPI/I²C 或普通时钟"}
    return None


def _peer_expected_signal(protocol, peer_signal):
    """Map peer signal to expected local signal across a point-to-point harness wire."""
    if protocol == "UART":
        return {"TX": "RX", "RX": "TX", "CTS": "RTS", "RTS": "CTS"}.get(peer_signal)
    if protocol in ("CAN", "I2C", "SPI"):
        return peer_signal
    return None


def _collect_board_components(graph, snapshots):
    """Index board-internal non-connector components attached to each (board_id, local_net)."""
    if not snapshots:
        return {}
    selected_by_board = {b["id"]: set(b["selected"]) for b in graph["boards"]}
    project_by_board = {b["id"]: b["project"] for b in graph["boards"]}
    by_net = defaultdict(list)

    for board_id, proj_name in project_by_board.items():
        snap = snapshots.get(proj_name)
        if not isinstance(snap, dict):
            continue
        netlist = snap.get("netlist")
        if not isinstance(netlist, dict):
            continue
        components = netlist.get("components")
        if not isinstance(components, dict):
            continue
        selected_refs = selected_by_board.get(board_id, set())
        for comp in components.values():
            if not isinstance(comp, dict):
                continue
            props = comp.get("props") or {}
            ref = props.get("Designator") or ""
            if not ref or ref in selected_refs:
                continue
            part_text = " ".join(
                str(props.get(k) or "")
                for k in ("Manufacturer Part", "Value", "Name", "Supplier Part", "FootprintName", "Description")
            ).strip()
            part_label = (
                props.get("Manufacturer Part")
                or props.get("Value")
                or props.get("Name")
                or props.get("Supplier Part")
                or ref
            )
            pin_map = comp.get("pinInfoMap") or {}
            for pin in pin_map.values():
                if not isinstance(pin, dict):
                    continue
                net = pin.get("net")
                if not net or not isinstance(net, str) or not net.strip():
                    continue
                by_net[(board_id, net)].append({
                    "ref": ref,
                    "part": str(part_label),
                    "part_text": part_text,
                    "pin_number": str(pin.get("number") or ""),
                    "pin_name": str(pin.get("name") or ""),
                })
    return by_net


def _component_evidence_for_pin(board_id, local_net, attached_comps):
    """Extract protocol/signal evidence and homonym warnings from board-internal components on the same net."""
    ev = []
    non_bus_warnings = []
    for comp in attached_comps:
        text = comp["part_text"]
        pin_name = comp["pin_name"]
        ref = comp["ref"]
        part = comp["part"]

        # Check non-bus components (op-amp, current-sense, LED) first
        for pat, desc in _NON_BUS_COMPONENTS:
            if pat.search(text) or re.fullmatch(r"LED\d*|D\d+", ref, re.I):
                if pat.search(text) or re.fullmatch(r"LED\d*", ref, re.I):
                    non_bus_warnings.append({
                        "source": "component_info",
                        "label": f"{board_id}/{ref}.{comp['pin_number']} ({part}, pin={pin_name})",
                        "detail": f"同网络 {local_net} 连接至 {desc}（{ref}: {part}），存在同名异义风险",
                    })
                    break

        # 1. Known IC family + pin name mapping
        matched_family = None
        for pat, proto, desc in _COMPONENT_HINTS:
            if pat.search(text):
                matched_family = (proto, desc)
                break
        if matched_family:
            proto, desc = matched_family
            pin_norm = _clean_token(pin_name)
            # Also try exact raw upper for pins like CAN+, /CS, CS#
            pin_raw_up = pin_name.strip().upper()
            sig = _IC_PIN_SIGNALS[proto].get(pin_raw_up) or _IC_PIN_SIGNALS[proto].get(pin_norm)
            if sig:
                ev.append({
                    "source": "component_info",
                    "protocol": proto,
                    "bus_index": "",
                    "signal": sig,
                    "strength": "strong",
                    "label": f"{ref}.{comp['pin_number']} ({part} · {pin_name})",
                    "detail": f"板内网络 {local_net} 接至 {desc} {ref}({part}) 引脚 {pin_name} → {proto} {sig}",
                })
                continue

        # 2. Direct pin-name parsing on attached MCU / IC (e.g. PA9/USART1_TX, PB6_I2C1_SCL)
        tokens = [t for t in re.split(r"[/|,;\s]+", pin_name) if t]
        for tok in tokens:
            parsed = parse_signal_label(tok, allow_weak_alias=False)
            if parsed and parsed["protocol"] in TARGET_PROTOCOLS:
                ev.append({
                    "source": "component_info",
                    "protocol": parsed["protocol"],
                    "bus_index": parsed["bus_index"],
                    "signal": parsed["signal"],
                    "strength": "strong",
                    "label": f"{ref}.{comp['pin_number']} ({part} · {pin_name})",
                    "detail": f"板内器件 {ref}({part}) 引脚功能 {tok} 指向 {parsed['protocol']} {parsed['signal']}",
                })
                break
    return ev, non_bus_warnings


def recognize_interfaces(graph, snapshots=None):
    """Run P8.1 multi-source interface recognition on an assembled topology graph.

    Never modifies `graph` or user `declarations`.
    """
    pins = graph["pins"]
    pin_by_ep = {(p["board"], p["ref"], p["number"]): p for p in pins}
    attached_by_net = _collect_board_components(graph, snapshots)

    # Wire adjacency (ep -> list of peer endpoints)
    peers_of = defaultdict(list)
    wire_id_of = {}
    for idx, (a, b) in enumerate(graph.get("wires", []), 1):
        wid = f"W{idx:02d}"
        ta, tb = tuple(a), tuple(b)
        peers_of[ta].append((tb, wid))
        peers_of[tb].append((ta, wid))
        wire_id_of[(ta, tb)] = wid
        wire_id_of[(tb, ta)] = wid

    # Pass 1: Collect net_name, pin_name, and component_info evidence per pin
    base_records = {}
    for p in pins:
        ep = (p["board"], p["ref"], p["number"])
        evidence = []
        homonyms = []

        # Net name
        net = p.get("net")
        if net:
            h_reason = check_homonym(net)
            if h_reason:
                homonyms.append({"source": "net_name", "label": net, "detail": h_reason})
            else:
                parsed = parse_signal_label(net, allow_weak_alias=True)
                if parsed:
                    evidence.append({
                        "source": "net_name",
                        "protocol": parsed["protocol"],
                        "bus_index": parsed["bus_index"],
                        "signal": parsed["signal"],
                        "strength": parsed["strength"],
                        "label": net,
                        "detail": f"网络名 {net} → {parsed['protocol']} {parsed['signal']}"
                                  + (f"（{parsed['alias_note']}）" if parsed["alias_note"] else ""),
                    })

        # Connector pin name (when distinct from mere pin number)
        pname = p.get("name")
        if pname and pname != p.get("number"):
            h_reason = check_homonym(pname)
            if h_reason:
                homonyms.append({"source": "pin_name", "label": pname, "detail": h_reason})
            else:
                parsed = parse_signal_label(pname, allow_weak_alias=True)
                if parsed:
                    evidence.append({
                        "source": "pin_name",
                        "protocol": parsed["protocol"],
                        "bus_index": parsed["bus_index"],
                        "signal": parsed["signal"],
                        "strength": parsed["strength"],
                        "label": pname,
                        "detail": f"连接器针脚名 {pname} → {parsed['protocol']} {parsed['signal']}"
                                  + (f"（{parsed['alias_note']}）" if parsed["alias_note"] else ""),
                    })

        # Board-internal component evidence
        if net:
            comp_ev, non_bus = _component_evidence_for_pin(
                p["board"], net, attached_by_net.get((p["board"], net), [])
            )
            evidence.extend(comp_ev)
            homonyms.extend(non_bus)

        base_records[ep] = {"pin": p, "evidence": evidence, "homonyms": homonyms}

    # Index strong protocols present on each connector port (for sibling context)
    port_strong_protos = defaultdict(set)
    for ep, rec in base_records.items():
        for e in rec["evidence"]:
            if e["strength"] == "strong" and e["protocol"] in TARGET_PROTOCOLS:
                port_strong_protos[(ep[0], ep[1])].add(e["protocol"])

    # Pass 2: Add wiring_peer & sibling_pin context evidence
    for ep, rec in base_records.items():
        # Sibling context for weak labels (like bare CS or CLK)
        sib_protos = port_strong_protos.get((ep[0], ep[1]), set())
        for e in list(rec["evidence"]):
            if e["strength"] == "weak" and e["protocol"] == "AMBIGUOUS_CLK":
                if sib_protos == {"SPI"}:
                    rec["evidence"].append({
                        "source": "sibling_pin",
                        "protocol": "SPI",
                        "bus_index": "",
                        "signal": "SCK",
                        "strength": "weak",
                        "label": f"{ep[0]}/{ep[1]} 同端口 SPI 信号",
                        "detail": "同连接器存在 SPI 强证据，弱名称 CLK 候选为 SPI SCK（仍须人工确认）",
                    })
                elif sib_protos == {"I2C"}:
                    rec["evidence"].append({
                        "source": "sibling_pin",
                        "protocol": "I2C",
                        "bus_index": "",
                        "signal": "SCL",
                        "strength": "weak",
                        "label": f"{ep[0]}/{ep[1]} 同端口 I²C 信号",
                        "detail": "同连接器存在 I²C 强证据，弱名称 CLK 候选为 I²C SCL（仍须人工确认）",
                    })
            elif e["strength"] == "weak" and e["protocol"] == "SPI" and "SPI" in sib_protos:
                rec["evidence"].append({
                    "source": "sibling_pin",
                    "protocol": "SPI",
                    "bus_index": "",
                    "signal": e["signal"],
                    "strength": "contextual",
                    "label": f"{ep[0]}/{ep[1]} 同端口 SPI 信号",
                    "detail": f"同连接器存在 SPI 信号，支撑弱别名 {e['label']} 作为 SPI {e['signal']}",
                })

        # Wiring peer evidence (never mutate peer's own base_records)
        for peer_ep, wid in peers_of.get(ep, []):
            peer_pin = pin_by_ep.get(peer_ep)
            if not peer_pin:
                continue
            peer_decl = peer_pin.get("declaration")
            peer_label = "/".join(peer_ep)
            # Peer explicit valid declaration is strong wiring evidence
            if peer_decl and peer_decl.get("status") == "declared" and peer_decl["protocol"] in TARGET_PROTOCOLS:
                exp_sig = _peer_expected_signal(peer_decl["protocol"], peer_decl["signal"])
                if exp_sig:
                    rec["evidence"].append({
                        "source": "wiring_peer",
                        "protocol": peer_decl["protocol"],
                        "bus_index": "",
                        "signal": exp_sig,
                        "strength": "contextual",
                        "label": f"{wid} 对端 {peer_label} ({peer_decl['protocol']} {peer_decl['signal']})",
                        "detail": f"导线 {wid} 连接至对端已声明 {peer_label} ({peer_decl['protocol']} {peer_decl['signal']})，预期本端为 {peer_decl['protocol']} {exp_sig}",
                    })
                continue
            # Otherwise inspect peer's unambiguous strong evidence
            peer_strong = [
                pe for pe in base_records[peer_ep]["evidence"]
                if pe["strength"] == "strong" and pe["protocol"] in TARGET_PROTOCOLS
            ]
            peer_roles = {(pe["protocol"], pe["signal"]) for pe in peer_strong}
            if len(peer_roles) == 1:
                p_proto, p_sig = next(iter(peer_roles))
                exp_sig = _peer_expected_signal(p_proto, p_sig)
                if exp_sig:
                    peer_idx = next((pe["bus_index"] for pe in peer_strong if pe["bus_index"]), "")
                    rec["evidence"].append({
                        "source": "wiring_peer",
                        "protocol": p_proto,
                        "bus_index": peer_idx,
                        "signal": exp_sig,
                        "strength": "weak",
                        "label": f"{wid} 对端 {peer_label} ({peer_pin.get('net') or peer_pin.get('name')})",
                        "detail": f"导线 {wid} 对端 {peer_label} 指向 {p_proto} {p_sig}，推断本端候选为 {p_proto} {exp_sig}",
                    })

    # Pass 3: Resolve each pin's candidate, conflicts, and declaration preservation status
    pin_results = []
    bus_members = defaultdict(list)

    for p in pins:
        ep = (p["board"], p["ref"], p["number"])
        rec = base_records[ep]
        all_ev = rec["evidence"]
        homonyms = rec["homonyms"]
        decl = p.get("declaration")

        # Separate local evidence (net/pin/component) vs wiring/sibling evidence
        target_ev = [e for e in all_ev if e["protocol"] in TARGET_PROTOCOLS]
        non_target_ev = [e for e in all_ev if e["protocol"] in ("POWER", "GPIO")]
        ambig_clk = [e for e in all_ev if e["protocol"] == "AMBIGUOUS_CLK"]
        local_target = [e for e in target_ev if e["source"] in ("net_name", "pin_name", "component_info")]
        local_strong = [e for e in local_target if e["strength"] == "strong"]
        wiring_ev = [e for e in target_ev if e["source"] == "wiring_peer"]
        sibling_ev = [e for e in target_ev if e["source"] == "sibling_pin"]

        conflicts = []
        notes = [h["detail"] for h in homonyms]
        cand_proto = None
        cand_signal = None
        cand_bus = None
        status = "unknown"

        # Check homonym component contradiction against local target signals
        non_bus_comp_hits = [h for h in homonyms if h["source"] == "component_info"]

        if non_target_ev and target_ev:
            # e.g. net says VCC_3V3 but component/wiring says UART
            conflicts.append({
                "code": "REC-01",
                "reason": "电源/GPIO 证据与串行接口候选证据矛盾，禁止自动归类",
            })
            status = "conflict"
        elif non_target_ev and not target_ev:
            # Pure power or GPIO pin (keep out of serial interface candidates)
            status = "unknown"
        elif local_target or wiring_ev or sibling_ev:
            # Determine local roles
            local_roles = {(e["protocol"], e["signal"]) for e in local_target}
            local_indices = {e["bus_index"] for e in local_target if e["bus_index"]}
            all_roles = {(e["protocol"], e["signal"]) for e in target_ev}

            if len(local_roles) > 1 or len(local_indices) > 1:
                conflicts.append({
                    "code": "REC-02",
                    "reason": "本端网络名、针脚名或板内器件证据指向不同协议/角色/总线编号："
                              + " vs ".join(sorted(f"{pr} {sg}" for pr, sg in local_roles)),
                })
                status = "conflict"
            elif non_bus_comp_hits:
                conflicts.append({
                    "code": "REC-03",
                    "reason": "网络名看似总线信号，但板内器件属于非总线元件（同名异义冲突）："
                              + "；".join(h["detail"] for h in non_bus_comp_hits),
                })
                status = "conflict"
            elif local_strong:
                cand_proto, cand_signal = next(iter(local_roles))
                bus_idx = next(iter(local_indices), "")
                cand_bus = cand_proto + bus_idx
                # Check if wiring peer contradicts local strong evidence!
                wiring_roles = {(e["protocol"], e["signal"]) for e in wiring_ev}
                if wiring_roles and (cand_proto, cand_signal) not in wiring_roles:
                    conflicts.append({
                        "code": "REC-04",
                        "reason": f"本端识别为 {cand_proto} {cand_signal}，但跨板导线对端预期为 "
                                  + " / ".join(sorted(f"{pr} {sg}" for pr, sg in wiring_roles))
                                  + "（可能存在接反或跨接口误接）",
                    })
                    status = "conflict"
                else:
                    status = "candidate"
            elif local_target and not local_strong:
                # Weak local alias (e.g. bare CS / SDO / SDI)
                if sibling_ev or wiring_ev:
                    if len(all_roles) > 1:
                        conflicts.append({
                            "code": "REC-02",
                            "reason": "弱别名与同端口/对端接线证据存在冲突："
                                      + " vs ".join(sorted(f"{pr} {sg}" for pr, sg in all_roles)),
                        })
                        status = "conflict"
                    else:
                        cand_proto, cand_signal = next(iter(all_roles))
                        cand_bus = cand_proto
                        status = "candidate"
                else:
                    status = "ambiguous"
                    notes.append("仅有弱别名（无总线前缀、无同端口或器件上下文支撑），保留待确认")
            elif ambig_clk and not sibling_ev and not wiring_ev:
                status = "ambiguous"
                notes.append("仅有通用时钟名 CLK，缺少总线协议上下文，无法区分 SPI/I²C/普通时钟")
            elif wiring_ev or sibling_ev:
                # Inferred solely from peer wiring or sibling pin (e.g. generic net name N001)
                if len(all_roles) > 1:
                    conflicts.append({
                        "code": "REC-04",
                        "reason": "多条上下文证据指向不同接口："
                                  + " vs ".join(sorted(f"{pr} {sg}" for pr, sg in all_roles)),
                    })
                    status = "conflict"
                else:
                    cand_proto, cand_signal = next(iter(all_roles))
                    idx = next((e["bus_index"] for e in target_ev if e["bus_index"]), "")
                    cand_bus = cand_proto + idx
                    status = "candidate"
                    notes.append("仅由接线对端或同端口上下文推断，本端网络名未显式标注，须人工核对")
        elif ambig_clk:
            status = "ambiguous"
            notes.append("仅有通用时钟名 CLK，缺少协议上下文")

        # Never auto-overwrite user declaration; compare and preserve it strictly!
        decl_relation = "no_declaration"
        preserved_decl = None
        if decl:
            preserved_decl = {
                "status": decl["status"],
                "protocol": decl["protocol"],
                "signal": decl["signal"],
                "net": decl["net"],
                "source": decl["source"],
            }
            if decl["status"] != "declared":
                decl_relation = f"declaration_{decl['status']}"
                if cand_proto:
                    conflicts.append({
                        "code": "REC-05",
                        "reason": f"既有声明处于 {decl['status']} 状态（{decl['protocol']} {decl['signal']}），候选 {cand_proto} {cand_signal} 不会自动覆盖，请人工复核",
                    })
                    status = "conflict"
            elif cand_proto:
                if decl["protocol"] == cand_proto and decl["signal"] == cand_signal:
                    decl_relation = "matches_declaration"
                    if status == "candidate":
                        status = "confirmed_match"
                else:
                    decl_relation = "conflicts_with_declaration"
                    conflicts.append({
                        "code": "REC-05",
                        "reason": f"识别候选 ({cand_proto} {cand_signal}) 与人工声明 ({decl['protocol']} {decl['signal']}) 冲突；已保留人工声明，未自动覆盖",
                    })
                    status = "conflict"
            else:
                decl_relation = "user_declared_only"
                # If user declared a target protocol (e.g. net renamed arbitrarily), keep user declaration intact
                if decl["protocol"] in TARGET_PROTOCOLS:
                    notes.append("人工已声明该接口角色；识别模块未发现同名线索，保留人工声明不变")

        record = {
            "board": p["board"],
            "ref": p["ref"],
            "pin": p["number"],
            "endpoint": list(ep),
            "pin_name": p["name"],
            "net": p["net"],
            "candidate": (
                {"protocol": cand_proto, "bus": cand_bus, "signal": cand_signal}
                if cand_proto else None
            ),
            "status": status,
            "status_label": STATUS_LABELS[status],
            "evidence": all_ev,
            "conflicts": conflicts,
            "homonym_notes": notes,
            "user_declaration": preserved_decl,
            "declaration_relation": decl_relation,
            "auto_overwritten": False,
            "wires": [wid for _, wid in peers_of.get(ep, [])],
        }
        pin_results.append(record)

        if cand_proto in TARGET_PROTOCOLS:
            bus_members[(p["board"], p["ref"], cand_bus)].append(record)

    # Pass 4: Group candidates per (board, ref, bus) and detect missing / duplicate lines
    interfaces = []
    for (board, ref, bus), members in sorted(bus_members.items()):
        proto = members[0]["candidate"]["protocol"]
        signals = [m["candidate"]["signal"] for m in members]
        required = REQUIRED_SIGNALS[proto]
        missing = [s for s in required if s not in signals]
        duplicates = sorted({s for s in signals if signals.count(s) > 1})
        has_conflict = any(m["conflicts"] for m in members) or bool(duplicates)

        bus_conflicts = []
        for dup in duplicates:
            bus_conflicts.append({
                "code": "REC-06",
                "reason": f"{board}/{ref} {bus} 存在重复信号 {dup}（针脚 "
                          + ", ".join(m["pin"] for m in members if m["candidate"]["signal"] == dup) + "）",
            })
        for m in members:
            for c in m["conflicts"]:
                bus_conflicts.append({"code": c["code"], "pin": m["pin"], "reason": f"针 {m['pin']}: {c['reason']}"})

        if has_conflict:
            bus_status = "conflict"
        elif missing:
            bus_status = "incomplete"
        elif all(m["status"] == "confirmed_match" for m in members):
            bus_status = "confirmed_match"
        else:
            bus_status = "candidate"

        interfaces.append({
            "board": board,
            "ref": ref,
            "port": f"{board}/{ref}",
            "bus": bus,
            "protocol": proto,
            "status": bus_status,
            "status_label": STATUS_LABELS[bus_status],
            "members": [
                {
                    "pin": m["pin"],
                    "net": m["net"],
                    "signal": m["candidate"]["signal"],
                    "status": m["status"],
                    "declaration_relation": m["declaration_relation"],
                    "evidence_sources": sorted({e["source"] for e in m["evidence"]}),
                }
                for m in members
            ],
            "missing": missing,
            "duplicates": duplicates,
            "conflicts": bus_conflicts,
            "needs_confirmation": bus_status != "confirmed_match",
        })

    # Summary counters
    conflict_pins = [r for r in pin_results if r["status"] == "conflict"]
    ambiguous_pins = [r for r in pin_results if r["status"] == "ambiguous"]
    candidate_pins = [r for r in pin_results if r["status"] == "candidate"]
    confirmed_pins = [r for r in pin_results if r["status"] == "confirmed_match"]
    incomplete_buses = [b for b in interfaces if b["missing"]]
    conflict_buses = [b for b in interfaces if b["status"] == "conflict"]
    protocol_counts = {
        proto: sum(1 for b in interfaces if b["protocol"] == proto)
        for proto in TARGET_PROTOCOLS
    }

    overall_status = (
        "conflict" if (conflict_pins or conflict_buses)
        else "incomplete" if (incomplete_buses or ambiguous_pins or candidate_pins or not interfaces)
        else "confirmed_match"
    )

    return {
        "schema": "p8.1-recognition-v1",
        "overall_status": overall_status,
        "overall_label": STATUS_LABELS[overall_status],
        "advisory_notice": "接口识别候选仅供人工核对，永不自动覆盖已有端子声明。",
        "counts": {
            "total_pins": len(pin_results),
            "interfaces": len(interfaces),
            "by_protocol": protocol_counts,
            "confirmed_pins": len(confirmed_pins),
            "candidate_pins": len(candidate_pins),
            "conflict_pins": len(conflict_pins),
            "ambiguous_pins": len(ambiguous_pins),
            "incomplete_interfaces": len(incomplete_buses),
            "preserved_declarations": sum(1 for r in pin_results if r["user_declaration"] is not None),
        },
        "interfaces": interfaces,
        "pins": pin_results,
    }


def render_recognition_html(report):
    st = report["overall_status"]
    b_cls = "ok" if st == "confirmed_match" else "err" if st == "conflict" else "warn"

    def fmt_members(members):
        parts = [f"P{m['pin']}:{m['signal']}({m['net'] or '—'})" for m in members]
        return ", ".join(parts)

    def fmt_cand(cand):
        return f"{cand['bus']} {cand['signal']}" if cand else "—"

    def fmt_decl(rec):
        decl = rec["user_declaration"]
        return f"{decl['protocol']} {decl['signal']} ({rec['declaration_relation']})" if decl else "无声明"

    iface_rows = "".join(
        f"<tr><td class=\"mono\"><strong>{escape(b['port'])}</strong></td>"
        f"<td class=\"mono\">{escape(b['bus'])} ({escape(b['protocol'])})</td>"
        f"<td><span class=\"badge {b['status']}\">{escape(b['status_label'])}</span></td>"
        f"<td class=\"mono\">{escape(fmt_members(b['members']))}</td>"
        f"<td>{escape(', '.join(b['missing']) if b['missing'] else '完整')}</td>"
        f"<td>{escape('；'.join(c['reason'] for c in b['conflicts']) if b['conflicts'] else '无')}</td></tr>"
        for b in report["interfaces"]
    ) or '<tr><td colspan="6">未识别到 UART / CAN / SPI / I²C 候选接口</td></tr>'

    pin_rows = "".join(
        f"<tr><td class=\"mono\">{escape('/'.join(r['endpoint']))}</td>"
        f"<td class=\"mono\">{escape(r['net'] or '—')}</td>"
        f"<td class=\"mono\">{escape(fmt_cand(r['candidate']))}</td>"
        f"<td><span class=\"badge {r['status']}\">{escape(r['status_label'])}</span></td>"
        f"<td>{escape('；'.join(e['detail'] for e in r['evidence']) or '—')}</td>"
        f"<td>{escape('；'.join(c['reason'] for c in r['conflicts']) or '；'.join(r['homonym_notes']) or '—')}</td>"
        f"<td>{escape(fmt_decl(r))}</td></tr>"
        for r in report["pins"]
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EEMind P8.1 · 智能接口识别报告</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6fa;color:#14283e;font:13.5px/1.6 'Segoe UI','Microsoft YaHei',sans-serif}}
main{{max-width:1180px;margin:auto;padding:24px 3% 40px}}
header{{background:#142d46;color:#fff;padding:18px 24px;border-radius:12px}}
h1{{margin:4px 0 0;font-size:21px}}h2{{font-size:16px;color:#142d46;margin:20px 0 8px}}
.banner{{margin:14px 0;padding:12px 16px;border-radius:10px;border:1px solid #cbd5e1}}
.banner.ok{{background:#e6f7f2;border-color:#99e0cd;color:#065f46}}
.banner.warn{{background:#fff7e6;border-color:#f3d28e;color:#8a4f07}}
.banner.err{{background:#fff1f2;border-color:#f6b8c0;color:#9f1239}}
.card{{background:#fff;border:1px solid #d5e0ec;border-radius:10px;overflow:auto;margin-bottom:14px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}th,td{{padding:8px 10px;border-bottom:1px solid #e6edf5;text-align:left;vertical-align:top}}
th{{background:#f4f7fb;color:#334e68;white-space:nowrap}}.mono{{font-family:Consolas,monospace}}
.badge{{display:inline-block;padding:2px 8px;border-radius:6px;font-size:11.5px;font-weight:700;white-space:nowrap}}
.badge.confirmed_match{{background:#e6f7f2;color:#066d5c}}
.badge.candidate,.badge.incomplete,.badge.ambiguous,.badge.unknown{{background:#fff3d6;color:#8a4f07}}
.badge.conflict{{background:#ffe4e6;color:#9f1239}}
</style>
<main>
<header><small>EEMind P8.1 / INTERFACE RECOGNITION</small><h1>智能接口识别报告（UART / CAN / SPI / I²C）</h1></header>
<div class="banner {b_cls}"><strong>{escape(report['overall_label'])}</strong>
  <div>识别接口组 {report['counts']['interfaces']} 个（UART {report['counts']['by_protocol']['UART']} · CAN {report['counts']['by_protocol']['CAN']} · SPI {report['counts']['by_protocol']['SPI']} · I²C {report['counts']['by_protocol']['I2C']}）· 冲突针脚 {report['counts']['conflict_pins']} · 待确认候选 {report['counts']['candidate_pins']} · 缺线接口 {report['counts']['incomplete_interfaces']} · 已保护人工声明 {report['counts']['preserved_declarations']} 条</div>
  <div>{escape(report['advisory_notice'])}</div>
</div>
<h2>1. 按板卡与连接器分组的候选接口</h2>
<div class="card"><table><thead><tr><th>板卡/连接器</th><th>候选总线</th><th>状态</th><th>针脚成员</th><th>缺失项</th><th>冲突说明</th></tr></thead><tbody>{iface_rows}</tbody></table></div>
<h2>2. 逐针识别依据与人工声明对照</h2>
<div class="card"><table><thead><tr><th>板/位号/针</th><th>网络名</th><th>候选角色</th><th>状态</th><th>综合依据</th><th>冲突或歧义提示</th><th>人工声明（不自动覆盖）</th></tr></thead><tbody>{pin_rows}</tbody></table></div>
</main></html>"""


def export_recognition(folder, graph, snapshots=None):
    """Export recognition.json, recognition.csv, and recognition.html with read-back check."""
    report = recognize_interfaces(graph, snapshots)

    csv_rows = [["板卡", "连接器", "针号", "网络名", "候选总线", "候选信号", "识别状态", "证据来源", "冲突与提示", "人工声明", "声明关系"]]
    for r in report["pins"]:
        cand = r["candidate"] or {}
        decl = r["user_declaration"]
        csv_rows.append([
            r["board"], r["ref"], r["pin"], r["net"] or "",
            cand.get("bus", ""), cand.get("signal", ""),
            r["status_label"],
            " | ".join(e["detail"] for e in r["evidence"]),
            " | ".join([c["reason"] for c in r["conflicts"]] + r["homonym_notes"]),
            f"{decl['protocol']} {decl['signal']}" if decl else "",
            r["declaration_relation"],
        ])
    write_csv(folder / "recognition.csv", csv_rows)

    json_path = folder / "recognition.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(json_path.read_text(encoding="utf8")) != report:
        raise OSError("Recognition JSON readback verification failed")

    html = render_recognition_html(report)
    html_path = folder / "recognition.html"
    html_path.write_text(html, encoding="utf8")
    if html_path.read_text(encoding="utf8") != html:
        raise OSError("Recognition HTML readback verification failed")
    return report
