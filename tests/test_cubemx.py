"""Exercise the evidence boundary between a CubeMX project and a wiring manifest."""
from copy import deepcopy
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from eemind.workbench import Workbench
from eemind.cubemx import read_ioc
from pathlib import Path
import unittest

from eemind.contracts import read_json
from eemind.cubemx import analyze_ioc, parse_ioc
from eemind.pincheck import check_pins
from eemind.topology import build

DATA = Path(__file__).resolve().parents[1] / "examples/p8"


class CubeTests(unittest.TestCase):
    def setUp(self):
        self.text = (DATA / "host.ioc").read_text(encoding="utf8")
        self.boards = read_json(DATA / "p8-boards.json")
        self.spec = read_json(DATA / "p8-normal.json")

    def analyze(self, **kwargs):
        return analyze_ioc(self.text, build(self.spec, self.boards), self.boards, **kwargs)

    def test_standalone_order_and_labels(self):
        data = analyze_ioc("\ufeff" + self.text.replace("PA9", "PA9 (TX)").replace("LOG_TX", "Log\\ TX"))
        self.assertEqual(data["pins"][0]["label"], "Log TX")
        self.assertEqual(data["pins"][0]["line"], 12)
        self.assertEqual(data["virtual"], ["VP_SYS_VS_Systick"])
        self.assertEqual(data["status"], "unknown")
        self.assertIsNone(data["pinmap"])

    def test_shared_uart_checks_real_peer_and_preserves_alias(self):
        baseline = self.analyze()
        self.text = self.text.replace("=USART1_TX", "=S_TX") + "\nSH.S_TX.0=USART1_TX,Async\nSH.S_TX.ConfNb=1"
        result = self.analyze()
        self.assertEqual(result["pins"][0]["signal"], "S_TX")
        self.assertEqual(result["pinmap"], baseline["pinmap"])
        self.assertEqual(result["status"], "ok")
        self.spec = read_json(DATA / "p8-e2e-workbench.json")
        self.assertEqual(self.analyze()["counts"], {"ok": 2, "conflict": 2})

    def test_invalid_index_or_pin(self):
        for old, new in (("Mcu.Pin2=", "Mcu.Pin0="), ("Mcu.PinsNb=5", "Mcu.PinsNb=4"),
                         ("Mcu.Pin1=PA10", "Mcu.Pin1=PA9"), ("PA9.Signal=", "PA8.Signal="),
                         ("PA9.GPIO_Label=", "PA9.Signal=")):
            with self.assertRaises(ValueError):
                parse_ioc(self.text.replace(old, new))

    def test_generated_mapping_replays_without_wiring_feedback(self):
        good = self.analyze()
        self.assertEqual(good["counts"], {"ok": 4})
        self.assertEqual(good["controller"], ["host", "U1"])
        self.spec = read_json(DATA / "p8-e2e-workbench.json")
        bad = self.analyze()
        self.assertEqual(good["pinmap"], bad["pinmap"])
        self.assertEqual(bad["counts"], {"ok": 2, "conflict": 2})
        self.assertEqual(check_pins(build(self.spec, self.boards), self.boards, bad["pinmap"]), bad["check"])

    def test_ambiguous_controller_and_package(self):
        parts = self.boards["P8-PowerHost"]["netlist"]["components"]
        parts["extra"] = deepcopy(parts["c_u1"])
        parts["extra"]["props"]["Designator"] = "U9"
        self.boards["P8-PowerHost"]["pageRefs"]["P1"].append("U9")
        self.assertEqual(self.analyze()["status"], "unknown")
        self.assertEqual(self.analyze(controller="host/U1")["status"], "ok")
        self.text = self.text.replace("LQFP48", "LQFP64")
        self.assertEqual(self.analyze(controller="host/U1")["status"], "conflict")
        self.assertIsNone(self.analyze(controller="host/U1")["pinmap"])

    def test_ambiguous_peer_requires_explicit_binding(self):
        dec = next(d for d in self.spec["declarations"] if d["endpoint"] == ["comm", "J1", "2"])
        self.spec["declarations"] = [d for d in self.spec["declarations"] if d["endpoint"] != ["sensor", "J3", "1"]]
        self.spec["declarations"].append(dict(dec, endpoint=["sensor", "J3", "1"], net="UART1_RX"))
        pin = self.boards["P8-SensorNode"]["netlist"]["components"]["c_j3"]["pinInfoMap"]["1"]
        pin["net"] = "UART1_RX"
        result = self.analyze()
        self.assertEqual(len(result["pins"][0]["targets"]), 2)
        self.assertIsNone(result["pinmap"])
        self.assertEqual(self.analyze(targets={"PA9": ["comm", "J1", "2"]})["status"], "ok")

    def test_unknown_signal_and_duplicate_peer(self):
        self.text = self.text.replace("USART1_RX", "TIM1_CH1")
        self.assertIsNone(self.analyze()["pinmap"])
        self.text = self.text.replace("TIM1_CH1", "USART1_TX")
        self.assertEqual(self.analyze()["status"], "conflict")
        self.assertIsNone(self.analyze()["pinmap"])

    def test_wrong_bus_and_missing_master(self):
        self.text = self.text.replace("USART1_TX", "USART2_TX")
        self.assertEqual(self.analyze()["status"], "conflict")
        self.assertEqual(self.analyze()["matrix"]["pins"][0]["issues"][0]["code"], "MUX-03")
        self.text = self.text.replace("STM32F103C8T6", "STM32G071RBT6")
        self.assertEqual(self.analyze(controller="host/U1")["status"], "conflict")

    def test_directory_and_strict_cli_exports(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "项目.ioc"
            source.write_text(self.text, encoding="utf8")
            for code, name in ((0, "normal"), (2, "e2e-workbench"), (3, None)):
                dest = root / str(code)
                cmd = [sys.executable, "-X", "utf8", "-m", "eemind", "cubemx", "--ioc", root, "--strict"]
                if name:
                    cmd.extend(["--system", DATA / f"p8-{name}.json"])
                run = subprocess.run(cmd, cwd=DATA.parents[1], capture_output=True,
                                     env=dict(os.environ, EEMIND_OUTPUT_DIR=str(dest)))
                self.assertEqual(run.returncode, code, run.stderr)
                folder, = dest.iterdir()
                self.assertEqual((folder / "pinmap.json").exists(), code != 3)
                self.assertEqual(len(list(folder.iterdir())), 3 if code == 3 else 4)
            (root / "duplicate.ioc").write_text(self.text, encoding="utf8")
            with self.assertRaises(ValueError):
                read_ioc(root)

    def test_workbench_is_read_only_and_escapes_labels(self):
        with TemporaryDirectory() as tmp:
            work = Workbench(None, Path(tmp))
            sid = work.review(dict(system=json.dumps(self.spec), snapshots=json.dumps(self.boards),
                                   source="offline"))["id"]
            req = dict(id=sid, ioc=self.text.replace("LOG_TX", "=<script>"))
            result = work.cubemx(req)
            self.assertEqual(result["cubemx"]["counts"], {"ok": 4})
            saved = work.cubemx(dict(req, export=True))
            self.assertEqual(read_json(work.artifact(saved["id"], "pinmap.json")), result["cubemx"]["pinmap"])
            self.assertNotIn("<script>", work.artifact(saved["id"], "cubemx.html").read_text(encoding="utf8"))
            self.assertIn("'=<script>", work.artifact(saved["id"], "cubemx.csv").read_text(encoding="utf8"))
            self.assertEqual(work._get(sid).spec, self.spec)

    def test_explicit_wrong_bus_and_gpio_on_power(self):
        self.text = self.text.replace("USART1_TX", "USART2_TX")
        result = self.analyze(targets={"PA9": ["comm", "J1", "2"]})
        self.assertEqual(result["status"], "conflict")
        self.assertIsNone(result["pinmap"])
        self.text = self.text.replace("USART2_TX", "GPIO_Output").replace("LOG_TX", "GND")
        self.boards["P8-PowerHost"]["netlist"]["components"]["c_u1"]["pinInfoMap"]["30"]["net"] = "GND"
        result = self.analyze(targets={"PA9": ["host", "J1", "1"]})
        self.assertEqual(result["pins"][0]["status"], "conflict")
