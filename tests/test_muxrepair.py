import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from eemind.contracts import read_json
from eemind.cubemx import analyze_ioc, parse_ioc
from eemind.muxrepair import export_repair, preview
from eemind.topology import build
from eemind.workbench import Workbench

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/p8"
FIXTURE = ROOT / "examples/p95/remap-conflict.ioc"


class ReassignTests(unittest.TestCase):
    def setUp(self):
        self.text = FIXTURE.read_text(encoding="utf8")

    def test_minimum_change_and_replay(self):
        result, candidate = preview(self.text)
        self.assertEqual(result["moved"], 1)
        self.assertEqual(result["changes"][0]["proposed"], "PA9")
        self.assertEqual(analyze_ioc(candidate, matrix_only=True)["status"], "ok")
        self.assertEqual(preview(candidate)[0]["status"], "unchanged")
        self.assertEqual(preview(self.text), (result, candidate))

    def test_locks_and_explicit_protection(self):
        result, candidate = preview(self.text, ["PB6"])
        self.assertEqual(result["changes"][0]["proposed"], "PB7")
        self.assertIn("PB6.Signal=USART1_TX", candidate)
        self.assertEqual(preview(self.text + "PB6.Locked=true\n")[0]["changes"], result["changes"])
        self.assertEqual(preview(self.text, ["PB6", "PA10"])[0]["status"], "blocked")
        self.assertEqual(preview(self.text, ["PA9", "PB7"])[0]["status"], "blocked")
        with self.assertRaises(ValueError):
            preview(self.text, ["PZ1"])

    def test_preserve_local_settings_bom_and_newlines(self):
        source = "\ufeff" + (self.text + "PB6.GPIO_Label=TX\nPB6.GPIO_PuPd=GPIO_PULLUP\n"
                             "PB6.GPIOParameters=GPIO_Label,GPIO_PuPd\n# PB6\n").replace("\n", "\r\n")
        result, candidate = preview(source)
        self.assertEqual(candidate, source.replace("PB6.", "PA9.").replace("Pin0=PB6", "Pin0=PA9"))
        self.assertEqual(parse_ioc(candidate)["pins"][0]["label"], "TX")
        self.assertEqual(result["status"], "ready")

    def test_opposite_assignment_can_swap_in_one_pass(self):
        text = self.text.replace("PB6", "PA9").replace("USART1_TX", "USART1_TEMP")
        text = text.replace("USART1_RX", "USART1_TX").replace("USART1_TEMP", "USART1_RX")
        result, candidate = preview(text, ["PB6", "PB7"])
        self.assertEqual(result["moved"], 2)
        self.assertEqual([p["pin"] for p in parse_ioc(candidate)["pins"]], ["PA10", "PA9"])

    def test_g0_incorrect_explicit_af_repaired_in_place(self):
        text = self.text.replace("STM32F103C8T6", "STM32G071RBT6").replace("LQFP48", "LQFP64")
        text = text.replace("PB6", "PA9") + "PA9.GPIO_AF=AF0\n"
        result, candidate = preview(text)
        self.assertEqual(result["moved"], 0)
        self.assertIn("PA9.GPIO_AF=GPIO_AF1_USART1", candidate)
        self.assertEqual(preview(text, ["PA9"])[0]["status"], "blocked")

    def test_hardware_gate_and_stale_preview(self):
        boards = read_json(DATA / "p8-boards.json")
        graph = build(read_json(DATA / "p8-normal.json"), boards)
        result, candidate = preview(self.text, graph=graph, snapshots=boards)
        self.assertEqual(result["scope"], "hardware")
        self.assertEqual(analyze_ioc(candidate, graph, boards)["status"], "ok")
        self.assertNotEqual(result["preview_id"], preview(self.text)[0]["preview_id"])
        wrong = build(read_json(DATA / "p8-e2e-workbench.json"), boards)
        report, candidate = preview(self.text, graph=wrong, snapshots=boards)
        self.assertEqual(report["status"], "blocked")
        self.assertIsNone(candidate)
        healthy = (DATA / "host.ioc").read_text()
        self.assertEqual(preview(healthy, graph=wrong, snapshots=boards)[0]["status"], "blocked")

    def test_disk_replay_moves_manual_targets_and_rejects_changed_wiring(self):
        boards = read_json(DATA / "p8-boards.json")
        normal = build(read_json(DATA / "p8-normal.json"), boards)
        crossed = build(read_json(DATA / "p8-e2e-workbench.json"), boards)
        tx, rx = ["comm", "J1", "2"], ["comm", "J1", "3"]
        plan, candidate = preview(self.text, graph=normal, snapshots=boards, targets={"PB6": tx})
        self.assertEqual(plan["wiring"], {"controller": "host/U1", "targets": {"PA9": tx, "PA10": rx}})
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "copy"
            def save(graph):
                return export_repair(dest, plan, candidate, apply=True, confirmed=True,
                                     preview_id=plan["preview_id"], graph=graph, snapshots=boards)
            for bad in (None, crossed):
                with self.assertRaisesRegex(ValueError, "复查"):
                    save(bad)
                self.assertEqual(list(Path(tmp).iterdir()), [])
            result = save(normal)
            self.assertEqual(read_json(dest / "targets.json"), {"PA9": tx, "PA10": rx})
            self.assertEqual(result["wiring_replay"]["counts"], {"ok": 2})
            self.assertEqual([b["target"] for b in result["wiring_replay"]["bindings"]], [tx, rx])

    def test_unsupported_info_and_search_limit(self):
        self.assertEqual(preview(self.text.replace("LQFP48", "LQFP64"))[0]["status"], "unknown")
        self.assertEqual(preview(self.text.replace("USART1_RX", "USART1_TX"))[0]["status"], "blocked")
        result, candidate = preview(self.text, max_nodes=1)
        self.assertEqual(result["status"], "unknown")
        self.assertIsNone(candidate)

    def test_missing_external_channel_is_not_synthesized(self):
        incomplete = self.text.replace("PA10.Signal=USART1_RX", "PA10.Signal=GPIO_Input")
        self.assertEqual(preview(incomplete)[0]["status"], "unknown")

    def test_prevent_debug_pin_capture(self):
        source = self.text.replace("USART1_TX", "SPI1_SCK").replace("USART1_RX", "SPI1_MISO").replace("USART1.Mode=MODE_TX_RX", "SPI1.Direction=SPI_DIRECTION_2LINES")
        result, candidate = preview(source, ["PA5"])
        self.assertEqual(result["status"], "blocked")
        self.assertIsNone(candidate)

    def test_cli_preview_confirm_and_input_immutability(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "测试.ioc"
            original = self.text.replace("\n", "\r\n").encode("utf8")
            source.write_bytes(original)
            args = [sys.executable, "-X", "utf8", "-m", "eemind", "cubemx", "--repair-mux",
                    "--strict", "--ioc", source]
            def run(*extra):
                return subprocess.run([*args, *extra], cwd=ROOT, capture_output=True,
                                      env=dict(os.environ, EEMIND_OUTPUT_DIR=str(root / "out")))
            self.assertEqual(run().returncode, 0)
            folder, = (root / "out").iterdir()
            self.assertFalse((folder / "repaired.ioc").exists())
            pid = read_json(folder / "muxrepair.json")["preview_id"]
            self.assertNotEqual(run("--apply", "--preview-id", pid).returncode, 0)
            apply = ["--apply", "--confirm", "--preview-id", pid]
            self.assertNotEqual(run(*apply, "--lock-pin", "PB6").returncode, 0)
            self.assertEqual(len(list((root / "out").iterdir())), 1)
            self.assertEqual(run(*apply).returncode, 0)
            copy, = (root / "out").glob("*/repaired.ioc")
            self.assertEqual(source.read_bytes(), original)
            self.assertIn(b"PA9.Signal=USART1_TX\r\n", copy.read_bytes())
            self.assertEqual(run("--lock-pin", "PA10", "--lock-pin", "PB6").returncode, 2)

    def test_workbench_rejects_changed_inputs_and_nonboolean_confirmation(self):
        with TemporaryDirectory() as tmp:
            work = Workbench(None, Path(tmp))
            sid = work.review(dict(source="offline", system=(DATA / "p8-normal.json").read_text(encoding="utf8"),
                                   snapshots=(DATA / "p8-boards.json").read_text(encoding="utf8")))["id"]
            req = dict(id=sid, ioc=self.text, hardware=True)
            result = work.muxrepair(req)["muxrepair"]
            apply = dict(req, action="apply", preview_id=result["preview_id"], confirmed=True)
            for override in (dict(confirmed="false"), dict(ioc=self.text + "# change"),
                             dict(hardware=False), dict(locks=["PB6"])):
                with self.assertRaises(ValueError):
                    work.muxrepair(dict(apply, **override))
            self.assertEqual(list(Path(tmp).rglob("*.ioc")), [])
            saved = work.muxrepair(apply)
            self.assertIn("targets.json", saved["files"])
            self.assertEqual(read_json(work.artifact(saved["id"], "targets.json"))["PA9"], ["comm", "J1", "2"])
            copy = work.artifact(saved["id"], "repaired.ioc")
            self.assertEqual(preview(copy.read_text())[0]["status"], "unchanged")
            self.assertTrue(read_json(work.artifact(saved["id"], "muxrepair.json"))["applied"])
