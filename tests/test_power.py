import json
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


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.spec = read_json(EX / "power-budget.json")
        self.d = self.spec["declarations"]

    def check(self):
        graph = build(self.spec, self.boards)
        graph["review"] = review(graph)
        self.rows = graph["review"]
        self.html = render(graph)
        return [(f["level"], f["code"]) for row in self.rows for f in row["findings"]]

    def test_same_supply_two_headers(self):
        self.assertEqual(self.check(), [("error", "PWR-08")])
        self.assertIn("缺口 50 mA", self.html)
        self.assertIn("负载 230 mA", self.html)

    def test_exact_budget(self):
        self.d[3]["load_ma"] = 180
        self.assertEqual(self.check(), [("info", "PWR-09")])
        self.assertIn("余量 0 mA", self.html)

    def test_missing_budget(self):
        self.d[3].pop("load_ma")
        self.assertEqual(self.check(), [("unknown", "PWR-07")])

    def test_partial_load_known_overload(self):
        self.d[2]["load_ma"] = 650
        self.d[3].pop("load_ma")
        self.assertEqual(self.check(), [("unknown", "PWR-07"), ("error", "PWR-08")])
        self.assertEqual([r["status"] for r in self.rows], ["error"])
        reasons = {f["code"]: f["reason"] for f in self.rows[0]["findings"]}
        self.assertIn("已知 1 路", reasons["PWR-08"])
        self.assertIn("650 mA", reasons["PWR-08"])
        self.assertIn("500 mA", reasons["PWR-08"])
        self.assertIn("至少超出 150 mA", reasons["PWR-08"])
        self.assertIn("未提供负载", reasons["PWR-08"])
        self.assertIn("总额未确定", reasons["PWR-08"])
        self.assertNotIn("2 路合计", reasons["PWR-08"])
        self.assertNotIn("为零", reasons["PWR-08"])
        self.assertNotIn("缺口", reasons["PWR-08"])
        self.assertNotIn("余量", self.html)
        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "partial-overload.json"
            manifest.write_text(json.dumps(self.spec, ensure_ascii=False), encoding="utf8")
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "topology",
                 "--system", str(manifest), "--snapshots", str(EX / "boards.json"), "--strict"],
                cwd=folder, env={**os.environ, "PYTHONPATH": str(ROOT)},
                capture_output=True, encoding="utf8",
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn("PWR-07", proc.stdout)
            self.assertIn("PWR-08", proc.stdout)
            self.assertIn("至少超出 150 mA", proc.stdout)

    def test_voltage_and_overload(self):
        self.d[2]["range_v"] = [4, 5]
        self.assertEqual(self.check(), [("error", "PWR-05"), ("error", "PWR-08")])

    def test_conflicting_taps(self):
        self.d[0]["max_current_ma"] = 600
        self.assertEqual(self.check(), [("unknown", "PWR-06")])

    def test_no_double_count_for_repeated_sink(self):
        self.spec["boards"].pop()
        self.spec["wires"][1][1] = ["comm", "J2", "4"]
        self.d[-1] = dict(self.d[2], endpoint=["comm", "J2", "4"])
        self.assertEqual(self.check(), [("info", "PWR-09")])
        self.assertIn("余量 180 mA", self.html)

    def test_stale_budget(self):
        self.d[3]["net"] = "old"
        self.assertEqual(self.check(), [("unknown", "DATA-02"), ("unknown", "PWR-07")])

    def test_reject_invalid_current(self):
        for index, key, value in [(0, "max_current_ma", 0), (3, "load_ma", -1),
                                  (3, "load_ma", True), (3, "load_ma", 0.5),
                                  (1, "load_ma", 1), (2, "max_current_ma", 1)]:
            with self.subTest(field=key, value=value):
                original = self.d[index].copy()
                self.d[index][key] = value
                with self.assertRaisesRegex(ValueError, key):
                    self.check()
                self.d[index] = original
