from copy import deepcopy
from pathlib import Path
import unittest

from eemind.assembly import assembly_csv_rows, render_assembly
from eemind.contracts import read_json
from eemind.harness import revise_harness, sync_harness
from eemind.mating import align
from eemind.report import render
from eemind.review import review
from eemind.solver import solve
from eemind.topology import build, projects

DATA = Path(__file__).resolve().parents[1] / "examples/phase2"


class TestMating(unittest.TestCase):
    def setUp(self):
        self.spec = read_json(DATA / "mating-layout.json")
        self.data = read_json(DATA / "mating-boards.json")
        self.harness = self.spec["harness"]
        self.mate = self.harness["mates"][0]
        self.a, self.b = (self.harness["layouts"][p] for p in self.mate["ports"])
        self.b["grid"] = [["3", "1"], ["4", "2"]]

    def graph(self):
        graph = build(self.spec, self.data)
        graph["review"] = review(graph)
        return graph

    def result(self):
        return self.graph()["review"][-1]

    def codes(self):
        return {f["code"] for f in self.result()["findings"]}

    def test_cable_unaffected_even_if_profiles_differ(self):
        self.b["pitch_mm"] = [1, 1]
        self.harness.pop("mates")
        self.assertTrue(all(r["status"] == "no_conflict" for r in self.graph()["review"]))
        self.assertNotIn("直接对插", render_assembly(self.graph()))

    def test_good_pair_and_view_invariance(self):
        row = self.result()
        self.assertEqual(row["status"], "no_conflict")
        self.assertEqual(row["mapping"][1]["expected"], ["comm", "J1", "3"])
        self.harness["views"] = {"comm/J1": "rear"}
        self.spec["wires"] = [w[::-1] for w in self.spec["wires"]]
        self.assertEqual(row, self.result())
        self.assertEqual(self.codes(), {"FIT-00"})

    def test_mirrored_hazard_despite_electrical_pass(self):
        self.b["grid"] = [["1", "3"], ["2", "4"]]
        graph = self.graph()
        self.assertTrue(all(r["status"] == "no_conflict" for r in graph["review"][:-1]))
        self.assertEqual(self.codes(), {"FIT-09"})
        self.assertEqual(len(self.result()["findings"]), 4)
        self.assertIn("R1C1", render(graph))
        self.assertIn("FIT-09", render_assembly(graph))
        self.assertTrue(all(r[13] == "冲突" for r in assembly_csv_rows(graph)[1:]))

    def test_rotation_swaps_pitch_and_edge(self):
        self.b.update(grid=[["4", "3"], ["2", "1"]], key_edge="right", pitch_mm=[2.54, 2])
        self.mate["rotation_deg"] = 90
        self.assertEqual(align(self.b, 90), ([["1", "3"], ["2", "4"]], [2, 2.54], "top"))
        self.assertEqual(self.codes(), {"FIT-00"})
        self.assertEqual(align(self.b, 180)[2], "right")
        self.assertEqual(align(self.b, 270)[2], "bottom")

    def test_multiple_physical_conflicts(self):
        self.mate.update(families=["X", "Y"], contacts=["pin", "pin"])
        self.b.update(key_edge="bottom", pitch_mm=[1.27, 2.54])
        self.assertEqual(self.codes(), {"FIT-01", "FIT-02", "FIT-05", "FIT-07"})
        self.b["grid"] = [["1", "2", "3", "4"]]
        self.assertIn("FIT-06", self.codes())

    def test_holes_and_rotated_rectangle(self):
        self.a["grid"] = [["1", "2", None], ["3", "4", None]]
        self.b.update(grid=[["2", "4"], ["1", "3"], [None, None]], pitch_mm=[2.54, 2],
                      key_edge="right")
        self.mate["rotation_deg"] = 90
        self.assertIn("FIT-08", self.codes())
        self.b["grid"] = [[None, None], ["4", "3"], ["2", "1"]]
        self.assertEqual(self.codes(), {"FIT-00"})

    def test_missing_equal_pitch_and_key(self):
        self.b.pop("key_edge")
        self.assertEqual(self.result()["alternative_angles"], [180])
        self.a["pitch_mm"] = self.b["pitch_mm"] = [2, 2]
        self.assertEqual(self.result()["alternative_angles"], [90, 180, 270])
        self.b.pop("pitch_mm")
        self.mate.pop("contacts")
        self.mate.pop("families")
        self.assertEqual(self.codes(), {"FIT-01", "FIT-02", "FIT-05", "FIT-07", "FIT-11"})
        self.assertEqual(self.result()["status"], "unknown")

    def test_single_axis_pitch_and_mirrored_side_key(self):
        self.a.update(grid=[["1","2","3","4"]], pitch_mm=[2, None], key_edge="right")
        self.b.update(grid=[["4","2","3","1"]], pitch_mm=[2, None], key_edge="left")
        self.assertEqual(self.codes(), {"FIT-00"})

    def test_unconfirmed_layout_and_missing_connection(self):
        self.spec["wires"].pop()
        self.assertEqual(self.codes(), {"FIT-10"})
        self.harness.pop("layouts")
        self.assertEqual(self.codes(), {"FIT-04"})
        self.assertEqual(self.result()["status"], "unknown")

    def test_external_contact(self):
        self.spec["boards"].append(dict(id="spare", project="Demo-Socket"))
        self.spec["wires"][0][1][0] = "spare"
        self.spec["wires"][0].reverse()
        self.assertIn("FIT-03", self.codes())
        self.assertEqual(assembly_csv_rows(self.graph())[1][13], "冲突")
        self.assertIn("FIT-03", assembly_csv_rows(self.graph())[1][14])

    def add_second_pair(self):
        part = self.data["Demo-Pin"]["netlist"]["components"]
        part["J2"] = deepcopy(part["J1"])
        part["J2"]["props"]["Designator"] = "J2"
        self.spec["boards"].append(dict(id="aux", project="Demo-Socket"))
        pair = dict(self.mate, ports=["main/J2", "aux/J1"])
        self.harness["mates"].append(pair)
        self.harness["layouts"]["main/J2"] = deepcopy(self.a)
        self.harness["layouts"]["aux/J1"] = deepcopy(self.b)
        self.spec["wires"] += [[["main", "J2", a[2]], ["aux", "J1", b[2]]]
                               for a, b in self.spec["wires"]]
        return pair

    def test_wrong_socket_warning_and_different_series(self):
        pair = self.add_second_pair()
        rows = self.graph()["review"][-2:]
        self.assertEqual([r["status"] for r in rows], ["unknown", "unknown"])
        self.assertEqual(self.codes(), {"FIT-12"})
        self.assertIn("main/J1", rows[1]["findings"][0]["reason"])
        pair["families"] = ["DEMO-ALT", "DEMO-ALT"]
        self.assertEqual(self.codes(), {"FIT-00"})

    def test_wrong_socket_normalizes_key_and_keeps_harder_errors(self):
        self.add_second_pair()
        self.harness["layouts"]["main/J2"].update(key_edge="right", pitch_mm=[2.54, 2])
        row = self.result()
        self.assertEqual(row["status"], "error")
        self.assertTrue({"FIT-05", "FIT-07", "FIT-12"} <= self.codes())
        self.harness["layouts"]["main/J2"]["pitch_mm"] = [1.27, 2]
        self.assertNotIn("FIT-12", self.codes())

    def test_validation(self):
        for change in ({"ports": ["main/J1", "main/J2"]}, {"rotation_deg": True},
                       {"rotation_deg": 45}, {"contacts": ["pin", "pin "]},
                       {"families": [None]}, {"source": 1}, {"unknown": 2}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                spec = deepcopy(self.spec)
                spec["harness"]["mates"][0].update(change)
                projects(spec)
        self.harness["mates"].append(self.mate)
        with self.assertRaises(ValueError):
            projects(self.spec)
        self.harness["mates"].pop()
        self.mate["ports"][0] = "main/J3"
        with self.assertRaisesRegex(ValueError, "未知连接器"):
            self.graph()

    def test_preserved_in_revisions_no_cutting(self):
        self.harness["wires"] = [dict(endpoints=self.spec["wires"][0], note="test", length_mm=120)]
        saved, graph = revise_harness(self.spec, self.data, self.spec["wires"], self.harness)
        self.assertEqual(saved["harness"]["mates"], [self.mate])
        self.assertEqual(sync_harness(saved, saved["wires"], keep_specs=False)["harness"]["mates"], [self.mate])
        rows = assembly_csv_rows(graph)
        self.assertEqual(rows[1][9:12], ["", "", ""])
        self.assertEqual(rows[1][12], "直接对插 · 不裁线 · test")
        self.assertNotIn("120 mm", render_assembly(graph))

    def test_solver_checks_full_mating_review(self):
        cfg = read_json(DATA / "uart-pins.json")
        self.assertEqual(solve(self.spec, self.data, cfg)["status"], "solved")
        self.b.pop("key_edge")
        self.assertEqual(solve(self.spec, self.data, cfg)["status"], "unknown")
        self.b["key_edge"] = "bottom"
        result = solve(self.spec, self.data, cfg)
        self.assertEqual(result["status"], "unsatisfiable")
        self.assertIn("FIT-05", result["issues"])
