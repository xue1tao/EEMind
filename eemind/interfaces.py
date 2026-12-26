"""Advisory signal recognition. No inferred rating or drive mode is authoritative."""
from collections import defaultdict
import re

# Network names are hints, so use whole tokens and preserve the numbered bus.
_BUSES = {
    "UART": ("TX", "RX", "CTS", "RTS"),
    "CAN": ("H", "L"),
    "I2C": ("SDA", "SCL"),
    "SPI": ("MOSI", "MISO", "SCK", "CS"),
}
_PAIRS = {"UART": {"TX", "RX"}, "CAN": {"H", "L"},
          "I2C": {"SDA", "SCL"}, "SPI": {"SCK", "MOSI", "MISO"}}
_ALIAS = {"TXD": "TX", "RXD": "RX", "SCLK": "SCK", "NSS": "CS"}
_PREFIX = {"UART": "USART|UART", "CAN": "CAN", "I2C": "I2C", "SPI": "SPI"}


def identify(label):
    """Return (protocol, optional bus index, signal) or None."""
    if not label:
        return None
    name = label.strip().upper().replace("-", "_")
    if name in {"GND", "DGND", "AGND", "PGND", "VSS"}:
        return "POWER", "", "GND"
    if re.fullmatch(r"(?:(?:VCC|VDD|VIN|VBUS|VOUT)_?)?\+?\d+V\d*|VCC|VDD|VIN|VBUS|VOUT", name):
        return "POWER", "", "RAIL"
    if re.fullmatch(r"GPIO_?\d+", name):
        return "GPIO", "", name
    for bus, signals in _BUSES.items():
        prefix = _PREFIX[bus]
        match = re.fullmatch(rf"(?:(?:{prefix})_?(\d*)_?)?([A-Z]+)", name)
        if not match:
            continue
        index, suffix = match.groups()
        role = _ALIAS.get(suffix, suffix)
        if role in signals and not (index is None and (bus == "CAN" or role == "CS")):
            return bus, index or "", role
    return None


def hint(pin):
    matches = {}
    for field in ("net", "name"):
        value = identify(pin[field])
        if value:
            matches[field] = value
    if not matches:
        return {"status": "unknown", "evidence": []}
    evidence = [{"field": k, "label": pin[k]} for k in matches]
    roles = {(proto, signal) for proto, _, signal in matches.values()}
    numbers = {i for _, i, _ in matches.values() if i}
    if len(roles) > 1 or len(numbers) > 1:
        return {"status": "ambiguous", "evidence": evidence}
    protocol, signal = roles.pop()
    return {"status": "candidate", "protocol": protocol, "signal": signal,
            "bus": protocol + next(iter(numbers), ""), "evidence": evidence}


def annotate(pins):
    groups = defaultdict(list)
    for pin in pins:
        h = pin["hint"] = hint(pin)
        if h["status"] == "candidate":
            groups[(pin["board"], pin["ref"], h["bus"])].append(pin)
    result = []
    for (board, ref, bus), members in sorted(groups.items()):
        protocol = members[0]["hint"]["protocol"]
        signals = [p["hint"]["signal"] for p in members]
        missing = sorted(_PAIRS.get(protocol, set()) - set(signals))
        duplicates = sorted({s for s in signals if signals.count(s) > 1}) if protocol in _PAIRS else []
        result.append({"board": board, "ref": ref, "bus": bus, "protocol": protocol,
                       "members": [{"number": p["number"], "signal": p["hint"]["signal"]}
                                   for p in members],
                       "missing": missing, "duplicates": duplicates})
    return result
