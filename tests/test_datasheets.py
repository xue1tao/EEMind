"""Unit tests for P8.2 traceable datasheet & electrical attribute extraction."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from eemind.contracts import read_json
from eemind.datasheets import (
    apply_datasheet_decisions,
    export_datasheets,
    extract_datasheets,
    normalize_unit_value,
    parse_structured_excerpt_lines,
)
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


class DatasheetExtractionTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.spec = read_json(EX / "rewired.json")
        self.graph = build(self.spec, self.boards)

    def test_raw_lines_reject_ambiguous_fields_before_apply(self):
        prefix = "limit | recommended_operating | max_current_ma | "
        before = deepcopy(self.spec)
        for fields in ("max=1 MAX = 2 unit=A", "max=1 unit=A | unit=mA",
                       "max=1, max=2 unit=A", "max=1 unit=A | page=1 | PAGE=2",
                       "max=1e-999 unit=A", "max=1e999 unit=A", "max=NaN unit=A",
                       "max=0,35 unit=A", "max=1+2 unit=A", "max=1 unt=A"):
            doc = {"part_number": "TEST", "raw_lines": ["", prefix + fields]}
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, r"raw_lines\[1\]"):
                apply_datasheet_decisions(self.spec, self.boards, {"DS-001": "accept"}, [doc])
        self.assertEqual(self.spec, before)

    def test_raw_lines_preserve_conditions_and_zero(self):
        line = ("limit | recommended_operating | max_current_ma | MIN = 0, Max=3.5e-1 unit=A"
                " | table=Table 2 | condition=Ta=25C, Vin=5V")
        entry, = parse_structured_excerpt_lines([line])
        self.assertEqual((entry["min"], entry["max"], entry["unit"]), (0, .35, "A"))
        self.assertEqual(entry["condition"], "Ta=25C, Vin=5V")
        with self.assertRaisesRegex(ValueError, "raw_lines"):
            parse_structured_excerpt_lines(["limit | recommended_operating"])

    def test_prefix_case_and_extreme_values(self):
        for unit, expected in [("mΩ", .001), ("mOhm", .001), ("MΩ", 1e6), ("MOhm", 1e6),
                               ("kΩ", 1000), ("Ohm", 1), ("μA", .001), ("uA", .001)]:
            self.assertEqual(normalize_unit_value(1, unit)["normalized_value"], expected)
        for unit in ("MV", "MA", "MW"):
            self.assertFalse(normalize_unit_value(1, unit)["ok"])
        self.assertFalse(normalize_unit_value(1e308, "A")["ok"])
        self.assertFalse(normalize_unit_value(10**400, "A")["ok"])
        self.assertEqual(normalize_unit_value(.29, "V", "voh_min_mv")["normalized_value"], 290)

    def test_fractional_declarations_are_not_silently_rounded(self):
        for field, key, unit, value in (("load_ma", "max", "uA", 400), ("max_current_ma", "max", "mA", 2.8),
                                        ("voh_min_mv", "min", "V", 2.7008)):
            param = dict(name="limit", target_field=field, rating_class="recommended_operating",
                         page="3", table="DC", unit=unit, **{key:value})
            docs = [dict(part_number="TEST", package="QFN", doc_version="1", parameters=[param],
                         endpoint=["main", "J1", "4"])]
            item = extract_datasheets(self.graph, self.boards, docs)["candidates"][0]
            self.assertEqual(item["status"], "precision_limit")
            self.assertFalse(item["eligible_for_declaration"])
            with self.assertRaisesRegex(ValueError, "自动取整"):
                apply_datasheet_decisions(self.spec, self.boards, {item["id"]:"accept"}, docs)

    def test_missing_rating_cannot_be_assumed_recommended(self):
        docs = [dict(part_number="TEST", package="QFN", doc_version="1", parameters=[
            dict(name="limit", target_field="max_current_ma", page="3", table="DC", unit="mA", max=500)])]
        item = extract_datasheets(self.graph, self.boards, docs)["candidates"][0]
        self.assertEqual(item["status"], "missing_data")
        self.assertFalse(item["eligible_for_declaration"])

    def test_unit_conversions_and_invalid_units(self):
        # Voltage conversions
        c1 = normalize_unit_value(3300, "mV", "range_v")
        self.assertTrue(c1["ok"])
        self.assertAlmostEqual(c1["normalized_value"], 3.3)
        self.assertEqual(c1["normalized_unit"], "V")

        c2 = normalize_unit_value(2.4, "V", "voh_min_mv")
        self.assertTrue(c2["ok"])
        self.assertAlmostEqual(c2["normalized_value"], 2400.0)
        self.assertEqual(c2["normalized_unit"], "mV")

        # Current conversions (A -> mA, uA -> mA)
        c3 = normalize_unit_value(0.35, "A", "max_current_ma")
        self.assertTrue(c3["ok"])
        self.assertAlmostEqual(c3["normalized_value"], 350.0)
        self.assertEqual(c3["normalized_unit"], "mA")

        c4 = normalize_unit_value(720, "µA", "load_ma")
        self.assertTrue(c4["ok"])
        self.assertAlmostEqual(c4["normalized_value"], 0.72)

        # Wrong dimension / unknown unit rejected
        bad_dim = normalize_unit_value(500, "mA", "range_v")
        self.assertFalse(bad_dim["ok"])
        bad_unit = normalize_unit_value(5, "furlong", "range_v")
        self.assertFalse(bad_unit["ok"])
        bad_bool = normalize_unit_value(True, "V", "range_v")
        self.assertFalse(bad_bool["ok"])

    def test_recommended_vs_absolute_maximum_strictly_separated(self):
        docs = [
            {
                "doc_id": "DS-TEST-REG",
                "part_number": "AMS1117-3.3",
                "package": "SOT-223",
                "expected_package": "SOT-223",
                "doc_version": "Rev. 2024",
                "endpoint": ["main", "J1", "4"],
                "protocol": "POWER",
                "signal": "SOURCE",
                "parameters": [
                    {
                        "name": "vout_rec", "target_field": "range_v",
                        "rating_class": "recommended_operating",
                        "min": 3234, "max": 3366, "unit": "mV",
                        "page": "p.3", "table": "Table 2", "condition": "IOUT=10mA, Tj=25C",
                    },
                    {
                        "name": "vin_abs_max", "target_field": "range_v",
                        "rating_class": "absolute_maximum",
                        "min": -0.3, "max": 15.0, "unit": "V",
                        "page": "p.2", "table": "Table 1 Abs Max", "condition": "极限应力",
                    },
                ],
            }
        ]
        rep = extract_datasheets(self.graph, self.boards, docs)
        rec_c = next(c for c in rep["candidates"] if c["parameter"] == "vout_rec")
        abs_c = next(c for c in rep["candidates"] if c["parameter"] == "vin_abs_max")

        self.assertEqual(rec_c["status"], "ready")
        self.assertTrue(rec_c["eligible_for_declaration"])
        self.assertEqual(rec_c["normalized_value"], [3.234, 3.366])

        self.assertEqual(abs_c["status"], "absolute_maximum_only")
        self.assertFalse(abs_c["eligible_for_declaration"])

        # Attempting to accept absolute maximum MUST be refused and never write to spec
        spec_orig = deepcopy(self.spec)
        with self.assertRaisesRegex(ValueError, "绝对最大额定值"):
            apply_datasheet_decisions(self.spec, self.boards, {abs_c["id"]: "accept"}, docs)
        self.assertEqual(self.spec, spec_orig)

    def test_same_series_different_package_and_pin_mismatch_blocked(self):
        docs = [
            {
                "doc_id": "DS-STM32-LQFP64",
                "part_number": "STM32F103RBT6",
                "package": "LQFP64",
                "expected_package": "LQFP48",
                "doc_version": "DS5319 Rev. 18",
                "expected_pin": "30",
                "pin": "PA9/USART1_TX",
                "endpoint": ["main", "J1", "3"],
                "pins": {
                    "42": {"name": "PA9/USART1_TX", "direction": "io", "max_current_ma": 20, "abs_max_v": 5.5},
                },
                "parameters": [
                    {
                        "name": "vdd_rec", "target_field": "range_v",
                        "rating_class": "recommended_operating",
                        "min": 2.0, "max": 3.6, "unit": "V",
                        "page": "p.35", "table": "Table 9", "condition": "Ta=-40..85C",
                    },
                ],
            }
        ]
        rep = extract_datasheets(self.graph, self.boards, docs)
        statuses = {c["status"] for c in rep["candidates"]}
        self.assertIn("package_mismatch", statuses)
        self.assertIn("pin_mismatch", statuses)
        self.assertTrue(all(not c["eligible_for_declaration"] for c in rep["candidates"]))
        self.assertEqual(rep["overall_status"], "conflict")

    def test_missing_pages_and_contradictory_values(self):
        docs = [
            {
                "doc_id": "DS-MISSING",
                "part_number": "TEST-IC-A",
                "package": "SOIC-8",
                "doc_version": "Rev. 1",
                "missing_pages": ["p.4 Recommended Operating Conditions"],
                "parameters": [],
            },
            {
                "doc_id": "DS-CONTRA-1",
                "part_number": "AMS1117-3.3",
                "package": "SOT-223",
                "doc_version": "Rev. A",
                "endpoint": ["main", "J1", "4"],
                "parameters": [
                    {"name": "iout_a", "target_field": "max_current_ma", "rating_class": "recommended_operating",
                     "max": 800, "unit": "mA", "page": "p.3", "table": "Table 2", "condition": "Rev A"},
                ],
            },
            {
                "doc_id": "DS-CONTRA-2",
                "part_number": "AMS1117-3.3",
                "package": "SOT-223",
                "doc_version": "Rev. B",
                "endpoint": ["main", "J1", "4"],
                "parameters": [
                    {"name": "iout_b", "target_field": "max_current_ma", "rating_class": "recommended_operating",
                     "max": 0.5, "unit": "A", "page": "p.5", "table": "Table 4", "condition": "Rev B"},
                ],
            },
        ]
        rep = extract_datasheets(self.graph, self.boards, docs)
        self.assertEqual(rep["counts"]["missing_data"], 1)
        self.assertEqual(len(rep["contradictions"]), 1)
        contra_cands = [c for c in rep["candidates"] if c["status"] == "contradiction"]
        self.assertEqual(len(contra_cands), 2)
        self.assertTrue(all(not c["eligible_for_declaration"] for c in contra_cands))

    def test_missing_table_entry_does_not_poison_valid_candidate_as_contradiction(self):
        docs = [{
            "doc_id": "DS-MIX", "part_number": "AMS1117-3.3", "package": "TO-252",
            "doc_version": "Rev. 1", "endpoint": ["main", "J1", "4"],
            "parameters": [
                {"name": "valid_v", "target_field": "range_v", "rating_class": "recommended_operating",
                 "min": 3.234, "max": 3.366, "unit": "V", "page": "p.3", "table": "Table 2", "condition": "ok"},
                {"name": "untraceable_v", "target_field": "range_v", "rating_class": "recommended_operating",
                 "min": 3.0, "max": 3.6, "unit": "V", "page": "", "table": "", "condition": "no page/table"},
            ],
        }]
        rep = extract_datasheets(self.graph, self.boards, docs)
        by_p = {c["parameter"]: c for c in rep["candidates"]}
        self.assertEqual(by_p["valid_v"]["status"], "ready")
        self.assertEqual(by_p["untraceable_v"]["status"], "missing_data")

    def test_accept_and_reject_decisions_and_original_unchanged(self):
        # Remove max_current_ma from main/J1/4 so datasheet candidate can fill it on a copy
        spec = deepcopy(self.spec)
        for d in spec["declarations"]:
            d.pop("max_current_ma", None)
        docs = [
            {
                "doc_id": "DS-AMS1117",
                "part_number": "AMS1117-3.3",
                "package": "SOT-223",
                "expected_package": "SOT-223",
                "doc_version": "Rev. 2024",
                "endpoint": ["main", "J1", "4"],
                "protocol": "POWER",
                "signal": "SOURCE",
                "raw_lines": [
                    "iout_limit | recommended_operating | max_current_ma | max=0.8 unit=A | page=p.3 | table=Table 2 | condition=Ta=25C",
                ],
                "parameters": [
                    {"name": "vout_rec", "target_field": "range_v", "rating_class": "recommended_operating",
                     "min": 3.25, "max": 3.35, "unit": "V", "page": "p.3", "table": "Table 2", "condition": "Ta=25C"},
                ],
            }
        ]
        parsed_lines = parse_structured_excerpt_lines(docs[0]["raw_lines"])
        self.assertEqual(len(parsed_lines), 1)
        self.assertEqual(parsed_lines[0]["max"], 0.8)

        orig_json = json.dumps(spec, sort_keys=True)
        # Reject ALL -> copy equals original declarations!
        rep_base = extract_datasheets(build(spec, self.boards), self.boards, docs)
        all_reject = {c["id"]: "reject" for c in rep_base["candidates"]}
        new_spec_rej, _, rep_rej, applied_rej = apply_datasheet_decisions(spec, self.boards, all_reject, docs)
        self.assertEqual(applied_rej, [])
        self.assertEqual(new_spec_rej["declarations"], spec["declarations"])
        self.assertEqual(rep_rej["counts"]["rejected"], 2)
        self.assertEqual(json.dumps(spec, sort_keys=True), orig_json)

        # Accept iout_limit (800 mA), reject vout_rec -> only max_current_ma written to copy, original unchanged!
        iout_c = next(c for c in rep_base["candidates"] if c["target_field"] == "max_current_ma")
        vout_c = next(c for c in rep_base["candidates"] if c["target_field"] == "range_v")
        new_spec_acc, _, _, applied_acc = apply_datasheet_decisions(
            spec, self.boards, {iout_c["id"]: "accept", vout_c["id"]: "reject"}, docs
        )
        self.assertEqual(len(applied_acc), 1)
        self.assertEqual(applied_acc[0]["value"], 800.0)
        d4 = next(d for d in new_spec_acc["declarations"] if d["endpoint"] == ["main", "J1", "4"])
        self.assertEqual(d4["max_current_ma"], 800)
        self.assertIn("AMS1117-3.3 (SOT-223)", d4["source"])
        self.assertIn("p.3", d4["source"])
        # Original spec untouched!
        self.assertEqual(json.dumps(spec, sort_keys=True), orig_json)

    def test_decisions_follow_ordered_documents_and_ignore_object_key_order(self):
        first = read_json(ROOT / "examples/p8/units-excerpt.json")[0]
        first.update(endpoint=["main", "J1", "4"], parameters=first["parameters"][:1])
        second = dict(first, part_number="OTHER", parameters=[dict(first["parameters"][0], max=.6)])
        docs = [first, second]
        key = extract_datasheets(self.graph, self.boards, docs)["candidates"][0]["id"]
        decisions = {key: "accept"}
        stable = [dict(reversed(list(d.items()))) for d in docs]
        applied = apply_datasheet_decisions(self.spec, self.boards, decisions, stable, overwrite_existing=True)[3]
        self.assertEqual([x["value"] for x in applied], [350])
        for changed in (docs[::-1], [dict(first, parameters=[dict(first["parameters"][0], max=.9)]), second]):
            with self.assertRaisesRegex(ValueError, "重新提取"):
                apply_datasheet_decisions(self.spec, self.boards, decisions, changed, overwrite_existing=True)

    def test_cross_part_write_conflict_is_independent_of_order_and_overwrite(self):
        first = read_json(ROOT / "examples/p8/units-excerpt.json")[0]
        first.update(endpoint=["main", "J1", "4"], parameters=first["parameters"][:1])
        second = dict(first, part_number="OTHER", parameters=[dict(first["parameters"][0], max=.6)])
        before = deepcopy(self.spec)
        for docs in ([first, second], [second, first]):
            rows = extract_datasheets(self.graph, self.boards, docs)["candidates"]
            decisions = {c["id"]: "accept" for c in rows}
            report = extract_datasheets(self.graph, self.boards, docs, decisions)
            self.assertEqual(report["overall_status"], "conflict")
            self.assertEqual(report["counts"]["accepted"], 0)
            self.assertEqual(report["counts"]["blocked"], 2)
            self.assertEqual(report["counts"]["conflicts"], 2)
            self.assertEqual(report["contradictions"][0]["candidate_ids"], list(decisions))
            for overwrite in (False, True):
                with self.assertRaisesRegex(ValueError, "同一端点 main/J1/4"):
                    apply_datasheet_decisions(self.spec, self.boards, decisions, docs,
                                              overwrite_existing=overwrite)
            decisions[rows[1]["id"]] = "reject"
            applied = apply_datasheet_decisions(self.spec, self.boards, decisions, docs,
                                                overwrite_existing=True)[3]
            self.assertEqual([a["value"] for a in applied], [rows[0]["normalized_value"]])
        self.assertEqual(self.spec, before)

    def test_equal_values_in_different_units_keep_both_citations(self):
        doc = read_json(ROOT / "examples/p8/units-excerpt.json")[0]
        doc.update(endpoint=["main", "J1", "4"], parameters=doc["parameters"][:1])
        docs = [doc, dict(doc, part_number="OTHER", parameters=[dict(doc["parameters"][0], max=350, unit="mA")])]
        rows = extract_datasheets(self.graph, self.boards, docs)["candidates"]
        copy, _, _, applied = apply_datasheet_decisions(
            self.spec, self.boards, {r["id"]: "accept" for r in rows}, docs, overwrite_existing=True)
        self.assertEqual(len(applied), 2)
        declaration = next(x for x in copy["declarations"] if x["endpoint"] == doc["endpoint"])
        self.assertEqual(declaration["max_current_ma"], 350)
        for row in rows:
            self.assertIn(row["source_citation"], declaration["source"])

    def test_cli_strict_exit_codes_and_exports(self):
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env = {**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": tmp}
            ds_ok = tmp_path / "ds_ok.json"
            ds_ok.write_text(json.dumps([{
                "doc_id": "DS-OK", "part_number": "AMS1117-3.3", "package": "SOT-223",
                "doc_version": "Rev.1", "endpoint": ["main", "J1", "4"],
                "parameters": [{"name": "iout", "target_field": "max_current_ma",
                                "rating_class": "recommended_operating", "max": 800, "unit": "mA",
                                "page": "p.3", "table": "Table 2", "condition": "Ta=25C"}],
            }]), encoding="utf8")
            dec_ok = tmp_path / "dec_ok.json"
            candidate = extract_datasheets(self.graph, self.boards, read_json(ds_ok))["candidates"][0]
            dec_ok.write_text(json.dumps({candidate["id"]: "accept"}), encoding="utf8")

            # Pending without decisions -> exit 3
            p3 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "datasheet",
                 "--system", str(EX / "rewired.json"), "--datasheet", str(ds_ok), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p3.returncode, 3, p3.stdout + p3.stderr)

            # With decision -> exit 0
            p0 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "datasheet",
                 "--system", str(EX / "rewired.json"), "--datasheet", str(ds_ok),
                 "--decisions", str(dec_ok), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p0.returncode, 0, p0.stdout + p0.stderr)

            dec_ok.write_text(json.dumps({"DS-001": "accept"}), encoding="utf8")
            stale = subprocess.run(p0.args, cwd=tmp, env=env, capture_output=True, encoding="utf8")
            self.assertEqual(stale.returncode, 2)
            self.assertIn("重新提取", stale.stdout)

            # Package mismatch -> exit 2
            ds_bad = tmp_path / "ds_bad.json"
            ds_bad.write_text(json.dumps([{
                "doc_id": "DS-BAD", "part_number": "STM32F103RBT6", "package": "LQFP64",
                "expected_package": "LQFP48", "doc_version": "Rev.18",
                "parameters": [{"name": "vdd", "target_field": "range_v",
                                "rating_class": "recommended_operating", "min": 2.0, "max": 3.6, "unit": "V",
                                "page": "p.35", "table": "Table 9", "condition": "Ta=25C"}],
            }]), encoding="utf8")
            p2 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "datasheet",
                 "--system", str(EX / "rewired.json"), "--datasheet", str(ds_bad), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p2.returncode, 2, p2.stdout + p2.stderr)

            runs = list(tmp_path.glob("datasheet-*"))
            self.assertEqual(len(runs), 4)
            for r in runs:
                self.assertTrue((r / "datasheet_extract.json").is_file())
                self.assertTrue((r / "datasheet_extract.csv").is_file())
                self.assertTrue((r / "datasheet_extract.html").is_file())


if __name__ == "__main__":
    unittest.main()
