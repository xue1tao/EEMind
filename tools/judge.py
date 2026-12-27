"""Run the contest cases through the public offline CLI and check its files."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, help="Test a locally built EEMind.exe instead of the checkout")
    args = parser.parse_args()
    exe = args.exe.resolve() if args.exe else None
    command = [exe] if exe else [sys.executable, "-X", "utf8", "-m", "eemind"]
    data = (exe.parent if exe else ROOT) / "examples/phase2"
    destination = ROOT / "artifacts" / datetime.now().strftime("judge-%Y%m%d-%H%M%S-%f")
    destination.mkdir(parents=True)
    print("本轮证据", destination)
    records = []

    def case(key, code, *params):
        folder = destination / key
        process = subprocess.run([*command, *params], cwd=ROOT, capture_output=True, encoding="utf8",
                                 env={**os.environ, "EEMIND_OUTPUT_DIR": str(folder)}, timeout=45)
        (destination / (key + ".log")).write_text(process.stdout + process.stderr, encoding="utf8")
        require(process.returncode == code, f"{key} exit {process.returncode}, expected {code}")
        run, = folder.iterdir()
        files = sorted(p.name for p in run.iterdir() if p.is_file() and p.stat().st_size)
        require(any(name.endswith(".html") for name in files), key + ": missing report")
        records.append(dict(case=key, exit_code=code, files=files))
        return run

    for key, code, state, rules in (
        ("upgrade", 2, "error", ["UART-01", "UART-02"]),
        ("power-budget", 2, "error", ["PWR-08"]),
        ("i2c-addr-conflict", 2, "error", ["I2C-03"]),
        ("i2c-addr-incomplete", 3, "unknown", ["I2C-06"]),
    ):
        run = case(key, code, "topology", "--system", data / (key + ".json"), "--strict")
        rows = read(run / "topology.json")["review"]
        issues = [row for row in rows if row["status"] != "no_conflict"]
        found = sorted(f["code"] for row in issues for f in row["findings"])
        require(found == rules and all(row["status"] == state for row in issues), f"{key}: {found}")
        if key == "power-budget":
            require("缺口 50 mA" in issues[0]["findings"][0]["reason"], "budget")
        print("PASS", key, *rules)

    system = ["--system", data / "upgrade.json"]
    run = case("solve", 0, "solve", *system, "--constraints", data / "uart-pins.json")
    require((run / "wiring.csv").stat().st_size and read(run / "solution.json")["changed"] == 2
            and read(run / "solved.json")["wires"] == read(data / "rewired.json")["wires"], "wiring")
    require(all(row["status"] == "no_conflict" for row in read(run / "topology.json")["review"]), "review")
    print("PASS solve")
    run = case("blocked", 2, "solve", *system, "--constraints", data / "uart-blocked.json")
    require(read(run / "solution.json")["status"] == "unsatisfiable"
            and not any((run / f).exists() for f in ("wiring.csv", "solved.json")), "lock")
    print("PASS blocked")
    run = case("compare", 2, "compare", *system, "--baseline", data / "uart.json", "--strict")
    eco = read(run / "eco.json")
    require(len(eco["pins"]) == 12 and len(eco["wires"]["affected"]) == 2
            and eco["target"]["status"] == "error" and eco["plan"]["status"] == "solved"
            and (run / "changes.csv").stat().st_size, "ECO")
    print("PASS compare")
    (destination / "summary.json").write_text(json.dumps(records, indent=2), encoding="utf8")
    print(len(records), "个案例通过")


if __name__ == "__main__":
    main()
