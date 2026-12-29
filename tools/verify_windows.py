"""Test a locally built EEMind ZIP without importing the checkout or using a system Python in the app."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
from zipfile import ZipFile


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def verify(package, temp):
    expected = package.with_suffix(".zip.sha256").read_text(encoding="ascii").split()[0]
    require(sha256(package.read_bytes()).hexdigest() == expected, "Checksum mismatch")
    cwd = temp / "独立 工作目录"
    cwd.mkdir()
    with ZipFile(package) as archive:
        for name in archive.namelist():
            parts = name.split("/")
            require(parts[0] == package.stem and ".." not in parts and "\\" not in name
                    and ":" not in name and not any(p.startswith(".") for p in parts)
                    and "__pycache__" not in parts and not name.endswith((".log", ".eprj3")),
                    f"Unexpected package entry {name}")
        archive.extractall(temp / "中文 路径")
    root = temp / "中文 路径" / package.stem
    files = {p: p.stat().st_mtime_ns for p in root.rglob("*")}
    require((root / "runtime/LICENSE.txt").stat().st_size > 0, "Missing license")
    env = {key: os.environ[key] for key in ("SystemRoot", "TEMP", "TMP", "COMSPEC") if key in os.environ}
    env.update(PATH=str(Path(env["SystemRoot"]) / "System32"), USERPROFILE=str(cwd),
               LOCALAPPDATA=str(cwd / "本地 数据"), PYTHONPATH=str(cwd), PYTHONHOME=str(cwd))
    (cwd / "eemind.py").write_text("raise RuntimeError('Untrusted import')", encoding="ascii")
    output = Path(env["LOCALAPPDATA"]) / "EEMind/artifacts"
    data = root / "examples/phase2"

    def run(code, *args):
        result = subprocess.run([root / "EEMind.exe", *args], env=env, cwd=cwd, timeout=30,
                                capture_output=True, encoding="utf8")
        log = result.stdout + result.stderr
        require(result.returncode == code, f"{args} expected {code}, got {result.returncode}\n{log}")
        print(args[0], code, "OK")
        return log

    def export(code, *args):
        before = set(output.iterdir())
        run(code, *args)
        folder, = set(output.iterdir()) - before
        require(all(p.stat().st_size for p in folder.iterdir()), "Empty file")
        return folder

    require("16 个示例" in run(0, "check"), "Missing examples")
    require("replay OK" in run(0, "replay"), "Replay failed")
    run(1, "topology", "--system", "missing.json")
    draft = export(0, "prepare", "--project", "main=主控 板", "--netlist",
                   f"main={root / 'examples/phase1/netlist.json'}", "--connector", "main=J1")
    require((draft / "connectors.csv").is_file(), "Missing connector inventory")
    pcb = export(0, "prepare", "--project", "check=EEMind-PCB-Check",
                 "--snapshots", data / "pcb-boards.json")
    candidates = read(pcb / "layout-candidates.json")
    require(candidates["check/J1"]["layout"]["grid"] == [["4"], ["3"], ["2"], ["1"]]
            and candidates["check/J2"]["layout"]["grid"] == [["4", "3", "2", "1"]]
            and "harness" not in read(pcb / "system.json"), "Incorrect PCB pad recognition")
    empty = export(3, "topology", "--system", draft / "system.json", "--strict")
    graph = read(empty / "topology.json")
    require(len(graph["pins"]) == 4 and not graph["wires"] and graph["boards"][0]["drc_count"] is None,
            "Invalid standalone netlist replay")
    export(3, "topology", "--strict")
    system = ["--system", data / "upgrade.json"]
    report = export(2, "topology", *system, "--strict")
    review = read(report / "topology.json")["review"]
    require(sum(row["status"] == "error" for row in review) == 2, "Expected UART errors")
    levels = export(2, "topology", "--system", data / "uart-levels.json", "--strict")
    require(any(row["status"] == "error" and row.get("levels", {}).get("high_mv") == -300
                for row in read(levels / "topology.json")["review"]), "Incorrect high margin")
    partial = export(2, "topology", "--system", data / "power-partial.json", "--strict")
    require(any(row["status"] == "error" and {"PWR-07", "PWR-08"}.issubset(
                {item["code"] for item in row["findings"]})
                for row in read(partial / "topology.json")["review"]), "Missing overload evidence")
    result = export(0, "solve", *system, "--constraints", data / "uart-pins.json")
    require(read(result / "solved.json")["wires"] == read(data / "rewired.json")["wires"],
            "Incorrect wiring")
    require(len(list(result.iterdir())) == 8 and (result / "wiring.csv").is_file(), "Missing exports")
    locked = export(2, "solve", *system, "--constraints", data / "uart-blocked.json")
    require(read(locked / "solution.json")["status"] == "unsatisfiable" and
            not any((locked / f).exists() for f in ("wiring.csv", "solved.json")), "Invalid lock handling")
    change = export(2, "compare", *system, "--baseline", data / "uart.json", "--strict")
    eco = read(change / "eco.json")
    require(len(eco["pins"]) == 12 and len(eco["wires"]["affected"]) == 2
            and eco["plan"]["status"] == "solved" and (change / "eco.html").is_file()
            and (change / "changes.csv").is_file(), "Unexpected ECO")
    asm = export(0, "assembly", "--system", data / "rewired.json", "--strict")
    require({p.name for p in asm.iterdir()} == {"assembly.html", "harness.csv"}, "Missing assembly exports")
    debug = ["--system", data / "debug-layout.json", "--snapshots", data / "debug-boards.json"]
    layout = export(0, "assembly", *debug)
    drawing = (layout / "assembly.html").read_text(encoding="utf8")
    require(drawing.count("× 缺位") == 2 and 'data-slot="R4C1"><b>8</b>' in drawing
            and 'data-slot="R4C2"><b>8</b>' in drawing, "Incorrect multi-row view")
    require("端 B 列" in (layout / "harness.csv").read_text(encoding="utf-8-sig"), "Missing coordinates")
    before_asm = set(output.iterdir())
    run(3, "assembly", *debug, "--strict")
    require(set(output.iterdir()) == before_asm, "Unconfirmed layout example was exported in strict mode")
    run(2, "assembly", *system, "--strict")
    require(set(output.iterdir()) == before_asm, "Strict assembly should not export conflicted harness")
    fixture = data / "mating-layout.json"
    pads = data / "mating-boards.json"
    def direct(path):
        return ("--system", path, "--snapshots", pads, "--strict")

    conflict = export(2, "topology", *direct(fixture))
    rows = read(conflict / "topology.json")["review"]
    require([r["status"] for r in rows] == ["no_conflict"] * 4 + ["error"]
            and rows[-1]["findings"][0]["code"] == "FIT-09", "Missed mirror error")
    blocked = set(output.iterdir())
    run(2, "assembly", *direct(fixture))
    corrected = read(fixture)
    layout = corrected["harness"]["layouts"]["comm/J1"]
    layout["grid"] = [row[::-1] for row in layout["grid"]]
    edited = cwd / "mate.json"
    edge = layout.pop("key_edge")
    edited.write_text(json.dumps(corrected), encoding="utf8")
    run(3, "assembly", *direct(edited))
    require(set(output.iterdir()) == blocked, "Unsafe mating instructions exported")
    layout["key_edge"] = edge
    edited.write_text(json.dumps(corrected), encoding="utf8")
    accepted = export(0, "assembly", *direct(edited))
    require((accepted / "harness.csv").read_text(encoding="utf-8-sig").count("不裁线") == 4,
            "Direct contacts treated as cable")
    # P7.8–P7.13 portable checks (strict pass on p7-e2e-harness + strict block on upgrade)
    p7 = ["--system", data / "p7-e2e-harness.json", "--strict"]
    sel = export(0, "select", *p7)
    require("XHP-4" in (sel / "bom_draft.csv").read_text(encoding="utf-8-sig"), "Missing P7.8 BOM part")
    amp = export(0, "ampacity", *p7)
    require("MIL-W-5088L" in (amp / "ampacity.csv").read_text(encoding="utf-8-sig"), "Missing P7.9 basis")
    rt = export(0, "route", *p7)
    require("420.0" in (rt / "routing.csv").read_text(encoding="utf-8-sig"), "Missing P7.10 manual length")
    dwg = export(0, "drawing", *p7)
    require("DWG-EEMIND-P7E2E-001" in (dwg / "drawing.html").read_text(encoding="utf8"), "Missing P7.11 drawing")
    mfg = export(0, "manufacture", *p7)
    require(read(mfg / "manufacturing.json")["verification"]["passed"] is True, "P7.12 readback failed")
    before_mfg = set(output.iterdir())
    run(2, "manufacture", *system, "--strict")
    require(set(output.iterdir()) == before_mfg, "Conflicted harness exported by strict manufacture")
    tst = export(0, "testplan", *p7)
    require(read(tst / "test_plan.json")["overall_status"] == "pass", "P7.13 testplan failed")
    require(read(tst / "test_plan.json")["field_accepted"] is False, "Demo counted as measurement")
    run(3, "testplan", "--system", data / "rewired.json", "--strict")
    run(3, "testplan", *p7, "--records", tst / "test_record_template.json")
    before = set(output.iterdir())
    run(2, "manufacture", *p7, "--snapshots", data / "boards.json")
    bad = read(data / "p7-e2e-harness.json")
    bad["harness"]["ampacity"]["wires"]["W04"]["return_wire"] = "W99"
    case = cwd / "invalid-return.json"
    case.write_text(json.dumps(bad), encoding="utf8")
    bad_args = ["--system", case, "--snapshots", data / "p7-e2e-boards.json", "--strict"]
    run(3, "manufacture", *bad_args)
    require(set(output.iterdir()) == before, "Invalid geometry or return published production artifacts")
    run(3, "testplan", *bad_args)
    bad["harness"]["test_records"]["isolation_tested"] = "false"
    case.write_text(json.dumps(bad), encoding="utf8")
    run(1, "testplan", *bad_args)

    # P8.1–P8.6 portable CLI checks (normal=0, conflict=2, incomplete=3, offline ask=0, repair=0)
    p8 = root / "examples/p8"
    for mode in ("recognize", "powertree", "diagnose"):
        export(0, mode, "--system", p8 / "p8-normal.json", "--strict")
    for mode in ("recognize", "datasheet", "powertree", "diagnose"):
        export(2, mode, "--system", p8 / "p8-conflict.json", "--strict")
        export(3, mode, "--system", p8 / "p8-incomplete.json", "--strict")
    cube_args = ["cubemx", "--strict", "--ioc", p8]
    standalone = export(3, *cube_args)
    require(not (standalone / "pinmap.json").exists(), "Standalone CubeMX produced a hardware mapping")
    normal = export(0, *cube_args, "--system", p8 / "p8-normal.json")
    swapped = export(2, *cube_args, "--system", p8 / "p8-e2e-workbench.json")
    require(read(normal / "pinmap.json") == read(swapped / "pinmap.json"), "Mapping depended on wiring")
    require(read(swapped / "cubemx.json")["counts"] == {"ok": 2, "conflict": 2}, "CubeMX wiring mismatch")
    matrix = export(0, *cube_args, "--matrix-only")
    require(read(matrix / "cubemx.json")["matrix"]["counts"] == {"ok": 4}, "Matrix evidence missing")
    remap = export(2, "cubemx", "--matrix-only", "--strict", "--ioc", root / "examples/p95/remap-conflict.ioc")
    require(read(remap / "cubemx.json")["matrix"]["counts"] == {"conflict": 2}, "Mixed remap was accepted")
    require((root / "eemind/data/STM32-LICENSE.txt").is_file(), "Missing ST license")
    official = export(0, "cubemx", "--matrix-only", "--strict", "--ioc", root / "examples/p97")
    require(read(official / "cubemx.json")["counts"] == {"ok": 9}, "ST board import did not match")
    repair_args = ["cubemx", "--repair-mux", "--strict", "--ioc", root / "examples/p95/remap-conflict.ioc"]
    preview = export(0, *repair_args, "--lock-pin", "PB6")
    plan = read(preview / "muxrepair.json")
    require(plan["changes"][0]["proposed"] == "PB7", "Locked TX was moved")
    require(not (preview / "repaired.ioc").exists(), "Preview produced a copy")
    run(1, *repair_args, "--apply", "--confirm", "--preview-id", plan["preview_id"])
    saved = export(0, *repair_args, "--lock-pin", "PB6", "--apply", "--confirm", "--preview-id", plan["preview_id"])
    export(0, "cubemx", "--matrix-only", "--strict", "--ioc", saved / "repaired.ioc")
    blocked = export(2, *repair_args, "--lock-pin", "PB6", "--lock-pin", "PA10")
    require(not (blocked / "repaired.ioc").exists(), "Locked assignment was published")
    pin_args = ["pincheck", "--strict", "--pinmap", p8 / "pinmap.json", "--system"]
    pins = export(0, *pin_args, p8 / "p8-normal.json")
    require(read(pins / "pincheck.json")["counts"]["ok"] == 2, "Expected two UART matches")
    swapped = export(2, *pin_args, p8 / "p8-e2e-workbench.json")
    require(read(swapped / "pincheck.json")["counts"]["conflict"] == 2, "UART swap was missed")
    header = cwd / "引脚.h"
    header.write_text("#define LOG_TX PA9", encoding="utf8")
    partial_pins = export(3, *pin_args, p8 / "p8-normal.json", "--firmware", header)
    require(read(partial_pins / "pincheck.json")["counts"]["unknown"] == 1, "Missing RX was accepted")
    # P8.7: a healthy demo still needs deliberate review of datasheet candidates.
    export(3, "datasheet", "--system", p8 / "p8-normal.json", "--strict")
    bad = read(data / "p7-e2e-harness.json")
    bad["power_tree"] = {
        "sources": [dict(id="SRC", board="main", net="VCC_3V3", voltage_v=3.3, max_current_ma=10)],
        "loads": [dict(id="L", board="main", net="VCC_3V3", load_ma=900)],
    }
    case.write_text(json.dumps(bad), encoding="utf8")
    before = set(output.iterdir())
    require("PT-OVERLOAD" in run(2, "manufacture", *bad_args), "Power overload was ignored")
    require(set(output.iterdir()) == before, "Overloaded harness published production artifacts")
    ask_dir = export(0, "ask", "--system", p8 / "p8-conflict.json", "--query", "有哪些故障？")
    require(read(ask_dir / "assistant_reply.json")["actual_adapter"] == "offline_rule", "Expected offline_rule")
    rep_dir = export(0, "repair", "--system", p8 / "p8-e2e-workbench.json", "--apply", "--confirm")
    require((rep_dir / "repaired_system.json").is_file(), "Missing P8.6 repaired copy")
    require(read(rep_dir / "repair_diff.json")["original_untouched"] is True, "Original touched flag invalid")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        log = run(1, "ui", "--no-browser", "--port", str(sock.getsockname()[1]))
        require("Cannot start EEMind UI" in log, "Port error not reported")
    require(files == {p: p.stat().st_mtime_ns for p in root.rglob("*")}, "Installation changed")
    print("PASS", package.name, expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        verify(args.package.resolve(), Path(temp))
