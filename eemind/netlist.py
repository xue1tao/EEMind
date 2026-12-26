"""Read the observed JLCEDA 2.0.0 format. Unknown metadata stays unknown."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Pin:
    ref: str
    number: str
    name: str
    net: str | None
    supplier_part: str | None
    footprint: str | None


def require_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid {label}")
    return value


def pins_for(data, refs):
    if not isinstance(data, dict) or data.get("version") != "2.0.0":
        raise ValueError("Unsupported JLCEDA netlist version")
    components = data.get("components")
    if not isinstance(components, dict) or not components:
        raise ValueError("Expected nonempty components object")
    if not refs or len(refs) != len(set(refs)):
        raise ValueError("Select distinct connector references")
    found = {}
    for key, item in components.items():
        props = item.get("props") if isinstance(item, dict) else None
        if not isinstance(props, dict):
            raise ValueError(f"Missing props for {key}")
        ref = require_text(props.get("Designator"), f"{key}.Designator")
        if ref not in refs:
            continue
        if ref in found:
            raise ValueError(f"Ambiguous designator {ref}")
        info = item.get("pinInfoMap")
        if not isinstance(info, dict) or not info:
            raise ValueError(f"Missing pinInfoMap for {ref}")
        found[ref] = {}
        for slot, pin in info.items():
            if not isinstance(pin, dict):
                raise ValueError(f"Invalid pin {ref}.{slot}")
            number = require_text(pin.get("number"), "pin number")
            name = require_text(pin.get("name"), "pin name")
            if slot != number or number in found[ref]:
                raise ValueError(f"Inconsistent pin number {ref}.{slot}")
            if "net" not in pin or not isinstance(pin["net"], (str, type(None))):
                raise ValueError(f"Missing or invalid net field {ref}.{number}")
            net = pin["net"]
            found[ref][number] = Pin(ref, number, name,
                                     net if net and net.strip() else None,
                                     props.get("Supplier Part"), props.get("FootprintName"))
    missing = set(refs) - found.keys()
    if missing:
        raise ValueError(f"Missing connectors: {sorted(missing)}")
    return [found[r][n] for r in sorted(found) for n in sorted(found[r])]


def check_connections(pins, expected):
    actual = {(pin.ref, pin.number): pin.net for pin in pins}
    wanted = {(ref, num): require_text(net, "expected net")
              for ref, mapping in expected.items() for num, net in mapping.items()}
    if not wanted or len(actual) != len(pins):
        raise ValueError("Empty expectations or duplicate pins")
    errors = []
    for key in sorted(actual.keys() | wanted.keys()):
        if key not in wanted or actual.get(key) != wanted[key]:
            errors.append(f"{key[0]}.{key[1]}: expected {wanted.get(key)!r}, got {actual.get(key)!r}")
    if errors:
        raise ValueError(" | ".join(errors))
