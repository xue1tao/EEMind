from copy import deepcopy
from pathlib import Path
import unittest

from eemind.contracts import read_json
from eemind.report import render
from eemind.review import review
from eemind.topology import build

EX = Path(__file__).resolve().parents[1] / "examples/phase2"


class DigitalReviewTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.spec = read_json(EX / "spi.json")

    def findings(self):
        graph = build(self.spec, self.boards)
        graph["review"] = review(graph)
        self.html = render(graph)
        return [(f["level"], f["code"]) for row in graph["review"] for f in row["findings"]]

    def test_spi_four_wire(self):
        self.assertEqual(self.findings(), [])
        self.assertIn("SPI SCK controller", self.html)

    def test_spi_data_swap(self):
        self.spec = read_json(EX / "spi-swap.json")
        self.assertEqual(self.findings(), [("error", "SPI-01")] * 2)
        self.assertIn("host/J3/2=MISO", self.html)

    def test_spi_one_stale_endpoint_cannot_prove_a_swap(self):
        self.spec = read_json(EX / "spi-swap.json")
        self.spec["declarations"][0]["net"] = "old"
        items = self.findings()
        self.assertEqual(items.count(("error", "SPI-01")), 1)
        self.assertIn(("unknown", "DATA-02"), items)

    def test_spi_missing_and_mixed_roles(self):
        for role in (None, "peripheral"):
            self.spec["declarations"][0].pop("spi_role")
            if role:
                self.spec["declarations"][0]["spi_role"] = role
            self.assertIn(("unknown", "SPI-02"), self.findings())
            self.spec = read_json(EX / "spi.json")

    def test_spi_unwired_select(self):
        self.spec["wires"].pop()
        self.assertIn(("unknown", "SPI-03"), self.findings())

    def test_spi_two_controllers(self):
        for fact in self.spec["declarations"]:
            fact["spi_role"] = "controller"
        self.assertIn(("unknown", "SPI-04"), self.findings())

    def test_spi_split_peers(self):
        other = deepcopy(self.spec)
        for board in other["boards"]:
            board["id"] += "2"
        for wire in other["wires"]:
            for end in wire:
                end[0] += "2"
        for fact in other["declarations"]:
            fact["endpoint"][0] += "2"
        a, b = self.spec["wires"][3], other["wires"][3]
        a[1], b[1] = b[1], a[1]
        for key in other:
            self.spec[key].extend(other[key])
        self.assertIn(("unknown", "SPI-06"), self.findings())

    def test_spi_shared_select_and_return_signal(self):
        self.spec["boards"][0]["connectors"].append("J4")
        self.spec["boards"].append(dict(self.spec["boards"][1], id="third"))
        for fact in deepcopy(self.spec["declarations"]):
            if fact["endpoint"][0] == "host":
                fact["endpoint"][1] = "J4"
            else:
                fact["endpoint"][0] = "third"
            self.spec["declarations"].append(fact)
        for n in "1234":
            self.spec["wires"].append([["host", "J4", n], ["third", "J3", n]])
        self.assertEqual(self.findings().count(("unknown", "SPI-05")), 2)

    def gpio(self, left, right):
        # Synthetic net names only in memory. Never edit the captured board file.
        snap = self.boards["EEMind-Main-V2"]
        snap["netlist"]["components"]["gge3"]["pinInfoMap"]["1"]["net"] = "GPIO1"
        ends = self.spec["wires"][0]
        self.spec["wires"] = [ends]
        self.spec["declarations"] = []
        for ep, mode in zip(ends, (left, right)):
            fact = dict(endpoint=ep, net="GPIO1", protocol="GPIO", source="test", signal=mode)
            if mode in ("push_pull", "open_drain"):
                fact.update(signal="OUT", drive=mode)
            self.spec["declarations"].append(fact)
        return self.findings()

    def test_gpio_output_input(self):
        self.assertEqual(self.gpio("push_pull", "IN"), [])
        self.assertIn("GPIO OUT push_pull", self.html)

    def test_gpio_push_pull_contention(self):
        for drive in ("push_pull", "open_drain"):
            self.assertEqual(self.gpio("push_pull", drive), [("error", "GPIO-02")])

    def test_gpio_unknown_drive_or_direction(self):
        for mode in ("OUT", "BIDIR"):
            self.assertEqual(self.gpio(mode, "push_pull"), [("unknown", "GPIO-01")])

    def test_gpio_open_drain_and_no_driver(self):
        self.assertEqual(self.gpio("open_drain", "open_drain"), [("unknown", "GPIO-03")])
        self.assertEqual(self.gpio("IN", "IN"), [("unknown", "GPIO-04")])

    def test_reject_invalid_or_irrelevant_metadata(self):
        for field, value in (("spi_role", "master"), ("drive", "push_pull")):
            self.spec = read_json(EX / "spi.json")
            self.spec["declarations"][0][field] = value
            with self.assertRaisesRegex(ValueError, field):
                self.findings()
        self.gpio("IN", "IN")
        self.spec["declarations"][0]["drive"] = "open_drain"
        with self.assertRaisesRegex(ValueError, "drive"):
            self.findings()
