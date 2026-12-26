import copy
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from eemind.contracts import read_json
from eemind.report import render
from eemind.review import review
from eemind.topology import build


ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


class I2CWiringReviewTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.straight = read_json(EX / "i2c.json")
        self.swapped = read_json(EX / "i2c-swap.json")

    def test_straight_through_confirms_order_with_scope_note(self):
        graph = build(self.straight, self.boards)
        rows = review(graph)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r["status"] == "no_conflict" for r in rows))
        info = [f for r in rows for f in r["findings"]]
        self.assertEqual([f["code"] for f in info], ["I2C-02", "I2C-02"])
        self.assertTrue(all(f["level"] == "info" for f in info))
        for item in info:
            self.assertIn("地址", item["reason"])
            self.assertIn("上拉", item["reason"])
            self.assertNotIn("通过", item["reason"])

    def test_swapped_sda_scl_reports_error_with_endpoints(self):
        graph = build(self.swapped, self.boards)
        rows = review(graph)
        errors = [r for r in rows if r["status"] == "error"]
        self.assertEqual(len(errors), 2)
        reasons = [f["reason"] for r in errors for f in r["findings"] if f["code"] == "I2C-01"]
        self.assertEqual(len(reasons), 2)
        self.assertTrue(any("sensor_a/J1/2" in r and "sensor_b/J1/3" in r for r in reasons))
        self.assertTrue(any("sensor_b/J1/2" in r and "sensor_a/J1/3" in r for r in reasons))

    def test_unwired_same_name_boards_have_no_false_positive(self):
        spec = copy.deepcopy(self.straight)
        spec["wires"] = []
        self.assertEqual(review(build(spec, self.boards)), [])

        # Add a third unwired EEMind-Sensor board with declarations alongside two wired boards.
        spec = copy.deepcopy(self.straight)
        spec["boards"].append({"id": "sensor_c", "project": "EEMind-Sensor"})
        spec["declarations"].extend([
            {"endpoint": ["sensor_c", "J1", "2"], "net": "I2C_SDA",
             "protocol": "I2C", "signal": "SDA", "source": "测试假设"},
            {"endpoint": ["sensor_c", "J1", "3"], "net": "I2C_SCL",
             "protocol": "I2C", "signal": "SCL", "source": "测试假设"},
        ])
        rows = review(build(spec, self.boards))
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r["status"] == "no_conflict" for r in rows))
        self.assertTrue(all("sensor_c" not in "/".join(ep) for r in rows for ep in r["endpoints"]))

    def test_missing_declaration_marks_unknown_and_no_wiring_confirmation(self):
        spec = copy.deepcopy(self.straight)
        spec["declarations"] = [d for d in spec["declarations"]
                                if d["endpoint"] != ["sensor_b", "J1", "2"]]
        rows = review(build(spec, self.boards))
        sda_row = next(r for r in rows if ["sensor_a", "J1", "2"] in r["endpoints"])
        self.assertEqual(sda_row["status"], "unknown")
        self.assertEqual([f["code"] for f in sda_row["findings"]], ["DATA-01"])

    def test_stale_declaration_marks_unknown_without_false_i2c_error(self):
        boards = copy.deepcopy(self.boards)
        boards["EEMind-Sensor"]["netlist"]["components"]["gge1"]["pinInfoMap"]["2"]["net"] = "I2C_SDA_V2"
        rows = review(build(self.swapped, boards))
        for pin in (["sensor_a", "J1", "2"], ["sensor_b", "J1", "2"]):
            row = next(r for r in rows if pin in r["endpoints"])
            self.assertEqual(row["status"], "unknown")
            self.assertEqual([f["code"] for f in row["findings"]], ["DATA-02"])

    def test_conflicting_declaration_marks_unknown(self):
        spec = copy.deepcopy(self.straight)
        for decl in spec["declarations"]:
            if decl["endpoint"] == ["sensor_b", "J1", "2"]:
                decl["signal"] = "SCL"
        rows = review(build(spec, self.boards))
        sda_row = next(r for r in rows if ["sensor_b", "J1", "2"] in r["endpoints"])
        self.assertEqual(sda_row["status"], "unknown")
        self.assertEqual([f["code"] for f in sda_row["findings"]], ["DATA-03"])

    def test_cli_strict_and_html_for_i2c_wiring(self):
        for name, expected_code, expected_text in [
            ("i2c", 0, "I2C-02"),
            ("i2c-swap", 2, "I2C-01"),
        ]:
            with self.subTest(case=name), TemporaryDirectory() as folder:
                proc = subprocess.run(
                    [sys.executable, "-X", "utf8", "-m", "eemind", "topology",
                     "--system", str(EX / f"{name}.json"), "--strict"],
                    cwd=folder, env={**os.environ, "PYTHONPATH": str(ROOT)},
                    capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(proc.returncode, expected_code, proc.stderr)
                self.assertIn(expected_text, proc.stdout)
                html_files = list(Path(folder).glob("artifacts/*/topology.html"))
                self.assertEqual(len(html_files), 1)
                html = html_files[0].read_text(encoding="utf-8")
                self.assertIn(expected_text, html)
                if name == "i2c":
                    self.assertIn("未检查", html)

    def test_render_direct_includes_i2c_findings(self):
        graph = build(self.swapped, self.boards)
        graph["review"] = review(graph)
        html = render(graph)
        self.assertIn("I2C-01", html)
        self.assertIn("sensor_a/J1/2", html)
        self.assertIn("sensor_b/J1/3", html)
