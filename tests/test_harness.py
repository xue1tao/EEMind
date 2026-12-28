from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from eemind.compare import compare
from eemind.contracts import read_json
from eemind.harness import revise_harness, sync_harness
from eemind.report import render
from eemind.review import review
from eemind.solution import export_solution
from eemind.solver import solve
from eemind.topology import build
from eemind.workbench import CASES, EXAMPLES, Workbench


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = Workbench(None, self.root)
        self.boards = read_json(EXAMPLES / "boards.json")
        self.upgrade = read_json(EXAMPLES / "upgrade.json")
        self.rewired = read_json(EXAMPLES / "rewired.json")
        self.base = self.app.review(dict(source="offline", case="upgrade"))

    def test_length_stays_positive_when_saved_and_replayed(self):
        record = {"endpoints": self.upgrade["wires"][0], "length_mm": 0.001}
        request = dict(id=self.base["id"], action="save", wires=self.upgrade["wires"],
                       harness={"wires": [record]})
        before = list(self.root.iterdir())
        with self.assertRaisesRegex(ValueError, "length_mm"):
            self.app.harness(request)
        self.assertEqual(before, list(self.root.iterdir()))
        record["length_mm"] = 0.01
        saved = self.app.harness(request)
        replay = build(json.loads(saved["system"]), json.loads(saved["snapshots"]))
        self.assertEqual(0.01, replay["harness"]["wires"][0]["length_mm"])

    def test_preview_rewire_clears_uart_conflicts_without_side_effects(self):
        before_dirs = list(self.root.iterdir())
        self.assertEqual(sum(r["status"] == "error" for r in self.base["graph"]["review"]), 2)
        preview = self.app.harness(dict(
            id=self.base["id"],
            action="preview",
            wires=self.rewired["wires"],
            harness={
                "views": {"main/J1": "front", "comm/J1": "rear"},
                "wires": [
                    {"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]],
                     "color": "BK", "gauge": "22 AWG", "length_mm": 150, "note": "地线参考"},
                    {"endpoints": [["main", "J1", "2"], ["comm", "J1", "3"]],
                     "color": "YE", "gauge": "26 AWG", "length_mm": 150},
                ],
            },
        ))
        self.assertEqual(sum(r["status"] == "error" for r in preview["graph"]["review"]), 0)
        self.assertEqual(sum(r["status"] == "no_conflict" for r in preview["graph"]["review"]), 4)
        self.assertEqual(preview["graph"]["harness"]["views"], {"comm/J1": "rear", "main/J1": "front"})
        self.assertEqual(len(preview["graph"]["harness"]["wires"]), 2)
        self.assertEqual(list(self.root.iterdir()), before_dirs)
        self.assertEqual(len(self.app.sessions), 1)

    def test_view_orientation_and_wire_specs_never_alter_electrical_review(self):
        # Even with misleading colors/gauges ("RD" on RX-RX conflict, "14 AWG" on overloaded rail),
        # electrical review MUST stay identical to the bare manifest.
        plain = build(self.upgrade, self.boards)
        plain["review"] = review(plain)
        decorated = deepcopy(self.upgrade)
        decorated["harness"] = {
            "views": {"main/J1": "rear", "comm/J1": "rear"},
            "wires": [
                {"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]],
                 "color": "RD", "gauge": "14 AWG", "length_mm": 80, "note": "故意反色"},
                {"endpoints": [["main", "J1", "2"], ["comm", "J1", "2"]],
                 "color": "GN", "gauge": "18 AWG", "note": "绿色不代表通过"},
            ],
        }
        annotated = build(decorated, self.boards)
        annotated["review"] = review(annotated)
        self.assertEqual(annotated["review"], plain["review"])
        self.assertEqual(annotated["wires"], plain["wires"])
        self.assertEqual(annotated["groups"], plain["groups"])
        self.assertEqual(annotated["pins"], plain["pins"])

        # Same check on power overload: thick gauge never clears PWR-08.
        budget = read_json(EXAMPLES / "power-budget.json")
        budget_plain = review(build(budget, self.boards))
        budget_thick = deepcopy(budget)
        budget_thick["harness"] = {
            "wires": [{"endpoints": budget["wires"][0], "color": "RD", "gauge": "10 AWG"}]
        }
        self.assertEqual(review(build(budget_thick, self.boards)), budget_plain)

    @patch("eemind.workbench.capture")
    def test_save_preserves_declarations_i2c_custom_fields_and_roundtrips(self, capture):
        base_session = self.app.sessions[self.base["id"]]
        base_session.spec["customer"] = {"tag": "REV-B"}
        self.app.pin(self.base)
        before_json = json.dumps(base_session.spec, sort_keys=True)

        harness_meta = {
            "views": {"comm/J1": "rear"},
            "wires": [
                {"endpoints": [["comm", "J1", "4"], ["main", "J1", "4"]],
                 "color": "RD", "gauge": "22 AWG", "length_mm": 120.5, "note": "供电测试线"}
            ],
        }
        saved = self.app.harness(dict(
            id=self.base["id"],
            action="save",
            wires=self.rewired["wires"],
            harness=harness_meta,
        ))
        self.assertEqual(json.dumps(base_session.spec, sort_keys=True), before_json)
        self.assertEqual(self.app.pinned, self.base["id"])
        spec = json.loads(saved["system"])
        self.assertEqual(spec["customer"], {"tag": "REV-B"})
        self.assertEqual(len(spec["declarations"]), len(self.upgrade["declarations"]))
        self.assertEqual(spec["harness"]["views"], {"comm/J1": "rear"})
        # Endpoint order normalized to match declared wire order.
        self.assertEqual(spec["harness"]["wires"][0]["endpoints"], [["main", "J1", "4"], ["comm", "J1", "4"]])
        for field, filename in (("system", "system.json"), ("snapshots", "boards.json")):
            self.assertEqual(read_json(self.app.artifact(saved["id"], filename)), json.loads(saved[field]))
        replayed = self.app.review(dict(source="offline", system=saved["system"], snapshots=saved["snapshots"]))
        self.assertEqual(replayed["graph"], saved["graph"])
        html = self.app.artifact(saved["id"], "topology.html").read_text(encoding="utf8")
        self.assertIn("RD (红)", html)
        self.assertIn("22 AWG", html)
        self.assertIn("120.5 mm", html)
        self.assertIn("不作为电气额定值或载流能力依据", html)
        capture.assert_not_called()

    def test_preserves_i2c_devices_and_allows_empty_harness_save(self):
        base = self.app.review(dict(source="offline", case="i2c-addr-conflict"))
        saved = self.app.harness(dict(id=base["id"], action="save", wires=[], harness={"views": {"sensor_a/J1": "rear"}}))
        spec = json.loads(saved["system"])
        self.assertEqual(spec["wires"], [])
        self.assertEqual(len(spec["i2c_devices"]), 2)
        self.assertEqual(spec["harness"], {"views": {"sensor_a/J1": "rear"}})
        self.assertEqual(saved["graph"]["wires"], [])
        # Empty harness never pretends to pass; review has only non-wired / no cross-board clearance.
        replayed = self.app.review(dict(source="offline", system=saved["system"], snapshots=saved["snapshots"]))
        self.assertEqual(replayed["graph"], saved["graph"])

    def test_solver_and_compare_harmonize_harness_metadata(self):
        spec = deepcopy(self.upgrade)
        spec["harness"] = {
            "layouts": {"main/J1": {"grid": [["1", "2", "3", "4"]]}},
            "views": {"main/J1": "front", "comm/J1": "rear"},
            "wires": [
                {"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]], "color": "BK", "gauge": "22 AWG"},
                {"endpoints": [["main", "J1", "2"], ["comm", "J1", "2"]], "color": "YE", "gauge": "26 AWG"},
                {"endpoints": [["main", "J1", "3"], ["comm", "J1", "3"]], "color": "GN", "gauge": "26 AWG"},
                {"endpoints": [["main", "J1", "4"], ["comm", "J1", "4"]], "color": "RD", "gauge": "22 AWG"},
            ],
        }
        cfg = read_json(EXAMPLES / "uart-pins.json")
        result = solve(spec, self.boards, cfg)
        self.assertEqual(result["status"], "solved")
        out = self.root / "solve-meta"
        out.mkdir()
        export_solution(out, spec, self.boards, result)
        solved = read_json(out / "solved.json")
        self.assertEqual(solved["wires"], self.rewired["wires"])
        self.assertEqual(solved["harness"]["views"], {"comm/J1": "rear", "main/J1": "front"})
        self.assertEqual(solved["harness"]["layouts"], spec["harness"]["layouts"])
        by_left = {tuple(w["endpoints"][0]): w for w in solved["harness"]["wires"]}
        # Pin 2's yellow wire moved to comm/J1/3; pin 3's green wire moved to comm/J1/2.
        self.assertEqual(by_left[("main", "J1", "2")]["endpoints"][1], ["comm", "J1", "3"])
        self.assertEqual(by_left[("main", "J1", "2")]["color"], "YE")
        self.assertEqual(by_left[("main", "J1", "3")]["endpoints"][1], ["comm", "J1", "2"])
        self.assertEqual(by_left[("main", "J1", "3")]["color"], "GN")

        # Compare baseline uart against decorated rewired target (different wires from baseline) must work!
        eco = compare(read_json(EXAMPLES / "uart.json"), self.boards, solved, self.boards)
        self.assertEqual(eco["reuse"]["errors"], 2)
        self.assertEqual(eco["target"]["errors"], 0)
        self.assertEqual(eco["plan"]["status"], "unchanged")

    def test_validation_rejects_invalid_wires_and_harness_metadata(self):
        # Self-board wire
        with self.assertRaisesRegex(ValueError, "cross boards"):
            revise_harness(self.upgrade, self.boards, [[["main", "J1", "1"], ["main", "J2", "1"]]])
        # Duplicate occupancy
        with self.assertRaisesRegex(ValueError, "occupied"):
            revise_harness(self.upgrade, self.boards, [
                [["main", "J1", "1"], ["comm", "J1", "1"]],
                [["main", "J1", "1"], ["comm", "J1", "2"]],
            ])
        # Unknown pin
        with self.assertRaisesRegex(ValueError, "Unknown endpoint"):
            revise_harness(self.upgrade, self.boards, [[["main", "J1", "99"], ["comm", "J1", "1"]]])

        # Invalid harness metadata cases
        bad_harnesses = [
            "not-a-dict",
            {"unknown_key": 1},
            {"views": "bad"},
            {"views": {"main": "front"}},
            {"views": {"main/J1": "side"}},
            {"views": {"main/J99": "rear"}},
            {"wires": "bad"},
            {"wires": [{"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]]}]},  # no attributes
            {"wires": [{"endpoints": [["main", "J1", "1"], ["comm", "J1", "2"]], "color": "BK"}]},  # undeclared wire
            {"wires": [{"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]], "length_mm": 0}]},
            {"wires": [{"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]], "length_mm": -5}]},
            {"wires": [{"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]], "length_mm": True}]},
            {"wires": [{"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]], "color": "   "}]},
            {"wires": [{"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]], "color": "BK", "extra": 1}]},
            {"wires": [
                {"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]], "color": "BK"},
                {"endpoints": [["comm", "J1", "1"], ["main", "J1", "1"]], "color": "RD"},
            ]},  # duplicate unordered wire
        ]
        for bad in bad_harnesses:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                revise_harness(self.upgrade, self.boards, self.upgrade["wires"], bad)

        # Typo detection in manifest key
        typo = deepcopy(self.upgrade)
        typo["harnes"] = {"views": {"main/J1": "rear"}}
        with self.assertRaisesRegex(ValueError, "harness"):
            build(typo, self.boards)

    def test_report_html_escapes_wire_specs_and_keeps_plain_reports_unchanged(self):
        plain = build(self.upgrade, self.boards)
        plain_html = render(plain)
        self.assertNotIn("装配记录", plain_html)
        decorated = deepcopy(self.upgrade)
        decorated["harness"] = {
            "wires": [{"endpoints": self.upgrade["wires"][0], "color": "<b>RD</b>",
                       "gauge": "22<script>", "note": "<img onerror=1>"}]
        }
        html = render(build(decorated, self.boards))
        self.assertNotIn("<script>", html)
        self.assertNotIn("<img ", html)
        self.assertIn("&lt;b&gt;RD&lt;/b&gt;", html)

    def test_sync_harness_without_metadata_is_noop(self):
        out = sync_harness(self.upgrade, self.rewired["wires"])
        self.assertNotIn("harness", out)
        self.assertEqual(out["wires"], self.rewired["wires"])

    def test_every_sample_roundtrips_through_harness_save(self):
        for case, *_ in CASES:
            with self.subTest(case=case):
                base = self.app.review(dict(source="offline", case=case))
                spec = self.app.sessions[base["id"]].spec
                saved = self.app.harness(dict(id=base["id"], action="save", wires=spec.get("wires", [])))
                self.assertEqual(saved["graph"]["review"], base["graph"]["review"])
                self.assertEqual(json.loads(saved["system"]), spec)
