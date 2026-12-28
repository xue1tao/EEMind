"""Unit tests for P8.4 intelligent fault diagnosis."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from eemind.contracts import read_json
from eemind.diagnose import diagnose, export_diagnosis
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


class DiagnoseTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")

    def test_uart_swap_deduplication_and_exact_localization(self):
        spec = read_json(EX / "upgrade.json")
        graph = build(spec, self.boards)
        rep = diagnose(graph, spec, self.boards)
        self.assertEqual(rep["overall_status"], "fault")
        self.assertGreaterEqual(rep["counts"]["dedup_saved"], 1)
        uart_diag = next(d for d in rep["diagnoses"] if d["category"] == "uart_swap")
        self.assertEqual(uart_diag["priority"], "P0")
        self.assertIn("UART-01", uart_diag["rule_codes"])
        self.assertIn("UART-02", uart_diag["rule_codes"])
        self.assertEqual(uart_diag["location"]["boards"], ["comm", "main"])
        self.assertEqual(uart_diag["location"]["ports"], ["comm/J1", "main/J1"])
        self.assertEqual(uart_diag["location"]["wire_ids"], ["W02", "W03"])
        self.assertTrue(uart_diag["facts"])
        self.assertTrue(uart_diag["possible_causes"])
        self.assertTrue(uart_diag["recommendations"])
        self.assertTrue(uart_diag["verification_steps"])

    def test_multi_fault_injection_partial_fix_keeps_other_faults_visible(self):
        # Inject 3 independent issues simultaneously:
        # (1) UART swap (W02/W03)
        # (2) 5V -> 3.3V power overload (320 mA > 310 mA)
        # (3) Missing datasheet page
        spec = read_json(EX / "upgrade.json")
        # Limit connectors to J1 so unwired J2/J3/J4 don't add unrelated noise
        for b in spec["boards"]:
            b["connectors"] = ["J1"]
        # Add max_current_ma on main/J1/4 (matching BUCK-3V3) and load_ma on comm/J1/4
        for d in spec["declarations"]:
            if d["endpoint"] == ["main", "J1", "4"]:
                d["max_current_ma"] = 1000
            if d["endpoint"] == ["comm", "J1", "4"]:
                d["load_ma"] = 300
        spec["power_tree"] = {
            "sources": [{"id": "SRC-5V", "board": "main", "net": "VCC_5V", "voltage_v": 5.0,
                         "max_current_ma": 310.0, "source": "测试前级"}],
            "converters": [{"id": "BUCK-3V3", "board": "main", "part_number": "MP1584EN",
                            "topology": "buck", "input_net": "VCC_5V", "output_net": "VCC_3V3",
                            "vin_v": 5.0, "vout_v": 3.3, "efficiency": 0.90, "max_current_ma": 1000, "source": "测试"}],
            "loads": [{"id": "LD-5V", "board": "main", "net": "VCC_5V", "load_ma": 100, "source": "测试"}],
        }
        spec["datasheets"] = [{
            "doc_id": "DS-MISS", "part_number": "U_TEST", "package": "SOIC-8",
            "doc_version": "Rev.1", "missing_pages": ["p.4"], "parameters": [],
        }]

        rep1 = diagnose(build(spec, self.boards), spec, self.boards)
        cats1 = {d["category"] for d in rep1["diagnoses"]}
        self.assertIn("uart_swap", cats1)
        self.assertIn("power_overload", cats1)
        self.assertIn("missing_or_unknown", cats1)
        # Priority ordering: P0 items precede P2 items
        priorities = [d["priority"] for d in rep1["diagnoses"]]
        self.assertEqual(priorities, sorted(priorities))

        # Fix ONLY UART swap (swap W02/W03 endpoints on comm) -> UART disappears, overload & missing stay!
        spec2 = deepcopy(spec)
        spec2["wires"][1] = [["main", "J1", "2"], ["comm", "J1", "3"]]
        spec2["wires"][2] = [["main", "J1", "3"], ["comm", "J1", "2"]]
        # Intentionally pass stale graph["review"] to verify diagnose() recomputes freshly!
        g2 = build(spec2, self.boards)
        g2["review"] = [{"group": 1, "endpoints": [], "status": "error",
                         "findings": [{"level": "error", "code": "STALE-CACHE", "reason": "should be ignored"}]}]
        rep2 = diagnose(g2, spec2, self.boards)
        cats2 = {d["category"] for d in rep2["diagnoses"]}
        self.assertNotIn("uart_swap", cats2)
        self.assertIn("power_overload", cats2)
        self.assertIn("missing_or_unknown", cats2)
        self.assertFalse(any("STALE-CACHE" in d["rule_codes"] for d in rep2["diagnoses"]))

        # Now fix overload & missing datasheet too -> healthy!
        spec3 = deepcopy(spec2)
        spec3["power_tree"]["sources"][0]["max_current_ma"] = 500.0
        spec3.pop("datasheets")
        rep3 = diagnose(build(spec3, self.boards), spec3, self.boards)
        self.assertEqual(rep3["overall_status"], "healthy")
        self.assertEqual(rep3["counts"]["total"], 0)

    def test_insufficient_evidence_never_asserts_single_cause(self):
        spec = read_json(EX / "i2c-addr-incomplete.json")
        rep = diagnose(build(spec, self.boards), spec, self.boards)
        self.assertEqual(rep["overall_status"], "incomplete")
        self.assertGreaterEqual(rep["counts"]["P2"], 1)
        for d in rep["diagnoses"]:
            self.assertFalse(d["single_cause_asserted"])
            self.assertGreaterEqual(len(d["possible_causes"]), 2)
            self.assertIn("不足以断言唯一原因", d["uncertainty_note"])

    def test_cli_strict_exit_codes_and_exports(self):
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env = {**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": tmp}
            # Fault -> exit 2
            p2 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "diagnose",
                 "--system", str(EX / "upgrade.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p2.returncode, 2, p2.stdout + p2.stderr)
            # Incomplete -> exit 3
            p3 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "diagnose",
                 "--system", str(EX / "i2c-addr-incomplete.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p3.returncode, 3, p3.stdout + p3.stderr)
            # Healthy (spi.json only selects J3 and has complete declarations + no conflicts) -> exit 0
            p0 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "diagnose",
                 "--system", str(EX / "spi.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p0.returncode, 0, p0.stdout + p0.stderr)
            runs = list(tmp_path.glob("diagnose-*"))
            self.assertEqual(len(runs), 3)
            for r in runs:
                self.assertTrue((r / "diagnosis.json").is_file())
                self.assertTrue((r / "diagnosis.csv").is_file())
                self.assertTrue((r / "diagnosis.html").is_file())


if __name__ == "__main__":
    unittest.main()
