"""Read an EEMind sample or assemble a multi-board topology."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .bridge import Bridge, locate_project
from .netlist import pins_for, check_connections
from .capture import capture
from .topology import build, projects
from .report import write_report
from .contracts import read_json
from .review import review

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/phase1"
SYSTEM = EXAMPLE.parent / "phase2"


def topology(args):
    spec = read_json(args.system)
    names = projects(spec)
    if args.from_eda:
        snapshots, output = capture(args.config, names)
    else:
        path = args.snapshots or args.system.with_name("boards.json")
        snapshots = read_json(path)
        output = None
    graph = build(spec, snapshots)
    graph["review"] = review(graph)
    if output is None:
        from datetime import datetime
        output = Path("artifacts") / datetime.now().strftime("replay-%Y%m%d-%H%M%S-%f")
        output.mkdir(parents=True)
    path = output / "topology.json"
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(path.read_text(encoding="utf8")) != graph:
        raise OSError("Topology export verification failed")
    print("Topology:", path.resolve())
    print("Report:", write_report(path).resolve())
    print("Boards:", len(graph["boards"]), "pins:", len(graph["pins"]),
          "local nets:", len(graph["local_nets"]), "wires:", len(graph["wires"]),
          "groups:", len(graph["groups"]), "unresolved:", len(graph["unresolved"]))
    errors = sum(r["status"] == "error" for r in graph["review"])
    unknown = sum(r["status"] == "unknown" for r in graph["review"])
    print("Review items:", len(graph["review"]), "errors:", errors, "unknown:", unknown)
    if not graph["wires"]:
        print("未声明跨板导线，无法完成跨板检查。")
    for row in graph["review"]:
        prefix = (f"I2C({'+'.join(f'G{g:02}' for g in row['groups'])})"
                  if row.get("kind") == "i2c_bus" else f"G{row['group']:02}")
        for item in row["findings"]:
            print(f"{prefix} {item['code']} {item['reason']}")
    if args.strict:
        if errors:
            return 2
        if unknown or not graph["wires"] or not graph["review"]:
            return 3
    return 0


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
    parser.add_argument("mode", choices=["replay", "live", "topology"])
    parser.add_argument("--system", type=Path, default=SYSTEM / "system.json")
    parser.add_argument("--strict", action="store_true", help="Exit 2 on conflict, 3 on incomplete review")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--from-eda", action="store_true")
    source.add_argument("--snapshots", type=Path)
    parser.add_argument("--config", type=Path,
                        default=Path.home() / "Documents/LCEDA-Pro/config.json")
    args = parser.parse_args()
    if args.mode == "topology":
        try:
            return topology(args)
        except (ValueError, OSError, RuntimeError) as exc:
            parser.exit(1, f"Input or capture failed: {exc}\n")
    if args.from_eda or args.snapshots or args.strict or args.system != SYSTEM / "system.json":
        parser.error("Source selection requires topology mode")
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
    raise SystemExit(main())
