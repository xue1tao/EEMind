"""Source-labelled declarations apply to one exact terminal and net revision."""
import json
from math import isfinite

from .netlist import require_text
from .levels import validate_levels


ROLES = {
    "UART": {"TX", "RX", "RTS", "CTS"},
    "CAN": {"H", "L"},
    "I2C": {"SCL", "SDA"},
    "SPI": {"MOSI", "MISO", "SCK", "CS"},
    "GPIO": {"IN", "OUT", "BIDIR"},
    "POWER": {"GND", "SOURCE", "SINK"},
}
FIELDS = {"endpoint", "net", "source", "protocol", "signal", "range_v", "spi_role", "drive",
          "max_current_ma", "load_ma", "pullup", "can_termination_ohm", "logic_mv"}
I2C_DEVICE_FIELDS = {"board", "id", "sda", "scl", "address", "source", "role", "via_mux"}
I2C_ROLES = {"target", "controller", "mux"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key {key}")
        result[key] = value
    return result


def parse_json(text):
    def invalid_number(value):
        raise ValueError(f"Invalid JSON number {value}")

    return json.loads(text.lstrip("\ufeff"), object_pairs_hook=_unique, parse_constant=invalid_number)


def read_json(path):
    try:
        return parse_json(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def read_constraints(path):
    data = read_json(path)
    if not isinstance(data, dict):
        got = "null" if data is None else type(data).__name__
        raise ValueError(f"{path.name}: Expected constraints JSON object, got {got}")
    return data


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
        if "spi_role" in item and (proto != "SPI" or item["spi_role"] not in ("controller", "peripheral")):
            raise ValueError(f"Invalid spi_role for {key}")
        if "drive" in item and (proto != "GPIO" or signal != "OUT"
                                or item["drive"] not in ("push_pull", "open_drain")):
            raise ValueError(f"Invalid drive for {key}")
        for field, role in (("max_current_ma", "SOURCE"), ("load_ma", "SINK")):
            if field in item and (signal != role or type(item[field]) is not int
                                  or item[field] < (1 if role == "SOURCE" else 0)):
                raise ValueError(f"Invalid {field} for {key}")
        if "can_termination_ohm" in item:
            value = item["can_termination_ohm"]
            if proto != "CAN" or signal != "H" or (value is not None and (type(value) is not int or value <= 0)):
                raise ValueError(f"Invalid can_termination_ohm for {key}")
        if "pullup" in item:
            pu = item["pullup"]
            if proto != "I2C" or not isinstance(pu, dict) or set(pu) != {"ohm", "rail", "window_ohm"}:
                raise ValueError(f"Invalid pullup for {key}")
            require_text(pu["rail"], f"{key}.pullup.rail")
            r, window = pu["ohm"], pu["window_ohm"]
            if ((r is not None and (type(r) is not int or r <= 0))
                    or not isinstance(window, list) or len(window) != 2
                    or not all(type(v) is int and v > 0 for v in window) or window[0] > window[1]):
                raise ValueError(f"Invalid pullup resistance for {key}")
        if "range_v" in item:
            bounds = item["range_v"]
            if (proto != "POWER" or signal == "GND"
                    or not isinstance(bounds, list) or len(bounds) != 2
                    or not all(type(v) is int or (type(v) is float and isfinite(v))
                               for v in bounds) or bounds[0] > bounds[1]):
                raise ValueError(f"Invalid range_v for {key}")
        validate_levels(item, key)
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


def attach_i2c_devices(pins, devices, board_ids=None):
    """Validate optional top-level i2c_devices declarations without duplicating per-pin addresses."""
    if not isinstance(devices, list):
        raise ValueError("Expected i2c_devices list")
    index = {(pin["board"], pin["ref"], pin["number"]): pin for pin in pins}
    boards = set(board_ids) if board_ids is not None else {pin["board"] for pin in pins}
    seen = set()
    records = []
    for item in devices:
        if not isinstance(item, dict) or set(item) - I2C_DEVICE_FIELDS:
            raise ValueError(f"Invalid i2c_device fields: {item}")
        dev_id = require_text(item.get("id"), "i2c_device.id")
        source = require_text(item.get("source"), f"{dev_id}.source")
        endpoints = {}
        for line in ("sda", "scl"):
            ep = item.get(line)
            if (not isinstance(ep, list) or len(ep) != 3
                    or not all(isinstance(s, str) for s in ep) or tuple(ep) not in index):
                raise ValueError(f"Unknown i2c_device {line} endpoint {ep}")
            endpoints[line] = ep
        sda, scl = endpoints["sda"], endpoints["scl"]
        if sda[0] != scl[0]:
            raise ValueError(f"i2c_device {dev_id} sda and scl must belong to the same board")
        if tuple(sda) == tuple(scl):
            raise ValueError(f"i2c_device {dev_id} sda and scl cannot be the same endpoint")
        if "board" in item:
            board = require_text(item.get("board"), f"{dev_id}.board")
            if board not in boards:
                raise ValueError(f"Unknown i2c_device board {board}")
            if board != sda[0]:
                raise ValueError(f"i2c_device {board}/{dev_id} board does not match endpoints")
        else:
            board = sda[0]
        key = (board, dev_id)
        if key in seen:
            raise ValueError(f"Duplicate i2c_device {board}/{dev_id}")
        seen.add(key)
        role = item.get("role", "target")
        if not isinstance(role, str) or role not in I2C_ROLES:
            raise ValueError(f"Invalid i2c_device role for {board}/{dev_id}")
        address = item.get("address")
        if address is not None:
            if role == "controller":
                raise ValueError(f"Invalid address for controller i2c_device {board}/{dev_id}")
            if type(address) is not int or not (0 <= address <= 0x7F):
                raise ValueError(f"Invalid 7-bit I2C address {address!r} for {board}/{dev_id}")
        via_mux = item.get("via_mux")
        if via_mux is not None:
            require_text(via_mux, f"{board}/{dev_id}.via_mux")
        record = {
            "board": board,
            "id": dev_id,
            "role": role,
            "sda": list(sda),
            "scl": list(scl),
            "address": address,
            "source": source,
        }
        if via_mux is not None:
            record["via_mux"] = via_mux
        records.append(record)
    return sorted(records, key=lambda d: (d["board"], d["id"]))
