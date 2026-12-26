import unittest

from eemind.interfaces import identify, hint, annotate


class InterfaceTests(unittest.TestCase):
    def test_aliases(self):
        for name, expected in {
            "uart_tx": ("UART", "", "TX"), "USART2-RXD": ("UART", "2", "RX"),
            "TXD": ("UART", "", "TX"), "CAN1H": ("CAN", "1", "H"),
            "CAN_L": ("CAN", "", "L"), "I2C2_SCL": ("I2C", "2", "SCL"),
            "SPI3_SCLK": ("SPI", "3", "SCK"), "GPIO_7": ("GPIO", "", "GPIO_7"),
            "+5V": ("POWER", "", "RAIL"), "VCC_3V3": ("POWER", "", "RAIL")
        }.items():
            with self.subTest(name=name):
                self.assertEqual(identify(name), expected)

    def test_avoid_substrings(self):
        for name in ["CTX", "H", "L", "TX_LED", "GNDSENSE", "VCC_EN", "CAN_TX", "1", None]:
            self.assertIsNone(identify(name))

    def test_conflicting_pin_and_net(self):
        for name in ("RX", "CAN_H", "UART2_TX"):
            result = hint({"name": name, "net": "UART1_TX"})
            self.assertEqual(result["status"], "ambiguous")
            self.assertEqual(len(result["evidence"]), 2)

    def test_unknown_and_numbered(self):
        self.assertEqual(hint({"net": None, "name": "1"})["status"], "unknown")
        self.assertEqual(hint({"net": "UART3_TX", "name": "TX"})["bus"], "UART3")

    def test_no_mixing_buses_or_connectors(self):
        pins = [{"board": "a", "ref": ref, "number": str(i), "name": str(i), "net": net}
                for i, (ref, net) in enumerate([("J1", "UART1_TX"), ("J1", "UART2_RX"),
                                                ("J2", "UART1_RX"), ("J2", "UART1_RX")])]
        buses = annotate(pins)
        self.assertEqual([b["missing"] for b in buses], [["RX"], ["TX"], ["TX"]])
        self.assertEqual(buses[-1]["duplicates"], ["RX"])

    def test_name_alone_is_only_a_hint(self):
        result = hint({"net": "VCC_12V", "name": "3"})
        self.assertNotIn("voltage", result)
        self.assertEqual(result["status"], "candidate")
