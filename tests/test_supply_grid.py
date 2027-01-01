"""Independent closed-form oracles for active devices and incomplete networks."""
from fractions import Fraction
from itertools import permutations, product
import unittest

from test_budget_bounds import domain, run_tree, source, stage


class SupplyGrid(unittest.TestCase):
    def test_competing_paths(self):
        for eta, a, b, bias in product((55, 80, 97), (0, 13, 211), (0, 34, 219), (0, 7)):
            t = dict(sources=[source(limit=200)],
                     converters=[stage(k, end=k, iq=bias, efficiency=eta/100) for k in "ab"],
                     loads=[dict(id="d"+k, board="b", net=k, load_ma=v)
                            for k, v in zip("ab", (a, b))])
            demand = 2*bias + Fraction(50*(a+b), eta)
            res = run_tree(t)
            self.assertAlmostEqual(domain(res, "x")["total_current_ma"], float(demand), delta=.000051)
            for net, value in zip("ab", (a, b)):
                d = domain(res, net)
                if demand > 200:
                    self.assertEqual(d["supply_path"], "error")
                    self.assertIsNone(d["available_margin_ma"])
                else:
                    limit = min(500-value, (200-demand)*eta/50)
                    self.assertAlmostEqual(d["available_margin_ma"], float(limit), delta=.000051)

    def test_overlapping_cycles(self):
        edges = [dict(stage(k, u, v, 5, 5, iq=1, reverse_blocking=True),
                      topology="load_switch") for k, u, v in
                 (("a", "x", "y"), ("b", "y", "x"), ("c", "x", "z"), ("d", "z", "x"))]
        for order in permutations(edges):
            r = run_tree(dict(converters=list(order), loads=[
                dict(id="d"+k, board="b", net=k, load_mw=v)
                for k, v in zip("xyz", (0, 37, 103))]))
            for k, power in zip("xyz", (0, 37, 103)):
                d = domain(r, k)
                self.assertTrue(d["in_cycle"])
                self.assertEqual(d["demand_lower_bound_ma"], float(Fraction(power, 5)))
                self.assertIsNone(d["total_current_ma"])
                self.assertEqual(d["supply_path"], "error")

    def test_scenarios_do_not_select_actual_feed(self):
        for load in (0, 75, 112):
            scenarios = [dict(name=str(n), voltage_v=10,
                              shares_ppm={"src10": n, "backup": 1000000-n})
                         for n in (0, 250000, 500000, 1000000)]
            t = dict(sources=[source(), dict(source(), id="backup")], scenarios=scenarios,
                     loads=[dict(id="d", board="b", net="x", load_ma=load)])
            d = domain(run_tree(t), "x")
            self.assertIsNone(d["available_margin_ma"])
            for scenario in d["scenarios"]:
                for a in scenario["allocations"]:
                    expected = Fraction(load*scenario["shares_ppm"][a["feed"]], 1000000)
                    self.assertEqual(a["required_lower_ma"], float(expected))
                    self.assertEqual(a["rating"], "exceeded" if expected > 100 else "within")
