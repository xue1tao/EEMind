"""Replay six EEMind interface samples without opening an EDA session."""
import argparse
import json
from pathlib import Path

from eemind.compare import compare
from eemind.contracts import read_json
from eemind.diagnose import diagnose
from eemind.prepare import draft
from eemind.repair import preview_repair
from eemind.topology import build

DATA = Path(__file__).resolve().parents[1] / "examples/phase2"


def sample(name):
    return read_json(DATA / (name + ".json"))


def inventory(graph):
    fields = ("board", "ref", "number", "page", "name", "net", "supplier_part", "footprint")
    return sorted(tuple(pin[k] for k in fields) for pin in graph["pins"])


def verify(boards):
    expected = sample("boards")
    if set(boards) != set(expected):
        raise ValueError("仅支持六个 EEMind 接口样板，板卡集合不一致")
    spec = draft([f"b{i}={name}" for i, name in enumerate(sorted(expected))], [])
    graph = build(spec, boards)
    baseline = build(spec, expected)
    if inventory(graph) != inventory(baseline) or graph["groups"] != baseline["groups"]:
        raise ValueError("针脚、封装、物料、图页或网络分组与基线不一致")
    counts = dict(boards=len(graph["boards"]), pages=sum(len(b["pages"]) for b in graph["boards"]),
                  connectors=sum(len(b["selected"]) for b in graph["boards"]),
                  pins=len(graph["pins"]), groups=len(graph["groups"]))
    if counts != dict(boards=6, pages=7, connectors=14, pins=56, groups=28):
        raise ValueError("六板接口数量与基线不一致")
    if any(type(b["drc_count"]) is not int or b["drc_count"] != 0 for b in graph["boards"]):
        raise ValueError("DRC 数据缺失或存在未解决条目")
    original, changed, fixed, locks = map(sample, ("uart", "upgrade", "rewired", "uart-pins"))
    diff = compare(original, boards, changed, boards, locks)
    preview = preview_repair(changed, boards, constraints=locks)
    if (len(diff["pins"]) != 12 or len(diff["wires"]["affected"]) != 2
            or diff["plan"]["status"] != "solved" or diff["plan"]["changed"] != 2
            or not preview["can_apply"] or preview["_candidate_spec"]["wires"] != fixed["wires"]):
        raise ValueError("改版差异或修复线序偏离预期")
    cases = {}
    for name, case in (("original", original), ("upgrade", changed), ("preview", preview["_candidate_spec"])):
        result = diagnose(build(case, boards), case, boards)
        codes = sorted({c for d in result["diagnoses"] for c in d["rule_codes"]})
        expected_codes = ["PT-MISSING-LOAD"]
        if name == "upgrade":
            expected_codes.extend(["REC-04", "UART-01", "UART-02"])
        if codes != expected_codes or result["overall_status"] != ("fault" if name == "upgrade" else "incomplete"):
            raise ValueError(f"{name} 诊断不符合预期 {codes}")
        cases[name] = dict(status=result["overall_status"], codes=codes)
    return dict(inventory=counts, drc=0, changed_pins=len(diff["pins"]),
                affected_wires=len(diff["wires"]["affected"]), cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshots", type=Path, help="boards.json from a separate six-board prepare run")
    args = parser.parse_args()
    try:
        result = verify(read_json(args.snapshots) if args.snapshots else sample("boards"))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"FAIL {error}\n")
    result["input"] = "provided_snapshot" if args.snapshots else "bundled_snapshot"
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
