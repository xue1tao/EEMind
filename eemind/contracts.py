"""Source-labelled declarations apply to one exact terminal and net revision."""
import json
from math import isfinite

from .netlist import require_text


ROLES = {
    "UART": {"TX", "RX", "RTS", "CTS"},
    "CAN": {"H", "L"},
    "I2C": {"SCL", "SDA"},
    "SPI": {"MOSI", "MISO", "SCK", "CS"},
    "GPIO": {"IN", "OUT", "BIDIR"},
    "POWER": {"GND", "SOURCE", "SINK"},
}
FIELDS = {"endpoint", "net", "source", "protocol", "signal", "range_v"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key {key}")
        result[key] = value
    return result


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def attach(pins, declarations):
    """Preserve proposals and stale records, but never apply them as facts."""
    index = {(pin["board"], pin["ref"], pin["number"]): pin for pin in pins}
    if not isinstance(declarations, list):
        raise ValueError("Expected declarations list")
    seen = set()
    for item in declarations:
        if not isinstance(item, dict) or set(item) - FIELDS:
            raise ValueError(f"Invalid declaration fields: {item}")
        endpoint = item.get("endpoint")
        if (not isinstance(endpoint, list) or len(endpoint) != 3
                or not all(isinstance(s, str) for s in endpoint) or tuple(endpoint) not in index):
            raise ValueError(f"Unknown declaration endpoint {endpoint}")
        key = tuple(endpoint)
        if key in seen:
            raise ValueError(f"Duplicate declaration {key}")
        seen.add(key)
        for field in ("net", "source", "protocol", "signal"):
            require_text(item.get(field), f"{key}.{field}")
        proto, signal = item["protocol"], item["signal"]
        if signal not in ROLES.get(proto, set()):
            raise ValueError(f"Invalid protocol or signal for {key}")
        if "range_v" in item:
            bounds = item["range_v"]
            if (proto != "POWER" or signal == "GND"
                    or not isinstance(bounds, list) or len(bounds) != 2
                    or not all(type(v) is int or (type(v) is float and isfinite(v))
                               for v in bounds) or bounds[0] > bounds[1]):
                raise ValueError(f"Invalid range_v for {key}")
        pin = index[key]
        h = pin["hint"]
        if pin["net"] != item["net"]:
            status = "stale"
        elif h["status"] == "ambiguous":
            status = "conflict"
        elif h["status"] == "candidate" and (
            proto != h["protocol"] or
            (proto == "POWER" and (signal == "GND") != (h["signal"] == "GND")) or
            (proto not in ("POWER", "GPIO") and signal != h["signal"])
        ):
            status = "conflict"
        else:
            status = "declared"
        pin["declaration"] = {"status": status, **{k: v for k, v in item.items() if k != "endpoint"}}
