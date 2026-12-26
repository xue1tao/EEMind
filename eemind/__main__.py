"""Run the phase-one replay or live check."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .bridge import Bridge, locate_project
from .netlist import pins_for, check_connections

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/phase1"


def verify(snapshot, expected):
    pins = pins_for(snapshot["netlist"], list(expected))
    check_connections(pins, expected)
    for ref in expected:
        part = snapshot["source"][ref]
        names = sorted((p.number, p.name) for p in pins if p.ref == ref)
        if (sorted((p["pinNumber"], p["pinName"]) for p in part["pins"]) != names
                or part["mirror"] is not (ref == "J1")):
            raise ValueError(f"Source geometry differs for {ref}")
    if snapshot["drc"] != []:
        raise ValueError(f"Review DRC: {snapshot['drc']}")
    return pins


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["replay", "live"])
    parser.add_argument("--config", type=Path,
                        default=Path.home() / "Documents/LCEDA-Pro/config.json")
    args = parser.parse_args()
    expected = json.loads((EXAMPLE / "expected.json").read_text(encoding="utf8"))
    if args.mode == "replay":
        data = json.loads((EXAMPLE / "netlist.json").read_text(encoding="utf8"))
        pins = pins_for(data, list(expected))
        check_connections(pins, expected)
    else:
        root, project = locate_project(args.config)
        bridge = Bridge(root)
        snapshot = bridge.read(project)
        pins = verify(snapshot, expected)
        report = {"project": project.stem, "doc": snapshot["doc"], "drc": snapshot["drc"],
                  "pins": [asdict(p) for p in pins]}
        out = bridge.run / "verified.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        if json.loads(out.read_text(encoding="utf8")) != report:
            raise OSError("Export verification failed")
        print("Report:", out)
    for p in pins:
        print(f"{p.ref}.{p.number}  {p.name}  {p.net}  {p.supplier_part}")
    print(f"{args.mode} OK: {len(pins)} pins, {len({p.net for p in pins})} nets")


if __name__ == "__main__":
    main()
