from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace
import csv
import os
import subprocess
import sys
import unittest

from eemind.contracts import read_json
from eemind.eco import export_eco, compare_cli

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.snap = read_json(EX / "boards.json")

    def cli(self, name, expected, *extras):
        run = subprocess.run([sys.executable, "-X", "utf8", "-m", "eemind", "compare",
                              "--baseline", str(EX / "uart.json"), "--system", str(EX / (name + ".json")),
                              "--strict", *extras], cwd=self.work, env={**os.environ, "PYTHONPATH": str(ROOT)},
                             capture_output=True, text=True, encoding="utf8")
        self.assertEqual(run.returncode, expected, run.stderr)
        return next((self.work / "artifacts").glob("eco-*"))

    def test_proposal_does_not_clear_conflicts(self):
        out = self.cli("upgrade", 2)
        self.assertEqual(read_json(out / "solved.json"), read_json(EX / "rewired.json"))
        self.assertEqual(read_json(out / "eco.json")["target"]["errors"], 2)
        self.assertIn("UART-01", (out / "eco.html").read_text(encoding="utf8"))
        with (out / "changes.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(len(list(csv.reader(f))), 14)

    def test_repaired_requires_no_new_wiring(self):
        out = self.cli("rewired", 0)
        self.assertEqual({f.name for f in out.iterdir()}, {"changes.csv", "eco.json", "eco.html"})

    def test_old_scope_missing(self):
        out = self.cli("can", 3)
        self.assertIn("未匹配端子", (out / "eco.html").read_text(encoding="utf8"))

    def test_failed_lock_has_no_suggested_harness(self):
        out = self.cli("upgrade", 2, "--constraints", str(EX / "uart-blocked.json"))
        self.assertFalse((out / "wiring.csv").exists())
        self.assertEqual(read_json(out / "eco.json")["plan"]["status"], "unsatisfiable")

    def test_escape_metadata(self):
        changed = read_json(EX / "uart.json")
        self.snap["EEMind-Main"]["netlist"]["components"]["gge1"]["props"]["Supplier Part"] = "<script>"
        export_eco(self.work, changed, read_json(EX / "boards.json"), changed, self.snap)
        html = (self.work / "eco.html").read_text(encoding="utf8")
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)

    @patch("eemind.eco.capture")
    def test_online_capture_deduplicated(self, capture):
        args = SimpleNamespace(baseline=EX / "uart.json", system=EX / "upgrade.json",
                               constraints=None, from_eda=True, config="cfg", strict=True, baseline_snapshots=None)
        capture.return_value = self.snap, self.work
        self.assertEqual(compare_cli(args), 2)
        capture.assert_called_once_with("cfg", ["EEMind-Main", "EEMind-Comm", "EEMind-Main-V2"], phase=5)

    @patch("eemind.eco.capture")
    def test_archived_baseline_not_recaptured(self, capture):
        args = SimpleNamespace(baseline=EX / "uart.json", system=EX / "upgrade.json",
                               constraints=None, from_eda=True, config="cfg", strict=True, baseline_snapshots=EX / "boards.json")
        capture.return_value = self.snap, self.work
        self.assertEqual(compare_cli(args), 2)
        capture.assert_called_once_with("cfg", ["EEMind-Main-V2", "EEMind-Comm"], phase=5)
