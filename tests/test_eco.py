from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace
import csv
import json
import os
import subprocess
import sys
import unittest

from eemind.__main__ import analyze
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

    def test_explicit_non_object_constraints_rejected_for_conflicting_and_clean_targets(self):
        invalid_payloads = [
            ("null", None),
            ("array", []),
            ("string", "uart-pins"),
            ("number", 42),
            ("float", 3.14),
            ("bool-true", True),
            ("bool-false", False),
        ]
        for target in ("upgrade", "uart"):
            for label, payload in invalid_payloads:
                for strict in (True, False):
                    with self.subTest(target=target, payload=label, strict=strict):
                        cfg_path = self.work / f"bad-{label}.json"
                        cfg_path.write_text(json.dumps(payload), encoding="utf8")
                        out_dir = self.work / f"out-{target}-{label}-{int(strict)}"
                        cmd = [sys.executable, "-X", "utf8", "-m", "eemind", "compare",
                               "--baseline", str(EX / "uart.json"),
                               "--system", str(EX / f"{target}.json"),
                               "--constraints", str(cfg_path)]
                        if strict:
                            cmd.append("--strict")
                        proc = subprocess.run(
                            cmd, cwd=self.work,
                            env={**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": str(out_dir)},
                            capture_output=True, text=True, encoding="utf8",
                        )
                        combined = proc.stdout + proc.stderr
                        self.assertEqual(proc.returncode, 1, combined)
                        self.assertNotIn("Traceback", combined)
                        self.assertIn("JSON object", combined)
                        self.assertFalse(out_dir.exists())

    def test_valid_constraints_omitted_pins_and_blocked_preserved(self):
        def run_compare(name, target, expected, *extras):
            out_dir = self.work / f"valid-{name}"
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "compare",
                 "--baseline", str(EX / "uart.json"), "--system", str(EX / f"{target}.json"),
                 "--strict", *extras],
                cwd=self.work,
                env={**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": str(out_dir)},
                capture_output=True, text=True, encoding="utf8",
            )
            self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
            return next(out_dir.glob("eco-*"))

        out_clean = run_compare("clean-omitted", "uart", 0)
        self.assertEqual(read_json(out_clean / "eco.json")["plan"]["status"], "unchanged")
        self.assertFalse((out_clean / "wiring.csv").exists())
        self.assertFalse((out_clean / "solved.json").exists())

        out_pins = run_compare("upgrade-pins", "upgrade", 2, "--constraints", str(EX / "uart-pins.json"))
        self.assertEqual(read_json(out_pins / "eco.json")["plan"]["status"], "solved")
        self.assertTrue((out_pins / "wiring.csv").is_file())
        self.assertTrue((out_pins / "solved.json").is_file())

        out_clean_pins = run_compare("clean-pins", "uart", 0, "--constraints", str(EX / "uart-pins.json"))
        self.assertEqual(read_json(out_clean_pins / "eco.json")["plan"]["status"], "solved")
        self.assertTrue((out_clean_pins / "wiring.csv").is_file())
        self.assertTrue((out_clean_pins / "solved.json").is_file())

        out_blocked = run_compare("upgrade-blocked", "upgrade", 2, "--constraints", str(EX / "uart-blocked.json"))
        self.assertEqual(read_json(out_blocked / "eco.json")["plan"]["status"], "unsatisfiable")
        self.assertFalse((out_blocked / "wiring.csv").exists())
        self.assertFalse((out_blocked / "solved.json").exists())

    @patch("eemind.__main__.capture")
    @patch("eemind.eco.capture")
    def test_invalid_constraints_rejected_before_eda_capture(self, eco_capture, main_capture):
        for label, payload in (("null", None), ("array", []), ("string", "x"), ("number", 1), ("bool", False)):
            with self.subTest(payload=label):
                cfg_path = self.work / f"eda-bad-{label}.json"
                cfg_path.write_text(json.dumps(payload), encoding="utf8")
                with self.assertRaisesRegex(ValueError, "JSON object"):
                    compare_cli(SimpleNamespace(
                        baseline=EX / "uart.json", system=EX / "upgrade.json",
                        constraints=cfg_path, from_eda=True, config="cfg", strict=True,
                        baseline_snapshots=None, snapshots=None,
                    ))
                eco_capture.assert_not_called()

                with self.assertRaisesRegex(ValueError, "JSON object"):
                    analyze(SimpleNamespace(
                        mode="solve", system=EX / "upgrade.json", constraints=cfg_path,
                        from_eda=True, config="cfg", snapshots=None, strict=False,
                    ))
                main_capture.assert_not_called()

    def test_solve_cli_rejects_non_object_constraints_without_export(self):
        for label, payload in (("null", None), ("array", []), ("string", "x"), ("number", 1), ("bool", True)):
            with self.subTest(payload=label):
                cfg_path = self.work / f"solve-bad-{label}.json"
                cfg_path.write_text(json.dumps(payload), encoding="utf8")
                out_dir = self.work / f"solve-out-{label}"
                proc = subprocess.run(
                    [sys.executable, "-X", "utf8", "-m", "eemind", "solve",
                     "--system", str(EX / "upgrade.json"), "--constraints", str(cfg_path)],
                    cwd=self.work,
                    env={**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": str(out_dir)},
                    capture_output=True, text=True, encoding="utf8",
                )
                combined = proc.stdout + proc.stderr
                self.assertEqual(proc.returncode, 1, combined)
                self.assertNotIn("Traceback", combined)
                self.assertIn("JSON object", combined)
                self.assertFalse(out_dir.exists())
