import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from eemind.contracts import read_json
from eemind.workbench import CASES, Workbench


class ElectricalTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = Workbench(None, self.root)
        self.base = self.app.review(dict(source="offline", case="power-budget"))
        self.change = dict(endpoint=["comm", "J1", "4"], net="VCC_3V3",
                           fields=dict(protocol="POWER", signal="SINK", load_ma=250,
                                       range_v=[3, 3.6], source="手动测试"))

    def edit(self, *changes, action="preview", base=None):
        return self.app.electrical(dict(id=(base or self.base)["id"], action=action, changes=list(changes)))

    def test_preview_no_disk_no_session(self):
        before = list(self.root.iterdir())
        self.assertEqual(self.base["graph"]["review"][0]["status"], "error")
        result = self.edit(self.change)
        self.assertEqual(result["review"][0]["status"], "no_conflict")
        self.assertEqual(list(self.root.iterdir()), before)
        self.assertEqual(len(self.app.sessions), 1)

    @patch("eemind.workbench.capture")
    def test_save_isolated_copy_roundtrip(self, capture):
        base = self.app.sessions[self.base["id"]]
        base.spec["customer"] = {"revision": "A"}
        self.app.pin(self.base)
        old = json.dumps(base.spec)
        saved = self.edit(self.change, action="save")
        self.assertEqual(json.dumps(base.spec), old)
        self.assertEqual(self.app.pinned, self.base["id"])
        self.assertEqual(json.loads(saved["system"])["customer"], {"revision": "A"})
        for field, filename in (("system", "system.json"), ("snapshots", "boards.json")):
            self.assertEqual(read_json(self.app.artifact(saved["id"], filename)), json.loads(saved[field]))
        data = self.app.review(saved)
        self.assertEqual(data["graph"], saved["graph"])
        self.assertEqual(len(saved["power_locks"]), 2)
        self.assertEqual(saved["graph"]["review"], self.edit(self.change)["review"])
        capture.assert_not_called()

    def test_remove_and_restore(self):
        removed = self.edit(dict(self.change, fields=None), action="save")
        self.assertEqual(removed["graph"]["review"][0]["status"], "unknown")
        self.assertEqual(self.edit(self.change, base=removed)["review"][0]["status"], "no_conflict")

    def test_inconsistent_inputs_fail_atomically(self):
        for bad in (dict(self.change, net="NEW"), dict(self.change, endpoint=["x", "J2", "4"]),
                    dict(self.change, fields={}), dict(self.change, endpoint=["a", 1, 3]),
                    *(dict(self.change, fields=self.change["fields"] | extra) for extra in (
                        {"source": " "}, {"load_ma": -1}, {"net": "fake"}, {"range_v": [4, 2]},
                        {"endpoint": []}, {"pullup": {}}, {"unknown": 5}))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.edit(bad, action="save")
        with self.assertRaises(ValueError):
            self.edit(self.change, self.change, action="save")
        with self.assertRaises(ValueError):
            self.edit(self.change, action="typo")
        self.assertEqual(len(list(self.root.iterdir())), 1)

    def test_hint_conflict_is_not_a_pass(self):
        base = self.app.review(dict(case="uart", source="offline"))
        result = self.edit(dict(endpoint=["main", "J1", "2"], net="UART_TX",
                                fields=dict(protocol="UART", signal="RX", source="测试")), base=base)
        self.assertIn("DATA-03", [f["code"] for row in result["review"] for f in row["findings"]])

    def test_every_sample_roundtrips_without_changing_review(self):
        for case, *_ in CASES:
            with self.subTest(case=case):
                base = self.app.review(dict(source="offline", case=case))
                spec = self.app.sessions[base["id"]].spec
                changes = [dict(endpoint=d["endpoint"], net=d["net"], fields={
                    k: v for k, v in d.items() if k not in {"endpoint", "net"}})
                    for d in spec.get("declarations", [])]
                if not changes:
                    continue
                saved = self.edit(*changes, base=base, action="save")
                self.assertEqual(saved["graph"]["review"], base["graph"]["review"])
                self.assertEqual(json.loads(saved["system"]), spec)
