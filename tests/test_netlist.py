import json
import unittest
from pathlib import Path

from eemind.netlist import check_connections, pins_for


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "phase1"


class NetlistTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((EXAMPLE / "netlist.json").read_text(encoding="utf8"))
        self.expected = json.loads((EXAMPLE / "expected.json").read_text(encoding="utf8"))
        self.j1 = self.data["components"]["gge1"]
        self.pin = self.j1["pinInfoMap"]["2"]

    def extract(self):
        return pins_for(self.data, list(self.expected))

    def test_verified_sample(self):
        pins = self.extract()
        self.assertEqual(len(pins), 8)
        self.assertEqual({p.supplier_part for p in pins}, {"C124378"})
        self.assertEqual(len({p.net for p in pins}), 4)
        check_connections(pins, self.expected)

    def test_name_is_not_number(self):
        self.pin["name"] = "TX"
        self.assertEqual(self.extract()[1].number, "2")
        self.assertEqual(self.extract()[1].name, "TX")

    def test_unknown_net_not_a_pass(self):
        self.pin["net"] = ""
        self.assertIsNone(self.extract()[1].net)
        with self.assertRaisesRegex(ValueError, "J1.2"):
            check_connections(self.extract(), self.expected)

    def test_swapped(self):
        self.pin["net"] = "UART_RX"
        with self.assertRaisesRegex(ValueError, "J1.2.*UART_TX.*UART_RX"):
            check_connections(self.extract(), self.expected)

    def test_missing_net_field(self):
        del self.pin["net"]
        with self.assertRaisesRegex(ValueError, "net field"):
            self.extract()

    def test_ambiguous(self):
        self.data["components"]["other"] = self.j1
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            self.extract()

    def test_missing_connector(self):
        with self.assertRaisesRegex(ValueError, "J9"):
            pins_for(self.data, ["J9"])

    def test_pin_mismatch(self):
        self.pin["number"] = "3"
        with self.assertRaisesRegex(ValueError, "pin number"):
            self.extract()

    def test_future_schema(self):
        self.data["version"] = "3.0.0"
        with self.assertRaisesRegex(ValueError, "version"):
            self.extract()

    def test_no_false_empty_success(self):
        del self.j1["pinInfoMap"]
        with self.assertRaisesRegex(ValueError, "pinInfoMap"):
            self.extract()
