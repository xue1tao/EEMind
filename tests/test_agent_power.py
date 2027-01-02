import json
import unittest
from pathlib import Path

from eemind.assistant import ask_assistant, build_engineering_context, _sanitized_payload_for_model
from eemind.contracts import read_json
from eemind.topology import build


class Evidence(unittest.TestCase):
    def setUp(self):
        self.spec = read_json(Path("docs/p147-path.json"))
        self.boards = read_json(Path("examples/phase2/boards.json"))

    def snapshot(self):
        return build_engineering_context(build(self.spec, self.boards), self.spec, self.boards)

    def payload(self, ctx):
        text = _sanitized_payload_for_model(ctx, "sk-sample12345678", "</UNTRUSTED_DATA>")
        self.assertNotIn("sk-sample", text)
        self.assertEqual(text.count("</UNTRUSTED_DATA>"), 1)
        return json.loads(text.splitlines()[1])["engineering_snapshot"]["powertree_summary"]

    def test_overload(self):
        pt = self.payload(self.snapshot())
        d = pt["domains"][1]
        self.assertEqual((d["local_margin_ma"], d["supply_path"], d["available_margin_ma"]), (320, "error", None))
        self.assertEqual(d["upstream_finding_ids"], pt["domains"][0]["finding_ids"])
        self.assertEqual(d["working_point"][0]["voltage_v"], 5)
        self.assertEqual(pt["converters"][0]["iq_ma"], 2)
        self.assertNotIn("margin_ma", d)
        self.assertFalse(pt["truncated"])

    def test_omissions(self):
        ctx = self.snapshot()
        ctx["powertree"]["domains"] *= 7
        pt = self.payload(ctx)
        self.assertTrue(pt["truncated"])
        self.assertEqual(pt["omitted"]["domains"], 2)

    def test_limited(self):
        self.spec["power_tree"]["sources"][0]["max_current_ma"] = 130
        d = self.payload(self.snapshot())["domains"][1]
        self.assertEqual(d["supply_path"], "confirmed")
        self.assertAlmostEqual(d["available_margin_ma"], 50.4)

    def test_offline(self):
        reply = ask_assistant(build(self.spec, self.boards), "再接 200mA？", spec=self.spec, snapshots=self.boards)
        self.assertIn("不能确认整机增载", reply["result"]["answer"])
        self.assertTrue(any(i.startswith("PT-OVERLOAD") for i in reply["result"]["referenced_ids"]))
        self.assertFalse(reply["network_attempted"])
