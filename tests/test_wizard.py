import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from eemind.contracts import read_json
from eemind.workbench import EXAMPLES, Workbench


class WizardTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(tmp)
        config = root / "config.json"
        config.write_text(json.dumps({"APP_PROJECT_DIR": [tmp]}), encoding="utf8")
        self.app = Workbench(config, root)
        self.names = ["EEMind-Main-V2", "EEMind-Comm"]
        self.boards = [dict(id=key, project=name) for key, name in zip(["main", "comm"], self.names)]
        for name in self.names:
            (root / name).mkdir()
            (root / name / (name + ".eprj3")).write_bytes(b"fixture")
        (root / "missing").mkdir()
        self.snap = read_json(EXAMPLES / "boards.json")

    @patch("eemind.workbench.capture")
    def test_catalog_no_capture_or_paths_and_exact_confirmation(self, capture):
        self.assertEqual(self.app.catalog({"source": "eda"}), sorted(self.names))
        request = dict(source="eda", boards=self.boards)
        for change in ({}, {"confirmed": self.names[::-1]},
                       {"confirmed": self.names, "snapshots": "{}"},
                       {"confirmed": ["absent"], "boards": [dict(id="x", project="absent")]},
                       {"confirmed": ["../x"], "boards": [dict(id="x", project="../x")]}):
            with self.assertRaises(ValueError):
                self.app.inspect_boards(request | change)
        capture.assert_not_called()
        self.snap[self.names[0]]["netlist"]["projectId"] = "PRIVATE"
        capture.return_value = self.snap, None
        data = self.app.inspect_boards(dict(request, confirmed=self.names))
        self.assertNotIn("PRIVATE", json.dumps(data))
        self.assertEqual(set(data["snapshots"]), set(self.names))
        self.assertEqual(data["boards"][0]["selected"], ["J1", "J2", "J3", "J4"])
        for b in self.boards:
            b["connectors"] = ["J1"]
        spec = dict(boards=self.boards, wires=[[["main", "J1", "2"], ["comm", "J1", "2"]]])
        review = self.app.review(dict(source="offline", system=json.dumps(spec),
                                      snapshots=json.dumps(data["snapshots"])))
        self.assertEqual(len(review["graph"]["pins"]), 8)
        self.assertEqual(review["graph"]["wires"], spec["wires"])
        capture.assert_called_once_with(self.app.config, self.names, phase=7)

    @patch("eemind.workbench.capture")
    def test_offline_and_sample_match(self, capture):
        sample = self.app.inspect_boards(dict(source="sample", boards=self.boards))
        offline = dict(source="offline", snapshots=json.dumps(self.snap))
        self.assertEqual(self.app.catalog(offline), self.app.catalog({"source": "sample"}))
        self.assertEqual(self.app.inspect_boards(dict(offline, boards=self.boards)), sample)
        self.assertFalse(self.app.sessions)
        capture.assert_not_called()

    def test_pcb_summary_and_fallback_before_wiring(self):
        template = self.app.template({"case": "pcb-layout"})
        snapshots = json.loads(template["snapshots"])
        snapshots["EEMind-PCB-Check"]["geometry"]["J2"]["rotation_deg"] = 45
        response = self.app.inspect_boards(dict(source="offline", snapshots=json.dumps(snapshots),
                                                boards=json.loads(template["system"])["boards"]))
        self.assertEqual(response["pad_summary"]["A/J1"],
                         dict(source="pcb", side="top", rows=4, cols=1, status="candidate"))
        self.assertEqual(response["pad_summary"]["B/J2"]["status"], "manual")
        self.assertNotIn("pads", response["pad_summary"]["B/J2"])
        self.assertFalse(self.app.sessions)

    def test_invalid_snapshot_and_ids(self):
        for text in ("{}", '{"x":{},"x":{}}', '{"x":{"name":"y"}}'):
            with self.assertRaises(ValueError):
                self.app.catalog(dict(source="offline", snapshots=text))
        with self.assertRaisesRegex(ValueError, "Duplicate board"):
            self.app.inspect_boards(dict(source="sample", boards=self.boards * 2))
