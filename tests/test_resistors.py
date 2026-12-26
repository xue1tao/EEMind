from pathlib import Path
import unittest

from eemind.contracts import read_json
from eemind.report import render
from eemind.review import review
from eemind.topology import build

EX = Path(__file__).resolve().parents[1] / "examples/phase2"


class ResistanceTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.can = read_json(EX / "can.json")
        self.bus = read_json(EX / "i2c-addr-conflict.json")
        self.pullups = []
        for d in self.bus["declarations"]:
            if d["signal"] == "SDA":
                d["pullup"] = dict(ohm=4700, rail="3V3", window_ohm=[2350, 4700])
                self.pullups.append(d["pullup"])

    def check(self, spec):
        graph = build(spec, self.boards)
        graph["review"] = review(graph)
        self.html = render(graph)
        return {f["code"] for row in graph["review"] for f in row["findings"]}

    def test_parallel_pullups_inclusive_limits(self):
        self.assertIn("I2C-11", self.check(self.bus))
        self.assertIn("2350 Ω", self.html)
        self.pullups[0]["ohm"] = None
        self.assertIn("I2C-11", self.check(self.bus))
        self.assertIn("并联上拉 4700 Ω", self.html)

    def test_bad_pullups_do_not_hide_duplicate_address(self):
        self.pullups[0]["ohm"] = 4699
        self.assertTrue({"I2C-10", "I2C-03"} <= self.check(self.bus))
        for pu in self.pullups:
            pu["ohm"] = None
        self.assertTrue({"I2C-09", "I2C-03"} <= self.check(self.bus))

    def test_empty_window_intersection(self):
        self.pullups[0]["window_ohm"] = [5000, 6000]
        self.assertIn("I2C-10", self.check(self.bus))
        self.assertIn("没有交集", self.html)

    def test_mixed_domains_and_missing_information(self):
        self.pullups[1]["rail"] = "<other>"
        self.assertIn("I2C-08", self.check(self.bus))
        self.assertIn("&lt;other&gt;", self.html)
        self.bus["declarations"][1].pop("pullup")
        self.assertIn("I2C-08", self.check(self.bus))

    def test_can_termination(self):
        self.assertEqual(self.check(self.can), {"CAN-04"})
        for value in (None, 60, 240):
            self.can["declarations"][1]["can_termination_ohm"] = value
            self.assertEqual(self.check(self.can), {"CAN-03"})

    def test_can_incomplete_configuration(self):
        self.can["declarations"][1].pop("can_termination_ohm")
        self.assertEqual(self.check(self.can), {"CAN-02"})
        self.can["declarations"][5].pop("can_termination_ohm")
        self.assertEqual(self.check(self.can), set())

    def test_missing_low_line(self):
        self.can["wires"].pop(2)
        self.assertEqual(self.check(self.can), {"CAN-02"})

    def test_invalid_values(self):
        for field, value in (("ohm", 0), ("ohm", False), ("rail", " "), ("window_ohm", [2, 1])):
            old = self.pullups[0][field]
            self.pullups[0][field] = value
            with self.assertRaises(ValueError):
                self.check(self.bus)
            self.pullups[0][field] = old
        self.can["declarations"][2]["can_termination_ohm"] = 120
        with self.assertRaises(ValueError):
            self.check(self.can)
