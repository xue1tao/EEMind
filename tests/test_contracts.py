import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eemind.contracts import attach, read_json
from eemind.interfaces import annotate


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.pin = dict(board="a", ref="J1", number="1", net="VCC_5V", name="1")
        annotate([self.pin])
        self.fact = dict(endpoint=["a", "J1", "1"], net="VCC_5V", protocol="POWER",
                         signal="SOURCE", source="fixture spec", range_v=[4.8, 5.2])

    def test_source_and_bounds(self):
        attach([self.pin], [self.fact])
        result = self.pin["declaration"]
        self.assertEqual(result["status"], "declared")
        self.assertEqual(result["source"], "fixture spec")
        self.assertEqual(result["range_v"], [4.8, 5.2])

    def test_old_net(self):
        self.pin["net"] = "VCC_12V"
        attach([self.pin], [self.fact])
        self.assertEqual(self.pin["declaration"]["status"], "stale")

    def test_contradiction(self):
        self.fact.pop("range_v")
        self.fact["signal"] = "GND"
        attach([self.pin], [self.fact])
        self.assertEqual(self.pin["declaration"]["status"], "conflict")

    def test_range_format(self):
        for bounds in (None, [True, 1], [5, 3], ["3", 5], [1], [1, float("inf")]):
            with self.subTest(bounds=bounds), self.assertRaisesRegex(ValueError, "range_v"):
                attach([self.pin], [dict(self.fact, range_v=bounds)])

    def test_missing_reference_or_source(self):
        for change in (dict(endpoint=["b","J1","1"]), dict(source="  "),
                       dict(endpoint=["a","J1",1]), dict(signal="UNKNOWN"), dict(volt=3)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                attach([self.pin], [dict(self.fact, **change)])

    def test_reject_double_declaration(self):
        with self.assertRaisesRegex(ValueError, "Duplicate declaration"):
            attach([self.pin], [self.fact, self.fact])

    def test_duplicate_json_field_rejected(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "wrong.json"
            path.write_text('{"A":{"net":"TX","net":"RX"}}', encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Duplicate JSON key net"):
                read_json(path)
