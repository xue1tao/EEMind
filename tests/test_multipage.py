import unittest
from pathlib import Path

from eemind.contracts import read_json
from eemind.topology import build


class MultiPageTests(unittest.TestCase):
    def setUp(self):
        self.spec = {"boards": [{"id": "main", "project": "EEMind-Main-V2"}]}
        self.data = read_json(Path(__file__).resolve().parents[1] / "examples/phase2/boards.json")
        self.rev = self.data["EEMind-Main-V2"]

    def test_second_page_captured(self):
        g = build(self.spec, self.data)
        self.assertEqual(len(g["pins"]), 16)
        self.assertEqual({p["ref"] for p in g["pins"] if p["page"] == "P2"}, {"J3", "J4"})
        spi = [s for s in g["interfaces"] if s["bus"] == "SPI1"]
        self.assertEqual(len(spi), 2)
        self.assertTrue(all(not s["missing"] for s in spi))

    def test_missing_page(self):
        del self.rev["pageRefs"]["P2"]
        with self.assertRaisesRegex(ValueError, "pageRefs"):
            build(self.spec, self.data)

    def test_missing_in_export(self):
        parts = self.rev["netlist"]["components"]
        parts.pop(next(iter(parts)))
        with self.assertRaisesRegex(ValueError, "page/netlist mismatch"):
            build(self.spec, self.data)

    def test_shared_designator(self):
        self.rev["pageRefs"]["P2"].append("J1")
        with self.assertRaisesRegex(ValueError, "J1.*P1.*P2"):
            build(self.spec, self.data)

    def test_manual_selection_on_page_two(self):
        self.spec["boards"][0]["connectors"] = ["J4"]
        g = build(self.spec, self.data)
        self.assertEqual(len(g["pins"]), 4)
        self.assertEqual({p["page"] for p in g["pins"]}, {"P2"})
