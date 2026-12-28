from copy import deepcopy
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from eemind.assembly import assembly_csv_rows, export_assembly, render_assembly
from eemind.contracts import read_json
from eemind.review import review
from eemind.topology import build
from eemind.workbench import EXAMPLES, Workbench


ROOT = Path(__file__).resolve().parents[1]


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.boards = read_json(EXAMPLES / "boards.json")
        self.upgrade = read_json(EXAMPLES / "upgrade.json")
        self.rewired = read_json(EXAMPLES / "rewired.json")
        self.system = read_json(EXAMPLES / "system.json")

    def cli(self, *args, code=0):
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "eemind", *args],
            cwd=self.root,
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            capture_output=True, text=True, encoding="utf8",
        )
        self.assertEqual(proc.returncode, code, proc.stderr + proc.stdout)
        return proc.stdout

    def test_explicit_connector_with_slash_survives_assembly_export(self):
        def rename(data):
            return json.loads(json.dumps(data).replace('"J1"', '"J/A"'))

        spec = rename(self.upgrade)
        for board in spec["boards"]:
            board["connectors"] = ["J/A"]
        spec["harness"] = {"views": {"comm/J/A": "rear"}}
        graph = build(spec, rename(self.boards))
        graph["review"] = review(graph)
        export_assembly(self.root, graph)
        self.assertIn("J/A", (self.root / "assembly.html").read_text("utf8"))
        self.assertIn("J/A", (self.root / "harness.csv").read_text("utf-8-sig"))

    def test_clean_assembly_with_views_and_wire_specs(self):
        spec = deepcopy(self.rewired)
        spec["harness"] = {
            "views": {"main/J1": "front", "comm/J1": "rear"},
            "wires": [
                {"endpoints": [["main", "J1", "1"], ["comm", "J1", "1"]],
                 "color": "BK", "gauge": "22 AWG", "length_mm": 150, "note": "主地线"},
                {"endpoints": [["main", "J1", "2"], ["comm", "J1", "3"]],
                 "color": "YE", "gauge": "26 AWG", "length_mm": 150},
                {"endpoints": [["main", "J1", "3"], ["comm", "J1", "2"]],
                 "color": "GN", "gauge": "26 AWG", "length_mm": 150},
                {"endpoints": [["main", "J1", "4"], ["comm", "J1", "4"]],
                 "color": "RD", "gauge": "22 AWG", "length_mm": 150},
            ],
        }
        graph = build(spec, self.boards)
        graph["review"] = review(graph)
        out = self.root / "asm-ok"
        out.mkdir()
        summary = export_assembly(out, graph)
        self.assertEqual(summary["status"], "no_conflict")
        html = (out / "assembly.html").read_text(encoding="utf8")
        self.assertIn("已实现规则未见冲突", html)
        self.assertIn("正视 · 插接面", html)
        self.assertIn("背视 · 进线面", html)
        self.assertIn("针序镜像 · 物理针号不变", html)
        self.assertIn("不作为载流能力、耐压或器件额定值依据", html)
        self.assertIn("BK（黑）", html)
        self.assertIn("22 AWG", html)
        self.assertIn("150 mm", html)
        self.assertIn("线材规格汇总", html)
        # Verify rear-view pinout table reverses visual pin order while keeping physical numbers.
        rear_section = html.split("comm/J1 · 背视 · 进线面", 1)[1]
        pos4 = rear_section.index('<td class="mono">4</td>')
        pos1 = rear_section.index('<td class="mono">1</td>')
        self.assertLess(pos4, pos1)

        with (out / "harness.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1][0], "W01")
        self.assertEqual(rows[1][4], "正视 · 插接面")
        self.assertEqual(rows[1][8], "背视 · 进线面")
        self.assertEqual(rows[1][9:14], ["BK", "22 AWG", "150", "主地线", "未见冲突"])

    def test_conflict_and_unknown_never_render_misleading_success(self):
        # Conflicted harness
        bad = build(self.upgrade, self.boards)
        bad["review"] = review(bad)
        html_bad = render_assembly(bad)
        self.assertIn("禁止按此图直接装配", html_bad)
        self.assertIn("UART-01", html_bad)
        self.assertIn("UART-02", html_bad)
        self.assertNotIn("已实现规则未见冲突", html_bad)
        rows_bad = assembly_csv_rows(bad)
        self.assertEqual(rows_bad[2][13], "冲突")

        # Unknown / undeclared harness
        unk = build(self.system, self.boards)
        unk["review"] = review(unk)
        html_unk = render_assembly(unk)
        self.assertIn("审查待确认", html_unk)
        self.assertIn("DATA-01", html_unk)
        self.assertNotIn("已实现规则未见冲突", html_unk)
        rows_unk = assembly_csv_rows(unk)
        self.assertEqual(rows_unk[1][13], "待确认")

    def test_html_and_csv_escape_untrusted_text(self):
        spec = deepcopy(self.rewired)
        spec["harness"] = {
            "wires": [{"endpoints": spec["wires"][0], "color": "<script>x</script>",
                       "gauge": "=SUM(A1)", "note": "+CMD"}]
        }
        graph = build(spec, self.boards)
        graph["review"] = review(graph)
        out = self.root / "esc"
        out.mkdir()
        export_assembly(out, graph)
        html = (out / "assembly.html").read_text(encoding="utf8")
        self.assertNotIn("<script>x</script>", html)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", html)
        with (out / "harness.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[1][10], "'=SUM(A1)")
        self.assertEqual(rows[1][12], "'+CMD")

    def test_workbench_assembly_endpoint_and_harness_save_exports(self):
        app = Workbench(None, self.root)
        base = app.review(dict(source="offline", case="rewired"))
        # Invalid views must fail atomically without creating directories.
        before = set(Path(base["directory"]).iterdir())
        with self.assertRaises(ValueError):
            app.assembly(dict(id=base["id"], views={"main/J99": "rear"}))
        self.assertEqual(set(Path(base["directory"]).iterdir()), before)

        asm = app.assembly(dict(id=base["id"], views={"comm/J1": "rear"}))
        self.assertEqual(asm["summary"]["status"], "no_conflict")
        self.assertEqual(set(asm["files"]), {"assembly.html", "harness.csv"})
        self.assertIn("comm/J1 · 背视 · 进线面",
                      app.artifact(asm["id"], "assembly.html").read_text(encoding="utf8"))

        # Saving a non-empty harness copy includes assembly.html and harness.csv;
        # saving an empty harness copy omits them.
        saved_non_empty = app.harness(dict(id=base["id"], action="save", wires=self.rewired["wires"]))
        self.assertIn("assembly.html", saved_non_empty["files"])
        self.assertIn("harness.csv", saved_non_empty["files"])
        saved_empty = app.harness(dict(id=base["id"], action="save", wires=[]))
        self.assertNotIn("assembly.html", saved_empty["files"])
        self.assertNotIn("harness.csv", saved_empty["files"])
        with self.assertRaisesRegex(ValueError, "没有跨板导线"):
            app.assembly(dict(id=saved_empty["id"]))

    def test_cli_assembly_strict_and_non_strict(self):
        # Clean rewired passes strict mode and exports both files.
        out = self.cli("assembly", "--system", str(EXAMPLES / "rewired.json"), "--strict", code=0)
        self.assertIn("assembly.html", out)
        self.assertIn("harness.csv", out)
        runs = list((self.root / "artifacts").glob("assembly-*"))
        self.assertEqual(len(runs), 1)
        self.assertEqual({p.name for p in runs[0].iterdir()}, {"assembly.html", "harness.csv"})

        # Strict mode refuses conflicted upgrade.json (exit 2) and writes NO directory.
        self.cli("assembly", "--system", str(EXAMPLES / "upgrade.json"), "--strict", code=2)
        self.assertEqual(len(list((self.root / "artifacts").glob("assembly-*"))), 1)

        # Strict mode refuses undeclared system.json (exit 3) and writes NO directory.
        self.cli("assembly", "--system", str(EXAMPLES / "system.json"), "--strict", code=3)
        self.assertEqual(len(list((self.root / "artifacts").glob("assembly-*"))), 1)

        # Non-strict mode on conflicted upgrade.json writes warning-stamped assembly drawing.
        self.cli("assembly", "--system", str(EXAMPLES / "upgrade.json"), code=0)
        runs = sorted((self.root / "artifacts").glob("assembly-*"))
        self.assertEqual(len(runs), 2)
        self.assertIn("禁止按此图直接装配", (runs[-1] / "assembly.html").read_text(encoding="utf8"))

        # Empty harness fails cleanly with exit 1.
        empty = self.root / "empty.json"
        empty.write_text(json.dumps(dict(self.rewired, wires=[])), encoding="utf8")
        self.cli("assembly", "--system", str(empty), "--snapshots", str(EXAMPLES / "boards.json"), code=1)
