from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from eemind.contracts import read_json
from tools.robot_check import DATA, audit, check, export
from tools.robot_extract import REV, parse


class RobotTests(unittest.TestCase):
    def setUp(self):
        self.data = read_json(DATA)

    def test_evidence_and_baseline(self):
        self.assertEqual(self.data["revision"], REV)
        self.assertEqual(len(self.data["sha256"]), 9)
        result = check(self.data)[0]
        self.assertEqual(result["grids"]["sensor/J1"]["grid"][0][0], "16")
        self.assertEqual(result["grids"]["main/J1"]["grid"][0][0], "1")
        self.assertIn("PT-GND-SHORT", result["injected"]["swap_supply"]["codes"])
        self.assertEqual(result["injected"]["swap_channels"]["mismatches"], [4, 5])
        self.assertEqual(result["status"], "incomplete")

    def test_malformed_harness_or_input(self):
        with self.assertRaises(ValueError):
            audit(self.data, [1]*16)
        with self.assertRaises(ValueError):
            parse('(footprint "x" (pad "1")')

    def test_drift_is_not_silently_accepted(self):
        self.data["boards"]["sensor"]["parts"]["C4"]["nets"]["2"] = "/5"
        with self.assertRaisesRegex(ValueError, "Channel 4"):
            check(self.data)

    def test_firmware_reassignment(self):
        self.data["firmware"]["encoder"]["ENCODER_LEFT_A"] = 13
        with self.assertRaisesRegex(ValueError, "evidence"):
            check(self.data)

    def test_offline_files_and_no_overwrite(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp) / "report"
            self.assertTrue(export(folder).is_file())
            self.assertEqual(len(read_json(folder / "system.json")["wires"]), 16)
            with self.assertRaises(FileExistsError):
                export(folder)
