"""Unit tests for P7.12 manufacturing files generation, read-back verification, and strict release gate."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from eemind.contracts import read_json
from eemind.manufacturing import evaluate_manufacturing, export_manufacturing, verify_manufacturing_outputs
from eemind.review import review
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/phase2"


def _make_graph(spec, snaps=None):
    snaps = snaps if snaps is not None else read_json(EXAMPLES / "p7-e2e-boards.json")
    graph = build(spec, snaps)
    graph["review"] = review(graph)
    return graph


def _ready_spec():
    spec = read_json(EXAMPLES / "rewired.json")
    spec["harness"] = {
        "views": {"main/J1": "front", "comm/J1": "rear"},
        "wires": [
            {"endpoints": spec["wires"][0], "color": "BK", "gauge": "22 AWG"},
            {"endpoints": spec["wires"][1], "color": "GN", "gauge": "24 AWG"},
            {"endpoints": spec["wires"][2], "color": "WH", "gauge": "24 AWG"},
            {"endpoints": spec["wires"][3], "color": "RD", "gauge": "22 AWG"},
        ],
        "selection": {
            "default_spare_terminals": 1,
            "ports": {
                "main/J1": {"board_part": "B4B-XH-A"},
                "comm/J1": {"board_part": "B4B-XH-A"},
            },
        },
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
                "W04": {"load_ma": 200, "voltage_v": 3.3, "path_mode": "round_trip", "return_wire": "W01"},
            },
        },
        "routing": {
            "metric": "manhattan",
            "reserve_fixed_mm": 30,
            "reserve_pct": 10,
            "boards": {
                "main": {"x_mm": 0, "y_mm": 0, "z_mm": 0},
                "comm": {"x_mm": 200, "y_mm": 50, "z_mm": 0},
            },
        },
        "process": {
            "drawing_no": "DWG-MFG-001",
            "revision": "Rev. A",
            "title": "主控-通信生产验证线束",
            "author": "EEMind QA",
            "length_tolerance": "±5 mm (IPC/WHMA-A-620)",
            "sleeve_spec": "Ø5 mm 黑色阻燃波纹管",
            "label_spec": "两端距壳体 25 mm 处热缩线号管",
            "crimp_standard": "IPC/WHMA-A-620 Class 2",
        },
    }
    return spec


class ManufacturingTests(unittest.TestCase):
    def test_confirmed_package_exports_and_passes_readback_cross_check(self):
        spec = _ready_spec()
        g = _make_graph(spec)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            pkg = export_manufacturing(out, g, confirmed_only=True)
            self.assertTrue(pkg["confirmed_ready"])
            self.assertEqual(pkg["release_status"], "confirmed")
            self.assertTrue(pkg["verification"]["passed"])
            # 4 wires * (250 path + 30 + 25 = 305 mm) = 1220 mm = 1.22 m
            self.assertEqual(pkg["verification"]["cut_total_mm"], 1220.0)
            self.assertAlmostEqual(pkg["verification"]["bom_wire_m"], 1.22, places=3)
            for fname in ("procurement_bom.csv", "cut_list.csv", "crimp_table.csv",
                          "wire_labels.csv", "assembly_sop.html", "drawing.html",
                          "drawing.json", "manufacturing.json"):
                self.assertTrue((out / fname).is_file(), f"Missing {fname}")
            # Read back BOM and verify no fabricated stock or price
            with (out / "procurement_bom.csv").open(encoding="utf-8-sig") as f:
                bom = list(csv.DictReader(f))
            self.assertTrue(all(row["库存"] == "未查询" and row["单价"] == "未查询" for row in bom))

    def test_detects_same_count_edits_and_corrupt_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            pkg = export_manufacturing(out, _make_graph(_ready_spec()), confirmed_only=True)
            for name, col, replacement in [
                ("procurement_bom", "数量", "999"), ("crimp_table", "压接端子型号", "BAD-PART"),
                ("crimp_table", "物理针号", "99"), ("wire_labels", "线号", "W99"),
                ("cut_list", "裁线长度(mm)", "300"),
            ]:
                path = out / (name + ".csv")
                original = path.read_bytes()
                with path.open(encoding="utf-8-sig", newline="") as f:
                    rows = list(csv.reader(f))
                idx = rows[0].index(col)
                rows[1][idx] = replacement
                if name == "cut_list":
                    rows[2][idx] = "310"  # same aggregate length
                with path.open("w", encoding="utf-8-sig", newline="") as f:
                    csv.writer(f).writerows(rows)
                with self.subTest(name=name, col=col), self.assertRaisesRegex(OSError, name):
                    verify_manufacturing_outputs(out, pkg)
                path.write_bytes(original)
            for name in ("assembly_sop.html", "drawing.html", "drawing.json", "manufacturing.json"):
                path = out / name
                original = path.read_bytes()
                path.write_text("{}", encoding="utf8")
                with self.subTest(name=name), self.assertRaisesRegex(OSError, name):
                    verify_manufacturing_outputs(out, pkg)
                path.write_bytes(original)

    def test_draft_cannot_claim_release_and_failed_check_publishes_nothing(self):
        from unittest.mock import patch
        g = _make_graph(_ready_spec())
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            with patch("eemind.manufacturing.verify_manufacturing_outputs", side_effect=OSError("failed")):
                with self.assertRaises(OSError):
                    export_manufacturing(out, g, confirmed_only=True)
            self.assertEqual(list(out.iterdir()), [])
            pkg = export_manufacturing(out, g, force_draft=True)
            self.assertFalse(pkg["confirmed_ready"])
            for path in [*out.glob("*.csv"), *out.glob("*.html")]:
                self.assertIn("草稿", path.read_text(encoding="utf8"))
            with self.assertRaises(FileExistsError):
                export_manufacturing(out, g)

    def test_direct_mate_not_cut_and_zero_crimp(self):
        spec = read_json(EXAMPLES / "mating-layout.json")
        snaps = read_json(EXAMPLES / "mating-boards.json")
        # Fix B-side layout so mating review passes
        spec["harness"]["layouts"]["comm/J1"]["grid"] = [r[::-1] for r in spec["harness"]["layouts"]["comm/J1"]["grid"]]
        spec["harness"]["process"] = {
            "drawing_no": "DWG-MATE-001", "revision": "Rev. A", "title": "直接对插装配",
            "author": "QA", "length_tolerance": "N/A", "sleeve_spec": "N/A",
            "label_spec": "N/A", "crimp_standard": "N/A",
        }
        g = _make_graph(spec, snaps)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            pkg = export_manufacturing(out, g, confirmed_only=True)
            self.assertEqual(pkg["counts"]["cuttable_wires"], 0)
            self.assertEqual(pkg["counts"]["direct_mate_contacts"], 4)
            self.assertEqual(pkg["counts"]["crimp_operations"], 0)
            self.assertEqual(pkg["counts"]["label_count"], 0)
            self.assertTrue(pkg["verification"]["passed"])

    def test_blocks_confirmed_export_on_conflict_and_incomplete(self):
        # 1. Conflict (electrical error) -> strict exit 2 & confirmed_only raises ValueError
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            res_err = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "manufacture",
                 "--system", str(EXAMPLES / "upgrade.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res_err.returncode, 2)

            # 2. Incomplete (missing process / unverified selection) -> strict exit 3
            res_inc = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "manufacture",
                 "--system", str(EXAMPLES / "rewired.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res_inc.returncode, 3)

            # 3. Ampacity over-limit blocks confirmed export with exit 2
            bad = _ready_spec()
            bad["harness"]["ampacity"]["wires"]["W04"]["load_ma"] = 9000
            bad_path = p / "over.json"
            bad_path.write_text(json.dumps(bad), encoding="utf8")
            res_ov = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "manufacture",
                 "--system", str(bad_path), "--snapshots", str(EXAMPLES / "p7-e2e-boards.json"), "--strict"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res_ov.returncode, 2)
            with self.assertRaises(ValueError):
                export_manufacturing(p / "denied", _make_graph(bad), confirmed_only=True)


if __name__ == "__main__":
    unittest.main()
