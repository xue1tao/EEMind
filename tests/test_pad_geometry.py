import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eemind.contracts import read_json
from eemind.layout import face, validate_layout
from eemind.pad_geometry import clean_geometry, recognize
from eemind.prepare import compact_draft, export_draft
from eemind.topology import build

DATA = Path(__file__).resolve().parents[1] / "examples/phase2"
PROJECT = "EEMind-PCB-Check"


def library(rows):
    pads = [dict(number=n, x_mil=x, y_mil=y) for n, x, y in rows]
    return recognize(dict(source="library", pads=pads), [{"number": n} for n, _, _ in rows])


class PadRecognition(unittest.TestCase):
    def setUp(self):
        self.spec = read_json(DATA / "pcb-layout.json")
        self.snap = read_json(DATA / "pcb-boards.json")
        self.raw = self.snap[PROJECT]["geometry"]

    def test_measured_board_replay(self):
        with tempfile.TemporaryDirectory() as tmp, patch("eemind.prepare.output_root", return_value=Path(tmp)):
            directory, graph = export_draft(self.spec, self.snap)
            items = read_json(directory / "layout-candidates.json")
            self.assertEqual(items, graph["layout_candidates"])
            self.assertEqual(set(items), {"A/J1", "B/J2"})
            self.assertNotIn("harness", graph)
            self.assertNotIn("harness", read_json(directory / "system.json"))
            self.assertEqual(read_json(directory / "boards.json"), self.snap)
        a, b = items["A/J1"], items["B/J2"]
        self.assertEqual(a["pads"], self.raw["J1"]["pads"])
        self.assertEqual(b["pads"], self.raw["J2"]["pads"])
        self.assertEqual((a["rotation_deg"], b["side"]), (90, "bottom"))
        self.assertEqual(a["layout"]["grid"], [["4"], ["3"], ["2"], ["1"]])
        self.assertEqual(b["layout"]["grid"], [["4", "3", "2", "1"]])
        self.assertEqual(a["layout"]["pitch_mm"], [None, 2.54])
        self.assertEqual(b["layout"]["pitch_mm"], [2.54, None])
        self.assertEqual(face(a["layout"], "front")["positions"]["1"]["y_mm"], 7.62)
        self.assertEqual(face(b["layout"], "rear")["positions"]["1"]["x_mm"], 0)

    def test_manual_precedence_and_old_snapshots(self):
        layout = {"grid": [["1", "2"], ["3", "4"]]}
        self.spec["harness"] = {"layouts": {"A/J1": layout}}
        graph = build(self.spec, self.snap)
        self.assertEqual(graph["harness"]["layouts"], {"A/J1": layout})
        self.snap[PROJECT].pop("geometry")
        graph.pop("layout_candidates")
        self.assertEqual(build(self.spec, self.snap), graph)

    def test_compaction_filters_nonselected_geometry_and_ids(self):
        self.spec["boards"].pop()
        self.spec["wires"] = []
        self.raw["J1"]["uuid"] = "private"
        self.raw["J1"]["pads"][0]["path"] = "private"
        graph, compact = compact_draft(self.spec, self.snap)
        self.assertEqual(set(compact[PROJECT]["geometry"]), {"J1"})
        self.assertNotIn("private", str(compact))
        self.assertEqual(build(self.spec, compact)["layout_candidates"], graph["layout_candidates"])

    def test_shuffled_gaps_alphanumeric_and_rounding(self):
        item = library([("A3", 50, 100), ("04", -50, 0), ("01", -50, 100),
                        ("06", 50, 0.001), ("02", 0, 100)])
        self.assertEqual(item["layout"]["grid"], [["01", "02", "A3"], ["04", None, "06"]])
        dx, dy = item["layout"]["pitch_mm"]
        self.assertEqual(dx, 1.27)
        self.assertAlmostEqual(dy, 2.54, delta=0.0005)
        self.assertEqual(item["gaps"], 1)
        item = library([("a", 0, 0), ("b", 100, 0), ("c", 300, 0)])
        self.assertEqual(item["layout"]["grid"], [["a", "b", None, "c"]])

    def test_manual_fallback(self):
        for reason, rows in [
            ("irregular", [("1", 0, 0)]),
            ("irregular", [("1", 0, 0), ("2", 10, 10)]),
            ("irregular", [("1", 0, 0), ("2", 100, 0), ("3", 203, 0)]),
            ("overlap", [("1", 0, 0), ("2", 0, 0)]),
            ("pins", [("1", 0, 0), ("1", 100, 0)]),
            ("bounds", [("1", 0, 0), ("2", 1, 0), ("3", 64, 0)]),
        ]:
            with self.subTest(reason=reason):
                item = library(rows)
                self.assertEqual((item["status"], item["reason"]), ("manual", reason))
                self.assertNotIn("layout", item)

    def test_invalid_or_unbound_pcb_never_uses_library(self):
        for reason, fields in [
            ("unbound", dict(supplier_part="other")),
            ("unbound", dict(footprint="other")),
            ("rotation", dict(rotation_deg=45)),
            ("invalid_geometry", dict(side="other")),
            ("pins", dict(pads=self.raw["J1"]["pads"][1:])),
            ("ambiguous_component", dict(source="unavailable", reason="ambiguous_component")),
        ]:
            with self.subTest(reason=reason):
                with patch.dict(self.raw["J1"], fields):
                    graph = build(self.spec, self.snap)
                    self.assertEqual(graph["layout_candidates"]["A/J1"]["reason"], reason)
                    self.assertEqual(graph["layout_candidates"]["B/J2"]["status"], "candidate")
        for value in [True, 1e20, float("nan"), "0", None]:
            self.raw["J2"]["pads"][0]["x_mil"] = value
            self.assertEqual(clean_geometry(self.raw["J2"])["reason"], "invalid_geometry")

    def test_null_pitch_only_for_unused_axis(self):
        for pitch in ([None, 1], [None, None], [0, None], [False, 2]):
            with self.assertRaises(ValueError):
                validate_layout({"grid": [["1", "2"]], "pitch_mm": pitch}, "A/J1")
