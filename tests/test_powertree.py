"""Unit tests for P8.3 cross-board multi-stage power tree analysis."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from eemind.contracts import read_json
from eemind.powertree import analyze_power_tree, export_power_tree
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


class PowerTreeTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")

    def _two_stage_spec(self, limit_5v_ma=310.0, efficiency=0.90):
        """Hand-calculable two-stage example matching SELF_CHECK A3:
        5V rail feeds:
          - Buck (5V -> 3.3V, eff=90%, Iq=0) feeding cross-board comm 3.3V @ 300 mA -> 220 mA reflected on 5V
          - Direct 5V load on power board @ 100 mA
        Total on 5V = 220 + 100 = 320 mA. Limit 310 mA => overload by 10 mA!
        """
        return {
            "boards": [
                {"id": "power", "project": "EEMind-Power"},
                {"id": "comm", "project": "EEMind-Comm"},
            ],
            "wires": [
                [["power", "J1", "1"], ["comm", "J1", "1"]],
                [["power", "J1", "4"], ["comm", "J1", "4"]],
            ],
            "declarations": [
                {"endpoint": ["power", "J1", "1"], "net": "GND", "protocol": "POWER", "signal": "GND", "source": "P8.3 测试"},
                {"endpoint": ["comm", "J1", "1"], "net": "GND", "protocol": "POWER", "signal": "GND", "source": "P8.3 测试"},
                {"endpoint": ["power", "J1", "4"], "net": "VCC_3V3", "protocol": "POWER", "signal": "SOURCE",
                 "range_v": [3.2, 3.4], "max_current_ma": 500, "source": "P8.3 Buck 输出"},
                {"endpoint": ["comm", "J1", "4"], "net": "VCC_3V3", "protocol": "POWER", "signal": "SINK",
                 "range_v": [3.0, 3.6], "load_ma": 300, "source": "P8.3 3.3V 通信负载"},
            ],
            "power_tree": {
                "sources": [
                    {"id": "SRC-5V", "board": "power", "net": "VCC_5V", "voltage_v": 5.0,
                     "range_v": [4.9, 5.1], "max_current_ma": limit_5v_ma, "source": "5V 稳压前级"},
                ],
                "converters": [
                    {"id": "BUCK-3V3", "board": "power", "part_number": "MP1584EN",
                     "topology": "buck", "input_net": "VCC_5V", "output_net": "VCC_3V3",
                     "vin_v": 5.0, "vin_range_v": [4.5, 28.0], "vout_v": 3.3, "vout_range_v": [3.2, 3.4],
                     "efficiency": efficiency, "iq_ma": 0.0, "max_current_ma": 1000, "source": "Buck 规格书"},
                ],
                "loads": [
                    {"id": "LD-5V-AUX", "board": "power", "net": "VCC_5V", "load_ma": 100, "source": "5V 侧直接负载"},
                ],
            },
        }

    def test_hand_calculated_two_stage_overload_and_ok(self):
        # Overload at limit=310 mA (reflected 220 mA + direct 100 mA = 320 mA > 310 mA)
        # Keep power/J1/4 SOURCE declaration present so P3 review() AND P8.3 powertree both work seamlessly!
        spec = self._two_stage_spec(limit_5v_ma=310.0)
        graph = build(spec, self.boards)
        rep = analyze_power_tree(graph, spec)

        dom_5v = next(d for d in rep["domains"] if "VCC_5V" in d["label"])
        dom_3v3 = next(d for d in rep["domains"] if "VCC_3V3" in d["label"])
        self.assertEqual(len(dom_3v3["feeds"]), 1)
        self.assertEqual(dom_3v3["feeds"][0]["id"], "BUCK-3V3")
        self.assertAlmostEqual(dom_3v3["total_current_ma"], 300.0, places=4)
        self.assertAlmostEqual(dom_5v["direct_load_ma"], 100.0, places=4)
        self.assertAlmostEqual(dom_5v["downstream_reflected_ma"], 220.0, places=4)
        self.assertAlmostEqual(dom_5v["total_current_ma"], 320.0, places=4)
        self.assertAlmostEqual(dom_5v["margin_ma"], -10.0, places=4)
        self.assertEqual(rep["overall_status"], "error")
        self.assertTrue(any(f["code"] == "PT-OVERLOAD" for f in dom_5v["findings"]))

        # Raising 5V limit to 350 mA clears overload with exact 30 mA margin!
        spec_ok = deepcopy(spec)
        spec_ok["power_tree"]["sources"][0]["max_current_ma"] = 350.0
        rep_ok = analyze_power_tree(build(spec_ok, self.boards), spec_ok)
        dom_5v_ok = next(d for d in rep_ok["domains"] if "VCC_5V" in d["label"])
        self.assertEqual(rep_ok["overall_status"], "ok")
        self.assertAlmostEqual(dom_5v_ok["margin_ma"], 30.0, places=4)

    def test_ldo_vs_buck_current_reflection(self):
        spec = self._two_stage_spec(limit_5v_ma=500.0)
        spec["declarations"] = [d for d in spec["declarations"] if d["endpoint"] != ["power", "J1", "4"]]
        spec["power_tree"]["converters"][0]["topology"] = "ldo"
        spec["power_tree"]["converters"][0]["iq_ma"] = 5.0
        spec["power_tree"]["converters"][0].pop("efficiency")
        rep = analyze_power_tree(build(spec, self.boards), spec)
        # For LDO: I_in = I_out(300) + Iq(5) = 305 mA; plus 100 mA direct = 405 mA
        dom_5v = next(d for d in rep["domains"] if "VCC_5V" in d["label"])
        self.assertAlmostEqual(dom_5v["downstream_reflected_ma"], 305.0, places=4)
        self.assertAlmostEqual(dom_5v["total_current_ma"], 405.0, places=4)
        self.assertEqual(rep["overall_status"], "ok")

    def test_repeated_taps_not_double_counted(self):
        spec = read_json(EX / "power-budget.json")
        # Wire comm J1/4 AND J2/4 to power J1/4 and J2/4 (same local rail comm/VCC_3V3!)
        spec["boards"].pop()  # remove sensor
        spec["wires"][1][1] = ["comm", "J2", "4"]
        spec["declarations"][-1] = dict(spec["declarations"][2], endpoint=["comm", "J2", "4"])
        rep = analyze_power_tree(build(spec, self.boards), spec)
        dom = rep["domains"][0]
        # comm load is 320 mA ONCE, NOT 640 mA! Supply 500 mA => margin 180 mA, status ok
        self.assertAlmostEqual(dom["total_current_ma"], 320.0, places=4)
        self.assertAlmostEqual(dom["margin_ma"], 180.0, places=4)
        self.assertEqual(rep["overall_status"], "ok")
        self.assertGreaterEqual(rep["counts"]["deduplicated_rails"], 1)

    def test_dual_source_and_backfeed_evidence(self):
        spec = self._two_stage_spec(limit_5v_ma=1000.0)
        spec["declarations"] = [d for d in spec["declarations"] if d["endpoint"] != ["power", "J1", "4"]]
        # Add a second unprotected 5.2V source on VCC_5V -> dual source + backfeed risk!
        spec["power_tree"]["sources"].append({
            "id": "SRC-USB-5V2", "board": "power", "net": "VCC_5V", "voltage_v": 5.2,
            "range_v": [5.1, 5.3], "max_current_ma": 500.0, "reverse_blocking": False, "source": "USB 5V 外部输入",
        })
        rep = analyze_power_tree(build(spec, self.boards), spec)
        self.assertEqual(rep["overall_status"], "error")
        self.assertGreaterEqual(rep["counts"]["backfeed_risks"], 1)
        self.assertGreaterEqual(rep["counts"]["dual_sources"], 1)
        bf = next(f for f in rep["findings"] if f["code"] == "PT-BACKFEED")
        self.assertAlmostEqual(bf["voltage_diff_v"], 0.2, places=4)

        # Adding explicit OR-ing protection clears PT-BACKFEED error!
        spec["power_tree"]["protections"] = [
            {"id": "D-OR1", "board": "power", "net": "VCC_5V", "type": "ideal_diode",
             "blocks_backfeed": True, "source": "LM66200 理想二极管合路"},
        ]
        rep_prot = analyze_power_tree(build(spec, self.boards), spec)
        self.assertEqual(rep_prot["counts"]["backfeed_risks"], 0)
        self.assertEqual(rep_prot["overall_status"], "unknown")
        self.assertTrue(any(f["code"] == "PT-DUAL-SOURCE" and f["level"] == "unknown"
                            for f in rep_prot["findings"]))

    def test_reverse_blocking_is_not_current_sharing(self):
        spec = self._two_stage_spec(limit_5v_ma=1000)
        feeds = spec["power_tree"]["sources"]
        feeds[0]["reverse_blocking"] = True
        feeds.append(dict(feeds[0], id="backup"))
        report = analyze_power_tree(build(spec, self.boards), spec)
        self.assertEqual(report["counts"]["backfeed_risks"], 0)
        self.assertEqual(report["overall_status"], "unknown")
        self.assertIsNone(next(d for d in report["domains"] if len(d["feeds"]) == 2)["margin_ma"])

    def test_exact_switching_boundary_and_true_small_overload(self):
        for limit, expected in [(150, "ok"), (150.000001, "ok"), (149.999999, "error")]:
            with self.subTest(limit=limit):
                spec = self._two_stage_spec()
                spec["declarations"] = []
                tree = spec["power_tree"]
                tree["sources"] = [dict(id="s", board="power", net="X", voltage_v=15, max_current_ma=limit)]
                tree["converters"] = [dict(id="c", board="power", topology="buck", input_net="X",
                                           output_net="Y", vin_v=15, vout_v=1.8, efficiency=0.72,
                                           max_power_mw=1620)]
                tree["loads"] = [dict(id="l", board="power", net="Y", load_ma=900)]
                report = analyze_power_tree(build(spec, self.boards), spec)
                json.dumps(report, allow_nan=False)
                self.assertEqual(report["overall_status"], expected)
                if expected == "error":
                    fault, = [f for f in report["findings"] if f["code"] == "PT-OVERLOAD"]
                    self.assertGreater(fault["overload_ma"], 0)
                    self.assertNotIn("超出 0.0 mA", fault["reason"])

    def test_decimal_load_sum_and_power_limit(self):
        spec = self._two_stage_spec()
        spec["declarations"] = []
        spec["power_tree"] = dict(
            sources=[dict(id="s", board="power", net="X", voltage_v=3, max_power_mw=0.9)],
            loads=[dict(id="a", board="power", net="X", load_ma=0.1),
                   dict(id="b", board="power", net="X", load_mw=0.6)])
        self.assertEqual(analyze_power_tree(build(spec, self.boards), spec)["overall_status"], "ok")

    def test_missing_board_is_local_to_both_converter_domains(self):
        tree = self._two_stage_spec(900)["power_tree"]
        for group in tree.values():
            for node in group:
                node["board"] = "removed"
        graph = {"pins": [], "boards": [{"id": "real"}]}
        tree["sources"].append(dict(id="ok", board="real", net="A", voltage_v=6, max_current_ma=70))
        report = analyze_power_tree(graph, power_tree_override=tree)
        for d in report["domains"]:
            if d["label"] == "real/A":
                self.assertEqual(d["status"], "ok")
            else:
                self.assertEqual(d["status"], "unknown")
                self.assertTrue(d["has_missing_data"])
                self.assertIsNone(d["margin_ma"])
                self.assertIn("PT-UNKNOWN-BOARD", {f["code"] for f in d["findings"]})

    def test_watts_without_voltage_keep_known_overload(self):
        tree = dict(sources=[dict(id="s", board="a", net="x", max_current_ma=90)],
                    loads=[dict(id="led", board="a", net="x", load_mw=810),
                           dict(id="motor", board="a", net="x", load_ma=110)])
        graph = {"pins": [], "boards": [{"id": "a"}]}
        report = analyze_power_tree(graph, power_tree_override=tree)
        d, = report["domains"]
        self.assertEqual({f["code"] for f in d["findings"]}, {"PT-MISSING-VOLTAGE", "PT-OVERLOAD"})
        self.assertEqual(d["margin_ma"], -20)
        self.assertEqual(d["direct_load_ma"], 110)
        self.assertIsNone(d["total_current_ma"])
        self.assertEqual(d["loads"][0]["load_mw"], 810)

    def test_multi_input_no_arbitrary_voltage_or_double_reflection(self):
        for reverse in (False, True):
            spec = self._two_stage_spec(400)
            pt = spec["power_tree"]
            conv = pt["converters"][0]
            conv.update(reverse_blocking=True, max_current_ma=200)
            pt["converters"].append(dict(conv, id="aux", vout_v=3.5, vout_range_v=[3.4, 3.6]))
            if reverse:
                pt["converters"].reverse()
            report = analyze_power_tree(build(spec, self.boards), spec)
            self.assertEqual(report["overall_status"], "unknown")
            shared, = [d for d in report["domains"] if len(d["feeds"]) == 2]
            self.assertIsNone(shared["nominal_v"])
            self.assertIsNone(shared["total_power_mw"])
            self.assertTrue(all(c["input_current_ma"] is None for c in report["converters"]))
            self.assertTrue(all(d["margin_ma"] is None for d in report["domains"]))

    def test_ambiguous_rail_cannot_borrow_load_voltage(self):
        tree = dict(sources=[dict(id=str(v), board="a", net="x", voltage_v=v,
                                  reverse_blocking=True) for v in (9, 6)],
                    loads=[dict(id="led", board="a", net="x", voltage_v=9, load_mw=540)])
        for _ in range(2):
            tree["sources"].reverse()
            report = analyze_power_tree({"pins": [], "boards": [{"id": "a"}]}, power_tree_override=tree)
            d, = report["domains"]
            self.assertEqual(d["status"], "unknown")
            self.assertIsNone(d["nominal_v"])
            self.assertIsNone(d["loads"][0]["load_ma"])
            self.assertIsNone(d["total_current_ma"])
            self.assertIn("PT-MISSING-VOLTAGE", {f["code"] for f in d["findings"]})

    def test_missing_power_limit_voltage_hides_spare_capacity(self):
        tree = dict(sources=[dict(id="s", board="a", net="x", max_current_ma=90, max_power_mw=200)],
                    loads=[dict(id="led", board="a", net="x", load_ma=50)])
        report = analyze_power_tree({"pins": [], "boards": [{"id": "a"}]}, power_tree_override=tree)
        d, = report["domains"]
        self.assertIsNone(d["margin_ma"])
        self.assertTrue(d["has_missing_data"])


    def test_inconsistent_taps_cannot_publish_a_spare_budget(self):
        spec = read_json(EX / "power-budget.json")
        spec["boards"].pop()
        spec["wires"][1][1] = ["comm", "J2", "4"]
        spec["declarations"][-1] = dict(spec["declarations"][2], endpoint=["comm", "J2", "4"], load_ma=810)
        report = analyze_power_tree(build(spec, self.boards), spec)
        d, = report["domains"]
        self.assertEqual(d["status"], "unknown")
        self.assertIsNone(d["margin_ma"])
        self.assertIsNone(d["total_current_ma"])
        self.assertIn("PT-TAP-CONFLICT", {f["code"] for f in d["findings"]})

    def test_partial_downstream_still_proves_upstream_overload(self):
        spec = self._two_stage_spec()
        spec["power_tree"]["loads"].append(dict(id="extra", board="comm", net="VCC_3V3"))
        report = analyze_power_tree(build(spec, self.boards), spec)
        self.assertEqual(report["overall_status"], "error")
        self.assertTrue(all(d["total_current_ma"] is None for d in report["domains"]))
        self.assertIsNone(report["converters"][0]["input_current_ma"])
        self.assertEqual(next(d for d in report["domains"] if d["margin_ma"] is not None)["margin_ma"], -10)

    def test_multisource_all_windows_unsafe(self):
        tree = dict(sources=[dict(id=str(v), board="a", net="x", voltage_v=v,
                                  reverse_blocking=True) for v in (6, 8)],
                    loads=[dict(id="led", board="a", net="x", range_v=[3, 4], load_ma=40)])
        report = analyze_power_tree({"pins": [], "boards": [{"id": "a"}]}, power_tree_override=tree)
        self.assertEqual(report["overall_status"], "error")
        self.assertIn("PT-VOLTAGE-MISMATCH", {f["code"] for f in report["findings"]})

    def test_cycle_detection(self):
        spec = self._two_stage_spec(limit_5v_ma=1000.0)
        spec["declarations"] = [d for d in spec["declarations"] if d["endpoint"] != ["power", "J1", "4"]]
        # Add reverse converter 3.3V -> 5V creating a closed power loop!
        spec["power_tree"]["converters"].append({
            "id": "BOOST-LOOP", "board": "power", "part_number": "MT3608",
            "topology": "boost", "input_net": "VCC_3V3", "output_net": "VCC_5V",
            "vin_v": 3.3, "vout_v": 5.0, "efficiency": 0.85, "max_current_ma": 500, "source": "反例环路",
        })
        rep = analyze_power_tree(build(spec, self.boards), spec)
        self.assertEqual(rep["overall_status"], "error")
        self.assertGreaterEqual(rep["counts"]["cycles"], 1)
        self.assertTrue(any(f["code"] == "PT-CYCLE" for f in rep["findings"]))

    def test_missing_efficiency_capacity_and_load_marked_unknown(self):
        spec = self._two_stage_spec(limit_5v_ma=1000.0)
        spec["declarations"] = [d for d in spec["declarations"] if d["endpoint"] != ["power", "J1", "4"]]
        # Remove buck efficiency, remove source max_current_ma, remove 5V load_ma
        spec["power_tree"]["converters"][0].pop("efficiency")
        spec["power_tree"]["sources"][0].pop("max_current_ma")
        spec["power_tree"]["loads"][0].pop("load_ma")
        rep = analyze_power_tree(build(spec, self.boards), spec)
        self.assertEqual(rep["overall_status"], "unknown")
        codes = {f["code"] for f in rep["findings"]}
        self.assertIn("PT-MISSING-EFFICIENCY", codes)
        self.assertIn("PT-MISSING-LOAD", codes)

    def test_cli_strict_exit_codes_and_exports(self):
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env = {**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": tmp}
            # Overload -> exit 2
            spec_err = self._two_stage_spec(limit_5v_ma=310.0)
            spec_err["declarations"] = [d for d in spec_err["declarations"] if d["endpoint"] != ["power", "J1", "4"]]
            f_err = tmp_path / "pt_err.json"
            f_err.write_text(json.dumps(spec_err), encoding="utf8")
            p2 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "powertree",
                 "--system", str(f_err), "--snapshots", str(EX / "boards.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p2.returncode, 2, p2.stdout + p2.stderr)

            # Missing efficiency -> exit 3
            spec_unk = deepcopy(spec_err)
            spec_unk["power_tree"]["sources"][0]["max_current_ma"] = 1000.0
            spec_unk["power_tree"]["converters"][0].pop("efficiency")
            f_unk = tmp_path / "pt_unk.json"
            f_unk.write_text(json.dumps(spec_unk), encoding="utf8")
            p3 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "powertree",
                 "--system", str(f_unk), "--snapshots", str(EX / "boards.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p3.returncode, 3, p3.stdout + p3.stderr)

            # Valid budget -> exit 0
            spec_ok = deepcopy(spec_err)
            spec_ok["power_tree"]["sources"][0]["max_current_ma"] = 500.0
            f_ok = tmp_path / "pt_ok.json"
            f_ok.write_text(json.dumps(spec_ok), encoding="utf8")
            p0 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "powertree",
                 "--system", str(f_ok), "--snapshots", str(EX / "boards.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p0.returncode, 0, p0.stdout + p0.stderr)
            runs = list(tmp_path.glob("powertree-*"))
            self.assertEqual(len(runs), 3)
            for r in runs:
                self.assertTrue((r / "power_tree.json").is_file())
                self.assertTrue((r / "power_tree.csv").is_file())
                self.assertTrue((r / "power_tree.html").is_file())


if __name__ == "__main__":
    unittest.main()
