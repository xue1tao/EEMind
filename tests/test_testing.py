"""Unit tests for P7.13 harness continuity testing, miswire/short detection, and acceptance gating."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from eemind.contracts import read_json
from eemind.review import review
from eemind.testing import build_test_template, evaluate_test_plan, export_test_package
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/phase2"


def _graph():
    spec = read_json(EXAMPLES / "rewired.json")
    snaps = read_json(EXAMPLES / "boards.json")
    g = build(spec, snaps)
    g["review"] = review(g)
    return g


class TestingAcceptanceTests(unittest.TestCase):
    def test_untested_never_marked_pass(self):
        rep = evaluate_test_plan(_graph(), None)
        self.assertEqual(rep["overall_status"], "incomplete")
        self.assertEqual(rep["data_origin"], "expected_only")
        self.assertEqual(rep["counts"]["continuity"]["untested"], 4)
        self.assertGreater(rep["counts"]["isolation"]["untested"], 0)
        self.assertIn("未测不得判合格", rep["overall_label"])

        # Partial measured (3 of 4 wires measured, 1 untested) -> STILL incomplete!
        partial = {
            "data_origin": "field_measured",
            "isolation_tested": True,
            "continuity": {
                "W01": {"status": "measured", "connected": True, "resistance_ohm": 0.1},
                "W02": {"status": "measured", "connected": True, "resistance_ohm": 0.1},
                "W03": {"status": "measured", "connected": True, "resistance_ohm": 0.1},
                "W04": {"status": "untested"},
            },
        }
        rep2 = evaluate_test_plan(_graph(), partial)
        self.assertEqual(rep2["overall_status"], "incomplete")
        self.assertEqual(rep2["counts"]["continuity"]["untested"], 1)

    def test_normal_pass_open_short_and_miswire_trace_to_endpoints(self):
        g = _graph()
        base = {
            "data_origin": "constructed_demo",
            "operator": "QA",
            "instrument": "Fixture",
            "isolation_tested": True,
            "continuity_threshold_ohm": 1.0,
            "continuity": {
                f"W0{i}": {"status": "measured", "connected": True, "resistance_ohm": 0.15}
                for i in range(1, 5)
            },
            "shorts": [],
            "miswires": [],
        }
        # 1. Normal PASS (still clearly distinguishes constructed_demo vs field_measured)
        r_pass = evaluate_test_plan(g, base)
        self.assertEqual(r_pass["overall_status"], "pass")
        self.assertEqual(r_pass["data_origin"], "constructed_demo")
        self.assertEqual(r_pass["counts"]["defects"], 0)

        # 2. Open circuit on W02
        rec_open = json.loads(json.dumps(base))
        rec_open["continuity"]["W02"] = {"status": "measured", "connected": False}
        r_open = evaluate_test_plan(g, rec_open)
        self.assertEqual(r_open["overall_status"], "fail")
        self.assertEqual(r_open["counts"]["continuity"]["open"], 1)
        self.assertEqual(r_open["defects"][0]["type"], "open")
        self.assertIn("main/J1/2", r_open["defects"][0]["endpoints"])
        self.assertIn("comm/J1/3", r_open["defects"][0]["endpoints"])

        # 3. Short circuit between main/J1/1 (W01) and main/J1/4 (W04)
        rec_short = json.loads(json.dumps(base))
        rec_short["shorts"] = [["main/J1/1", "main/J1/4"]]
        r_short = evaluate_test_plan(g, rec_short)
        self.assertEqual(r_short["overall_status"], "fail")
        self.assertEqual(r_short["counts"]["continuity"]["short"], 2)
        self.assertTrue(any(r["verdict"] == "short" for r in r_short["isolation"]))

        # 4. Miswire: W02 (main/J1/2 expected -> comm/J1/3) actually wired to comm/J1/2!
        rec_mw = json.loads(json.dumps(base))
        rec_mw["miswires"] = [{"wire_id": "W02", "actual_b": "comm/J1/2", "note": "2/3 脚接反"}]
        r_mw = evaluate_test_plan(g, rec_mw)
        self.assertEqual(r_mw["overall_status"], "fail")
        self.assertEqual(r_mw["counts"]["continuity"]["miswire"], 1)
        mw_def = r_mw["defects"][0]
        self.assertEqual(mw_def["type"], "miswire")
        self.assertEqual(mw_def["endpoints"], ["main/J1/2", "comm/J1/3", "comm/J1/2"])

    def test_template_missing_measurements_and_stale_plan(self):
        g = _graph()
        record = build_test_template(g)
        self.assertEqual(evaluate_test_plan(g, record)["overall_status"], "incomplete")
        record.update(isolation_tested=True, operator="QA", instrument="DMM", timestamp="2026-12-28 18:30")
        for wire in record["continuity"].values():
            wire.update(status="measured", connected=True)
        self.assertFalse(evaluate_test_plan(g, record)["field_accepted"])
        for wire in record["continuity"].values():
            wire["resistance_ohm"] = 1
        self.assertTrue(evaluate_test_plan(g, record)["field_accepted"])
        record["continuity"]["W01"]["resistance_ohm"] = 1.00004
        self.assertEqual(evaluate_test_plan(g, record)["overall_status"], "fail")
        record["continuity"]["W01"]["resistance_ohm"] = 1
        g["wires"].reverse()
        report = evaluate_test_plan(g, record)
        self.assertTrue(report["stale"])
        self.assertEqual(report["overall_status"], "incomplete")

    def test_source_and_invalid_references(self):
        g = _graph()
        base = dict(data_origin="constructed_demo", isolation_tested=True, continuity={
            f"W{i:02d}": dict(status="measured", connected=True, resistance_ohm=0.12)
            for i in range(1, 5)})
        demo = evaluate_test_plan(g, base)
        self.assertFalse(demo["field_accepted"])
        self.assertNotIn("已实测通过", demo["overall_label"])
        for origin in ("field_measured", "expected_only"):
            self.assertEqual(evaluate_test_plan(g, dict(base, data_origin=origin))["overall_status"], "incomplete")
        for patch in (dict(data_origin=None), dict(isolation_tested="false"),
                      dict(continuity={"W01": {"connected":"false"}}),
                      dict(shorts=[["main/J1/1", "missing"]]),
                      dict(miswires=[dict(wire_id="W99", actual_b="main/J1/3")])):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                evaluate_test_plan(g, dict(base, **patch))

    def test_export_and_cli_strict_exit_codes(self):
        g = _graph()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            # Untested -> strict exit 3
            res_inc = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "testplan",
                 "--system", str(EXAMPLES / "rewired.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res_inc.returncode, 3)

            # Measured PASS -> strict exit 0 & export readback
            rec_ok = {
                "data_origin": "field_measured",
                **build_test_template(g),
                "timestamp": "2026-12-28 12:00",
                "operator": "Tester A",
                "instrument": "Fluke 87V",
                "isolation_tested": True,
                "continuity": {
                    f"W0{i}": {"status": "measured", "connected": True, "resistance_ohm": 0.12}
                    for i in range(1, 5)
                },
            }
            rec_file = p / "rec_ok.json"
            rec_file.write_text(json.dumps(rec_ok), encoding="utf8")
            res_ok = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "testplan",
                 "--system", str(EXAMPLES / "rewired.json"), "--records", str(rec_file), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res_ok.returncode, 0)

            out = p / "pkg"
            out.mkdir()
            export_test_package(out, g, rec_ok)
            for fname in ("continuity_table.csv", "miswire_matrix.csv",
                          "test_record_template.json", "test_plan.json", "test_report.html"):
                self.assertTrue((out / fname).is_file(), f"Missing {fname}")
            with (out / "continuity_table.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 4)
            self.assertTrue(all(r["判定"] == "合格" and r["数据来源"] == "实物实测记录" for r in rows))

            # Measured OPEN -> strict exit 2
            rec_bad = json.loads(json.dumps(rec_ok))
            rec_bad["continuity"]["W01"]["connected"] = False
            bad_file = p / "rec_bad.json"
            bad_file.write_text(json.dumps(rec_bad), encoding="utf8")
            res_bad = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "testplan",
                 "--system", str(EXAMPLES / "rewired.json"), "--records", str(bad_file), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res_bad.returncode, 2)


if __name__ == "__main__":
    unittest.main()
