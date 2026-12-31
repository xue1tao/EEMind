"""Static engineering invariants, independent of archived exercises."""
import unittest
from test_budget_bounds import tree, source, stage, domain, run_tree


def circuit(kind, vin, vout, load=100):
    t = tree(0)
    t["sources"] = [source("x", vin, 5000)]
    t["loads"][1]["load_ma"] = load
    c = t["converters"][0]
    c.update(topology=kind, vin_v=vin, vout_v=vout)
    if kind in ("buck", "boost", "buck_boost"):
        c["efficiency"] = 0.9
    return t


class Conversion(unittest.TestCase):
    def test_direction_and_energy(self):
        for kind in ("ldo", "load_switch", "ideal_diode", "buck", "boost", "buck_boost"):
            for vin, vout in [(4, 9), (9, 4), (5, 5), (5, 5.00001), (5.00001, 5)]:
                for load in (0, 1, 123.45):
                    with self.subTest(kind=kind, vin=vin, vout=vout, load=load):
                        r = run_tree(circuit(kind, vin, vout, load))
                        impossible = (kind == "boost" and vin > vout or
                                      kind not in ("boost", "buck_boost") and vin < vout)
                        c = r["converters"][0]
                        if impossible:
                            self.assertEqual(r["overall_status"], "error")
                            self.assertIsNone(c["loss_mw"])
                            self.assertIsNone(c["input_current_ma"])
                            self.assertIsNone(domain(r, "x")["total_current_ma"])
                        else:
                            self.assertEqual(r["overall_status"], "ok")
                            self.assertGreaterEqual(c["loss_mw"], 0)
                            self.assertAlmostEqual(c["output_power_mw"], vout * load, delta=.006)

    def test_independent_missing_fields(self):
        t = circuit("boost", 15, 8)
        c = t["converters"][0]
        del c["efficiency"], c["max_current_ma"]
        r = run_tree(t)
        self.assertTrue({"PT-TOPOLOGY", "PT-MISSING-EFFICIENCY", "PT-MISSING-CAPACITY"}
                        <= {f["code"] for f in r["findings"]})
        self.assertEqual(r["overall_status"], "error")
