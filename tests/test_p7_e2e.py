"""End-to-end P7.8–P7.13 integration tests: full happy path, parameter cascade, and exception blocking."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from eemind.contracts import read_json
from eemind.manufacturing import export_manufacturing
from eemind.review import review
from eemind.routing import analyze_routing
from eemind.testing import evaluate_test_plan
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/phase2"
E2E_SPEC = EXAMPLES / "p7-e2e-harness.json"


class P7EndToEndTests(unittest.TestCase):
    def test_single_case_passes_full_p78_to_p713_strict_cli(self):
        for mode in ("topology", "assembly", "select", "ampacity", "route", "drawing", "manufacture", "testplan"):
            cmd = [sys.executable, "-X", "utf8", "-m", "eemind", mode,
                   "--system", str(E2E_SPEC), "--strict"]
            res = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Mode {mode} failed:\n{res.stdout}\n{res.stderr}")

    def test_parameter_change_cascades_length_and_voltage_drop_while_preserving_manual(self):
        spec = read_json(E2E_SPEC)
        snaps = read_json(EXAMPLES / "boards.json")
        g1 = build(spec, snaps)
        g1["review"] = review(g1)
        r1 = analyze_routing(g1)
        w4_before = next(w for w in r1["wires"] if w["wire_id"] == "W04")
        w2_before = next(w for w in r1["wires"] if w["wire_id"] == "W02")
        self.assertEqual(w2_before["manual_mm"], 420.0)

        # Move comm board from x=220 to x=720 (+500mm)
        spec["harness"]["routing"]["boards"]["comm"]["x_mm"] = 720
        g2 = build(spec, snaps)
        g2["review"] = review(g2)
        r2 = analyze_routing(g2)
        w4_after = next(w for w in r2["wires"] if w["wire_id"] == "W04")
        w2_after = next(w for w in r2["wires"] if w["wire_id"] == "W02")
        self.assertAlmostEqual(w4_after["path_mm"] - w4_before["path_mm"], 500.0, places=1)
        self.assertGreater(w4_after["linked_voltage_drop_mv"], w4_before["linked_voltage_drop_mv"])
        # Manual confirmed length on W02 stays 420.0 and gets flagged manual_short!
        self.assertEqual(w2_after["manual_mm"], 420.0)
        self.assertEqual(w2_after["status"], "manual_short")

    def test_edit_preserves_settings_and_reindexes_wire_overrides(self):
        from eemind.harness import revise_harness, sync_harness
        spec = read_json(E2E_SPEC)
        snapshots = read_json(EXAMPLES / "boards.json")
        edited = json.loads(json.dumps(spec["harness"]))
        edited["wires"][0]["gauge"] = "24 AWG"
        saved, graph = revise_harness(spec, snapshots, spec["wires"], edited)
        for key in ("selection", "ampacity", "routing", "process", "test_records"):
            self.assertIn(key, saved["harness"])
        self.assertTrue(evaluate_test_plan(graph)["stale"])
        reverse = sync_harness(spec, spec["wires"][::-1])
        self.assertEqual(reverse["harness"]["routing"]["manual_lengths"], {"W05":420})
        self.assertEqual(reverse["harness"]["ampacity"]["wires"]["W03"]["return_wire"], "W06")
        self.assertTrue(evaluate_test_plan(build(reverse, snapshots))["stale"])

    def test_exception_blocking_across_selection_manufacturing_and_testing(self):
        spec = read_json(E2E_SPEC)
        snaps = read_json(EXAMPLES / "boards.json")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            # 1. Inject incompatible 14 AWG wire on JST XH -> blocks select & manufacture (exit 2)
            bad_sel = json.loads(json.dumps(spec))
            bad_sel["harness"]["wires"][0]["gauge"] = "14 AWG"
            bad_file = p / "bad_sel.json"
            bad_file.write_text(json.dumps(bad_sel), encoding="utf8")
            for mode in ("select", "manufacture"):
                res = subprocess.run(
                    [sys.executable, "-X", "utf8", "-m", "eemind", mode,
                     "--system", str(bad_file), "--snapshots", str(EXAMPLES / "boards.json"), "--strict"],
                    cwd=ROOT, capture_output=True, text=True,
                )
                self.assertEqual(res.returncode, 2, f"{mode} should block incompatible gauge")

            # 2. Remove a test measurement -> testplan --strict MUST exit 3 (never PASS!)
            inc_tst = json.loads(json.dumps(spec))
            inc_tst["harness"]["test_records"]["continuity"]["W06"] = {"status": "untested"}
            g_inc = build(inc_tst, snaps)
            g_inc["review"] = review(g_inc)
            rep = evaluate_test_plan(g_inc)
            self.assertEqual(rep["overall_status"], "incomplete")

            # 3. Clean package exports and read-back verifies all production artifacts
            g_ok = build(spec, snaps)
            g_ok["review"] = review(g_ok)
            out = p / "mfg_ok"
            out.mkdir()
            pkg = export_manufacturing(out, g_ok, confirmed_only=True)
            self.assertTrue(pkg["verification"]["passed"])


if __name__ == "__main__":
    unittest.main()
