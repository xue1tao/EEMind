"""Unit tests for P7.10 spatial routing, common coordinate transform, manual length preservation, and voltage-drop linkage."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from eemind.contracts import read_json
from eemind.review import review
from eemind.routing import analyze_routing, export_routing, local_to_global
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/phase2"


def _make_graph(spec, snaps=None):
    snaps = snaps if snaps is not None else read_json(EXAMPLES / "boards.json")
    graph = build(spec, snaps)
    graph["review"] = review(graph)
    return graph


class RoutingTests(unittest.TestCase):
    def test_missing_board_placement_explicitly_reported(self):
        spec = read_json(EXAMPLES / "rewired.json")
        # No harness.routing.boards -> MUST report missing_placement and NEVER subtract local coords!
        report = analyze_routing(_make_graph(spec))
        self.assertEqual(report["status"], "missing_placement")
        self.assertEqual(report["missing_boards"], ["comm", "main"])
        for w in report["wires"]:
            self.assertEqual(w["status"], "missing_placement")
            self.assertIsNone(w["path_mm"])
            self.assertTrue(any("共同坐标系" in n for n in w["notes"]))

    def test_local_to_global_rotation_and_transform(self):
        # Local (10, 0, 0) on board at (100, 50, 10) rotated +90 deg -> global (100, 60, 10)
        g = local_to_global((10.0, 0.0, 0.0), {"x_mm": 100.0, "y_mm": 50.0, "z_mm": 10.0, "rotation_deg": 90.0})
        self.assertEqual(g, (100.0, 60.0, 10.0))

    def test_board_move_recalculates_length_cascades_voltage_drop_and_preserves_manual_value(self):
        spec = read_json(EXAMPLES / "rewired.json")
        spec["harness"] = {
            "wires": [
                {"endpoints": spec["wires"][0], "color": "BK", "gauge": "22 AWG"},
                {"endpoints": spec["wires"][1], "color": "GN", "gauge": "24 AWG"},
                {"endpoints": spec["wires"][2], "color": "WH", "gauge": "24 AWG"},
                {"endpoints": spec["wires"][3], "color": "RD", "gauge": "22 AWG"},
            ],
            "ampacity": {
                "table": "chassis_open_air_30c",
                "ambient_c": 30,
                "bundle_count": 4,
                "path_mode": "round_trip",
                "wires": {
                    "W01": {"load_ma": 500, "voltage_v": 5.0, "path_mode": "one_way"},
                    "W02": {"load_ma": 20, "voltage_v": 3.3, "path_mode": "one_way"},
                    "W03": {"load_ma": 20, "voltage_v": 3.3, "path_mode": "one_way"},
                    "W04": {"load_ma": 1000, "voltage_v": 5.0, "path_mode": "round_trip", "return_wire": "W01"},
                },
            },
            "routing": {
                "metric": "manhattan",
                "reserve_fixed_mm": 30,
                "reserve_pct": 10,
                "boards": {
                    "main": {"x_mm": 0, "y_mm": 0, "z_mm": 0, "rotation_deg": 0},
                    "comm": {"x_mm": 200, "y_mm": 100, "z_mm": 0, "rotation_deg": 90},
                },
                "ports": {
                    "main/J1": {"local_x_mm": 20, "local_y_mm": 0, "local_z_mm": 0, "source": "PCB CAD"},
                    "comm/J1": {"local_x_mm": 10, "local_y_mm": 0, "local_z_mm": 0, "source": "PCB CAD"},
                },
                "waypoints": [{"id": "WP1", "x_mm": 120, "y_mm": 0, "z_mm": 0, "label": "线槽拐点"}],
                "manual_lengths": {"W02": 420.0},
            },
        }
        r1 = analyze_routing(_make_graph(spec))
        w1_a = {w["wire_id"]: w for w in r1["wires"]}
        # main/J1 global = (20, 0, 0); comm/J1 local (10,0) rot 90 at (200,100) = (200, 110, 0)
        # Manhattan via WP1(120,0,0): |120-20| + (|200-120|+|110-0|) = 100 + 190 = 290 mm
        self.assertEqual(w1_a["W04"]["path_mm"], 290.0)
        self.assertEqual(w1_a["W04"]["margin_mm"], 59.0)  # 30 + 29
        self.assertEqual(w1_a["W04"]["cut_mm"], 349.0)
        # W02 preserves manual length 420.0 while still showing estimated cut 349.0!
        self.assertEqual(w1_a["W02"]["manual_mm"], 420.0)
        self.assertEqual(w1_a["W02"]["effective_mm"], 420.0)
        self.assertEqual(w1_a["W02"]["status"], "manual_confirmed")

        # Move comm board farther away -> x_mm = 600 -> path increases by 400 mm!
        spec["harness"]["routing"]["boards"]["comm"]["x_mm"] = 600
        r2 = analyze_routing(_make_graph(spec))
        w1_b = {w["wire_id"]: w for w in r2["wires"]}
        self.assertEqual(w1_b["W04"]["path_mm"], 690.0)
        self.assertEqual(w1_b["W04"]["cut_mm"], 789.0)
        # Voltage drop on W04 MUST increase when board moves farther!
        self.assertGreater(w1_b["W04"]["linked_voltage_drop_mv"], w1_a["W04"]["linked_voltage_drop_mv"] * 2.0)
        # Manual length on W02 is STILL preserved at 420.0, AND now flagged manual_short (< 690 mm)!
        self.assertEqual(w1_b["W02"]["manual_mm"], 420.0)
        self.assertEqual(w1_b["W02"]["status"], "manual_short")

    def test_cli_strict_and_csv_export(self):
        spec = read_json(EXAMPLES / "rewired.json")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            s1 = p / "no_pose.json"
            s1.write_text(json.dumps(spec), encoding="utf8")
            r_miss = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "route",
                 "--system", str(s1), "--snapshots", str(EXAMPLES / "boards.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(r_miss.returncode, 3)

            spec["harness"] = {
                "wires": [{"endpoints": w, "gauge": "22 AWG"} for w in spec["wires"]],
                "routing": {
                    "boards": {
                        "main": {"x_mm": 0, "y_mm": 0, "z_mm": 0},
                        "comm": {"x_mm": 150, "y_mm": 50, "z_mm": 0},
                    }
                },
            }
            out = p / "out"
            out.mkdir()
            rep = export_routing(out, _make_graph(spec))
            self.assertEqual(rep["status"], "estimated")
            with (out / "routing.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0][0], "线号")
            self.assertEqual(len(rows), 5)


if __name__ == "__main__":
    unittest.main()
