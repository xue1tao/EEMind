from pathlib import Path
import unittest
from unittest.mock import patch

from eemind.capture import capture, connector_options


class CaptureTests(unittest.TestCase):
    @patch("eemind.capture.locate_project", return_value=(Path("fixture"), Path("project")))
    @patch("eemind.capture.Bridge")
    def test_batch_only_selected_parts_and_close(self, bridge, locate):
        app = bridge.return_value
        app.isolated.return_value.__enter__.return_value = "own"
        refs = ["J" + str(i) for i in range(1, 42)] + ["AUX", "U1"]
        groups = []

        def invoke(sid, path, name, **kwargs):
            self.assertEqual(sid, "own")
            if path.name == "read_board.js":
                return {"name": name, "pages": ["p"], "drc": [],
                        "netlist": {"components": {r: {"props": {"Designator": r}} for r in refs}},
                        "footprints": {r: {"uuid": "local-only"} for r in refs}}
            self.assertEqual(path.name, "read_geometry.js")
            group = kwargs["refs"]
            groups.append(group)
            self.assertEqual(set(kwargs["footprints"]), set(group))
            return {"name": name, "pcbCount": 0, "geometry": {
                r: {"source": "unavailable", "reason": "missing_geometry"} for r in group}}

        app.invoke.side_effect = invoke
        opts = connector_options({"boards": [{"project": "p", "connectors": ["AUX"]}]})
        result, _ = capture(None, ["p","p"], **opts)
        self.assertEqual([len(g) for g in groups], [20,20,2])
        self.assertEqual(set(result["p"]["geometry"]), set(refs) - {"U1"})
        self.assertNotIn("local-only", str(result))
        app.isolated.return_value.__exit__.assert_called_once()
        locate.assert_called_once()

    @patch("eemind.capture.locate_project", return_value=(Path("fixture"), Path("project")))
    @patch("eemind.capture.Bridge")
    def test_mismatched_response_is_not_accepted(self, bridge, _):
        app = bridge.return_value
        app.invoke.side_effect = [
            {"name": "p", "pages": ["p"], "netlist": {"components": {"a": {"props": {"Designator": "J1"}}}}},
            {"name": "p", "pcbCount": 1, "geometry": {"J2": {}}}]
        with self.assertRaisesRegex(RuntimeError, "geometry"):
            capture(None, ["p"])
        app.isolated.return_value.__exit__.assert_called_once()
