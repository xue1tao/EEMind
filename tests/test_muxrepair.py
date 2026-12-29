from pathlib import Path
import unittest

from eemind.contracts import read_json
from eemind.cubemx import analyze_ioc, parse_ioc
from eemind.muxrepair import preview
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/p8"
FIXTURE = ROOT / "examples/p95/remap-conflict.ioc"


class ReassignTests(unittest.TestCase):
    def setUp(self):
        self.text = FIXTURE.read_text(encoding="utf8")

    def test_minimum_change_and_replay(self):
        result, candidate = preview(self.text)
        self.assertEqual(result["moved"], 1)
        self.assertEqual(result["changes"][0]["proposed"], "PA9")
        self.assertEqual(analyze_ioc(candidate, matrix_only=True)["status"], "ok")
        self.assertEqual(preview(candidate)[0]["status"], "unchanged")
        self.assertEqual(preview(self.text), (result, candidate))

    def test_locks_and_explicit_protection(self):
        result, candidate = preview(self.text, ["PB6"])
        self.assertEqual(result["changes"][0]["proposed"], "PB7")
        self.assertIn("PB6.Signal=USART1_TX", candidate)
        self.assertEqual(preview(self.text + "PB6.Locked=true\n")[0]["changes"], result["changes"])
        self.assertEqual(preview(self.text, ["PB6", "PA10"])[0]["status"], "blocked")
        self.assertEqual(preview(self.text, ["PA9", "PB7"])[0]["status"], "blocked")
        with self.assertRaises(ValueError):
            preview(self.text, ["PZ1"])

    def test_preserve_local_settings_bom_and_newlines(self):
        source = "\ufeff" + (self.text + "PB6.GPIO_Label=TX\nPB6.GPIO_PuPd=GPIO_PULLUP\n"
                             "PB6.GPIOParameters=GPIO_Label,GPIO_PuPd\n# PB6\n").replace("\n", "\r\n")
        result, candidate = preview(source)
        self.assertEqual(candidate, source.replace("PB6.", "PA9.").replace("Pin0=PB6", "Pin0=PA9"))
        self.assertEqual(parse_ioc(candidate)["pins"][0]["label"], "TX")
        self.assertEqual(result["status"], "ready")

    def test_opposite_assignment_can_swap_in_one_pass(self):
        text = self.text.replace("PB6", "PA9").replace("USART1_TX", "USART1_TEMP")
        text = text.replace("USART1_RX", "USART1_TX").replace("USART1_TEMP", "USART1_RX")
        result, candidate = preview(text, ["PB6", "PB7"])
        self.assertEqual(result["moved"], 2)
        self.assertEqual([p["pin"] for p in parse_ioc(candidate)["pins"]], ["PA10", "PA9"])

    def test_g0_incorrect_explicit_af_repaired_in_place(self):
        text = self.text.replace("STM32F103C8T6", "STM32G071RBT6").replace("LQFP48", "LQFP64")
        text = text.replace("PB6", "PA9") + "PA9.GPIO_AF=AF0\n"
        result, candidate = preview(text)
        self.assertEqual(result["moved"], 0)
        self.assertIn("PA9.GPIO_AF=GPIO_AF1_USART1", candidate)
        self.assertEqual(preview(text, ["PA9"])[0]["status"], "blocked")

    def test_hardware_gate_and_stale_preview(self):
        boards = read_json(DATA / "p8-boards.json")
        graph = build(read_json(DATA / "p8-normal.json"), boards)
        result, candidate = preview(self.text, graph=graph, snapshots=boards)
        self.assertEqual(result["scope"], "hardware")
        self.assertEqual(analyze_ioc(candidate, graph, boards)["status"], "ok")
        self.assertNotEqual(result["preview_id"], preview(self.text)[0]["preview_id"])
        wrong = build(read_json(DATA / "p8-e2e-workbench.json"), boards)
        report, candidate = preview(self.text, graph=wrong, snapshots=boards)
        self.assertEqual(report["status"], "blocked")
        self.assertIsNone(candidate)
        healthy = (DATA / "host.ioc").read_text()
        self.assertEqual(preview(healthy, graph=wrong, snapshots=boards)[0]["status"], "blocked")

    def test_unsupported_info_and_search_limit(self):
        self.assertEqual(preview(self.text.replace("LQFP48", "LQFP64"))[0]["status"], "unknown")
        self.assertEqual(preview(self.text.replace("USART1_RX", "USART1_TX"))[0]["status"], "blocked")
        result, candidate = preview(self.text, max_nodes=1)
        self.assertEqual(result["status"], "unknown")
        self.assertIsNone(candidate)

    def test_missing_external_channel_is_not_synthesized(self):
        incomplete = self.text.replace("PA10.Signal=USART1_RX", "PA10.Signal=GPIO_Input")
        self.assertEqual(preview(incomplete)[0]["status"], "unknown")

    def test_prevent_debug_pin_capture(self):
        source = self.text.replace("USART1_TX", "SPI1_SCK").replace("USART1_RX", "SPI1_MISO").replace("USART1.Mode=MODE_TX_RX", "SPI1.Direction=SPI_DIRECTION_2LINES")
        result, candidate = preview(source, ["PA5"])
        self.assertEqual(result["status"], "blocked")
        self.assertIsNone(candidate)
