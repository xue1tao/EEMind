"""Unit tests for P7.9 wire ampacity, voltage drop, and power loss analysis."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from eemind.ampacity import analyze_ampacity, export_ampacity
from eemind.contracts import read_json
from eemind.review import review
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/phase2"


def _make_graph(spec, snaps=None):
    snaps = snaps if snaps is not None else read_json(EXAMPLES / "boards.json")
    graph = build(spec, snaps)
    graph["review"] = review(graph)
    return graph


class AmpacityTests(unittest.TestCase):
    def test_insufficient_without_cited_table_never_guesses_from_color_or_awg(self):
        spec = read_json(EXAMPLES / "rewired.json")
        # Even with red color + 22 AWG + 300mm length, without ampacity.table we MUST NOT assume safe current!
        spec["harness"] = {
            "wires": [
                {"endpoints": spec["wires"][0], "color": "BK", "gauge": "22 AWG", "length_mm": 300},
                {"endpoints": spec["wires"][1], "color": "GN", "gauge": "24 AWG", "length_mm": 300},
                {"endpoints": spec["wires"][2], "color": "WH", "gauge": "24 AWG", "length_mm": 300},
                {"endpoints": spec["wires"][3], "color": "RD", "gauge": "22 AWG", "length_mm": 300},
            ],
        }
        report = analyze_ampacity(_make_graph(spec))
        self.assertEqual(report["status"], "insufficient")
        for w in report["wires"]:
            self.assertIsNone(w["ampacity_limit_a"])
            self.assertEqual(w["status"], "insufficient")
            self.assertTrue(any("不凭线色或线规推定安全电流" in m for m in w["missing"]))

    def test_normal_round_trip_vs_one_way_calculation(self):
        spec = read_json(EXAMPLES / "rewired.json")
        # Wire 0 is GND, Wire 3 is 3V3 (load_ma=120mA on comm/J1/4, range_v=[3.0,3.6] -> 3.3V)
        spec["harness"] = {
            "wires": [
                {"endpoints": spec["wires"][0], "color": "BK", "gauge": "22 AWG", "length_mm": 500},
                {"endpoints": spec["wires"][1], "color": "GN", "gauge": "24 AWG", "length_mm": 500},
                {"endpoints": spec["wires"][2], "color": "WH", "gauge": "24 AWG", "length_mm": 500},
                {"endpoints": spec["wires"][3], "color": "RD", "gauge": "22 AWG", "length_mm": 500},
            ],
            "ampacity": {
                "table": "chassis_open_air_30c",
                "ambient_c": 30,
                "bundle_count": 4,
                "path_mode": "round_trip",
                "max_drop_pct": 5.0,
                "wires": {
                    "W01": {"load_ma": 200, "voltage_v": 3.3, "path_mode": "one_way"},
                    "W02": {"load_ma": 20, "voltage_v": 3.3, "path_mode": "one_way"},
                    "W03": {"load_ma": 20, "voltage_v": 3.3, "path_mode": "one_way"},
                    "W04": {"load_ma": 500, "voltage_v": 3.3, "path_mode": "round_trip", "return_wire": "W01"},
                },
            },
        }
        report = analyze_ampacity(_make_graph(spec))
        self.assertEqual(report["status"], "normal")
        by_id = {w["wire_id"]: w for w in report["wires"]}
        # W04 round-trip with W01 (500 + 500 = 1000mm) vs W01 one-way (500mm)
        self.assertEqual(by_id["W04"]["one_way_mm"], 500.0)
        self.assertEqual(by_id["W04"]["effective_length_mm"], 1000.0)
        self.assertEqual(by_id["W01"]["one_way_mm"], 500.0)
        self.assertEqual(by_id["W01"]["effective_length_mm"], 500.0)
        # Resistance of W04 (1000mm round-trip) must be 2x W01 (500mm one-way) since both are 22 AWG
        self.assertAlmostEqual(by_id["W04"]["resistance_ohm"], 2.0 * by_id["W01"]["resistance_ohm"], places=5)
        # 22 AWG open air 5.0A * 0.65 (4-wire bundle) = 3.25A
        self.assertAlmostEqual(by_id["W04"]["ampacity_limit_a"], 3.25, places=3)
        self.assertGreater(by_id["W04"]["voltage_drop_mv"], 0)
        self.assertGreater(by_id["W04"]["power_loss_mw"], 0)

    def test_over_limit_by_ampacity_and_by_voltage_drop(self):
        spec = read_json(EXAMPLES / "rewired.json")
        # 30 AWG wire carrying 1.5 A over 2000mm round-trip -> exceeds both ampacity and 5% drop!
        spec["harness"] = {
            "wires": [
                {"endpoints": spec["wires"][0], "color": "BK", "gauge": "30 AWG", "length_mm": 2000},
                {"endpoints": spec["wires"][1], "color": "GN", "gauge": "24 AWG", "length_mm": 300},
                {"endpoints": spec["wires"][2], "color": "WH", "gauge": "24 AWG", "length_mm": 300},
                {"endpoints": spec["wires"][3], "color": "RD", "gauge": "30 AWG", "length_mm": 2000},
            ],
            "ampacity": {
                "table": "harness_bundled_40c",
                "ambient_c": 50,
                "bundle_count": 8,
                "path_mode": "round_trip",
                "max_drop_pct": 3.0,
                "wires": {
                    "W01": {"load_ma": 100, "voltage_v": 5.0, "path_mode": "one_way"},
                    "W02": {"load_ma": 10, "voltage_v": 3.3, "path_mode": "one_way"},
                    "W03": {"load_ma": 10, "voltage_v": 3.3, "path_mode": "one_way"},
                    "W04": {"load_ma": 1500, "voltage_v": 5.0, "path_mode": "round_trip"},
                },
            },
        }
        report = analyze_ampacity(_make_graph(spec))
        self.assertEqual(report["status"], "over_limit")
        w4 = next(w for w in report["wires"] if w["wire_id"] == "W04")
        self.assertEqual(w4["status"], "over_limit")
        self.assertTrue(any("超出降额载流限值" in r for r in w4["reasons"]))
        self.assertTrue(any("压降比例" in r and "超出限值" in r for r in w4["reasons"]))

    def test_length_override_updates_voltage_drop_proportionally(self):
        spec = read_json(EXAMPLES / "rewired.json")
        spec["harness"] = {
            "wires": [
                {"endpoints": spec["wires"][0], "gauge": "22 AWG", "length_mm": 200},
                {"endpoints": spec["wires"][1], "gauge": "22 AWG", "length_mm": 200},
                {"endpoints": spec["wires"][2], "gauge": "22 AWG", "length_mm": 200},
                {"endpoints": spec["wires"][3], "gauge": "22 AWG", "length_mm": 200},
            ],
            "ampacity": {
                "table": "chassis_open_air_30c",
                "ambient_c": 30,
                "bundle_count": 1,
                "path_mode": "one_way",
                "wires": {"W04": {"load_ma": 1000, "voltage_v": 5.0}},
            },
        }
        g = _make_graph(spec)
        r1 = analyze_ampacity(g)
        r2 = analyze_ampacity(g, length_overrides={"W04": {"length_mm": 600.0, "length_source": "空间规划重算"}})
        w4_a = next(w for w in r1["wires"] if w["wire_id"] == "W04")
        w4_b = next(w for w in r2["wires"] if w["wire_id"] == "W04")
        self.assertAlmostEqual(w4_b["voltage_drop_mv"], w4_a["voltage_drop_mv"] * 3.0, places=1)
        self.assertEqual(w4_b["length_source"], "空间规划重算")

    def test_cli_strict_exit_codes_and_csv_export(self):
        spec = read_json(EXAMPLES / "rewired.json")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            # Insufficient -> exit 3
            s_ins = p / "ins.json"
            s_ins.write_text(json.dumps(spec), encoding="utf8")
            r_ins = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "ampacity",
                 "--system", str(s_ins), "--snapshots", str(EXAMPLES / "boards.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(r_ins.returncode, 3)

            # Normal -> exit 0 + CSV readback
            spec["harness"] = {
                "wires": [
                    {"endpoints": w, "gauge": "22 AWG", "length_mm": 250} for w in spec["wires"]
                ],
                "ampacity": {
                    "table": "chassis_open_air_30c",
                    "ambient_c": 30,
                    "bundle_count": 4,
                    "wires": {f"W0{i}": {"load_ma": 200, "voltage_v": 3.3} for i in range(1, 5)},
                },
            }
            out = p / "out"
            out.mkdir()
            rep = export_ampacity(out, _make_graph(spec))
            self.assertEqual(rep["status"], "normal")
            with (out / "ampacity.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0][0], "线号")
            self.assertEqual(len(rows), 5)

            # Over limit -> exit 2
            spec["harness"]["ampacity"]["wires"]["W04"]["load_ma"] = 8000
            s_bad = p / "bad.json"
            s_bad.write_text(json.dumps(spec), encoding="utf8")
            r_bad = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "ampacity",
                 "--system", str(s_bad), "--snapshots", str(EXAMPLES / "boards.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(r_bad.returncode, 2)


if __name__ == "__main__":
    unittest.main()
