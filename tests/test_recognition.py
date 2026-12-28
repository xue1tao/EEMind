"""Unit tests for P8.1 intelligent interface recognition."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from eemind.contracts import read_json
from eemind.recognition import check_homonym, export_recognition, parse_signal_label, recognize_interfaces
from eemind.review import review
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


def _make_snapshot(name, components):
    return {
        "name": name,
        "schematic": "Schematic1",
        "pages": ["P1"],
        "drc": [],
        "netlist": {"version": "2.0.0", "components": components},
    }


def _connector(ref, pins, footprint="HDR-TH_4P-P2.54-V-M"):
    return {
        "props": {"Designator": ref, "FootprintName": footprint},
        "pinInfoMap": {
            str(num): {"number": str(num), "name": str(pname), "net": net}
            for num, pname, net in pins
        },
    }


def _ic(ref, part, pins):
    return {
        "props": {"Designator": ref, "Manufacturer Part": part, "FootprintName": "SOIC-8"},
        "pinInfoMap": {
            str(num): {"number": str(num), "name": str(pname), "net": net}
            for num, pname, net in pins
        },
    }


class RecognitionTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")

    def test_four_protocols_positive_examples(self):
        cases = [
            ("rewired.json", "UART", ["J1"]),
            ("can.json", "CAN", ["J1"]),
            ("spi.json", "SPI", None),
            ("i2c.json", "I2C", ["J1"]),
        ]
        for fname, proto, conns in cases:
            with self.subTest(case=fname, protocol=proto):
                spec = read_json(EX / fname)
                if conns:
                    for b in spec["boards"]:
                        b["connectors"] = list(conns)
                graph = build(spec, self.boards)
                graph["review"] = review(graph)
                rep = recognize_interfaces(graph, self.boards)
                self.assertEqual(rep["counts"]["by_protocol"][proto], 2)
                self.assertEqual(rep["counts"]["conflict_pins"], 0)
                self.assertEqual(rep["counts"]["incomplete_interfaces"], 0)
                self.assertEqual(rep["overall_status"], "confirmed_match")

        # Also check full rewired.json (with unwired J2/J3/J4) keeps unwired pins as unconfirmed candidates
        full_graph = build(read_json(EX / "rewired.json"), self.boards)
        full_rep = recognize_interfaces(full_graph, self.boards)
        self.assertEqual(full_rep["counts"]["by_protocol"]["UART"], 4)
        self.assertEqual(full_rep["counts"]["by_protocol"]["SPI"], 2)
        self.assertEqual(full_rep["counts"]["conflict_pins"], 0)
        self.assertEqual(full_rep["overall_status"], "incomplete")

    def test_aliases_for_all_four_protocols(self):
        samples = {
            "USART2_TXD": ("UART", "2", "TX"),
            "DBG_RXD": ("UART", "", "RX"),
            "UTX": ("UART", "", "TX"),
            "CAN1_P": ("CAN", "1", "H"),
            "CAN1_MINUS": ("CAN", "1", "L"),
            "TWI1_SDA": ("I2C", "1", "SDA"),
            "I2C2_CLK": ("I2C", "2", "SCL"),
            "SPI1_COPI": ("SPI", "1", "MOSI"),
            "SPI1_CIPO": ("SPI", "1", "MISO"),
            "SPI1_SCLK": ("SPI", "1", "SCK"),
            "SPI1_NCS": ("SPI", "1", "CS"),
            "NSS": ("SPI", "", "CS"),
        }
        for label, expected in samples.items():
            with self.subTest(label=label):
                got = parse_signal_label(label)
                self.assertIsNotNone(got)
                self.assertEqual((got["protocol"], got["bus_index"], got["signal"]), expected)

    def test_homonym_traps_rejected(self):
        traps = [
            "TX_LED", "RX_EN", "CS_SENSE", "I_SENSE", "CAN_TX", "CAN_RX",
            "CAN_STB", "SDA_PG", "SCL_TEST", "SWCLK", "CLK_OUT", "CTX", "GNDSENSE",
        ]
        for label in traps:
            with self.subTest(label=label):
                self.assertIsNotNone(check_homonym(label))
                self.assertIsNone(parse_signal_label(label, allow_weak_alias=True))

    def test_component_evidence_recovers_neutral_net_and_catches_homonym(self):
        snaps = {
            "BoardA": _make_snapshot("BoardA", {
                "c1": _connector("J1", [
                    ("1", "1", "LINE_A"),
                    ("2", "2", "LINE_B"),
                    ("3", "3", "CS"),
                    ("4", "4", "GND"),
                ]),
                "u1": _ic("U1", "SN65HVD230", [
                    ("7", "CANH", "LINE_A"),
                    ("6", "CANL", "LINE_B"),
                ]),
                "u2": _ic("U2", "INA240A1", [
                    ("5", "OUT", "CS"),
                ]),
            }),
        }
        spec = {"boards": [{"id": "a", "project": "BoardA"}], "wires": []}
        graph = build(spec, snaps)
        rep = recognize_interfaces(graph, snaps)
        by_pin = {p["pin"]: p for p in rep["pins"]}
        # Neutral net names recovered via SN65HVD230 CANH/CANL component evidence
        self.assertEqual(by_pin["1"]["candidate"], {"protocol": "CAN", "bus": "CAN", "signal": "H"})
        self.assertEqual(by_pin["2"]["candidate"], {"protocol": "CAN", "bus": "CAN", "signal": "L"})
        self.assertTrue(any(e["source"] == "component_info" for e in by_pin["1"]["evidence"]))
        # Bare CS connected to INA240 current-sense amplifier -> conflict, never blindly SPI CS
        self.assertEqual(by_pin["3"]["status"], "conflict")
        self.assertTrue(any(c["code"] == "REC-03" for c in by_pin["3"]["conflicts"]))

    def test_wiring_evidence_infers_peer_and_detects_uart_swap_conflict(self):
        # 1. Upgrade example has UART TX-TX and RX-RX wiring conflict
        spec_bad = read_json(EX / "upgrade.json")
        graph_bad = build(spec_bad, self.boards)
        graph_bad["review"] = review(graph_bad)
        rep_bad = recognize_interfaces(graph_bad, self.boards)
        self.assertEqual(rep_bad["overall_status"], "conflict")
        rec04 = [c for p in rep_bad["pins"] for c in p["conflicts"] if c["code"] == "REC-04"]
        self.assertGreaterEqual(len(rec04), 4)

        # 2. Neutral net on board B inferred from wired board A strong UART TX/RX
        snaps = {
            "Host": _make_snapshot("Host", {
                "c1": _connector("J1", [("1", "1", "UART1_TX"), ("2", "2", "UART1_RX")]),
            }),
            "Slave": _make_snapshot("Slave", {
                "c1": _connector("J1", [("1", "1", "SIG_1"), ("2", "2", "SIG_2")]),
            }),
        }
        spec = {
            "boards": [{"id": "h", "project": "Host"}, {"id": "s", "project": "Slave"}],
            "wires": [[["h", "J1", "1"], ["s", "J1", "1"]], [["h", "J1", "2"], ["s", "J1", "2"]]],
        }
        graph = build(spec, snaps)
        rep = recognize_interfaces(graph, snaps)
        s_pins = {p["pin"]: p for p in rep["pins"] if p["board"] == "s"}
        self.assertEqual(s_pins["1"]["candidate"]["signal"], "RX")
        self.assertEqual(s_pins["2"]["candidate"]["signal"], "TX")
        self.assertEqual(s_pins["1"]["status"], "candidate")
        self.assertTrue(any(e["source"] == "wiring_peer" for e in s_pins["1"]["evidence"]))

    def test_missing_line_and_declaration_never_overwritten(self):
        snaps = {
            "BoardM": _make_snapshot("BoardM", {
                "c1": _connector("J1", [
                    ("1", "1", "I2C1_SDA"),
                    ("2", "2", "UART1_TX"),
                    ("3", "3", "SPI1_SCK"),
                    ("4", "4", "SPI1_MOSI"),
                ]),
            }),
        }
        # User explicitly declares pin 2 as GPIO OUT (disagrees with net name UART1_TX)
        spec = {
            "boards": [{"id": "m", "project": "BoardM"}],
            "wires": [],
            "declarations": [
                {"endpoint": ["m", "J1", "2"], "net": "UART1_TX", "protocol": "GPIO", "signal": "OUT",
                 "drive": "push_pull", "source": "人工实板确认复用为 GPIO"},
            ],
        }
        spec_before = deepcopy(spec)
        graph = build(spec, snaps)
        graph_decl_before = deepcopy(graph["pins"][1]["declaration"])
        rep = recognize_interfaces(graph, snaps)
        # Original spec and graph declaration MUST remain untouched!
        self.assertEqual(spec, spec_before)
        self.assertEqual(graph["pins"][1]["declaration"], graph_decl_before)

        pin2 = next(p for p in rep["pins"] if p["pin"] == "2")
        self.assertEqual(pin2["status"], "conflict")
        self.assertFalse(pin2["auto_overwritten"])
        self.assertEqual(pin2["user_declaration"]["protocol"], "GPIO")
        self.assertTrue(any(c["code"] == "REC-05" for c in pin2["conflicts"]))

        # Missing lines detected for I2C1 (missing SCL), UART1 (missing RX), SPI1 (missing MISO, CS)
        by_bus = {b["bus"]: b for b in rep["interfaces"]}
        self.assertEqual(by_bus["I2C1"]["missing"], ["SCL"])
        self.assertEqual(by_bus["UART1"]["missing"], ["RX"])
        self.assertEqual(by_bus["SPI1"]["missing"], ["MISO", "CS"])

    def test_cli_strict_exit_codes_and_exports(self):
        with TemporaryDirectory() as tmp:
            env = {**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": tmp}
            # 0: spi.json (all selected pins on J3 declared and matched)
            p0 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "recognize",
                 "--system", str(EX / "spi.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p0.returncode, 0, p0.stdout + p0.stderr)
            # 2: upgrade (wiring conflict)
            p2 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "recognize",
                 "--system", str(EX / "upgrade.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p2.returncode, 2, p2.stdout + p2.stderr)
            # 3: system.json (missing declarations -> candidate unconfirmed)
            p3 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "recognize",
                 "--system", str(EX / "system.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p3.returncode, 3, p3.stdout + p3.stderr)
            # Verify exported artifacts exist and read back
            runs = list(Path(tmp).glob("recognize-*"))
            self.assertEqual(len(runs), 3)
            for r in runs:
                self.assertTrue((r / "recognition.json").is_file())
                self.assertTrue((r / "recognition.csv").is_file())
                self.assertTrue((r / "recognition.html").is_file())


if __name__ == "__main__":
    unittest.main()
