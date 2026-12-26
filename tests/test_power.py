from pathlib import Path
import unittest

from eemind.contracts import read_json
from eemind.report import render
from eemind.review import review
from eemind.topology import build

EX = Path(__file__).resolve().parents[1] / "examples/phase2"


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.spec = read_json(EX / "power-budget.json")
        self.d = self.spec["declarations"]

    def check(self):
        graph = build(self.spec, self.boards)
        graph["review"] = review(graph)
        self.html = render(graph)
        return [(f["level"], f["code"]) for row in graph["review"] for f in row["findings"]]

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
