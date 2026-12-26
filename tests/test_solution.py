import csv
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from eemind.contracts import read_json
from eemind.solution import export_solution, render_solution
from eemind.solver import solve


ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


class SolutionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.spec = read_json(EX / "upgrade.json")
        self.boards = read_json(EX / "boards.json")
        self.cfg = read_json(EX / "uart-pins.json")

    def cli(self, *args, code=0):
        p = subprocess.run([sys.executable, "-X", "utf8", "-m", "eemind", *args],
                           cwd=self.work, env={**os.environ, "PYTHONPATH": str(ROOT)},
                           capture_output=True, text=True, encoding="utf8")
        self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        return p.stdout

    def run_solver(self, name, code=0, system="upgrade"):
        self.cli("solve", "--system", str(EX / (system + ".json")),
                 "--constraints", str(EX / (name + ".json")), code=code)
        return next((self.work / "artifacts").glob("solve-*"))

    def test_export_is_replayable(self):
        output = self.run_solver("uart-pins")
        result = read_json(output / "solution.json")
        self.assertEqual(result["changed"], 2)
        self.assertEqual(read_json(output / "solved.json"), read_json(EX / "rewired.json"))
        self.cli("topology", "--system", str(output / "solved.json"),
                 "--snapshots", str(EX / "boards.json"), "--strict")
        again = next((self.work / "artifacts").glob("replay-*"))
        for file in ("topology.json", "topology.html"):
            self.assertEqual((output / file).read_bytes(), (again / file).read_bytes())
        with (output / "wiring.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[2], ["main/J1/2", "UART RX", "comm/J1/2", "comm/J1/3", "UART TX", "换针", "否"])
        html = (output / "solution.html").read_text(encoding="utf8")
        self.assertIn("<svg", html)
        self.assertIn("UART-01", html)
        for anchor in ("before.html", "topology.html", "wiring.csv", "solved.json", "solution.json"):
            self.assertIn('href="' + anchor + '"', html)
            self.assertTrue((output / anchor).stat().st_size > 0)

    def test_locked_error_no_candidate_artifacts(self):
        output = self.run_solver("uart-blocked", 2)
        self.assertEqual({p.name for p in output.iterdir()},
                         {"before.json", "before.html", "solution.json", "solution.html"})
        self.assertIn("锁定 main/J1/2", (output / "solution.html").read_text(encoding="utf8"))

    def test_missing_fact_returns_three(self):
        self.spec["declarations"].pop()
        import json
        path = self.work / "partial.json"
        path.write_text(json.dumps(self.spec), encoding="utf8")
        self.cli("solve", "--system", str(path), "--snapshots", str(EX / "boards.json"),
                 "--constraints", str(EX / "uart-pins.json"), code=3)
        self.assertEqual(list(self.work.rglob("solved.json")), [])

    def test_tampering_with_lock_fails_verification(self):
        result = solve(self.spec, self.boards, self.cfg)
        result["constraints"]["locked"] = [self.spec["wires"][1]]
        with self.assertRaisesRegex(RuntimeError, "lock"):
            export_solution(self.work, self.spec, self.boards, result)
        self.assertFalse((self.work / "solved.json").exists())

    def test_final_review_can_veto(self):
        result = solve(self.spec, self.boards, self.cfg)
        self.spec["declarations"][3]["range_v"] = [10, 12]
        with self.assertRaisesRegex(RuntimeError, "review"):
            export_solution(self.work, self.spec, self.boards, result)
        self.assertFalse((self.work / "solved.json").exists())
        self.assertFalse((self.work / "wiring.csv").exists())

    def test_html_escapes_untrusted_strings(self):
        result = solve(self.spec, self.boards, self.cfg)
        result["before"][0]["reason"] = "<script>alert(1)</script>"
        page = render_solution(result)
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
