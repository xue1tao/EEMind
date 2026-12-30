"""Exhaustive 4-pin oracle for minimum-change wiring. No external dependencies."""
from itertools import permutations
import json
from pathlib import Path

from eemind.contracts import read_json
from eemind.solver import solve


EX = Path(__file__).resolve().parents[1] / "examples/phase2"
ORDERS = list(permutations(range(4)))


def synthetic():
    """Four separate rails with independent source voltages, in-memory only."""
    boards = read_json(EX / "boards.json")
    spec = read_json(EX / "uart.json")
    for i, board in enumerate(spec["boards"]):
        board["connectors"] = ["J1"]
        pins = boards[board["project"]]["netlist"]["components"]["gge1"]["pinInfoMap"]
        for j in range(4):
            name = f"TEST_RAIL_{j}"
            pins[str(j + 1)]["net"] = name
            spec["declarations"][4 * i + j].update(
                net=name, protocol="POWER", signal="SINK" if i else "SOURCE",
                range_v=[j + 1, j + 1], source="synthetic")
    return spec, boards


def oracle(windows, old, locked):
    # Evaluate all 24 assignments from the voltage intervals and locks only.
    feasible = []
    for order in ORDERS:
        if any(order[i] != j for i, j in locked):
            continue
        if all(windows[j][0] <= i + 1 <= windows[j][1] for i, j in enumerate(order)):
            cost = sum(a != b for a, b in zip(old, order))
            feasible.append((cost, order))
    if not feasible:
        return "unsatisfiable", None, None
    best = min(cost for cost, _ in feasible)
    winners = [order for cost, order in feasible if cost == best]
    if len(winners) != 1:
        return "unknown", None, None
    return "solved", best, winners[0]


def run():
    spec, boards = synthetic()
    left, right = ([wire[i] for wire in spec["wires"]] for i in (0, 1))
    cases = [
        ("unique", [[1, 1], [2, 2], [3, 3], [4, 4]], []),
        ("flexible", [[1, 2], [1, 3], [2, 4], [3, 4]], []),
        ("locked", [[1, 4]] * 4, [(0, 2)]),
        ("ambiguous", [[1, 2], [1, 2], [3, 4], [3, 4]], []),
        ("incompatible", [[1, 1], [1, 1], [2, 4], [2, 4]], []),
        ("bad-lock", [[1, 1], [2, 2], [3, 3], [4, 4]], [(0, 1)]),
    ]
    records = []
    for name, windows, locked in cases:
        for fact, window in zip(spec["declarations"][4:], windows):
            fact["range_v"] = window
        cfg = dict(left=left, right=right, locked=[[left[i], right[j]] for i, j in locked])
        for old in ORDERS:
            spec["wires"] = [[left[i], right[j]] for i, j in enumerate(old)]
            expected = oracle(windows, old, locked)
            result = solve(spec, boards, cfg)
            order = None
            if result["status"] == "solved":
                order = tuple(right.index(w[1]) for w in result["wires"])
            actual = result["status"], result.get("changed"), order
            evidence = None
            if expected[0] == "unknown":
                # Confirm both suggested destinations occur in distinct global minima.
                feasible = [p for p in ORDERS if all(p[i] == j for i, j in locked)
                            and all(windows[j][0] <= i+1 <= windows[j][1] for i, j in enumerate(p))]
                costs = {p: sum(a != b for a, b in zip(old, p)) for p in feasible}
                best = min(costs.values())
                winners = [p for p in feasible if costs[p] == best]
                info = result.get("ambiguity", {})
                evidence = (info.get("minimum_changes") == best and info.get("endpoint") in left
                            and len(info.get("options", [])) == 2 and any(
                                first != second
                                and [right[p[left.index(info["endpoint"])]] for p in (first, second)] == info["options"]
                                and info["options"][0] != info["options"][1]
                                and sum(a != b for a, b in zip(first, second)) == info.get("differing_pins")
                                for first in winners for second in winners))
            records.append(dict(case=name, previous=list(old), expected=expected, actual=actual,
                                ambiguity_verified=evidence, ok=expected == actual and evidence is not False))
    counts = {s: sum(r["expected"][0] == s for r in records)
              for s in ("solved", "unsatisfiable", "unknown")}
    counts["failed"] = sum(not r["ok"] for r in records)
    return {"counts": counts, "cases": records}


def main():
    data = run()
    dest = Path("artifacts/solver-benchmark.json")
    dest.parent.mkdir(exist_ok=True)
    raw = json.dumps(data, ensure_ascii=False, indent=2)
    dest.write_text(raw, encoding="utf8")
    if dest.read_text(encoding="utf8") != raw:
        raise OSError("Solver benchmark verification failed")
    print(dest.resolve(), data["counts"])
    return int(bool(data["counts"]["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
