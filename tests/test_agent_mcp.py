import unittest
from pathlib import Path
from types import SimpleNamespace

from eemind.agent_tools import Project
from eemind.mcp_server import Session, tool_result


def project(scope):
    p = Path("examples/phase2")
    return Project(SimpleNamespace(system=p/"upgrade.json", snapshots=p/"boards.json",
                                   constraints=p/scope if scope else None,
                                   baseline=p/"uart.json", baseline_snapshots=None))


class Tools(unittest.TestCase):
    def setUp(self):
        self.p = project("uart-pins.json")

    def test_lifecycle(self):
        s = Session(self.p)
        msg = dict(jsonrpc="2.0", id=1, method="tools/list")
        self.assertIn("error", s.receive(msg))
        s.receive(dict(msg, method="initialize"))
        self.assertIn("error", s.receive(msg))
        self.assertIsNone(s.receive(dict(jsonrpc="2.0", method="notifications/initialized")))
        self.assertEqual(len(s.receive(msg)["result"]["tools"]), 8)

    def test_no_path_or_override(self):
        for k in ("path", "constraints", "allow_external_upload"):
            self.assertTrue(tool_result(self.p, dict(name="export_report", arguments={k: True}))["isError"])
        self.assertTrue(tool_result(project(None), dict(name="solve_harness"))["isError"])

    def test_original_retained(self):
        before = self.p.call("review_topology", {})
        self.assertEqual(before["status"], "error")
        self.assertEqual(self.p.call("verify_wiring", {})["status"], "no_conflict")
        self.assertEqual(self.p.call("export_report", {})["topology"], before)

    def test_locks(self):
        p = project("uart-blocked.json")
        self.assertNotEqual(p.revision, self.p.revision)
        result = p.call("verify_wiring", {})
        self.assertEqual(result["status"], "unsatisfiable")
        self.assertNotIn("mapping", result)

    def test_bad_finding(self):
        self.assertTrue(tool_result(self.p, dict(name="explain_finding", arguments={"id": "x"}))["isError"])
