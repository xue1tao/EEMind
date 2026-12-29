"""Regression cases for package, peripheral remapping and AF evidence."""
from pathlib import Path
import unittest

from eemind.contracts import read_json
from eemind.cubemx import analyze_ioc
from eemind.topology import build

DATA = Path(__file__).resolve().parents[1] / "examples/p8"


def project(pins, device="STM32F103C8T6", package="LQFP48", extra=""):
    lines = [f"Mcu.CPN={device}", f"Mcu.Package={package}", f"Mcu.PinsNb={len(pins)}"]
    for index, (pin, signal) in enumerate(pins):
        lines.extend([f"Mcu.Pin{index}={pin}", f"{pin}.Signal={signal}"])
    return "\n".join(lines + [extra])


class MatrixTests(unittest.TestCase):
    def matrix(self, *args, **kwargs):
        return analyze_ioc(project(*args, **kwargs))["matrix"]

    def test_matrix_only_report_does_not_require_a_netlist(self):
        text = (DATA / "host.ioc").read_text()
        result = analyze_ioc(text, matrix_only=True)
        self.assertEqual(result["status"], "ok")
        self.assertIsNone(result["pinmap"])
        self.assertEqual(result["pins"][0]["pad"], "30")
        self.assertEqual(analyze_ioc(text)["status"], "unknown")

    def test_f1_consistent_and_mixed_remaps(self):
        pair = [("PB6", "USART1_TX"), ("PB7", "USART1_RX")]
        result = self.matrix(pair)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["pins"][0]["compatible"], ["USART1_REMAP1"])
        pair[1] = ("PA10", "USART1_RX")
        result = self.matrix(pair)
        self.assertEqual(result["status"], "conflict")
        self.assertTrue(all(p["issues"][0]["code"] == "MUX-06" for p in result["pins"]))

    def test_timer_intersection(self):
        pins = [("PA15", "TIM2_CH1"), ("PA2", "TIM2_CH3")]
        self.assertEqual(self.matrix(pins)["pins"][0]["compatible"], ["TIM2_REMAP1"])
        pins[1] = ("PA1", "TIM2_CH2")
        self.assertEqual(self.matrix(pins)["status"], "conflict")

    def test_g0_af_and_shared_pad(self):
        g0 = dict(device="STM32G071RBT6", package="LQFP64")
        pins = [("PA9", "USART1_TX"), ("PB7", "USART1_RX")]
        result = self.matrix(pins, **g0)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["pins"][0]["choices"], ["GPIO_AF1_USART1"])
        self.assertEqual(result["pins"][1]["choices"], ["GPIO_AF0_USART1"])
        bad = self.matrix(pins, extra="PA9.GPIO_AF=AF0", **g0)
        self.assertEqual(bad["pins"][0]["issues"][0]["code"], "MUX-04")
        aliases = [("PA9 [PA11]", "USART1_TX"), ("PA11 [PA9]", "SPI1_MISO")]
        result = self.matrix(aliases, **g0)
        self.assertEqual([p["pad"] for p in result["pins"]], ["43", "43"])
        self.assertEqual(result["counts"], {"conflict": 2})

    def test_shared_exti_and_peripheral_signal(self):
        for pins in ([("PA1", "GPIO_EXTI1"), ("PB1", "GPIO_EXTI1")],
                     [("PA9", "USART1_TX"), ("PB6", "USART1_TX")]):
            self.assertEqual(self.matrix(pins)["counts"], {"conflict": 2})
        self.assertEqual(self.matrix([("PA1", "GPIO_EXTI2")])["status"], "conflict")

    def test_modes_and_incomplete_peripheral(self):
        pins = [("PA9", "USART1_TX")]
        self.assertEqual(self.matrix(pins, extra="USART1.Mode=MODE_TX_RX")["status"], "unknown")
        self.assertEqual(self.matrix(pins, extra="USART1.Mode=MODE_RX")["status"], "conflict")
        self.assertEqual(self.matrix([("PB6", "I2C1_SCL")])["status"], "unknown")

    def test_debug_aliases_and_unassigned_uart(self):
        pins = [("PA13", "SYS_SWDIO"), ("PA14", "SYS_SWCLK")]
        self.assertEqual(self.matrix(pins)["status"], "ok")
        self.assertEqual(self.matrix(pins, extra="USART1.Mode=MODE_TX_RX")["status"], "unknown")

    def test_model_and_package_boundaries(self):
        pins = [("PA9", "USART1_TX")]
        self.assertEqual(self.matrix(pins, device="STM32F401CCU6")["status"], "unknown")
        self.assertEqual(self.matrix(pins, package="LQFP64")["status"], "conflict")
        self.assertEqual(self.matrix([("PE1", "GPIO_Output")])["status"], "conflict")
        self.assertEqual(self.matrix([("PA9", "USART1_TX")], device="STM32F103CBTx")["status"], "ok")
        self.assertEqual(self.matrix([("PA9", "USART1_TX")], device="STM32F103C6T6")["status"], "unknown")

    def test_grid_vs_netlist_pad(self):
        boards = read_json(DATA / "p8-boards.json")
        spec = read_json(DATA / "p8-normal.json")
        pins = boards["P8-PowerHost"]["netlist"]["components"]["c_u1"]["pinInfoMap"]
        pins["99"] = dict(pins.pop("30"), number="99")
        result = analyze_ioc((DATA / "host.ioc").read_text(), build(spec, boards), boards)
        self.assertEqual(result["status"], "conflict")
        self.assertIn("MUX-08", result["pins"][0]["reason"])
        self.assertIsNone(result["pinmap"])

    def test_legitimate_pin_without_connection_evidence(self):
        boards = read_json(DATA / "p8-boards.json")
        spec = read_json(DATA / "p8-normal.json")
        spec["wires"] = []
        result = analyze_ioc((DATA / "host.ioc").read_text(), build(spec, boards), boards)
        self.assertEqual(result["matrix"]["status"], "ok")
        self.assertEqual(result["status"], "unknown")
        self.assertIsNone(result["pinmap"])
