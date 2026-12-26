import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import subprocess
import sys

from eemind.contracts import read_json
from eemind.review import review
from eemind.report import render
from eemind.topology import build


ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.spec = read_json(EX / "uart.json")

    def check(self, spec=None):
        g = build(spec or self.spec, self.boards)
        return [f["code"] for r in review(g) for f in r["findings"]]

    def test_swap_and_fix(self):
        self.assertEqual(self.check(), [])
        old = read_json(EX / "upgrade.json")
        fixed = read_json(EX / "rewired.json")
        self.assertEqual(self.spec["wires"], old["wires"])
        self.assertEqual(old["declarations"], fixed["declarations"])
        self.assertEqual(sorted(self.check(old)), ["UART-01", "UART-02"])
        self.assertEqual(self.check(fixed), [])

    def test_incomplete_data_never_clears_group(self):
        rows = review(build(read_json(EX / "system.json"), self.boards))
        self.assertEqual([r["status"] for r in rows], ["unknown"] * 4)

    def test_stale(self):
        self.spec["boards"][0]["project"] = "EEMind-Main-V2"
        self.assertEqual(self.check(), ["DATA-02", "DATA-02"])

    def test_range_outside(self):
        self.assertEqual(self.check(read_json(EX / "power-risk.json")), ["PWR-05"])

    def test_boundary_equal(self):
        self.spec["declarations"][3]["range_v"] = [3, 3.6]
        self.assertEqual(self.check(), [])

    def test_missing_supply_range(self):
        del self.spec["declarations"][3]["range_v"]
        self.assertEqual(self.check(), ["PWR-04"])

    def test_both_supplies(self):
        self.spec["declarations"][7]["signal"] = "SOURCE"
        self.assertEqual(self.check(), ["PWR-02"])

    def test_wrong_protocol(self):
        self.spec["wires"] = [[["main","J1","2"], ["comm","J1","4"]]]
        self.assertEqual(self.check(), ["LINK-01"])

    def test_power_ground(self):
        self.spec["wires"] = [[["main","J1","4"], ["comm","J1","1"]]]
        self.assertEqual(self.check(), ["PWR-01"])

    def test_can_polarity(self):
        pair = [["a","J1","2"], ["b","J1","3"]]
        spec = {"boards": [{"id": i, "project":"EEMind-Motor"} for i in ["a","b"]],
                "wires":[pair], "declarations":[
                    dict(endpoint=e, net="CAN_"+s, protocol="CAN", signal=s, source="test")
                    for e,s in zip(pair, ["H","L"])]}
        self.assertEqual(self.check(spec), ["CAN-01"])

    def test_unknown_with_error(self):
        spec = read_json(EX / "upgrade.json")
        spec["boards"].append({"id":"third","project":"EEMind-Comm"})
        spec["wires"].append([["main","J2","3"], ["third","J1","3"]])
        row = next(r for r in review(build(spec,self.boards)) if len(r["endpoints"]) == 4)
        self.assertEqual(row["status"], "error")
        self.assertEqual({f["code"] for f in row["findings"]}, {"DATA-01","UART-01"})

    def test_html_escapes_sources(self):
        spec = read_json(EX / "upgrade.json")
        spec["declarations"][0]["source"] = "<img src=x>"
        graph = build(spec, self.boards)
        graph["review"] = review(graph)
        html = render(graph)
        self.assertIn("UART-01", html)
        self.assertIn("&lt;img src=x&gt;", html)
        self.assertNotIn("<img src=x>", html)

    def test_cli_codes_and_artifacts(self):
        for case, code in [("uart",0), ("upgrade",2), ("rewired",0), ("system",3),
                           ("power-risk",2), ("not-present",1)]:
            with self.subTest(case=case), TemporaryDirectory() as folder:
                proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "eemind", "topology",
                                       "--system", str(EX / (case+".json")), "--strict"],
                                      cwd=folder, env={**os.environ, "PYTHONPATH":str(ROOT)},
                                      capture_output=True)
                self.assertEqual(proc.returncode, code, proc.stderr)
                if code != 1:
                    self.assertEqual(len(list(Path(folder).glob("artifacts/*/topology.html"))), 1)
