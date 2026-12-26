import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eemind.bridge import locate_project
from eemind.topology import build, projects
from eemind.report import render

HERE = Path(__file__).resolve().parents[1] / "examples/phase2"


class TopologyTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((HERE / "system.json").read_text(encoding="utf8"))
        self.boards = json.loads((HERE / "boards.json").read_text(encoding="utf8"))
        self.main = self.boards["EEMind-Main"]["netlist"]["components"]["gge1"]

    def run_graph(self):
        return build(self.spec, self.boards)

    def test_independent_boards(self):
        self.spec.pop("wires")
        graph = self.run_graph()
        self.assertEqual(len(graph["boards"]), 5)
        self.assertEqual(len(graph["pins"]), 40)
        self.assertEqual(len(graph["groups"]), 20)
        self.assertEqual(len([n for n in graph["local_nets"] if n["net"] == "GND"]), 5)
        self.assertTrue(all(len({p[0] for p in g}) == 1 for g in graph["groups"]))

    def test_report_escapes_data(self):
        self.main["pinInfoMap"]["1"]["net"] = "<script>alert(1)</script>"
        html = render(self.run_graph())
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_report_anchors(self):
        html = render(self.run_graph())
        for i in range(1, 17):
            self.assertEqual(html.count(f'id="g{i}"'), 1)
            self.assertIn(f'href="#g{i}"', html)

    def test_reordered_components(self):
        before = self.run_graph()
        for board in self.boards.values():
            data = board["netlist"]
            data["components"] = dict(reversed(list(data["components"].items())))
        self.assertEqual(before, self.run_graph())

    def test_declared_connections_only(self):
        graph = self.run_graph()
        self.assertEqual(len(graph["groups"]), 16)
        self.assertEqual(len(graph["local_nets"]), 20)
        tx = next(g for g in graph["groups"] if ["main","J1","2"] in g)
        self.assertEqual(tx, [[b,j,"2"] for b in ["comm","main"] for j in ["J1","J2"]])
        self.assertEqual({p["net"] for p in graph["pins"]
                          if [p["board"],p["ref"],p["number"]] in tx}, {"UART_TX","UART_RX"})

    def test_repeat_design(self):
        self.spec["boards"].append({"id":"spare","project":"EEMind-Comm"})
        self.assertEqual(len(self.run_graph()["groups"]), 20)

    def test_duplicate_board_id(self):
        self.spec["boards"].append(self.spec["boards"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.run_graph()

    def test_missing_pin(self):
        self.spec["wires"][0][0][2] = "99"
        with self.assertRaisesRegex(ValueError, "Unknown endpoint"):
            self.run_graph()

    def test_duplicate_terminal(self):
        self.spec["wires"].append(self.spec["wires"][0])
        with self.assertRaisesRegex(ValueError, "occupied"):
            self.run_graph()

    def test_unknown_nets_stay_separate(self):
        self.spec["wires"] = []
        for p in self.main["pinInfoMap"].values():
            p["net"] = None
        graph = self.run_graph()
        self.assertEqual(len(graph["unresolved"]), 4)
        self.assertEqual(len(graph["groups"]), 24)

    def test_footprint_fallback(self):
        self.spec["wires"] = []
        self.main["props"]["Designator"] = "A55"
        self.assertEqual(self.run_graph()["boards"][0]["candidates"]["A55"], ["footprint"])

    def test_manual_selection(self):
        self.spec["wires"] = []
        self.main["props"].update(Designator="A55", FootprintName="Custom")
        self.spec["boards"][0]["connectors"] = ["A55"]
        self.assertEqual(self.run_graph()["boards"][0]["selected"], ["A55"])

    def test_unknown_project(self):
        del self.boards["EEMind-Motor"]
        with self.assertRaisesRegex(ValueError, "Motor"):
            self.run_graph()

    def test_duplicate_pages(self):
        self.boards["EEMind-Comm"]["pages"] = ["P1","P1"]
        with self.assertRaisesRegex(ValueError, "duplicate page names.*Comm"):
            self.run_graph()

    def test_bad_pin_reports_its_board(self):
        del self.main["pinInfoMap"]["2"]["net"]
        with self.assertRaisesRegex(ValueError, "main/EEMind-Main/Schematic1:.*J1.2"):
            self.run_graph()

    def test_refuse_relative_path(self):
        self.spec["boards"][0]["project"] = "../escape"
        with self.assertRaisesRegex(ValueError, "path"):
            projects(self.spec)

    def test_ambiguous_config(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            paths = [folder/"a", folder/"b"]
            for path in paths:
                (path/"Board").mkdir(parents=True)
                (path/"Board/Board.eprj3").write_bytes(b"test")
            config = folder/"config.json"
            config.write_text(json.dumps({"APP_PROJECT_DIR": list(map(str, paths))}), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "exactly one"):
                locate_project(config, "Board")
