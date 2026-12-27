import csv
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from eemind.__main__ import main
from eemind.compare import compare
from eemind.contracts import read_json
from eemind.prepare import draft, export_draft, from_netlists
from eemind.topology import build
from eemind.workbench import Workbench


FIXTURE = Path(__file__).resolve().parents[1] / "examples/phase2/boards.json"


class PrepareTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, EEMIND_OUTPUT_DIR=str(self.root)))
        self.snapshots = read_json(FIXTURE)
        self.rev = self.snapshots["EEMind-Main-V2"]

    def test_six_boards_offline_roundtrip_to_workbench(self):
        argv = ["eemind", "prepare", "--snapshots", str(FIXTURE)]
        for i, name in enumerate(self.snapshots):
            argv.extend(["--project", f"b{i}={name}"])
        with patch("sys.argv", argv), patch("sys.stdout", io.StringIO()), patch("eemind.__main__.capture") as cli:
            self.assertEqual(main(), 0)
            cli.assert_not_called()
        folder, = self.root.iterdir()
        graph = Workbench(None, self.root).review({
            "source": "offline", "system": (folder / "system.json").read_text(encoding="utf8"),
            "snapshots": (folder / "boards.json").read_text(encoding="utf8")})["graph"]
        self.assertEqual(len(graph["boards"]), 6)
        self.assertEqual(sum(len(b["selected"]) for b in graph["boards"]), 14)
        self.assertEqual(len(graph["pins"]), 56)
        self.assertEqual(graph["wires"], [])
        self.assertTrue(all(b["selection"] == "automatic" for b in graph["boards"]))

    def test_repeated_project_keeps_distinct_selections_and_empty_page(self):
        spec = draft(["a=EEMind-Main-V2", "b=EEMind-Main-V2"], ["a=J3", "b=J4"])
        folder, graph = export_draft(spec, self.snapshots)
        data = read_json(folder / "boards.json")
        self.assertEqual(list(data), ["EEMind-Main-V2"])
        self.assertEqual(data["EEMind-Main-V2"]["pageRefs"], {"P1": [], "P2": ["J3", "J4"]})
        self.assertEqual({(p["board"], p["ref"]) for p in graph["pins"]}, {("a", "J3"), ("b", "J4")})
        self.assertEqual(len(graph["groups"]), 8)

    def test_prepared_snapshots_preserve_upgrade_diagnosis_and_solution(self):
        def sample(name):
            return read_json(FIXTURE.with_name(name + ".json"))

        spec = draft(["main=EEMind-Main", "rev=EEMind-Main-V2", "comm=EEMind-Comm"], [])
        folder, _ = export_draft(spec, self.snapshots)
        data = read_json(folder / "boards.json")
        result = compare(sample("uart"), data, sample("upgrade"), data, sample("uart-pins"))
        self.assertEqual(len(result["pins"]), 12)
        self.assertEqual(len(result["wires"]["affected"]), 2)
        self.assertEqual(result["target"]["status"], "error")
        self.assertEqual(result["plan"]["status"], "solved")
        self.assertEqual(result["plan"]["changed"], 2)

    def test_only_selected_data_and_drc_count_leave_capture(self):
        self.rev["drc"] = [{"message": "PRIVATE"}]
        netlist = self.rev["netlist"]
        netlist["projectId"] = "PRIVATE"
        part = netlist["components"]["gge1"]
        part["props"]["Comment"] = "PRIVATE"
        part["pinInfoMap"]["2"].update(net="=1+2", private="PRIVATE")
        part["pinInfoMap"]["3"]["net"] = None
        folder, graph = export_draft(draft(["a=EEMind-Main-V2"], ["a=J1"]), self.snapshots)
        self.assertEqual(graph["boards"][0]["drc_count"], 1)
        self.assertEqual(graph["unresolved"], [["a", "J1", "3"]])
        for file in folder.iterdir():
            self.assertNotIn("PRIVATE", file.read_text(encoding="utf8"))
        with (folder / "connectors.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[2][7], "'=1+2")
        self.assertEqual(graph["pins"][1]["net"], "=1+2")

    def test_filter_cannot_hide_invalid_unselected_page(self):
        self.rev["pageRefs"]["P2"].remove("J3")
        with self.assertRaisesRegex(ValueError, "mismatch"):
            export_draft(draft(["a=EEMind-Main-V2"], ["a=J1"]), self.snapshots)
        self.assertFalse(list(self.root.iterdir()))

    def test_invalid_selection_rejected_before_eda(self):
        for args in (["--project", "x"], ["--project", "a=../board"],
                     ["--project", "a=one", "--project", "a=two"],
                     ["--project", "a=one", "--connector", "b=J1"],
                     ["--project", "a=one", "--connector", "a=J1", "--connector", "a=J1"]):
            with self.subTest(args=args), patch("sys.argv", ["eemind", "prepare", "--from-eda", *args]), \
                    patch("sys.stderr", io.StringIO()), patch("eemind.__main__.capture") as cli:
                with self.assertRaises(SystemExit) as exc:
                    main()
                self.assertEqual(exc.exception.code, 1)
                cli.assert_not_called()

    def test_unknown_drc_stays_unknown_and_invalid_count_is_rejected(self):
        spec = draft(["a=EEMind-Main-V2"], [])
        del self.rev["drc"]
        _, graph = export_draft(spec, self.snapshots)
        self.assertIsNone(graph["boards"][0]["drc_count"])
        for value in (False, -1, "0"):
            self.rev["drc_count"] = value
            with self.assertRaisesRegex(ValueError, "drc_count"):
                build(spec, self.snapshots)

    def test_exported_netlist_with_unusual_connector_and_other_components(self):
        path = self.root / "机器人 接口=左.net"
        data = self.rev["netlist"]
        part = data["components"]["gge1"]
        part["props"].update(Designator="PORT_L", FootprintName="CUSTOM")
        part["pinInfoMap"]["A1"] = dict(part["pinInfoMap"].pop("1"), number="A1")
        data["components"]["processor"] = {"props": {"Designator": "U1"}}
        path.write_text(json.dumps(data), encoding="utf-8-sig")
        args = ["eemind", "prepare", "--project", "a=控制 板", "--netlist", f"a={path}",
                "--connector", "a=PORT_L"]
        with patch("sys.argv", args), patch("sys.stdout", io.StringIO()), patch("eemind.__main__.capture") as cli:
            self.assertEqual(main(), 0)
            cli.assert_not_called()
        folder, = self.root.glob("prepare-*")
        snapshots = read_json(folder / "boards.json")
        graph = build(read_json(folder / "system.json"), snapshots)
        self.assertEqual({p["ref"] for p in graph["pins"]}, {"PORT_L"})
        self.assertIn("A1", {p["number"] for p in graph["pins"]})
        self.assertTrue(all(p["page"] is None for p in graph["pins"]))
        self.assertIsNone(graph["boards"][0]["drc_count"])
        self.assertNotIn("U1", snapshots["控制 板"]["netlist"]["components"])

    def test_standalone_file_per_project_even_for_multiple_instances(self):
        spec = draft(["a=板", "b=板", "c=另一块板"], [])
        path = FIXTURE.parent.parent / "phase1/netlist.json"
        other = self.root / "other.json"
        other.write_text(json.dumps(self.rev["netlist"]), encoding="utf8")
        graph = build(spec, from_netlists(spec, [f"a={path}", f"c={other}"]))
        self.assertEqual(len(graph["pins"]), 32)
        self.assertEqual(len(graph["groups"]), 16)
        for files in ([f"a={path}"], [f"x={path}"], [f"a={path}", f"b={path}"],
                      ["a=真实工程.eprj3", f"c={other}"], [f"a={FIXTURE}", f"c={other}"]):
            with self.subTest(files=files), self.assertRaises(ValueError):
                from_netlists(spec, files)

    def test_raw_and_live_sources_are_exclusive(self):
        for args in (["prepare", "--project", "a=one", "--from-eda"], ["topology"], ["check"]):
            with self.subTest(args=args), patch("sys.argv", ["eemind", *args, "--netlist", "a=test.net"]), \
                    patch("sys.stderr", io.StringIO()), patch("eemind.__main__.capture") as cli:
                with self.assertRaises(SystemExit) as exc:
                    main()
                self.assertEqual(exc.exception.code, 2)
                cli.assert_not_called()
