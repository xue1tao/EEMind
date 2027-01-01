"""Operating point, incomplete budget and path evidence contracts."""
import unittest

from test_budget_bounds import domain, run_tree, source, stage


def circuit(**demand):
    return dict(sources=[dict(id="rail", board="b", net="x", range_v=[6, 10],
                              max_current_ma=900)],
                loads=[dict(id="device", board="b", net="x", **demand)])


class OperatingPointTests(unittest.TestCase):
    def test_load_does_not_select_source_voltage(self):
        for extra in ({}, dict(voltage_v=8), dict(range_v=[5, 11]), dict(load_ma=250)):
            with self.subTest(extra=extra):
                r = run_tree(circuit(load_mw=2000, **extra))
                self.assertEqual(r["overall_status"], "unknown")
                for key in ("nominal_v", "total_current_ma", "available_margin_ma"):
                    self.assertIsNone(domain(r, "x")[key])

    def test_explicit_point_and_singleton(self):
        for point in (dict(voltage_v=8), dict(range_v=[8, 8])):
            t = circuit(load_mw=2000)
            t["sources"][0].update(point)
            x = domain(run_tree(t), "x")
            self.assertEqual((x["nominal_v"], x["available_margin_ma"]), (8, 650))

    def test_window_only_rating_and_exact_limits(self):
        t = circuit(load_ma=400)
        t["sources"][0].update(max_power_mw=2400)
        x = domain(run_tree(t), "x")
        self.assertEqual(x["status"], "unknown")
        self.assertIsNone(x["local_margin_ma"])
        t["loads"][0]["load_ma"] = 400.001
        self.assertEqual(run_tree(t)["overall_status"], "error")

    def test_missing_input_and_sibling(self):
        t = circuit(load_ma=1)
        t["sources"].append(source("z", 7))
        c = stage(vout=4, efficiency=0.75)
        del c["vin_v"]
        t["converters"] = [c]
        r = run_tree(t)
        self.assertIsNone(r["converters"][0]["input_current_ma"])
        self.assertIsNone(domain(r, "y")["available_margin_ma"])
        self.assertEqual(domain(r, "z")["available_margin_ma"], 100)

    def test_no_point_mixed_units_can_prove_overload(self):
        t = circuit(load_ma=800)
        t["loads"].append(dict(id="aux", board="b", net="x", load_mw=1001))
        self.assertEqual(run_tree(t)["overall_status"], "error")

    def test_dual_amount_impossible_in_window(self):
        self.assertEqual(run_tree(circuit(load_ma=100, load_mw=1200))["overall_status"], "error")
