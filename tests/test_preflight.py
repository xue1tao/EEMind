"""Offline validation must precede capture and output creation."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from eemind.__main__ import analyze
from eemind.contracts import read_json
from eemind.eco import compare_cli
from eemind.topology import projects
from eemind.workbench import EXAMPLES, Workbench


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.work = Workbench(None, self.path)
        self.config = read_json(EXAMPLES / "uart-pins.json")

    def test_spelling_and_metadata(self):
        spec = read_json(EXAMPLES / "uart.json")
        spec.update(metadata={}, i2c_notes="kept")
        board = spec["boards"][0]
        board.update(connector_note="kept")
        self.assertEqual(len(projects(spec)), 2)
        for key in ("connector", "Connectors", "conenctors", " connectors "):
            board[key] = ["J1"]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, r"boards\[0\].*connectors"):
                projects(spec)
            del board[key]
        with self.assertRaisesRegex(ValueError, "i2c_deivces.*i2c_devices"):
            projects(dict(spec, i2c_deivces=[]))

    @patch("eemind.workbench.capture")
    @patch("eemind.eco.capture")
    @patch("eemind.__main__.capture")
    def test_reject_before_capture(self, cli, eco, web):
        file = self.path / "constraints.json"
        args = SimpleNamespace(mode="solve", system=EXAMPLES/"upgrade.json", baseline=EXAMPLES/"uart.json",
                               constraints=file, from_eda=True, config=None, baseline_snapshots=None)
        cfg = self.config
        for bad in ({}, dict(cfg, locked=None), dict(cfg, lock=[]), dict(cfg, left=[["a"]]),
                    dict(cfg, right=cfg["left"]), dict(cfg, locked=cfg["locked"] * 2)):
            with self.subTest(config=bad):
                file.write_text(json.dumps(bad), encoding="utf8")
                for fn in (analyze, compare_cli):
                    with self.assertRaisesRegex(ValueError, "constraints.json"):
                        fn(args)
                with self.assertRaises(ValueError):
                    self.work.review(dict(case="upgrade", source="eda", constraints=bad,
                                          confirmed=["EEMind-Main-V2", "EEMind-Comm"]))
        for mock in (cli, eco, web):
            mock.assert_not_called()

    def test_mismatched_snapshot_has_no_review_export(self):
        cfg = self.config
        cfg["left"][1][2] = "99"
        with self.assertRaisesRegex(ValueError, "99"):
            self.work.review(dict(case="upgrade", source="offline", constraints=cfg))
        self.assertFalse(self.work.sessions)
        self.assertEqual(list(self.path.iterdir()), [])

    def test_compare_rejects_explicit_json_null(self):
        review = self.work.review(dict(case="upgrade", source="offline"))
        request = dict(id=review["id"], baseline={"case": "uart"})
        with self.assertRaisesRegex(ValueError, "JSON 对象"):
            self.work.compare(dict(request, constraints=None))
        self.assertEqual(self.work.compare(request)["eco"]["plan"]["status"], "solved")

    @patch("eemind.workbench.capture")
    def test_draft_check_has_no_session_capture_or_files(self, capture):
        with self.assertRaises(ValueError):
            self.work.template({"case": "boards"})
        sample = self.work.template({"case": "i2c-addr-conflict"})
        result = self.work.preflight({**sample, "source": "eda"})
        self.assertEqual((result["devices"], result["wires"]), (2, 4))
        for text in ('{"boards":[],"boards":[]}', sample["system"].replace("i2c_devices", "i2c_device")):
            with self.assertRaises(ValueError):
                self.work.preflight({"system": text})
        with self.assertRaises(ValueError):
            self.work.preflight({**sample, "constraints": json.dumps(self.config)})
        capture.assert_not_called()
        self.assertFalse(self.work.sessions)
        self.assertEqual(list(self.path.iterdir()), [])

    def test_replay_checks_both_inputs_and_rejects_stale_before_export(self):
        from eemind.solver import solve
        sample = self.work.template({"case": "upgrade"})
        original = self.work.review(dict(case="upgrade", source="offline"))
        run = self.work.solve(dict(id=original["id"], constraints=self.config))
        cfg = dict(self.config, replay=run["replay"])
        spec, snaps = (json.loads(sample[k]) for k in ("system", "snapshots"))
        self.assertEqual(solve(dict(reversed(list(spec.items()))), snaps, cfg)["status"], "solved")
        self.work.preflight(dict(id=original["id"], constraints=cfg))
        for key, message in (("system", "系统清单"), ("snapshots", "网表快照")):
            data = dict(sample, constraints=cfg)
            modified = dict(json.loads(data[key]), revision="B")
            data[key] = json.dumps(modified)
            with self.assertRaisesRegex(ValueError, message):
                self.work.preflight(data)
            with self.assertRaisesRegex(ValueError, message):
                self.work.review(dict(data, source="offline"))
            with self.assertRaisesRegex(ValueError, message):
                solve(modified if key == "system" else spec, modified if key == "snapshots" else snaps, cfg)
        self.assertEqual(len(list(self.path.iterdir())), 1)

    def test_replay_rejects_invalid_metadata(self):
        for source in (None, {}, {"version": True}, {"version": 2}, {"version": 1, "boards": ""}):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "约束重放"):
                self.work.preflight(dict(case="upgrade", constraints=dict(self.config, replay=source)))

    @patch("eemind.workbench.capture")
    def test_portable_replay_recomputes_success_and_failure_offline(self, capture):
        base = self.work.review(dict(case="upgrade", source="offline"))
        with self.assertRaisesRegex(ValueError, "先求解"):
            self.work.replay(dict(id=base["id"]))
        for blocked in (False, True):
            cfg = json.loads(json.dumps(self.config))
            if blocked:
                cfg["locked"].append([cfg["left"][1], cfg["right"][1]])
            run = self.work.solve(dict(id=base["id"], constraints=cfg))
            self.assertEqual(run["solution"]["status"], "unsatisfiable" if blocked else "solved")
            package = self.work.replay(dict(id=run["id"]))
            fresh = Workbench(None, self.path)
            data = fresh.replay(package)
            self.assertFalse(fresh.sessions)
            self.assertEqual(json.loads(data["system"]), read_json(EXAMPLES / "upgrade.json"))
            old = fresh.review(dict(data, source="offline"))
            result = fresh.solve(dict(id=old["id"], constraints=data["constraints"]))
            self.assertEqual(result["outcome"], data["expected"])
            self.assertEqual(result["solution"].get("mapping"), run["solution"].get("mapping"))
            broken = json.loads(package["file"])
            broken["constraints"]["locked"] = []
            with self.assertRaisesRegex(ValueError, "已变化"):
                fresh.replay(dict(file=json.dumps(broken)))
            with self.assertRaisesRegex(ValueError, "混用"):
                fresh.replay(dict(package, source="eda"))
        capture.assert_not_called()

    def test_demo_replays_match_independent_expected_ends(self):
        from eemind.replay import outcome_digest, unpack
        from eemind.solver import solve
        for name, pins in (("rewire", ["1", "4"]), ("blocked", ["1", "2", "4"])):
            file = Path(__file__).resolve().parents[1] / "docs" / "demo" / (name + ".json")
            data, expected = unpack(file.read_text(encoding="utf8"))
            spec, snaps, cfg = (json.loads(data[k]) for k in ("system", "snapshots", "constraints"))
            self.assertEqual(spec, read_json(EXAMPLES / "upgrade.json"))
            self.assertEqual(snaps, read_json(EXAMPLES / "boards.json"))
            self.assertEqual([w[0][2] for w in cfg["locked"]], pins)
            result = solve(spec, snaps, cfg)
            self.assertEqual(outcome_digest(result), expected)
            if name == "rewire":
                self.assertEqual([w[1][2] for w in result["wires"]], ["1", "3", "2", "4"])
                self.assertEqual(result["changed"], 2)
            else:
                self.assertEqual(result["status"], "unsatisfiable")
                self.assertNotIn("wires", result)
