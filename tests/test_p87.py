"""Independent regressions for the P8 handoff findings."""
from copy import deepcopy
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from eemind.contracts import read_json
from eemind.diagnose import diagnose
from eemind.powertree import analyze_power_tree
from eemind.testing import plan_id
from eemind.topology import build
from eemind.repair import propose_repairs, RepairError, apply_repair, preview_repair
from eemind.workbench import Workbench

ROOT = Path(__file__).resolve().parents[1]
P8 = ROOT / "examples/p8"


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.work = Workbench(self.folder / "config.json", self.folder)
        self.spec = read_json(P8 / "p8-e2e-workbench.json")
        self.boards = read_json(P8 / "p8-boards.json")
        self.session = self.work.review(dict(system=json.dumps(self.spec),
                                            snapshots=json.dumps(self.boards), source="offline"))["id"]

    def test_malformed_consent_never_reaches_model_or_changes_files(self):
        prev = self.work.repair(dict(id=self.session, action="preview"))["preview"]
        self.assertTrue(prev["can_apply"])
        before = set(self.folder.rglob("*"))
        with patch("eemind.assistant._resolve_api_key") as resolve:
            for bad in ("false", "true", 0, 1, [], {}, None):
                for field in ("enabled", "allow_external_upload"):
                    request = dict(id=self.session, adapter="openai_compatible", enabled=True,
                                   allow_external_upload=True)
                    request[field] = bad
                    with self.assertRaisesRegex(ValueError, field):
                        self.work.assistant(request)
                with self.assertRaisesRegex(ValueError, "overwrite_existing"):
                    self.work.datasheet(dict(id=self.session, action="apply", overwrite_existing=bad))
                with self.assertRaises(RepairError) as err:
                    self.work.repair(dict(id=self.session, action="apply",
                                          preview_id=prev["preview_id"], confirmed=bad))
                self.assertEqual(err.exception.code, "cancelled")
            resolve.assert_not_called()
        self.assertEqual(set(self.folder.rglob("*")), before)
        self.assertFalse(self.work.applied_previews)

    def test_voltage_contradictions_do_not_reduce_a_real_overload_to_healthy(self):
        normal = read_json(P8 / "p8-normal.json")
        tree = normal["power_tree"]
        tree["sources"][0]["max_current_ma"] = 310
        baseline = analyze_power_tree(build(normal, self.boards))
        self.assertEqual(baseline["converters"][0]["input_current_ma"], 220)
        self.assertIn("PT-OVERLOAD", [f["code"] for f in baseline["findings"]])
        for key, value, code in (("vin_v", 12, "PT-VIN-RANGE"), ("vout_v", 1.2, "PT-VOUT-RANGE")):
            with patch.dict(tree["converters"][0], {key: value}):
                graph = build(normal, self.boards)
                report = analyze_power_tree(graph)
                self.assertIn(code, [f["code"] for f in report["findings"]])
                self.assertIsNone(report["converters"][0]["input_current_ma"])
                self.assertEqual(diagnose(graph, normal, self.boards)["overall_status"], "fault")

    def test_manufacturing_blocks_explicit_power_faults_and_unknowns(self):
        phase = ROOT / "examples/phase2"
        spec = read_json(phase / "p7-e2e-harness.json")
        snapshots = phase / "p7-e2e-boards.json"
        boards = read_json(snapshots)
        original = plan_id(build(spec, boards), "test")
        spec["power_tree"] = dict(
            sources=[dict(id="SRC", board="main", net="VCC_3V3", voltage_v=3.3, max_current_ma=10)],
            loads=[dict(id="L", board="main", net="VCC_3V3", load_ma=900)])
        self.assertNotEqual(plan_id(build(spec, boards), "test"), original)
        for rc, code in ((2, "PT-OVERLOAD"), (3, "PT-MISSING-LOAD")):
            if rc == 3:
                spec["power_tree"]["loads"][0].pop("load_ma")
                spec["power_tree"]["sources"][0]["max_current_ma"] = 10000
            sid = self.work.review(dict(system=json.dumps(spec), snapshots=json.dumps(boards),
                                        source="offline"))["id"]
            before = set(self.folder.rglob("*"))
            with self.assertRaisesRegex(ValueError, code):
                self.work.manufacture(dict(id=sid, mode="confirmed"))
            self.assertEqual(set(self.folder.rglob("*")), before)
            src = self.folder / "input.json"
            src.write_text(json.dumps(spec), encoding="utf8")
            dest = self.folder / "strict"
            result = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "manufacture", "--strict",
                 "--system", str(src), "--snapshots", str(snapshots)], cwd=ROOT,
                env=dict(os.environ, EEMIND_OUTPUT_DIR=str(dest)), capture_output=True, encoding="utf8")
            self.assertEqual(result.returncode, rc, result.stdout + result.stderr)
            self.assertIn(code, result.stdout)
            self.assertFalse(any(p.is_file() for p in dest.rglob("*")))

    def test_bound_datasheet_requires_independent_component_and_net_evidence(self):
        doc = self.spec["datasheets"][0]
        for changes in (dict(part_number="DOES-NOT-MATCH-U3"), dict(ref="U999"),
                        dict(package="QFN", expected_package="QFN"),
                        dict(endpoint=["host", "J1", "2"]), dict(board="comm")):
            request = dict(id=self.session, datasheets=[dict(doc, **changes)])
            candidate = self.work.datasheet(request)["datasheet"]["candidates"][0]
            self.assertFalse(candidate["eligible_for_declaration"], changes)
            with self.assertRaisesRegex(ValueError, candidate["id"]):
                self.work.datasheet(dict(request, action="apply", decisions={candidate["id"]: "accept"}))

    def test_strict_json_on_interactive_inputs(self):
        doc = self.spec["datasheets"][0]
        good = self.work.datasheet(dict(id=self.session, datasheets=json.dumps([doc])))
        self.assertEqual(good, self.work.datasheet(dict(id=self.session, datasheets=[doc])))
        for bad in ('[{"part_number":"a","part_number":"b"}]', "null", "{}", [{"part_number":"x","pins":{"1":0}}],
                    [{"part_number":"x","parameters":[None]}], [{"part_number":"x","raw_lines":"bad"}]):
            with self.assertRaises(ValueError):
                self.work.datasheet(dict(id=self.session, datasheets=bad))
        for route in (self.work.cubemx, self.work.muxrepair):
            for text in ('{"PA9":[],"PA9":[]}', 'null', '[1]', '{} garbage'):
                with self.assertRaisesRegex(ValueError, "目标配置"):
                    route(dict(id=self.session, hardware=True, targets=text, ioc="bad"))

    def test_invalid_or_unwritable_decisions_cannot_publish(self):
        before = set(self.folder.rglob("*"))
        req = dict(id=self.session, action="apply")
        for decisions in ([], {"DS-9999": "accept"}):
            with self.assertRaises(ValueError):
                self.work.datasheet(dict(req, decisions=decisions))
        doc = deepcopy(self.spec["datasheets"][0])
        doc["parameters"][0].update(target_field="power_mw", unit="mW")
        key = self.work.datasheet(dict(id=self.session, datasheets=[doc]))["datasheet"]["candidates"][0]["id"]
        with self.assertRaisesRegex(ValueError, "不支持字段"):
            self.work.datasheet(dict(req, decisions={key:"accept"}, datasheets=[doc]))
        self.assertEqual(set(self.folder.rglob("*")), before)

    def test_changed_excerpts_block_preview_apply_and_repair(self):
        req = dict(id=self.session)
        row = self.work.datasheet(req)["datasheet"]["candidates"][0]
        self.assertEqual(row["label"], "DS-001")
        before = set(self.folder.rglob("*"))
        doc = self.spec["datasheets"][0]
        params = doc["parameters"]
        for change in (dict(doc_version="next"), dict(doc_id="another"),
                       dict(endpoint=["host", "J1", "3"]),
                       dict(parameters=params[::-1]),
                       dict(parameters=[dict(params[0], max=0.9), params[1]])):
            docs = [dict(doc, **change)]
            decisions = {row["id"]: "accept"}
            request = dict(req, datasheets=docs, decisions=decisions)
            report = self.work.datasheet(request)["datasheet"]
            self.assertEqual(report["counts"]["accepted"], 0)
            self.assertTrue(report["decision_errors"])
            with self.assertRaisesRegex(ValueError, "重新提取"):
                self.work.datasheet(dict(request, action="apply"))
            bundle = propose_repairs(dict(self.spec, datasheets=docs), self.boards,
                                     datasheet_decisions=decisions)
            proposal, = [x for x in bundle["proposals"] if x["kind"] == "apply_datasheet_candidates"]
            self.assertFalse(proposal["can_apply"])
            self.assertIn("重新提取", proposal["reason"])
        with self.assertRaisesRegex(ValueError, "重新提取"):
            self.work.datasheet(dict(req, action="apply", decisions={"DS-001": "accept"}))
        self.assertEqual(before, set(self.folder.rglob("*")))

    def test_manual_limit_is_not_silently_skipped_or_partially_applied(self):
        doc = deepcopy(self.spec["datasheets"][0])
        limit = doc["parameters"][0]
        limit["max"] = .6
        doc["parameters"] = [limit, dict(limit, name="voltage", target_field="range_v",
                                         min=3.2, max=3.4, unit="V")]
        req = dict(id=self.session, datasheets=[doc])
        rows = self.work.datasheet(req)["datasheet"]["candidates"][:2]
        req["decisions"] = {row["id"]: "accept" for row in rows}
        preview = self.work.datasheet(req)["datasheet"]["write_plan"]
        self.assertEqual([x["action"] for x in preview], ["conflict", "cite"])
        self.assertEqual((preview[0]["current"], preview[0]["proposed"]), (1000, 600))
        before = set(self.folder.rglob("*"))
        with self.assertRaisesRegex(ValueError, "1000 mA.*600"):
            self.work.datasheet(dict(req, action="apply"))
        self.assertEqual(set(self.folder.rglob("*")), before)
        copy = self.work.datasheet(dict(req, action="apply", overwrite_existing=True))
        self.assertEqual(len(copy["applied"]), 2)
        self.assertEqual(self.work.datasheet(req)["datasheet"]["write_plan"], preview)

    def test_stale_declaration_is_protected_even_when_overwriting(self):
        spec = deepcopy(self.spec)
        next(d for d in spec["declarations"] if d["endpoint"] == ["host", "J1", "4"])["net"] = "OLD"
        sid = self.work.review(dict(system=json.dumps(spec), snapshots=json.dumps(self.boards),
                                    source="offline"))["id"]
        key = self.work.datasheet(dict(id=sid))["datasheet"]["candidates"][0]["id"]
        with self.assertRaisesRegex(ValueError, "原声明"):
            self.work.datasheet(dict(id=sid, decisions={key: "accept"}, overwrite_existing=True, action="apply"))

    def test_saved_approval_evidence_matches_preview(self):
        req = dict(id=self.session)
        key = self.work.datasheet(req)["datasheet"]["candidates"][0]["id"]
        result = self.work.datasheet(dict(req, decisions={key: "accept"}, action="apply"))
        path, = self.folder.rglob("datasheet_extract.json")
        self.assertEqual(read_json(path), result["datasheet"])
        self.assertEqual(result["applied"][0]["candidate_id"], key)

    def test_custom_document_is_used_for_preview_apply_and_compact_reimport(self):
        doc = dict(self.spec["datasheets"][0], doc_id="UPDATED")
        request = dict(id=self.session, datasheets=[doc])
        item = self.work.datasheet(request)["datasheet"]["candidates"][0]
        result = self.work.datasheet(dict(request, action="apply", decisions={item["id"]: "accept"}))
        self.assertEqual(result["datasheet"]["candidates"][0]["doc_id"], "UPDATED")
        self.assertEqual(len(result["applied"]), 1)
        sid = self.work.review(dict(system=result["system"], snapshots=result["snapshots"],
                                    source="offline"))["id"]
        self.assertEqual(self.work.datasheet(dict(id=sid))["datasheet"]["candidates"][0], item)

    def test_power_draft_binds_analysis_repair_reimport_and_undo(self):
        tree = deepcopy(self.spec["power_tree"])
        tree["sources"][0]["max_current_ma"] = 310
        request = dict(id=self.session, power_tree=tree)
        self.assertEqual(self.work.powertree(request)["powertree"]["overall_status"], "error")
        self.assertIn("PT-OVERLOAD", json.dumps(self.work.diagnose(request)))
        self.assertEqual(self.work.repair(request)["diagnosis_before"]["P0"], 2)
        with patch("eemind.workbench.ask_assistant", return_value={}) as ask:
            self.work.assistant(request)
            self.assertEqual(ask.call_args.kwargs["spec"]["power_tree"], tree)
        copy = self.work.datasheet(dict(request, action="apply"))
        self.assertEqual(json.loads(copy["system"])["power_tree"], tree)
        preview = self.work.repair(dict(request, action="preview"))["preview"]
        self.assertFalse(preview["manufacturing_after"]["confirmed_ready"])
        apply = dict(request, action="apply", preview_id=preview["preview_id"], confirmed=True)
        with self.assertRaises(RepairError) as exc:
            self.work.repair(dict(apply, power_tree=self.spec["power_tree"]))
        self.assertEqual(exc.exception.code, "stale_preview")
        saved = self.work.repair(apply)
        self.assertEqual(read_json(Path(saved["directory"]) / "repaired_system.json")["power_tree"], tree)
        self.assertIn("PT-OVERLOAD", json.dumps(self.work.diagnose(dict(id=saved["id"]))))
        restored = self.work.repair(dict(id=saved["id"], action="undo"))
        self.assertEqual(json.loads(restored["system"]), dict(self.spec, power_tree=tree))
        self.assertEqual(self.work.powertree(dict(id=self.session))["powertree"]["overall_status"], "ok")

    def test_candidate_changed_after_preview_cannot_be_applied(self):
        preview = preview_repair(self.spec, self.boards)
        preview["_candidate_spec"]["power_tree"]["sources"][0]["max_current_ma"] = 10
        with self.assertRaises(RepairError) as exc:
            apply_repair(self.spec, self.boards, preview, confirmed=True)
        self.assertEqual(exc.exception.code, "stale_preview")

    def test_combined_limits_and_unresolved_power_inputs(self):
        spec = read_json(P8 / "p8-normal.json")
        tree = spec["power_tree"]
        with patch.dict(tree["sources"][0], max_power_mw=1550):
            report = analyze_power_tree(build(spec, self.boards))
            fault = next(f for f in report["findings"] if f["code"] == "PT-OVERLOAD")
            self.assertEqual(fault["overload_ma"], 10)
        with patch.dict(tree["sources"][0], voltage_v=12):
            report = analyze_power_tree(build(spec, self.boards))
            self.assertIn("PT-SOURCE-RANGE", [f["code"] for f in report["findings"]])
        with patch.dict(tree["converters"][0], efficiency=None):
            report = analyze_power_tree(build(spec, self.boards))
            self.assertEqual(report["overall_status"], "unknown")
            upstream = next(d for d in report["domains"] if "VCC_5V" in d["label"])
            self.assertIsNone(upstream["margin_ma"])
        with patch.dict(tree["sources"][0], board="absent"):
            report = analyze_power_tree(build(spec, self.boards))
            self.assertIn("PT-UNKNOWN-BOARD", [f["code"] for f in report["findings"]])
        with patch.dict(tree, loads=False):
            with self.assertRaisesRegex(ValueError, "power_tree.loads"):
                build(spec, self.boards)

    def test_explicit_datasheet_conflict_blocks_otherwise_ready_harness(self):
        phase = ROOT / "examples/phase2"
        spec = read_json(phase / "p7-e2e-harness.json")
        boards = read_json(phase / "p7-e2e-boards.json")
        doc = dict(self.spec["datasheets"][0], board="main", ref="U999", endpoint=["main", "J1", "4"])
        spec["datasheets"] = [doc]
        sid = self.work.review(dict(system=json.dumps(spec), snapshots=json.dumps(boards),
                                    source="offline"))["id"]
        with self.assertRaisesRegex(ValueError, "DS-001"):
            self.work.manufacture(dict(id=sid, mode="confirmed"))
