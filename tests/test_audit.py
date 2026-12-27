"""P6 regressions for offline manifests, CLI defaults and the workbench."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from eemind.compare import compare
from eemind.contracts import read_json
from eemind.eco import export_eco
from eemind.review import review
from eemind.solver import solve
from eemind.topology import build
from eemind.workbench import Workbench


def sample(name):
    return read_json(Path(__file__).resolve().parents[1] / "examples/phase2" / (name + ".json"))


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.snap = sample("boards")

    def test_can_partial(self):
        for index in (1, 2):
            with self.subTest(index=index):
                spec = sample("can")
                spec["wires"].pop(index)
                rows = review(build(spec, self.snap))
                self.assertEqual([r["status"] for r in rows if r["findings"]], ["unknown"])
                self.assertEqual([f["code"] for r in rows for f in r["findings"]], ["CAN-02"])
                result = compare(sample("can"), self.snap, spec, self.snap)
                self.assertEqual(result["plan"]["status"], "unknown")

    def test_can_unconfigured(self):
        spec = sample("can")
        spec["wires"].pop(1)
        for d in spec["declarations"]:
            d.pop("can_termination_ohm", None)
        self.assertTrue(all(not r["findings"] for r in review(build(spec, self.snap))))

    def test_shared_uart_net(self):
        spec = sample("uart")
        spec["wires"].append([["main", "J2", "2"], ["comm", "J2", "2"]])
        spec["declarations"] += [dict(d, endpoint=[d["endpoint"][0], "J2", "2"])
                                 for d in spec["declarations"] if d["endpoint"][1:] == ["J1", "2"]]
        self.assertTrue(all(r["status"] == "no_conflict" for r in review(build(spec, self.snap))))
        result = solve(spec, self.snap, sample("uart-pins"))
        self.assertEqual((result["status"], result["changed"]), ("solved", 0))

    def test_mux_both_directions(self):
        direct = sample("i2c-addr-conflict")
        mux = deepcopy(direct)
        mux["i2c_devices"][1]["via_mux"] = "U8"
        for old, new in ((mux, direct), (direct, mux)):
            with self.subTest(old=old["i2c_devices"][1].get("via_mux")), TemporaryDirectory() as tmp:
                dest = Path(tmp)
                eco = export_eco(dest, old, self.snap, new, self.snap)
                self.assertEqual(eco["devices"][0]["fields"], ["via_mux"])
                for file in ("changes.csv", "eco.html", "eco.json"):
                    self.assertIn("U8", (dest / file).read_text(encoding="utf8"))

    def test_crossed_supply_defaults_and_explicit_override(self):
        import json
        spec = sample("upgrade")
        wires = spec["wires"]
        wires[0][1], wires[3][1] = wires[3][1], wires[0][1]
        auto = compare(sample("uart"), self.snap, spec, self.snap)["plan"]
        self.assertEqual(auto["status"], "unsatisfiable")
        with TemporaryDirectory() as tmp:
            wb = Workbench(None, Path(tmp))
            data = wb.review({"system": json.dumps(spec), "snapshots": json.dumps(self.snap), "source": "offline"})
            self.assertEqual(data["power_locks"], auto["constraints"]["locked"])
            manual = dict(auto["constraints"], locked=[])
            result = wb.solve({"id": data["id"], "constraints": manual})
            self.assertEqual(result["solution"]["changed"], 4)
