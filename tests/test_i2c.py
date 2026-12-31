import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from eemind.__main__ import analyze
from eemind.compare import compare
from eemind.contracts import read_json
from eemind.eco import compare_cli
from eemind.report import render
from eemind.review import review
from eemind.topology import build, projects, validate_manifest


ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


class I2CWiringReviewTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.straight = read_json(EX / "i2c.json")
        self.swapped = read_json(EX / "i2c-swap.json")

    def test_straight_through_confirms_order_with_scope_note(self):
        graph = build(self.straight, self.boards)
        rows = review(graph)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r["status"] == "no_conflict" for r in rows))
        info = [f for r in rows for f in r["findings"]]
        self.assertEqual([f["code"] for f in info], ["I2C-02", "I2C-02"])
        self.assertTrue(all(f["level"] == "info" for f in info))
        for item in info:
            self.assertIn("地址", item["reason"])
            self.assertIn("上拉", item["reason"])
            self.assertNotIn("通过", item["reason"])

    def test_swapped_sda_scl_reports_error_with_endpoints(self):
        graph = build(self.swapped, self.boards)
        rows = review(graph)
        errors = [r for r in rows if r["status"] == "error"]
        self.assertEqual(len(errors), 2)
        reasons = [f["reason"] for r in errors for f in r["findings"] if f["code"] == "I2C-01"]
        self.assertEqual(len(reasons), 2)
        self.assertTrue(any("sensor_a/J1/2" in r and "sensor_b/J1/3" in r for r in reasons))
        self.assertTrue(any("sensor_b/J1/2" in r and "sensor_a/J1/3" in r for r in reasons))

    def test_unwired_same_name_boards_have_no_false_positive(self):
        spec = copy.deepcopy(self.straight)
        spec["wires"] = []
        self.assertEqual(review(build(spec, self.boards)), [])

        # Add a third unwired EEMind-Sensor board with declarations alongside two wired boards.
        spec = copy.deepcopy(self.straight)
        spec["boards"].append({"id": "sensor_c", "project": "EEMind-Sensor"})
        spec["declarations"].extend([
            {"endpoint": ["sensor_c", "J1", "2"], "net": "I2C_SDA",
             "protocol": "I2C", "signal": "SDA", "source": "测试假设"},
            {"endpoint": ["sensor_c", "J1", "3"], "net": "I2C_SCL",
             "protocol": "I2C", "signal": "SCL", "source": "测试假设"},
        ])
        rows = review(build(spec, self.boards))
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r["status"] == "no_conflict" for r in rows))
        self.assertTrue(all("sensor_c" not in "/".join(ep) for r in rows for ep in r["endpoints"]))

    def test_missing_declaration_marks_unknown_and_no_wiring_confirmation(self):
        spec = copy.deepcopy(self.straight)
        spec["declarations"] = [d for d in spec["declarations"]
                                if d["endpoint"] != ["sensor_b", "J1", "2"]]
        rows = review(build(spec, self.boards))
        sda_row = next(r for r in rows if ["sensor_a", "J1", "2"] in r["endpoints"])
        self.assertEqual(sda_row["status"], "unknown")
        self.assertEqual([f["code"] for f in sda_row["findings"]], ["DATA-01"])

    def test_stale_declaration_marks_unknown_without_false_i2c_error(self):
        boards = copy.deepcopy(self.boards)
        boards["EEMind-Sensor"]["netlist"]["components"]["gge1"]["pinInfoMap"]["2"]["net"] = "I2C_SDA_V2"
        rows = review(build(self.swapped, boards))
        for pin in (["sensor_a", "J1", "2"], ["sensor_b", "J1", "2"]):
            row = next(r for r in rows if pin in r["endpoints"])
            self.assertEqual(row["status"], "unknown")
            self.assertEqual([f["code"] for f in row["findings"]], ["DATA-02"])

    def test_conflicting_declaration_marks_unknown(self):
        spec = copy.deepcopy(self.straight)
        for decl in spec["declarations"]:
            if decl["endpoint"] == ["sensor_b", "J1", "2"]:
                decl["signal"] = "SCL"
        rows = review(build(spec, self.boards))
        sda_row = next(r for r in rows if ["sensor_b", "J1", "2"] in r["endpoints"])
        self.assertEqual(sda_row["status"], "unknown")
        self.assertEqual([f["code"] for f in sda_row["findings"]], ["DATA-03"])

    def test_cli_strict_and_html_for_i2c_wiring(self):
        for name, expected_code, expected_text in [
            ("i2c", 0, "I2C-02"),
            ("i2c-swap", 2, "I2C-01"),
        ]:
            with self.subTest(case=name), TemporaryDirectory() as folder:
                proc = subprocess.run(
                    [sys.executable, "-X", "utf8", "-m", "eemind", "topology",
                     "--system", str(EX / f"{name}.json"), "--strict"],
                    cwd=folder, env={**os.environ, "PYTHONPATH": str(ROOT)},
                    capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(proc.returncode, expected_code, proc.stderr)
                self.assertIn(expected_text, proc.stdout)
                html_files = list(Path(folder).glob("artifacts/*/topology.html"))
                self.assertEqual(len(html_files), 1)
                html = html_files[0].read_text(encoding="utf-8")
                self.assertIn(expected_text, html)
                if name == "i2c":
                    self.assertIn("未检查", html)

    def test_render_direct_includes_i2c_findings(self):
        graph = build(self.swapped, self.boards)
        graph["review"] = review(graph)
        html = render(graph)
        self.assertIn("I2C-01", html)
        self.assertIn("sensor_a/J1/2", html)
        self.assertIn("sensor_b/J1/3", html)


class I2CAddressReviewTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.conflict = read_json(EX / "i2c-addr-conflict.json")
        self.ok = read_json(EX / "i2c-addr-ok.json")
        self.incomplete = read_json(EX / "i2c-addr-incomplete.json")

    def bus_rows(self, spec, boards=None):
        rows = review(build(spec, boards or self.boards))
        return [r for r in rows if r.get("kind") == "i2c_bus"]

    def test_misbound_scl_is_not_evidence_of_a_short(self):
        self.conflict["i2c_devices"][0]["scl"] = ["sensor_a", "J2", "2"]
        rows = self.bus_rows(self.conflict)
        codes = {f["code"] for r in rows for f in r["findings"]}
        self.assertIn("I2C-04", codes)
        self.assertNotIn("I2C-01", codes)

    def test_controller_only_has_no_address_evidence(self):
        for dev in self.ok["i2c_devices"]:
            dev["role"] = "controller"
            dev.pop("address", None)
        self.assertEqual(self.bus_rows(self.ok)[0]["status"], "unknown")

    def test_local_bus_does_not_replace_cross_board_review(self):
        self.ok["wires"] = []
        with TemporaryDirectory() as folder:
            path = Path(folder) / "local.json"
            path.write_text(json.dumps(self.ok), encoding="utf8")
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "topology",
                 "--system", str(path), "--snapshots", str(EX / "boards.json"), "--strict"],
                cwd=folder, env={**os.environ, "PYTHONPATH": str(ROOT)},
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 3, proc.stderr)

    def test_same_bus_same_address_reports_conflict(self):
        buses = self.bus_rows(self.conflict)
        self.assertEqual(len(buses), 1)
        self.assertEqual(buses[0]["status"], "error")
        codes = [f["code"] for f in buses[0]["findings"]]
        self.assertEqual(codes, ["I2C-03"])
        reason = buses[0]["findings"][0]["reason"]
        self.assertIn("0x48", reason)
        self.assertIn("sensor_a/U1", reason)
        self.assertIn("sensor_b/U1", reason)

    def test_different_address_same_bus_and_same_address_different_bus_no_conflict(self):
        rows = review(build(self.ok, self.boards))
        self.assertTrue(all(r["status"] == "no_conflict" for r in rows))
        buses = [r for r in rows if r.get("kind") == "i2c_bus"]
        self.assertEqual(len(buses), 2)
        self.assertTrue(all(f["code"] == "I2C-02" and f["level"] == "info"
                            for b in buses for f in b["findings"]))

    def test_single_device_never_double_counted_across_sda_and_scl(self):
        spec = copy.deepcopy(self.conflict)
        spec["i2c_devices"] = [spec["i2c_devices"][0]]
        buses = self.bus_rows(spec)
        self.assertEqual(len(buses), 1)
        self.assertEqual(buses[0]["status"], "no_conflict")
        self.assertEqual([f["code"] for f in buses[0]["findings"]], ["I2C-02"])

    def test_unwired_same_net_and_ref_devices_never_merge(self):
        spec = copy.deepcopy(self.conflict)
        spec["wires"] = []
        buses = self.bus_rows(spec)
        self.assertEqual(len(buses), 2)
        self.assertTrue(all(b["status"] == "no_conflict" for b in buses))

    def test_daisy_chain_and_pass_through_connector_detects_conflict(self):
        spec = copy.deepcopy(self.conflict)
        spec["boards"].append({"id": "sensor_c", "project": "EEMind-Sensor"})
        spec["wires"].extend([
            [["sensor_b", "J2", "2"], ["sensor_c", "J1", "2"]],
            [["sensor_b", "J2", "3"], ["sensor_c", "J1", "3"]],
        ])
        spec["declarations"].extend([
            {"endpoint": ["sensor_b", "J2", "2"], "net": "I2C_SDA",
             "protocol": "I2C", "signal": "SDA", "source": "测试假设"},
            {"endpoint": ["sensor_b", "J2", "3"], "net": "I2C_SCL",
             "protocol": "I2C", "signal": "SCL", "source": "测试假设"},
            {"endpoint": ["sensor_c", "J1", "2"], "net": "I2C_SDA",
             "protocol": "I2C", "signal": "SDA", "source": "测试假设"},
            {"endpoint": ["sensor_c", "J1", "3"], "net": "I2C_SCL",
             "protocol": "I2C", "signal": "SCL", "source": "测试假设"},
        ])
        spec["i2c_devices"] = [
            {"id": "U1", "sda": ["sensor_a", "J1", "2"], "scl": ["sensor_a", "J1", "3"],
             "address": 0x48, "source": "测试假设"},
            {"id": "U1", "sda": ["sensor_c", "J1", "2"], "scl": ["sensor_c", "J1", "3"],
             "address": 0x48, "source": "测试假设"},
        ]
        buses = self.bus_rows(spec)
        self.assertEqual(len(buses), 1)
        self.assertEqual(buses[0]["status"], "error")
        self.assertEqual([f["code"] for f in buses[0]["findings"]], ["I2C-03"])

    def test_same_board_two_devices_same_address_conflict(self):
        spec = copy.deepcopy(self.conflict)
        spec["i2c_devices"] = [
            {"board": "sensor_a", "id": "U1", "sda": ["sensor_a", "J1", "2"],
             "scl": ["sensor_a", "J1", "3"], "address": 0x50, "source": "测试假设"},
            {"board": "sensor_a", "id": "U2", "sda": ["sensor_a", "J1", "2"],
             "scl": ["sensor_a", "J1", "3"], "address": 0x50, "source": "测试假设"},
        ]
        buses = self.bus_rows(spec)
        self.assertEqual(len(buses), 1)
        self.assertEqual(buses[0]["status"], "error")
        self.assertEqual([f["code"] for f in buses[0]["findings"]], ["I2C-03"])

    def test_missing_address_is_unknown(self):
        buses = self.bus_rows(self.incomplete)
        self.assertEqual(len(buses), 1)
        self.assertEqual(buses[0]["status"], "unknown")
        self.assertEqual([f["code"] for f in buses[0]["findings"]], ["I2C-06"])

    def test_reserved_address_is_unknown_without_false_conflict(self):
        for reserved in (0x00, 0x07, 0x78, 0x7F):
            with self.subTest(address=hex(reserved)):
                spec = copy.deepcopy(self.conflict)
                spec["i2c_devices"][0]["address"] = reserved
                spec["i2c_devices"][1]["address"] = reserved
                buses = self.bus_rows(spec)
                self.assertEqual(buses[0]["status"], "unknown")
                self.assertTrue(all(f["code"] == "I2C-06" for f in buses[0]["findings"]))

    def test_single_wire_only_is_unknown_and_no_false_conflict(self):
        spec = copy.deepcopy(self.conflict)
        # Keep only SDA wire; remove SCL wire.
        spec["wires"] = [w for w in spec["wires"] if w[0][2] != "3"]
        buses = self.bus_rows(spec)
        self.assertEqual(len(buses), 2)
        for bus in buses:
            self.assertEqual(bus["status"], "unknown")
            self.assertEqual([f["code"] for f in bus["findings"]], ["I2C-05"])

    def test_partial_bus_shared_sda_different_scl_is_unknown(self):
        spec = copy.deepcopy(self.ok)
        # Connect bus1_a/J2/2 (SDA) to bus2_a/J2/2 (SDA) so bus1 and bus2 share SDA but keep separate SCLs.
        spec["wires"].append([["bus1_a", "J2", "2"], ["bus2_a", "J2", "2"]])
        spec["declarations"].extend([
            {"endpoint": ["bus1_a", "J2", "2"], "net": "I2C_SDA",
             "protocol": "I2C", "signal": "SDA", "source": "测试假设"},
            {"endpoint": ["bus2_a", "J2", "2"], "net": "I2C_SDA",
             "protocol": "I2C", "signal": "SDA", "source": "测试假设"},
        ])
        buses = self.bus_rows(spec)
        self.assertEqual(len(buses), 2)
        for bus in buses:
            self.assertEqual(bus["status"], "unknown")
            self.assertEqual([f["code"] for f in bus["findings"]], ["I2C-05"])

    def test_missing_or_stale_or_wrong_role_terminal_declaration_is_unknown(self):
        # Missing pin declaration
        spec = copy.deepcopy(self.conflict)
        spec["declarations"] = [d for d in spec["declarations"]
                                if d["endpoint"] != ["sensor_b", "J1", "2"]]
        buses = self.bus_rows(spec)
        self.assertEqual(buses[0]["status"], "unknown")
        self.assertEqual([f["code"] for f in buses[0]["findings"]], ["I2C-04"])

        # Stale pin declaration
        boards = copy.deepcopy(self.boards)
        boards["EEMind-Sensor"]["netlist"]["components"]["gge1"]["pinInfoMap"]["2"]["net"] = "I2C_SDA_NEW"
        buses = self.bus_rows(self.conflict, boards=boards)
        self.assertEqual(buses[0]["status"], "unknown")
        self.assertTrue(all(f["code"] == "I2C-04" for f in buses[0]["findings"]))

        # Conflicting terminal declaration (DATA-03) on device pin -> I2C-04 unknown, no false conflict
        spec_conflict_decl = copy.deepcopy(self.conflict)
        for d in spec_conflict_decl["declarations"]:
            if d["endpoint"] == ["sensor_b", "J1", "2"]:
                d["signal"] = "SCL"
        buses_conflict_decl = self.bus_rows(spec_conflict_decl)
        self.assertEqual(buses_conflict_decl[0]["status"], "unknown")
        self.assertEqual([f["code"] for f in buses_conflict_decl[0]["findings"]], ["I2C-04"])

        # Wrong protocol declared on sda endpoint (distinct net/group, e.g. UART TX) -> I2C-04 unknown
        boards_uart = copy.deepcopy(self.boards)
        boards_uart["EEMind-Sensor"]["netlist"]["components"]["gge1"]["pinInfoMap"]["2"]["net"] = "UART_TX"
        boards_uart["EEMind-Sensor"]["netlist"]["components"]["gge2"]["pinInfoMap"]["2"]["net"] = "UART_TX"
        spec_wrong = copy.deepcopy(self.conflict)
        spec_wrong["wires"] = []
        for d in spec_wrong["declarations"]:
            if d["endpoint"][2] == "2":
                d["net"] = "UART_TX"
                d["protocol"] = "UART"
                d["signal"] = "TX"
        buses = self.bus_rows(spec_wrong, boards=boards_uart)
        self.assertEqual(len(buses), 2)
        for b in buses:
            self.assertEqual(b["status"], "unknown")
            self.assertEqual([f["code"] for f in b["findings"]], ["I2C-04"])

    def test_conflict_coexists_with_missing_address_as_error(self):
        spec = copy.deepcopy(self.conflict)
        spec["i2c_devices"].append({
            "board": "sensor_a", "id": "U2",
            "sda": ["sensor_a", "J1", "2"], "scl": ["sensor_a", "J1", "3"],
            "source": "测试假设 · 未知地址器件",
        })
        buses = self.bus_rows(spec)
        self.assertEqual(len(buses), 1)
        self.assertEqual(buses[0]["status"], "error")
        self.assertEqual({f["code"] for f in buses[0]["findings"]}, {"I2C-03", "I2C-06"})

    def test_mux_does_not_hide_direct_conflict(self):
        # Case 1: role="mux" on bus
        spec = copy.deepcopy(self.conflict)
        spec["i2c_devices"].append({
            "board": "sensor_a", "id": "U_MUX", "role": "mux",
            "sda": ["sensor_a", "J1", "2"], "scl": ["sensor_a", "J1", "3"],
            "address": 0x70, "source": "测试假设 · TCA9548A",
        })
        buses = self.bus_rows(spec)
        self.assertEqual(buses[0]["status"], "error")
        self.assertCountEqual([f["code"] for f in buses[0]["findings"]], ["I2C-07", "I2C-03"])
        downstream = dict(spec["i2c_devices"][0], id="downstream", via_mux="U_MUX/CH0")
        spec["i2c_devices"].insert(0, downstream)
        bus = self.bus_rows(spec)[0]
        conflict, = [f for f in bus["findings"] if f["level"] == "error"]
        self.assertNotIn("downstream", conflict["reason"])
        self.assertEqual(sum(f["level"] == "unknown" for f in bus["findings"]), 2)
        spec["i2c_devices"][1]["address"] = 0x39
        self.assertEqual(self.bus_rows(spec)[0]["status"], "unknown")

    def test_mux_channel_isolation_remains_unknown(self):
        spec2 = copy.deepcopy(self.conflict)
        spec2["i2c_devices"][0]["via_mux"] = "U_MUX/CH0"
        spec2["i2c_devices"][1]["via_mux"] = "U_MUX/CH1"
        buses2 = self.bus_rows(spec2)
        self.assertEqual(buses2[0]["status"], "unknown")
        self.assertEqual([f["code"] for f in buses2[0]["findings"]], ["I2C-07", "I2C-07"])

    def test_swapped_wiring_with_devices_reports_wiring_error_and_bus_unknown(self):
        spec = copy.deepcopy(self.conflict)
        spec["wires"][1] = [["sensor_a", "J1", "2"], ["sensor_b", "J1", "3"]]
        spec["wires"][2] = [["sensor_a", "J1", "3"], ["sensor_b", "J1", "2"]]
        rows = review(build(spec, self.boards))
        wiring_errors = [r for r in rows if r.get("group") and r["status"] == "error"]
        buses = [r for r in rows if r.get("kind") == "i2c_bus"]
        self.assertEqual(len(wiring_errors), 2)
        self.assertTrue(all(b["status"] == "unknown" for b in buses))
        self.assertTrue(all("I2C-05" in [f["code"] for f in b["findings"]] for b in buses))

    def test_reject_invalid_i2c_devices(self):
        base = {
            "board": "sensor_a", "id": "U1",
            "sda": ["sensor_a", "J1", "2"], "scl": ["sensor_a", "J1", "3"],
            "address": 72, "source": "测试假设",
        }
        invalid_cases = [
            ("bool_true", dict(base, address=True)),
            ("bool_false", dict(base, address=False)),
            ("addr_neg", dict(base, address=-1)),
            ("addr_high", dict(base, address=128)),
            ("addr_float", dict(base, address=72.0)),
            ("addr_str", dict(base, address="0x48")),
            ("dangling_sda", dict(base, sda=["sensor_a", "J1", "99"])),
            ("dangling_scl", dict(base, scl=["ghost", "J1", "3"])),
            ("dangling_board", dict(base, board="ghost")),
            ("board_mismatch", dict(base, board="sensor_b")),
            ("cross_board_pins", dict(base, scl=["sensor_b", "J1", "3"])),
            ("same_pin", dict(base, scl=["sensor_a", "J1", "2"])),
            ("empty_id", dict(base, id="   ")),
            ("empty_source", dict(base, source="")),
            ("extra_field", dict(base, extra=1)),
            ("bad_role", dict(base, role="master")),
            ("controller_addr", dict(base, role="controller", address=72)),
            ("bad_via_mux_bool", dict(base, via_mux=True)),
            ("bad_via_mux_empty", dict(base, via_mux="  ")),
        ]
        for name, bad in invalid_cases:
            with self.subTest(case=name), self.assertRaises(ValueError):
                spec = copy.deepcopy(self.conflict)
                spec["i2c_devices"] = [bad]
                build(spec, self.boards)

        # Duplicate (board, id) rejected
        with self.assertRaisesRegex(ValueError, "Duplicate i2c_device"):
            spec = copy.deepcopy(self.conflict)
            spec["i2c_devices"] = [base, dict(base, address=73)]
            build(spec, self.boards)

        # Non-list i2c_devices rejected
        with self.assertRaisesRegex(ValueError, "i2c_devices list"):
            spec = copy.deepcopy(self.conflict)
            spec["i2c_devices"] = {"U1": base}
            build(spec, self.boards)

    def test_backward_compat_old_manifests_unchanged(self):
        for name in ("system.json", "uart.json", "upgrade.json", "rewired.json", "power-risk.json"):
            with self.subTest(manifest=name):
                graph = build(read_json(EX / name), self.boards)
                self.assertNotIn("i2c_devices", graph)

    def test_reordered_components_and_devices_deterministic(self):
        before = build(self.ok, self.boards)
        boards = copy.deepcopy(self.boards)
        for board in boards.values():
            comps = board["netlist"]["components"]
            board["netlist"]["components"] = dict(reversed(list(comps.items())))
        spec = copy.deepcopy(self.ok)
        spec["i2c_devices"] = list(reversed(spec["i2c_devices"]))
        self.assertEqual(before, build(spec, boards))

    def test_html_renders_and_escapes_i2c_devices(self):
        spec = copy.deepcopy(self.conflict)
        spec["i2c_devices"][0]["id"] = "<U1>"
        spec["i2c_devices"][0]["source"] = "<script>alert(1)</script>"
        spec["i2c_devices"][1]["via_mux"] = "<mux>"
        graph = build(spec, self.boards)
        graph["review"] = review(graph)
        html = render(graph)
        self.assertIn("I²C 设备声明", html)
        self.assertIn("&lt;U1&gt;", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertIn("&lt;mux&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_cli_strict_codes_for_i2c_address_cases(self):
        cases = [
            ("i2c-addr-ok", 0, "I2C-02"),
            ("i2c-addr-conflict", 2, "I2C-03"),
            ("i2c-addr-incomplete", 3, "I2C-06"),
        ]
        for name, expected_code, expected_code_str in cases:
            with self.subTest(case=name), TemporaryDirectory() as folder:
                proc = subprocess.run(
                    [sys.executable, "-X", "utf8", "-m", "eemind", "topology",
                     "--system", str(EX / f"{name}.json"), "--strict"],
                    cwd=folder, env={**os.environ, "PYTHONPATH": str(ROOT)},
                    capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(proc.returncode, expected_code, proc.stderr)
                self.assertIn(expected_code_str, proc.stdout)
                json_files = list(Path(folder).glob("artifacts/*/topology.json"))
                html_files = list(Path(folder).glob("artifacts/*/topology.html"))
                self.assertEqual(len(json_files), 1)
                self.assertEqual(len(html_files), 1)
                data = json.loads(json_files[0].read_text(encoding="utf-8"))
                self.assertIn("i2c_devices", data)
                self.assertIn("I²C 设备声明", html_files[0].read_text(encoding="utf-8"))

    def test_manifest_key_omitted_empty_and_custom_metadata_allowed(self):
        # Omitted i2c_devices keeps wiring-only review (exit 0 on i2c.json).
        omitted = read_json(EX / "i2c.json")
        self.assertNotIn("i2c_devices", omitted)
        rows = review(build(omitted, self.boards))
        self.assertTrue(all(r["status"] == "no_conflict" for r in rows))

        # Explicit empty i2c_devices list is valid and produces no i2c_devices key in graph.
        empty = copy.deepcopy(omitted)
        empty["i2c_devices"] = []
        graph_empty = build(empty, self.boards)
        self.assertNotIn("i2c_devices", graph_empty)
        self.assertTrue(all(r["status"] == "no_conflict" for r in review(graph_empty)))

        # Unknown custom metadata keys remain compatible without affecting conflict checks.
        with_meta = copy.deepcopy(self.conflict)
        with_meta["notes"] = "rev A"
        with_meta["meta"] = {"owner": "ee"}
        with_meta["i2c_notes"] = "pullup external"
        buses = self.bus_rows(with_meta)
        self.assertEqual(buses[0]["status"], "error")
        self.assertEqual([f["code"] for f in buses[0]["findings"]], ["I2C-03"])

    def test_reject_mistyped_manifest_keys_without_silent_rewrite(self):
        variants = [
            ("i2c_device", "i2c_devices"),
            ("I2C_DEVICES", "i2c_devices"),
            ("I2c_Devices", "i2c_devices"),
            ("I2C_Device", "i2c_devices"),
            ("i2cDevices", "i2c_devices"),
            ("i2cDevice", "i2c_devices"),
            ("i2cdevices", "i2c_devices"),
            ("i2cdevice", "i2c_devices"),
            ("i2c__devices", "i2c_devices"),
            ("_i2c_devices", "i2c_devices"),
            ("i2c_devices_", "i2c_devices"),
            (" i2c_devices ", "i2c_devices"),
            (" i2c_device\t", "i2c_devices"),
            ("i2c-devices", "i2c_devices"),
            ("i2c-device", "i2c_devices"),
            ("i2c devices", "i2c_devices"),
            ("i²c_devices", "i2c_devices"),
            ("board", "boards"),
            ("Boards", "boards"),
            (" boards ", "boards"),
            ("wire", "wires"),
            ("Wires", "wires"),
            ("declaration", "declarations"),
            ("Declarations", "declarations"),
        ]
        for bad_key, canonical in variants:
            with self.subTest(bad_key=bad_key, canonical=canonical):
                spec = copy.deepcopy(self.conflict)
                spec[bad_key] = spec.pop(canonical)
                before = copy.deepcopy(spec)
                with self.assertRaises(ValueError) as ctx:
                    projects(spec)
                msg = str(ctx.exception)
                self.assertIn(repr(bad_key), msg)
                self.assertIn(canonical, msg)
                self.assertEqual(spec, before)

    def test_reject_coexisting_canonical_and_mistyped_keys(self):
        cases = [
            ("i2c_device", "i2c_devices"),
            ("I2C_DEVICES", "i2c_devices"),
            (" i2c_devices ", "i2c_devices"),
            ("board", "boards"),
            ("wire", "wires"),
            ("declaration", "declarations"),
        ]
        for bad_key, canonical in cases:
            with self.subTest(bad_key=bad_key, canonical=canonical):
                spec = copy.deepcopy(self.conflict)
                spec[bad_key] = []
                with self.assertRaises(ValueError) as ctx:
                    validate_manifest(spec)
                msg = str(ctx.exception)
                self.assertIn(repr(bad_key), msg)
                self.assertIn(canonical, msg)

        # Even when canonical i2c_devices is empty and mistyped key holds conflicting devices, reject.
        spec = copy.deepcopy(self.conflict)
        spec["i2c_device"] = spec["i2c_devices"]
        spec["i2c_devices"] = []
        with self.assertRaises(ValueError) as ctx:
            build(spec, self.boards)
        self.assertIn("'i2c_device'", str(ctx.exception))
        self.assertIn("i2c_devices", str(ctx.exception))

    def test_cli_typo_rejected_in_topology_solve_and_compare_both_sides(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            typo = copy.deepcopy(self.conflict)
            typo["i2c_device"] = typo.pop("i2c_devices")
            typo_path = work / "device-typo.json"
            typo_path.write_text(json.dumps(typo, ensure_ascii=False, indent=2), encoding="utf-8")

            coexist = copy.deepcopy(self.conflict)
            coexist["i2c_device"] = []
            coexist_path = work / "device-coexist.json"
            coexist_path.write_text(json.dumps(coexist, ensure_ascii=False, indent=2), encoding="utf-8")

            scope = {
                "left": [a for a, _ in self.conflict["wires"]],
                "right": [b for _, b in self.conflict["wires"]],
                "locked": [self.conflict["wires"][0], self.conflict["wires"][3]],
            }
            scope_path = work / "sensor-pins.json"
            scope_path.write_text(json.dumps(scope, ensure_ascii=False, indent=2), encoding="utf-8")
            snap = str(EX / "boards.json")

            def run_cli(out_dir, *cli_args):
                return subprocess.run(
                    [sys.executable, "-X", "utf8", "-m", "eemind", *cli_args],
                    cwd=work,
                    env={**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": str(out_dir)},
                    capture_output=True, text=True, encoding="utf-8",
                )

            # Correct duplicate address still exits 2 in topology --strict and solve (no wiring.csv).
            out_ok = work / "out-correct-solve"
            proc_ok = run_cli(out_ok, "solve", "--system", str(EX / "i2c-addr-conflict.json"),
                              "--snapshots", snap, "--constraints", str(scope_path))
            self.assertEqual(proc_ok.returncode, 2, proc_ok.stderr)
            self.assertEqual(list(out_ok.rglob("wiring.csv")), [])
            self.assertEqual(list(out_ok.rglob("solved.json")), [])

            # Explicit empty i2c_devices list exits 0 in topology --strict.
            empty = read_json(EX / "i2c.json")
            empty["i2c_devices"] = []
            empty_path = work / "empty-devices.json"
            empty_path.write_text(json.dumps(empty, ensure_ascii=False, indent=2), encoding="utf-8")
            proc_empty = run_cli(work / "out-empty", "topology", "--system", str(empty_path),
                                 "--snapshots", snap, "--strict")
            self.assertEqual(proc_empty.returncode, 0, proc_empty.stderr)

            rejected_runs = [
                ("topology-typo", ("topology", "--system", str(typo_path), "--snapshots", snap, "--strict")),
                ("topology-coexist", ("topology", "--system", str(coexist_path), "--snapshots", snap, "--strict")),
                ("solve-typo", ("solve", "--system", str(typo_path), "--snapshots", snap,
                                "--constraints", str(scope_path))),
                ("compare-target-typo", ("compare", "--baseline", str(EX / "i2c.json"),
                                         "--system", str(typo_path),
                                         "--baseline-snapshots", snap, "--snapshots", snap, "--strict")),
                ("compare-baseline-typo", ("compare", "--baseline", str(typo_path),
                                           "--system", str(EX / "i2c.json"),
                                           "--baseline-snapshots", snap, "--snapshots", snap, "--strict")),
            ]
            for name, cli_args in rejected_runs:
                with self.subTest(case=name):
                    out_dir = work / f"out-{name}"
                    proc = run_cli(out_dir, *cli_args)
                    combined = proc.stdout + proc.stderr
                    self.assertEqual(proc.returncode, 1, combined)
                    self.assertNotIn("Traceback", combined)
                    self.assertIn("'i2c_device'", combined)
                    self.assertIn("i2c_devices", combined)
                    self.assertFalse(out_dir.exists())

            # Direct compare() API also rejects typos on either side.
            for label, base_spec, target_spec in (
                ("target", read_json(EX / "i2c.json"), typo),
                ("baseline", typo, read_json(EX / "i2c.json")),
            ):
                with self.subTest(api_side=label), self.assertRaises(ValueError) as ctx:
                    compare(base_spec, self.boards, target_spec, self.boards)
                self.assertIn("'i2c_device'", str(ctx.exception))
                self.assertIn("i2c_devices", str(ctx.exception))

    @patch("eemind.__main__.capture")
    @patch("eemind.eco.capture")
    def test_typo_rejected_before_eda_capture(self, eco_capture, main_capture):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            typo = copy.deepcopy(self.conflict)
            typo["i2c_device"] = typo.pop("i2c_devices")
            typo_path = work / "typo.json"
            typo_path.write_text(json.dumps(typo), encoding="utf-8")

            with self.assertRaises(ValueError) as ctx:
                analyze(SimpleNamespace(mode="topology", system=typo_path, constraints=None,
                                        from_eda=True, config="cfg", snapshots=None, strict=True))
            self.assertIn("'i2c_device'", str(ctx.exception))
            main_capture.assert_not_called()

            for side, base_p, sys_p in (
                ("target", EX / "i2c.json", typo_path),
                ("baseline", typo_path, EX / "i2c.json"),
            ):
                with self.subTest(side=side), self.assertRaises(ValueError) as ctx:
                    compare_cli(SimpleNamespace(baseline=base_p, system=sys_p, constraints=None,
                                                from_eda=True, config="cfg", strict=True,
                                                baseline_snapshots=None, snapshots=None))
                self.assertIn("'i2c_device'", str(ctx.exception))
                eco_capture.assert_not_called()
