from copy import deepcopy
import csv
import json
from pathlib import Path
import tempfile
import unittest

from eemind.assembly import assembly_csv_rows, export_assembly, render_assembly
from eemind.contracts import read_json
from eemind.harness import sync_harness, validate_harness_structure
from eemind.layout import face
from eemind.review import review
from eemind.topology import build
from eemind.workbench import EXAMPLES, Workbench


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.spec = read_json(EXAMPLES / "debug-layout.json")
        self.snap = read_json(EXAMPLES / "debug-boards.json")
        self.layout = self.spec["harness"]["layouts"]["target/J1"]
        self.layout.update(key_edge="left", pitch_mm=[1.27, 2.54])

    def test_rear_preserves_rows_holes_and_electrical_identity(self):
        original = deepcopy(self.layout)
        front = face(self.layout, "front")
        rear = face(self.layout, "rear")
        self.assertEqual(front["grid"][3], [None, "8"])
        self.assertEqual(rear["grid"][3], ["8", None])
        self.assertEqual(rear["edge"], "right")
        self.assertEqual(rear["positions"]["9"], dict(row=5, col=2, x_mm=1.27, y_mm=10.16))
        self.assertEqual(self.layout, original)
        graph = build(self.spec, self.snap)
        plain = deepcopy(self.spec)
        del plain["harness"]
        self.assertEqual(review(graph), review(build(plain, self.snap)))
        self.assertEqual(graph["wires"], self.spec["wires"])

    def test_invalid_layout_rejected_before_writing(self):
        for patch in ({"grid": []}, {"grid": [[None]]}, {"grid": [[1]]}, {"grid": [["A"], []]},
                      {"grid": [["1", "1"]]}, {"grid": [[""]]}, {"grid": [["1"] * 65]},
                      {"pitch_mm": [0, 1]}, {"pitch_mm": [True, 1]}, {"pitch_mm": [1, float("inf")]},
                      {"pitch_mm": [1]}, {"key_edge": "upper"}, {"key_edge": []}, {"source": 3},
                      {"layout": 5}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_harness_structure({"layouts": {"main/J1": {**self.layout, **patch}}})

    def test_layout_must_match_exact_netlist_and_part(self):
        for field, new in (("grid", [["1"]]), ("grid", [["X"]]), ("footprint", "OTHER"),
                           ("supplier_part", "C000")):
            spec = deepcopy(self.spec)
            spec["harness"]["layouts"]["target/J1"][field] = new
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "target/J1"):
                build(spec, self.snap)
        self.spec["harness"]["layouts"]["target/Missing"] = self.layout
        with self.assertRaisesRegex(ValueError, "未知连接器"):
            build(self.spec, self.snap)

    def test_csv_print_and_override_agree_on_slot_and_wire(self):
        graph = build(self.spec, self.snap)
        graph["review"] = review(graph)
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            export_assembly(folder, graph)
            html = (folder / "assembly.html").read_text("utf8")
            with (folder / "harness.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
        self.assertIn('data-slot="R4C1"><b>8</b><small>W07', html)
        self.assertIn('data-slot="R4C2"><b>8</b><small>W07', html)
        self.assertEqual(html.count("× 缺位"), 2)
        self.assertEqual(rows[7][-10:-5], ["4", "2", "", "", ""])
        self.assertEqual(rows[7][-5:], ["4", "1", "0.0", "7.62", "right"])
        override = assembly_csv_rows(graph, {"target/J1": "front"})
        self.assertEqual(override[7][-5:], ["4", "2", "1.27", "7.62", "left"])
        self.assertEqual(rows[7][1:4], override[7][1:4])
        self.assertEqual(rows[7][5:8], override[7][5:8])

    def test_partial_layout_does_not_invent_unknown_positions(self):
        del self.spec["harness"]["layouts"]["probe/J1"]
        self.layout["source"] = "<script>alert(1)</script>"
        graph = build(self.spec, self.snap)
        html = render_assembly(graph)
        self.assertIn("probe/J1 未声明布局", html)
        self.assertNotIn("<script>", html)
        self.assertEqual(assembly_csv_rows(graph)[1][-10:-5], [""] * 5)
        del self.spec["harness"]
        self.assertEqual(len(assembly_csv_rows(build(self.spec, self.snap))[0]), 15)

    def test_arbitrary_non_numeric_and_zero_padded_numbers(self):
        self.assertEqual(list(face({"grid": [["A1", None, "01"], ["B1", "2", "1"]]},
                                   "rear")["positions"]), ["01", "A1", "1", "2", "B1"])

    def test_sync_preserves_layout_but_not_obsolete_records(self):
        self.spec["harness"]["wires"] = [{"endpoints": self.spec["wires"][0], "color": "RD"}]
        for carry in (True, False):
            edited = sync_harness(self.spec, self.spec["wires"][1:], keep_specs=carry)
            self.assertEqual(edited["harness"]["layouts"], self.spec["harness"]["layouts"])
            self.assertNotIn("wires", edited["harness"])

    def test_roundtrip_with_unconnected_pins_and_preflight(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Workbench(None, Path(folder))
            template = app.template({"case": "debug-layout"})
            base = app.review(dict(source="offline", **template))
            self.assertEqual(len(base["graph"]["pins"]), 18)
            req = dict(id=base["id"], action="save", wires=self.spec["wires"][:1],
                       harness=self.spec["harness"])
            saved = app.harness(req)
            replay = build(json.loads(saved["system"]), json.loads(saved["snapshots"]))
            self.assertEqual(replay["harness"]["layouts"], self.spec["harness"]["layouts"])
            before = set(Path(folder).iterdir())
            self.layout["grid"][0][0] = "XX"
            with self.assertRaisesRegex(ValueError, "布局与网表不符"):
                app.harness(req)
            self.assertEqual(before, set(Path(folder).iterdir()))
