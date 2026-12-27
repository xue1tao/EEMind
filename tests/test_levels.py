from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from eemind.compare import compare
from eemind.contracts import read_json
from eemind.report import render
from eemind.review import review
from eemind.solution import export_solution
from eemind.solver import solve
from eemind.topology import build


def sample(name):
    return read_json(Path(__file__).resolve().parents[1] / "examples/phase2" / (name + ".json"))


class LevelTests(unittest.TestCase):
    def setUp(self):
        self.snap = sample("boards")
        self.spec = sample("uart-levels")
        self.tx = self.spec["declarations"][1]
        self.rx = self.spec["declarations"][5]

    def rows(self):
        graph = build(self.spec, self.snap)
        graph["review"] = review(graph)
        self.html = render(graph)
        return graph["review"]

    def codes(self):
        return [f["code"] for r in self.rows() for f in r["findings"]]

    def test_both_directions_and_export(self):
        rows = {r["levels"]["driver"][0]: r for r in self.rows() if "levels" in r}
        self.assertEqual(rows["main"]["levels"]["high_mv"], -300)
        self.assertEqual(rows["main"]["status"], "error")
        self.assertEqual(rows["comm"]["levels"]["low_mv"], 500)
        self.assertEqual(rows["comm"]["status"], "no_conflict")
        self.assertIn("VOH_MIN 2700 mV", self.html)
        self.assertIn("LVL-02", self.html)

    def test_signal_and_input_cap_checked_independently(self):
        self.tx["logic_mv"].update(vol_max=900, vout_max=5000)
        self.assertEqual(set(self.codes()), {"LVL-02", "LVL-03", "LVL-04", "LVL-06"})

    def test_zero_margin(self):
        self.rx["logic_mv"].update(vih_min=2700)
        self.assertIn("LVL-05", self.codes())
        self.assertEqual(solve(self.spec, self.snap, sample("uart-pins"))["status"], "unknown")

    def test_missing_peer_and_stale(self):
        self.rx.pop("logic_mv")
        self.assertIn("LVL-01", self.codes())
        self.assertNotIn("LVL-02", self.codes())
        self.rx["net"] = "OLD"
        self.assertIn("DATA-02", self.codes())

    def test_invalid_data(self):
        for value in (True, 0.5, -1, "1", 5000, 10**18):
            self.tx["logic_mv"]["vol_max"] = value
            with self.assertRaisesRegex(ValueError, "logic_mv"):
                self.rows()
        self.tx["logic_mv"] = self.rx["logic_mv"]
        with self.assertRaisesRegex(ValueError, "logic_mv"):
            self.rows()

    def test_unsupported_protocol(self):
        self.spec = sample("can")
        self.spec["declarations"][1]["logic_mv"] = self.tx["logic_mv"]
        with self.assertRaisesRegex(ValueError, "logic_mv"):
            self.rows()

    def test_solver_and_compare(self):
        baseline = sample("uart")
        result = compare(baseline, self.snap, self.spec, self.snap)
        self.assertEqual(result["target"]["status"], "error")
        self.assertEqual(result["plan"]["status"], "unsatisfiable")
        with TemporaryDirectory() as tmp:
            export_solution(Path(tmp), self.spec, self.snap, result["plan"])
            self.assertFalse((Path(tmp) / "wiring.csv").exists())
        self.rx["logic_mv"]["vih_min"] = 2400
        self.assertEqual(solve(self.spec, self.snap, sample("uart-pins"))["status"], "solved")
        self.spec = baseline
        self.assertEqual(self.codes(), [])

    def test_spi_miso_is_driven_by_peripheral(self):
        self.spec = sample("spi")
        self.spec["declarations"][5]["logic_mv"] = self.tx["logic_mv"]
        self.spec["declarations"][1]["logic_mv"] = self.rx["logic_mv"]
        row, = [r for r in self.rows() if "levels" in r]
        self.assertEqual(row["levels"]["driver"][0], "device")
        self.assertEqual(row["status"], "error")

    def test_gpio_and_unsupported_open_drain(self):
        self.spec = sample("spi")
        part = self.snap["EEMind-Main-V2"]["netlist"]["components"]["gge3"]
        part["pinInfoMap"]["1"]["net"] = "GPIO1"
        self.spec["wires"] = self.spec["wires"][:1]
        output, receiver = (self.spec["declarations"][i] for i in (0, 4))
        self.spec["declarations"] = [output, receiver]
        for d in self.spec["declarations"]:
            d.pop("spi_role")
            d.update(net="GPIO1", protocol="GPIO")
        output.update(signal="OUT", drive="push_pull", logic_mv=self.tx["logic_mv"])
        receiver.update(signal="IN", logic_mv=self.rx["logic_mv"])
        self.assertEqual(self.codes(), ["LVL-02"])
        output["drive"] = "open_drain"
        with self.assertRaisesRegex(ValueError, "logic_mv"):
            self.rows()

    def test_no_level_conclusion_when_fanout_is_ambiguous(self):
        self.spec["wires"].append([["main","J2","2"], ["comm","J2","2"]])
        for item in (self.tx, self.rx):
            extra = deepcopy(item)
            extra["endpoint"][1] = "J2"
            self.spec["declarations"].append(extra)
        self.assertIn("LVL-01", self.codes())
        self.assertNotIn("LVL-02", self.codes())
