"""Deterministic, offline regression corpus. Run python -m tools.benchmark."""
from copy import deepcopy
from itertools import permutations
import json
from pathlib import Path

from eemind.contracts import read_json
from eemind.review import review
from eemind.topology import build

EX = Path(__file__).resolve().parents[1] / "examples/phase2"


def manifest(name):
    return read_json(EX / (name + ".json"))


def cases(boards):
    # Fixture truth: all four signals are distinct, and only matching pin numbers mate.
    for name in ("uart", "i2c", "can", "spi"):
        original = manifest(name)
        for order in permutations("1234"):
            spec = deepcopy(original)
            wrong = []
            for (left, right), number in zip(spec["wires"], order):
                right[2] = number
                if number != left[2]:
                    wrong.append(left)
            yield f"{name}-" + "".join(order), spec, boards, ("error" if wrong else "no_conflict"), wrong, None

    for address in (8, 32, 72, 80, 104, 119):
        for other in (address, address - 1 if address == 119 else address + 1):
            spec = manifest("i2c-addr-conflict")
            spec["i2c_devices"][0]["address"] = address
            spec["i2c_devices"][1]["address"] = other
            same = address == other
            yield f"addr-{address}-{other}", spec, boards, "error" if same else "no_conflict", [], "I2C-03" if same else None

    # 320 mA fixed, 500 mA available. Include exact limit and one mA over.
    for load, overload in ((0, False), (100, False), (179, False), (180, False),
                           (181, True), (230, True), (500, True)):
        spec = manifest("power-budget")
        spec["declarations"][3]["load_ma"] = load
        yield f"load-{load}", spec, boards, "error" if overload else "no_conflict", [], "PWR-08" if overload else None
    for name, status, code in (("power-risk", "error", "PWR-05"), ("rewired", "no_conflict", None),
                               ("i2c-addr-incomplete", "unknown", "I2C-06"), ("system", "unknown", "DATA-01")):
        yield name, manifest(name), boards, status, [], code

    synthetic = deepcopy(boards)
    synthetic["EEMind-Main-V2"]["netlist"]["components"]["gge3"]["pinInfoMap"]["1"]["net"] = "GPIO1"
    for a, b, status, code in (
        ("push_pull", "IN", "no_conflict", None), ("IN", "push_pull", "no_conflict", None),
        ("push_pull", "push_pull", "error", "GPIO-02"), ("open_drain", "push_pull", "error", "GPIO-02"),
        ("push_pull", "open_drain", "error", "GPIO-02"), ("open_drain", "IN", "unknown", "GPIO-03"),
        ("IN", "IN", "unknown", "GPIO-04"), ("BIDIR", "IN", "unknown", "GPIO-01"),
    ):
        spec = manifest("spi")
        spec["wires"] = spec["wires"][:1]
        spec["declarations"] = []
        for end, mode in zip(spec["wires"][0], (a, b)):
            d = dict(endpoint=end, signal=mode, net="GPIO1", protocol="GPIO", source="synthetic")
            if mode in ("push_pull", "open_drain"):
                d.update(signal="OUT", drive=mode)
            spec["declarations"].append(d)
        yield f"gpio-{a}-{b}", spec, synthetic, status, [], code


def run():
    records = []
    for name, spec, boards, expected, wrong, code in cases(manifest("boards")):
        results = review(build(spec, boards))
        statuses = {r["status"] for r in results}
        actual = next((s for s in ("error", "unknown", "no_conflict") if s in statuses), "empty")
        codes = sorted({item["code"] for r in results for item in r["findings"]})
        observed = []
        # Endpoint order in the graph is lexical. Match by board instance instead.
        if wrong:
            observed = sorted(ep for r in results if r["status"] == "error"
                              for ep in r["endpoints"] if ep[0] == wrong[0][0])
        ok = expected == actual and (not code or code in codes) and sorted(wrong) == observed
        records.append(dict(case=name, expected=expected, actual=actual, required_code=code,
                            codes=codes, expected_bad_pins=wrong, actual_bad_pins=observed, ok=ok))
    counts = {s: sum(r["expected"] == s for r in records) for s in ("error", "no_conflict", "unknown")}
    counts.update(missed=sum(r["expected"] == "error" and r["actual"] != "error" for r in records),
                  false_alarms=sum(r["expected"] == "no_conflict" and r["actual"] == "error" for r in records),
                  failed=sum(not r["ok"] for r in records))
    return {"counts": counts, "cases": records}


def main():
    result = run()
    out = Path("artifacts/benchmark.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf8")
    if read_json(out) != result:
        raise OSError("Benchmark report verification failed")
    print(out.resolve(), result["counts"])
    return int(bool(result["counts"]["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
