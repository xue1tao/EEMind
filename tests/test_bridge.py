import unittest
from pathlib import Path
from unittest.mock import Mock

from eemind.bridge import Bridge, checked_json, check_doctor, guard_target


class BridgeTests(unittest.TestCase):
    def test_top_level_false(self):
        with self.assertRaises(RuntimeError):
            checked_json('{"ok":false,"value":true}')

    def test_disconnected(self):
        with self.assertRaises(RuntimeError):
            check_doctor({"connected":False, "versionMatch":True, "resultChannel":True})

    def test_active_project(self):
        project = Path("EEMind-Main.eprj3").resolve()
        with self.assertRaises(RuntimeError):
            guard_target(project, [{"path":str(project), "status":"alive", "origin":"user"}])

    def test_throw_closes_only_new_session(self):
        project = Path("EEMind-Main.eprj3").resolve()
        bridge = Bridge.__new__(Bridge)
        before = [{"sessionId":"user", "origin":"user", "status":"alive"}]
        opened = {"sessionId":"mine", "mode":"HALF_OFFLINE", "headless":True, "path":str(project)}
        bridge.call = Mock(side_effect=[before, opened, {"sessionId":"mine","status":"closed"}, before])
        with self.assertRaisesRegex(ValueError, "bad data"):
            with bridge.isolated(project):
                raise ValueError("bad data")
        self.assertEqual(bridge.call.call_args_list[2].args,
                         ("session","close","--session","mine","--destroy"))

    def test_reused_id_is_never_closed(self):
        bridge = Bridge.__new__(Bridge)
        bridge.call = Mock(side_effect=[[{"sessionId":"user"}], {"sessionId":"user"}])
        with self.assertRaises(RuntimeError):
            with bridge.isolated(Path("sample")):
                self.fail("Should stop on reused session")
        self.assertEqual(bridge.call.call_count, 2)
