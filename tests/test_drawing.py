"""Unit tests for P7.11 professional multi-branch harness engineering drawing."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from eemind.contracts import read_json
from eemind.drawing import build_drawing_model, export_drawing, render_drawing
from eemind.review import review
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/phase2"


def _make_graph(spec, snaps=None):
    snaps = snaps if snaps is not None else read_json(EXAMPLES / "boards.json")
    graph = build(spec, snaps)
    graph["review"] = review(graph)
    return graph


class DrawingTests(unittest.TestCase):
    def test_missing_process_basis_marked_unconfirmed(self):
        spec = read_json(EXAMPLES / "rewired.json")
        html, model = render_drawing(_make_graph(spec))
        self.assertEqual(model["drawing_status"], "unconfirmed")
        self.assertGreater(len(model["unconfirmed_items"]), 0)
        self.assertIn("待确认", html)
        self.assertIn("@page", html)
        self.assertIn("table-header-group", html)

    def test_multi_branch_long_labels_observation_direction_and_confirmed_drawing(self):
        # Use 3-board power-budget multi-branch topology (main/J1 <-> comm/J1, main/J2 <-> sensor/J1)
        spec = read_json(EXAMPLES / "power-budget.json")
        # Fix power overload so electrical review is clean no_conflict
        for d in spec["declarations"]:
            if d["endpoint"] == ["comm", "J1", "4"]:
                d["load_ma"] = 200
        spec["harness"] = {
            "views": {"main/J1": "front", "comm/J1": "rear", "sensor/J1": "rear"},
            "wires": [
                {"endpoints": spec["wires"][0], "color": "RD", "gauge": "22 AWG", "length_mm": 320,
                 "note": "超长加工备注测试：耐油阻燃波纹管包裹并双端加装高温热缩线号套管防磨损标识"},
                {"endpoints": spec["wires"][1], "color": "RD", "gauge": "22 AWG", "length_mm": 450},
            ],
            "selection": {
                "ports": {
                    "main/J1": {"board_part": "B4B-XH-A"},
                    "main/J2": {"board_part": "B4B-XH-A"},
                    "comm/J1": {"board_part": "B4B-XH-A"},
                    "sensor/J1": {"board_part": "B4B-XH-A"},
                }
            },
            "routing": {
                "boards": {
                    "main": {"x_mm": 0, "y_mm": 0},
                    "comm": {"x_mm": 220, "y_mm": 40},
                    "sensor": {"x_mm": 260, "y_mm": -120},
                },
            },
            "process": {
                "drawing_no": "DWG-P711-001",
                "revision": "Rev. A",
                "title": "三板多分支供电线束工程图",
                "author": "EEMind Test",
                "length_tolerance": "±5 mm (IPC/WHMA-A-620 Class 2)",
                "sleeve_spec": "Ø6 mm 黑色阻燃波纹管",
                "label_spec": "两端距壳体 25 mm 处热缩线号管",
                "crimp_standard": "IPC/WHMA-A-620 拉力抽检",
            },
        }
        spec["boards"][0]["project"] = "EEMind-Main-V2"
        g = _make_graph(spec, read_json(EXAMPLES / "p7-e2e-boards.json"))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            model = export_drawing(out, g)
            self.assertEqual(model["drawing_status"], "confirmed")
            self.assertEqual(model["unconfirmed_items"], [])
            self.assertEqual(len(model["branches"]), 2)
            # Check observation directions match views
            self.assertEqual(model["ports"]["comm/J1"]["view"], "rear")
            self.assertEqual(model["ports"]["comm/J1"]["view_label"], "背视 · 进线面")
            self.assertEqual(model["ports"]["main/J1"]["view"], "front")
            # Check terminal & strip length pulled from verified JST XH catalog
            self.assertEqual(model["ports"]["comm/J1"]["terminal_part"], "SXH-001T-P0.6")
            self.assertIn("2.5–3.0 mm", model["ports"]["comm/J1"]["strip_mm"])
            html = (out / "drawing.html").read_text(encoding="utf8")
            self.assertIn("DWG-P711-001", html)
            self.assertIn("主干分支点 JNC-01", html)
            self.assertIn("背视 · 进线面", html)
            self.assertIn("SXH-001T-P0.6", html)

    def test_mixed_manual_lengths_have_no_shared_dimension(self):
        spec = read_json(EXAMPLES / "p7-e2e-harness.json")
        html, model = render_drawing(_make_graph(spec, read_json(EXAMPLES / "p7-e2e-boards.json")))
        br = model["branches"][0]
        self.assertIsNone(br["effective_mm"])
        self.assertEqual(br["wire_lengths_mm"]["W02"], 420)
        self.assertIn("W02 420.0 mm", html.split("</svg>")[0])
        self.assertIn("W04 354.5 mm", br["length_label"])

    def test_cli_strict_blocks_conflict_and_unconfirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            # Electrical conflict -> exit 2
            res_err = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "drawing",
                 "--system", str(EXAMPLES / "upgrade.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res_err.returncode, 2)
            # Clean electrical but missing process basis -> exit 3
            res_unk = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "drawing",
                 "--system", str(EXAMPLES / "rewired.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res_unk.returncode, 3)


if __name__ == "__main__":
    unittest.main()
