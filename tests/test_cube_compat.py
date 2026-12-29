"""CubeMX shared signal groups, board locks and a pinned ST configuration."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import subprocess
import unittest

from eemind.cubemx import analyze_ioc, read_ioc
from eemind.muxrepair import preview
from tools.cubemx_compat import compare_saved, round_trip, verify_hal

ROOT = Path(__file__).resolve().parents[1]
BOARD = next((ROOT / "examples/p97").glob("*.ioc"))


class CubeCompatTests(unittest.TestCase):
    def test_first_line_lock_and_signal_preserve_bom(self):
        text = (ROOT / "examples/p95/remap-conflict.ioc").read_text(encoding="utf8")
        plan, copy = preview("\ufeffPB6.Locked=true\n" + text)
        self.assertEqual(plan["changes"][0]["previous"], "PA10")
        self.assertTrue(copy.startswith("\ufeffPB6.Locked=true\n"))
        first = "PB6.Signal=USART1_TX\n"
        _, copy = preview("\ufeff" + first + text.replace(first, ""))
        self.assertTrue(copy.startswith("\ufeffPA9.Signal=USART1_TX\n"))
        with self.assertRaisesRegex(ValueError, "重复定义"):
            preview(text + "\nPB6.Locked=true\nPB6.Locked=false")

    def test_shared_mode_and_interrupt_line(self):
        text = (ROOT / "examples/p95/remap-conflict.ioc").read_text(encoding="utf8")
        text = text.replace("PB6", "PA9").replace("=USART1_RX", "=S_RX")
        text += "\nSH.S_RX.0=USART1_RX,Async\nSH.S_RX.ConfNb=1"
        self.assertEqual(analyze_ioc(text, matrix_only=True)["status"], "ok")
        for mode in ("MODE_TX", "USART_MODE_TX"):
            bad = text.replace("MODE_TX_RX", mode)
            self.assertEqual(analyze_ioc(bad, matrix_only=True)["status"], "conflict")
            self.assertEqual(preview(bad)[0]["status"], "blocked")
        wrong = text.replace("USART1_RX,Async", "GPIO_EXTI9,EXTI")
        self.assertEqual(analyze_ioc(wrong, matrix_only=True)["pins"][1]["status"], "conflict")

    def test_repeated_virtual_resource(self):
        text = "Mcu.CPN=STM32G071RBT6\nMcu.Pin0=VP_SYS\nMcu.Pin1=VP_SYS"
        with self.assertRaisesRegex(ValueError, "被列出多次"):
            analyze_ioc(text, matrix_only=True)

    def test_board_config_and_locks(self):
        text = read_ioc(BOARD)
        report = analyze_ioc(text, matrix_only=True)
        self.assertEqual(report["counts"], {"ok": 9})
        self.assertEqual(report["matrix"]["device"], "STM32G071R(6-8-B)Tx")
        self.assertEqual(preview(text)[0]["status"], "unchanged")
        changed = text.replace("PA2", "PB0")
        plan, copy = preview(changed)
        self.assertEqual(plan["status"], "blocked")
        self.assertIn("PB0", plan["locked"])
        self.assertIsNone(copy)

    def test_timer_and_shared_analog(self):
        text = """Mcu.CPN=STM32G071RBT6
Mcu.Package=LQFP64
Mcu.Pin0=PA9
Mcu.Pin1=PA4
Mcu.PinsNb=2
PA9.Signal=S_TIM1_CH2
PA4.Signal=SharedAnalog_PA4
SH.S_TIM1_CH2.0=TIM1_CH2,Input_Capture2_from_TI2
SH.S_TIM1_CH2.ConfNb=1
SH.SharedAnalog_PA4.0=DAC1_OUT1,DAC_OUT1_ExtAndInt
SH.SharedAnalog_PA4.1=ADC1_IN4,IN4
SH.SharedAnalog_PA4.ConfNb=2
"""
        report = analyze_ioc(text, matrix_only=True)
        self.assertEqual(report["counts"], {"ok": 2})
        self.assertEqual(report["matrix"]["pins"][0]["choices"], ["GPIO_AF2_TIM1"])
        self.assertEqual(report["pins"][1]["functions"], ["DAC1_OUT1", "ADC1_IN4"])
        altered = text.replace("PA9", "PC13")
        plan, candidate = preview(altered)
        self.assertEqual(plan["moved"], 1)
        self.assertIn(".Signal=S_TIM1_CH2", candidate)
        self.assertEqual(candidate[candidate.index("SH."):], text[text.index("SH."):])
        self.assertEqual(analyze_ioc(candidate, matrix_only=True)["status"], "ok")
        for bad in (text.replace("ConfNb=2", "ConfNb=1"), text.replace("SH.S_TIM1_CH2.0=", "SH.S_TIM1_CH2.2=")):
            self.assertEqual(analyze_ioc(bad, matrix_only=True)["status"], "unknown")
        self.assertEqual(analyze_ioc(text.replace("ADC1_IN4", "ADC1_IN5"), matrix_only=True)["status"], "conflict")

    def test_shared_signal_cannot_bypass_duplicate_checks(self):
        text = """Mcu.CPN=STM32G071RBT6
Mcu.Package=LQFP64
Mcu.Pin0=PA9
Mcu.Pin1=PB6
PA9.Signal=S_USART1_TX
PB6.Signal=USART1_TX
SH.S_USART1_TX.0=USART1_TX,Asynchronous
SH.S_USART1_TX.ConfNb=1
"""
        report = analyze_ioc(text, matrix_only=True)
        self.assertEqual(report["counts"], {"conflict": 2})
        self.assertEqual(preview(text)[0]["status"], "blocked")

    def test_external_roundtrip_detects_pin_loss_and_changed_settings(self):
        text = read_ioc(BOARD)
        self.assertEqual(compare_saved(text, text)["status"], "ok")
        modified = text.replace("PA2.Locked=true", "PA2.Locked=false")
        self.assertEqual(compare_saved(text, modified)["changed_keys"], ["PA2.Locked"])
        with self.assertRaisesRegex(ValueError, "GPIO assignments"):
            compare_saved(text, text.replace("PA2", "PD5"))

    def test_migration_reports_new_and_removed_settings_but_ignores_paths(self):
        text = read_ioc(BOARD)
        saved = text + "\nRCC.NewClock=1\nPA2.GPIO_Speed=FAST\n"
        for before, after, expected in [(text, saved, (None, "1")), (saved, text, ("1", None))]:
            report = compare_saved(before, after)
            self.assertEqual(report["status"], "review")
            self.assertEqual(report["changed_keys"], ["PA2.GPIO_Speed", "RCC.NewClock"])
            self.assertEqual(report["differences"]["RCC.NewClock"], dict(zip(("before", "after"), expected)))
        self.assertEqual(compare_saved(text, text + "\nProjectManager.LocalPath=test\n")["status"], "ok")

    def test_timeout_keeps_partial_log(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            error = subprocess.TimeoutExpired(["mock"], 120, output=b"loading", stderr=b"error")
            with patch("tools.cubemx_compat.cube_command", return_value=["mock"]), \
                    patch("tools.cubemx_compat.subprocess.run", side_effect=error):
                with self.assertRaisesRegex(ValueError, "timed out"):
                    round_trip(root, root / "run", "test", read_ioc(BOARD))
            self.assertEqual((root / "run/cubemx.log").read_bytes(), b"loadingerror")

    def test_exit_zero_without_saved_file_is_not_a_roundtrip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("tools.cubemx_compat.cube_command", return_value=["mock"]), \
                    patch("tools.cubemx_compat.subprocess.run", return_value=subprocess.CompletedProcess(
                        ["mock"], 0, b"", b"")):
                with self.assertRaisesRegex(ValueError, "did not save"):
                    round_trip(root, root / "run", "test", read_ioc(BOARD))

    def test_hal_alternate_function_mismatch(self):
        text = """GPIO_InitStruct.Pin = GPIO_PIN_9|GPIO_PIN_10;
        GPIO_InitStruct.Alternate = GPIO_AF1_USART1;
        HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);"""
        matrix = dict(pins=[dict(pin=name, choices=["GPIO_AF1_USART1"]) for name in ("PA9", "PA10")])
        self.assertEqual(len(verify_hal(matrix, text)), 2)
        with self.assertRaisesRegex(ValueError, "mismatch"):
            verify_hal(matrix, text.replace("AF1", "AF0"))
