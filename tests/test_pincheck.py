"""A green result requires actual pin and net evidence."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from eemind.workbench import Workbench
import unittest

from eemind.contracts import read_json
from eemind.pincheck import check_pins
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/p8"


class PinTests(unittest.TestCase):
    def setUp(self):
        self.cfg = read_json(DATA / "pinmap.json")
        self.boards = read_json(DATA / "p8-boards.json")
        self.spec = read_json(DATA / "p8-normal.json")

    def check(self, firmware=None):
        return check_pins(build(self.spec, self.boards), self.boards, self.cfg, firmware)

    def test_stm32_uart(self):
        result = self.check()
        self.assertEqual(result["status"], "ok")
        tx = result["rows"][0]
        self.assertEqual((tx["pad"], tx["line"], tx["net"]), ("30", 1, "UART1_TX"))
        self.assertIn(["comm", "J1", "2"], tx["reached"])

    def test_swapped_wire_and_duplicate_pin(self):
        a, b = self.spec["wires"][1:3]
        a[1], b[1] = b[1], a[1]
        self.assertEqual(self.check()["counts"]["conflict"], 2)
        result = self.check("#define LOG_TX PA9\n#define LOG_RX PA9")
        for row in result["rows"]:
            self.assertIn("PIN-05", [i["code"] for i in row["issues"]])

    def test_disconnected_same_named_net_is_not_evidence(self):
        self.spec["wires"] = []
        self.cfg["bindings"][0]["target"][-1] = "3"
        self.assertEqual(self.check()["counts"]["unknown"], 2)

    def test_missing_or_ambiguous_firmware(self):
        for text in ("", "#define LOG_TX PA9\n#define LOG_TX PA10", "#define LOG_TX PB0"):
            self.assertEqual(self.check(text)["status"], "unknown")

    def test_direction_and_stale_declaration(self):
        self.cfg["bindings"][0]["direction"] = "in"
        self.assertEqual(self.check()["status"], "conflict")
        for dec in self.spec["declarations"]:
            if dec["endpoint"] == ["comm", "J1", "2"]:
                dec["net"] = "obsolete"
        self.assertEqual(self.check()["status"], "unknown")

    def test_array_and_input_rejection(self):
        self.cfg["bindings"][0]["symbol"] = "ports[0]"
        self.cfg["bindings"][1]["symbol"] = "ports[1]"
        self.assertEqual(self.check("const int ports[] = {PA9, PA10}; // mapping")["status"], "ok")
        for text in ("#if MACRO", "run();", "const int ports[3] = {1,2};"):
            with self.assertRaises(ValueError):
                self.check(text)
        self.cfg["bindings"][0]["tagret"] = []
        with self.assertRaises(ValueError):
            self.check()

    def test_two_outputs_on_shared_net(self):
        pins = self.boards["P8-PowerHost"]["netlist"]["components"]["c_u1"]["pinInfoMap"]
        pins["31"]["net"] = pins["30"]["net"]
        self.cfg["bindings"][1]["direction"] = "out"
        rows = self.check()["rows"]
        self.assertTrue(all(any(i["code"] == "PIN-07" for i in r["issues"]) for r in rows))

    def test_cli_strict_and_exports(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            for code, text in ((0, self.cfg["firmware"]), (2, "#define LOG_TX PA10"), (3, "")):
                source = path / "pins.h"
                source.write_text(text, encoding="utf8")
                out = path / str(code)
                run = subprocess.run([sys.executable, "-X", "utf8", "-m", "eemind", "pincheck",
                                      "--system", DATA / "p8-normal.json", "--firmware", source,
                                      "--pinmap", DATA / "pinmap.json", "--strict"], cwd=ROOT,
                                     env=dict(os.environ, EEMIND_OUTPUT_DIR=str(out)), capture_output=True)
                self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                folder, = out.iterdir()
                self.assertEqual({p.suffix for p in folder.iterdir() if p.stat().st_size}, {".json", ".csv", ".html"})
                self.assertEqual(read_json(folder / "pincheck.json"), self.check(text))

    def test_workbench_export_is_escaped_and_readonly(self):
        with TemporaryDirectory() as tmp:
            work = Workbench(None, Path(tmp))
            sid = work.review(dict(source="offline", system=json.dumps(self.spec),
                                   snapshots=json.dumps(self.boards)))["id"]
            self.cfg["bindings"][0]["role"] = "=<script>bad</script>"
            data = dict(id=sid, pinmap=json.dumps(self.cfg))
            before = set(Path(tmp).rglob("*"))
            self.assertEqual(work.pincheck(data)["pincheck"]["status"], "ok")
            self.assertEqual(set(Path(tmp).rglob("*")), before)
            saved = work.pincheck(dict(data, export=True))
            out = Path(saved["directory"])
            self.assertNotIn("<script>", (out / "pincheck.html").read_text(encoding="utf8"))
            self.assertIn("'=<script>", (out / "pincheck.csv").read_text(encoding="utf8"))
            self.assertEqual(work._get(sid).spec, self.spec)

    def test_gpio_adc_alias_and_target_missing(self):
        pins = self.boards["P8-PowerHost"]["netlist"]["components"]["c_u1"]["pinInfoMap"]
        pins["30"]["name"] = "GPIO26_ADC0"
        result = self.check("#define LOG_TX 26")
        self.assertEqual(result["rows"][0]["status"], "ok")
        self.cfg["bindings"][1]["target"][0] = "missing"
        result = self.check("#define LOG_TX 26\n#define LOG_RX GPIO26")
        self.assertEqual(result["counts"]["conflict"], 2)

    def test_power_net_is_not_a_signal(self):
        pins = self.boards["P8-PowerHost"]["netlist"]["components"]["c_u1"]["pinInfoMap"]
        pins["30"]["net"] = "GND"
        self.cfg["bindings"][0]["target"] = ["host", "J1", "1"]
        self.assertEqual(self.check()["rows"][0]["issues"][0]["code"], "PIN-06")
        self.assertEqual(self.check()["status"], "conflict")
