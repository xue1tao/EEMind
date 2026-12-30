"""Verify that a normal engineering conflict and a broken test are not conflated."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import judge
from tools.contest_bundle import check_inventory


class JudgeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name)
        self.data = judge.ROOT / "examples/phase2"

    def test_missing_report_and_unexpected_output(self):
        for file in judge.DIAGNOSTICS:
            (self.dest / file).write_text("{}" if file.endswith(".json") else "<html>")
        with self.assertRaisesRegex(ValueError, "eco.html"):
            judge.verify_files("compare", self.dest)
        (self.dest / "wiring.csv").write_text("unexpected")
        with self.assertRaisesRegex(ValueError, "wiring.csv"):
            judge.verify_files("blocked", self.dest)

    def test_bundle_checks_bytes_revision_and_paths_before_running(self):
        from hashlib import sha256
        root = self.dest.resolve()
        exe = root / "EEMind-Windows-x64/EEMind.exe"
        revision = "a" * 40
        files = {}
        for name in ("REVISION.txt", "tools/judge.py", "README.md", "评审入口.html", "docs/demo/EEMind.mp4",
                     "docs/demo/route.mp4", "docs/demo/route.srt", "docs/demo/pins.mp4", "EEMind-Windows-x64/EEMind.exe"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = f"https://github.com/xue1tao/EEMind/tree/{revision}" if name == "REVISION.txt" else name
            path.write_bytes(data.encode())
            files[name] = sha256(path.read_bytes()).hexdigest()
        def write(commit=revision, **extra):
            (root / "BUNDLE.json").write_text(json.dumps(dict(commit=commit, files={**files, **extra})), encoding="utf8")
        write()
        self.assertEqual(judge.verify_bundle(root, exe), dict(commit=revision, checked_files=9))
        write("b" * 40)
        with self.assertRaisesRegex(ValueError, "提交号不一致"):
            judge.verify_bundle(root, exe)
        write(**{"../outside": "bad"})
        with self.assertRaisesRegex(ValueError, "路径错误"):
            judge.verify_bundle(root, exe)
        write()
        (root / "README.md").write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "README"):
            judge.verify_bundle(root, exe)
        (root / "README.md").unlink()
        with patch.object(judge, "ROOT", root), patch.object(judge.subprocess, "run") as launch, \
                patch("sys.argv", ["judge", "--verify-bundle", "--exe", str(exe)]), redirect_stdout(StringIO()):
            self.assertEqual(judge.main(), 1)
            launch.assert_not_called()

    def test_empty_review_rejected(self):
        (self.dest / "solution.json").write_text('{"status":"solved","changed":2}')
        (self.dest / "solved.json").write_bytes((self.data / "rewired.json").read_bytes())
        (self.dest / "topology.json").write_text('{"review":[]}')
        with self.assertRaisesRegex(ValueError, "4 组"):
            judge.verify_solution(self.dest, self.data)

    def test_correct_rule_on_wrong_pin_fails_walkthrough(self):
        rows = [dict(status="error", findings=[dict(code=code)],
                     endpoints=[["comm", "J1", pin], ["main", "J1", pin]])
                for code, pin in (("UART-02", "3"), ("UART-01", "2"))]
        (self.dest / "topology.json").write_text(json.dumps(dict(review=rows)), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "冲突端点"):
            judge.verify("upgrade", self.dest, self.data)

    def test_walkthrough_requires_verified_original_and_new_endpoints(self):
        import sys
        case = next(c for c in judge.CASES if c[0] == "solve")
        row = judge.run_case([sys.executable, "-X", "utf8", "-m", "eemind"], self.data, self.dest, case)
        self.assertTrue(row["passed"], row)
        run = (self.dest / row["report"]).parent
        sheet = run / "wiring.csv"
        raw = sheet.read_bytes()
        sheet.write_bytes(raw.replace(b"comm/J1/2,comm/J1/3", b"comm/J1/1,comm/J1/3"))
        with self.assertRaisesRegex(ValueError, "接线表"):
            judge.verify_solution(run, self.data)
        sheet.write_bytes(raw)
        path = run / "solution.json"
        data = judge.read(path)
        data["mapping"][1]["action"] = "keep"
        path.write_text(json.dumps(data), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "逐针映射"):
            judge.verify_solution(run, self.data)

    def test_failure_is_reported_and_remaining_cases_still_run(self):
        original = subprocess.run
        def fail_first(*args, **kw):
            if "upgrade" == Path(kw["env"]["EEMIND_OUTPUT_DIR"]).name:
                return subprocess.CompletedProcess(args, 1, "", "simulated failure")
            return original(*args, **kw)

        argv = ["judge", "--out", str(self.dest)]
        with patch("sys.argv", argv), patch.object(subprocess, "run", fail_first), redirect_stdout(StringIO()):
            self.assertEqual(judge.main(), 1)
        folder, = self.dest.iterdir()
        records = json.loads((folder / "summary.json").read_text(encoding="utf8"))
        self.assertEqual([row["passed"] for row in records], [False]+[True]*6)
        page = (folder / "index.html").read_text(encoding="utf8")
        self.assertIn("6 / 7", page)
        self.assertIn("实际为 1", page)
        self.assertIn("主案例证据不完整", page)
        self.assertNotIn('class="steps"', page)
        for row in records:
            self.assertTrue((folder / row["log"]).is_file())
            if row["passed"]:
                self.assertTrue((folder / row["report"]).is_file())

    def test_supplement_failure_preserves_base_results_and_fails_process(self):
        argv = ["judge", "--out", str(self.dest)]
        with patch("sys.argv", argv), patch.object(judge, "extended_checks", side_effect=ValueError("<bad>")), \
                redirect_stdout(StringIO()):
            self.assertEqual(judge.main(), 1)
        folder, = self.dest.iterdir()
        self.assertTrue(all(r["passed"] for r in judge.read(folder / "summary.json")))
        self.assertFalse(judge.read(folder / "extended.json")["passed"])
        self.assertIn("&lt;bad&gt;", (folder / "index.html").read_text(encoding="utf8"))

    def test_missing_portable_module(self):
        from unittest.mock import Mock
        source, binary = Mock(), Mock()
        source.namelist.return_value = ["eemind/web/app.js","eemind/new.py","tools/not_shipped.py"]
        binary.namelist.return_value = ["EEMind-Windows-x64/eemind/web/app.js"]
        with self.assertRaisesRegex(ValueError, "eemind/new.py"):
            check_inventory(source, binary)
