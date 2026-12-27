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

    def strict_run(self):
        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "system.json"
            manifest.write_text(json.dumps(self.spec, ensure_ascii=False), encoding="utf8")
            return subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "topology",
                 "--system", str(manifest), "--snapshots", str(EX / "boards.json"), "--strict"],
                cwd=folder, env={**os.environ, "PYTHONPATH": str(ROOT)},
                capture_output=True, encoding="utf8",
            )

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
        proc = self.strict_run()
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("PWR-07", proc.stdout)
        self.assertIn("PWR-08", proc.stdout)
        self.assertIn("至少超出 150 mA", proc.stdout)

    def test_partial_load_below_equal_and_over_limit(self):
        for load, overloaded in ((0, False), (320, False), (499, False), (500, False), (501, True)):
            with self.subTest(load=load):
                self.spec = read_json(EX / "power-budget.json")
                self.d = self.spec["declarations"]
                self.d[2]["load_ma"] = load
                self.d[3].pop("load_ma")
                findings = self.check()
                self.assertNotIn("余量", self.html)
                if overloaded:
                    self.assertEqual(findings, [("unknown", "PWR-07"), ("error", "PWR-08")])
                    self.assertEqual([r["status"] for r in self.rows], ["error"])
                    self.assertIn(f"至少超出 {load - 500} mA", self.rows[0]["findings"][1]["reason"])
                else:
                    self.assertEqual(findings, [("unknown", "PWR-07")])
                    self.assertEqual([r["status"] for r in self.rows], ["unknown"])
                    if load == 500:
                        proc = self.strict_run()
                        self.assertEqual(proc.returncode, 3, proc.stderr)
                        self.assertIn("PWR-07", proc.stdout)
                        self.assertNotIn("PWR-08", proc.stdout)
                        self.assertNotIn("PWR-09", proc.stdout)

    def test_partial_load_deduplicates_repeated_net_taps(self):
        for load, overloaded in ((320, False), (500, False), (650, True)):
            with self.subTest(load=load):
                self.spec = read_json(EX / "power-budget.json")
                self.d = self.spec["declarations"]
                self.d[2]["load_ma"] = load
                self.d[3].pop("load_ma")
                self.spec["wires"].append([["sensor", "J2", "4"], ["comm", "J2", "4"]])
                self.d.append(dict(self.d[2], endpoint=["comm", "J2", "4"]))
                self.d.append(dict(self.d[3], endpoint=["sensor", "J2", "4"]))
                findings = self.check()
                self.assertNotIn("余量", self.html)
                if overloaded:
                    self.assertEqual(findings, [("unknown", "PWR-07"), ("error", "PWR-08")])
                    self.assertEqual([r["status"] for r in self.rows], ["error"])
                    reason = self.rows[0]["findings"][1]["reason"]
                    self.assertIn("已知 1 路负载合计 650 mA", reason)
                    self.assertIn("至少超出 150 mA", reason)
                    self.assertIn("另有 1 路未提供负载", reason)
                else:
                    self.assertEqual(findings, [("unknown", "PWR-07")])
                    self.assertEqual([r["status"] for r in self.rows], ["unknown"])

    def test_partial_load_sums_distinct_board_instances(self):
        self.spec["boards"].append({"id": "comm2", "project": "EEMind-Comm"})
        self.spec["wires"].append([["comm", "J2", "4"], ["comm2", "J1", "4"]])
        self.d[3].pop("load_ma")
        self.d.append(dict(self.d[2], endpoint=["comm", "J2", "4"]))
        self.d.append(dict(self.d[2], endpoint=["comm2", "J1", "4"], load_ma=230))
        self.assertEqual(self.check(), [("unknown", "PWR-07"), ("error", "PWR-08")])
        self.assertEqual([r["status"] for r in self.rows], ["error"])
        reason = self.rows[0]["findings"][1]["reason"]
        self.assertIn("已知 2 路负载合计 550 mA", reason)
        self.assertIn("至少超出 50 mA", reason)
        self.assertIn("另有 1 路未提供负载", reason)

    def test_partial_load_guards_untrusted_or_ambiguous_groups(self):
        # Missing terminal declaration (DATA-01)
        with self.subTest(case="missing_declaration"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            self.d[2]["load_ma"] = 650
            self.d.pop(3)
            self.assertEqual(self.check(), [("unknown", "DATA-01"), ("unknown", "PWR-07")])
            self.assertEqual([r["status"] for r in self.rows], ["unknown"])

        # Stale terminal declaration (DATA-02)
        with self.subTest(case="stale_declaration"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            self.d[2]["load_ma"] = 650
            self.d[3].pop("load_ma")
            self.d[3]["net"] = "old"
            self.assertEqual(self.check(), [("unknown", "DATA-02"), ("unknown", "PWR-07")])
            self.assertEqual([r["status"] for r in self.rows], ["unknown"])

        # Conflicting terminal declaration (DATA-03)
        with self.subTest(case="conflict_declaration"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            self.d[2]["load_ma"] = 650
            self.d[3] = {
                "endpoint": ["sensor", "J1", "4"], "net": "VCC_3V3",
                "protocol": "POWER", "signal": "GND", "source": "测试假设，名称冲突",
            }
            self.assertEqual(self.check(), [("unknown", "DATA-03"), ("unknown", "PWR-07")])
            self.assertEqual([r["status"] for r in self.rows], ["unknown"])

        # Conflicting declarations on taps of the same sink rail (PWR-06)
        with self.subTest(case="conflicting_sink_taps"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            self.d[2]["load_ma"] = 650
            self.d[3].pop("load_ma")
            self.spec["wires"].append([["sensor", "J2", "4"], ["comm", "J2", "4"]])
            self.d.append(dict(self.d[2], endpoint=["comm", "J2", "4"], load_ma=320))
            self.d.append(dict(self.d[3], endpoint=["sensor", "J2", "4"]))
            self.assertEqual(self.check(), [("unknown", "PWR-06")])
            self.assertEqual([r["status"] for r in self.rows], ["unknown"])

        # Conflicting declarations on taps of the same source rail (PWR-06)
        with self.subTest(case="conflicting_source_taps"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            self.d[0]["max_current_ma"] = 600
            self.d[2]["load_ma"] = 650
            self.d[3].pop("load_ma")
            self.assertEqual(self.check(), [("unknown", "PWR-06")])
            self.assertEqual([r["status"] for r in self.rows], ["unknown"])

        # Multiple sources (PWR-02)
        with self.subTest(case="multiple_sources"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            self.d[2]["load_ma"] = 650
            self.d[3].pop("load_ma")
            self.spec["boards"].append({"id": "aux", "project": "EEMind-Power"})
            self.spec["wires"].append([["comm", "J2", "4"], ["aux", "J1", "4"]])
            self.d.append(dict(self.d[2], endpoint=["comm", "J2", "4"]))
            self.d.append(dict(self.d[0], endpoint=["aux", "J1", "4"]))
            self.assertEqual(self.check(), [("unknown", "PWR-02")])
            self.assertEqual([r["status"] for r in self.rows], ["unknown"])

        # Missing source limit
        with self.subTest(case="missing_source_limit"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            self.d[0].pop("max_current_ma")
            self.d[1].pop("max_current_ma")
            self.d[2]["load_ma"] = 650
            self.d[3].pop("load_ma")
            self.assertEqual(self.check(), [("unknown", "PWR-07")])
            self.assertEqual([r["status"] for r in self.rows], ["unknown"])

        # Both sinks omit load_ma while source has max_current_ma
        with self.subTest(case="all_sinks_missing_load"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            self.d[2].pop("load_ma")
            self.d[3].pop("load_ma")
            self.assertEqual(self.check(), [("unknown", "PWR-07")])
            self.assertEqual([r["status"] for r in self.rows], ["unknown"])
            self.assertNotIn("余量", self.html)

        # Same sink rail declares load_ma on one tap and omits it on another (PWR-06)
        with self.subTest(case="sink_tap_missing_load_conflict"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            self.d[2]["load_ma"] = 650
            self.d[3].pop("load_ma")
            self.spec["wires"].append([["sensor", "J2", "4"], ["comm", "J2", "4"]])
            tap = dict(self.d[2], endpoint=["comm", "J2", "4"])
            tap.pop("load_ma")
            self.d.append(tap)
            self.d.append(dict(self.d[3], endpoint=["sensor", "J2", "4"]))
            self.assertEqual(self.check(), [("unknown", "PWR-06")])
            self.assertEqual([r["status"] for r in self.rows], ["unknown"])

        # Voltage-only manifest (no current fields at all)
        with self.subTest(case="voltage_only"):
            self.spec = read_json(EX / "power-budget.json")
            self.d = self.spec["declarations"]
            for item in self.d:
                item.pop("max_current_ma", None)
                item.pop("load_ma", None)
            self.assertEqual(self.check(), [])
            self.assertEqual([r["status"] for r in self.rows], ["no_conflict"])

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
