"""Unit tests for P7.8 connector & wire smart selection and draft procurement BOM."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from eemind.contracts import read_json
from eemind.review import review
from eemind.selection import analyze_selection, export_selection
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/phase2"


def _make_graph(spec, snaps=None):
    snaps = snaps if snaps is not None else read_json(EXAMPLES / "boards.json")
    graph = build(spec, snaps)
    graph["review"] = review(graph)
    return graph


class SelectionTests(unittest.TestCase):
    def test_verified_exact_board_part_produces_bom_without_price_or_stock(self):
        spec = read_json(EXAMPLES / "rewired.json")
        spec["harness"] = {
            "wires": [
                {"endpoints": spec["wires"][0], "color": "BK", "gauge": "22 AWG", "length_mm": 250},
                {"endpoints": spec["wires"][1], "color": "GN", "gauge": "24 AWG", "length_mm": 250},
                {"endpoints": spec["wires"][2], "color": "WH", "gauge": "24 AWG", "length_mm": 250},
                {"endpoints": spec["wires"][3], "color": "RD", "gauge": "22 AWG", "length_mm": 250},
            ],
            "selection": {
                "default_spare_terminals": 2,
                "ports": {
                    "main/J1": {"board_part": "B4B-XH-A"},
                    "comm/J1": {"board_part": "B4B-XH-A"},
                },
            },
        }
        report = analyze_selection(_make_graph(spec, read_json(EXAMPLES / "p7-e2e-boards.json")))
        self.assertEqual(report["status"], "verified")
        self.assertEqual(report["counts"]["verified"], 2)
        for p in report["ports"]:
            self.assertEqual(p["status"], "verified")
            self.assertEqual(p["housing"]["part_number"], "XHP-4")
            self.assertEqual(p["terminal"]["part_number"], "SXH-001T-P0.6")
            self.assertEqual(p["terminal"]["net_quantity"], 4)
            self.assertEqual(p["terminal"]["spare_quantity"], 2)
            self.assertEqual(p["terminal"]["quantity"], 6)
            self.assertIn("E-XH-2023", p["basis"])
            self.assertIsNone(p["stock"])
            self.assertIsNone(p["unit_price"])
        bom_by_pn = {row["part_number"]: row for row in report["bom"]}
        self.assertEqual(bom_by_pn["XHP-4"]["quantity"], 2)
        self.assertEqual(bom_by_pn["SXH-001T-P0.6"]["quantity"], 12)
        self.assertEqual(bom_by_pn["UL1007-22AWG"]["quantity"], 0.5)
        self.assertEqual(bom_by_pn["UL1007-24AWG"]["quantity"], 0.5)
        for row in report["bom"]:
            self.assertIsNone(row["stock"])
            self.assertIsNone(row["unit_price"])
            self.assertIn("未查询", row["commercial_note"])

    def test_same_pitch_or_footprint_only_is_candidate_never_verified(self):
        # Default boards.json has HDR-M-2.54_1x4 footprint with LCSC C124375 (not an exact M20 board part).
        spec = read_json(EXAMPLES / "rewired.json")
        report = analyze_selection(_make_graph(spec))
        self.assertEqual(report["status"], "candidate")
        for p in report["ports"]:
            self.assertEqual(p["status"], "candidate")
            self.assertTrue(any("同系列或同针距不能单独作为配套证明" in r for r in p["reasons"]))

    def test_insufficient_when_unknown_part_and_no_pitch(self):
        snaps = read_json(EXAMPLES / "boards.json")
        for name in ("EEMind-Main-V2", "EEMind-Comm"):
            for comp in snaps[name]["netlist"]["components"].values():
                if comp["props"].get("Designator") == "J1":
                    comp["props"]["FootprintName"] = "CUSTOM_CONN_XYZ"
                    comp["props"]["Supplier Part"] = "UNKNOWN-PART-999"
        spec = read_json(EXAMPLES / "rewired.json")
        report = analyze_selection(_make_graph(spec, snaps))
        self.assertEqual(report["status"], "insufficient")
        self.assertEqual(report["counts"]["insufficient"], 2)
        self.assertEqual(report["bom"], [])

    def test_incompatible_wire_gauge_and_overcurrent(self):
        spec = read_json(EXAMPLES / "rewired.json")
        # JST PH rated 2.0A, AWG 30-24. Declare 16 AWG wire -> incompatible!
        spec["harness"] = {
            "wires": [
                {"endpoints": spec["wires"][0], "gauge": "16 AWG", "length_mm": 100},
            ],
            "selection": {
                "ports": {
                    "main/J1": {"board_part": "B4B-PH-K-S"},
                    "comm/J1": {"board_part": "B4B-PH-K-S"},
                }
            },
        }
        report = analyze_selection(_make_graph(spec))
        self.assertEqual(report["status"], "incompatible")
        self.assertEqual(report["counts"]["incompatible"], 2)
        self.assertTrue(any("超出端子" in r for r in report["ports"][0]["reasons"]))

        # Overcurrent: 2500 mA load on JST PH (2.0A rated)
        spec2 = read_json(EXAMPLES / "rewired.json")
        for d in spec2["declarations"]:
            if d["endpoint"] == ["comm", "J1", "4"]:
                d["load_ma"] = 2500
        spec2["harness"] = {
            "selection": {
                "ports": {
                    "main/J1": {"board_part": "B4B-PH-K-S"},
                    "comm/J1": {"board_part": "B4B-PH-K-S"},
                }
            }
        }
        report2 = analyze_selection(_make_graph(spec2))
        comm_port = next(p for p in report2["ports"] if p["port"] == "comm/J1")
        self.assertEqual(comm_port["status"], "incompatible")
        self.assertTrue(any("超出" in r and "额定电流" in r for r in comm_port["reasons"]))

    def test_direct_mate_excluded_from_cable_bom(self):
        spec = read_json(EXAMPLES / "mating-layout.json")
        snaps = read_json(EXAMPLES / "mating-boards.json")
        report = analyze_selection(_make_graph(spec, snaps))
        self.assertEqual(report["counts"]["direct_mate"], 2)
        self.assertEqual(report["bom"], [])

    def test_export_and_cli_strict_exit_codes(self):
        spec = read_json(EXAMPLES / "rewired.json")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Candidate-only -> strict exits 3
            cand_sys = tmp_path / "cand.json"
            cand_sys.write_text(json.dumps(spec), encoding="utf8")
            res = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "select",
                 "--system", str(cand_sys), "--snapshots", str(EXAMPLES / "boards.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 3)

            # Verified -> strict exits 0 and writes verified CSV & JSON
            spec["harness"] = {
                "selection": {"ports": {
                    "main/J1": {"board_part": "B4B-XH-A"},
                    "comm/J1": {"board_part": "B4B-XH-A"},
                }}
            }
            ver_sys = tmp_path / "ver.json"
            ver_sys.write_text(json.dumps(spec), encoding="utf8")
            out_dir = tmp_path / "out"
            out_dir.mkdir()
            report = export_selection(out_dir, _make_graph(spec, read_json(EXAMPLES / "p7-e2e-boards.json")))
            self.assertEqual(report["status"], "verified")
            with (out_dir / "bom_draft.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0][0], "类别")
            self.assertTrue(any("XHP-4" in r and "未查询" in r for r in rows[1:]))

            # Incompatible -> strict exits 2
            spec["harness"]["wires"] = [{"endpoints": spec["wires"][0], "gauge": "12 AWG"}]
            bad_sys = tmp_path / "bad.json"
            bad_sys.write_text(json.dumps(spec), encoding="utf8")
            res2 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "select",
                 "--system", str(bad_sys), "--snapshots", str(EXAMPLES / "boards.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res2.returncode, 2)


if __name__ == "__main__":
    unittest.main()
