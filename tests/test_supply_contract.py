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

class PartialBudgetTests(unittest.TestCase):
    def test_cycle_preserves_local_loads_in_both_orders(self):
        t = dict(converters=[stage("a", efficiency=.8),
                             dict(stage("b", "y", "x", 5, 10, efficiency=.7), topology="boost")],
                 loads=[dict(id="p", board="b", net="x", load_mw=630),
                        dict(id="i", board="b", net="y", load_ma=81)])
        for _ in range(2):
            t["converters"].reverse()
            r = run_tree(t)
            for net, expected in (("x", 63), ("y", 81)):
                d = domain(r, net)
                self.assertTrue(d["in_cycle"])
                self.assertEqual(d["direct_load_ma"], expected)
                self.assertEqual(d["demand_lower_bound_ma"], expected)
                self.assertIsNone(d["total_current_ma"])
                self.assertIsNone(d["available_margin_ma"])
                self.assertEqual(len(d["loads"]), 1)

    def test_shared_output_charges_only_declared_static_current(self):
        t = dict(sources=[source(limit=6)], converters=[
            stage("one", iq=3, efficiency=.9, reverse_blocking=True),
            stage("two", iq=4, efficiency=.8, reverse_blocking=True)],
            loads=[dict(id="out", board="b", net="y", load_ma=193)])
        for _ in range(2):
            r = run_tree(t)
            d = domain(r, "x")
            self.assertEqual(d["demand_lower_bound_ma"], 7)
            self.assertEqual(d["margin_ma"], -1)
            self.assertIsNone(d["total_current_ma"])
            self.assertTrue(all(c["input_current_ma"] is None for c in r["converters"]))
            t["converters"].reverse()

    def test_conditional_is_separate_from_static_draw(self):
        t = dict(sources=[source(), source(voltage=13)], converters=[stage(iq=7, efficiency=.5)],
                 loads=[dict(id="out", board="b", net="y", load_ma=43)])
        r = run_tree(t)
        self.assertEqual(domain(r, "x")["demand_lower_bound_ma"], 7)
        self.assertIsNone(domain(r, "x")["total_current_ma"])
        c, = r["converters"]
        self.assertEqual(c["conditional_estimate"]["input_current_ma"], 50)
        self.assertIsNone(c["input_current_ma"])

class PathEvidenceTests(unittest.TestCase):
    def test_missing_output_rating_does_not_erase_input_budget(self):
        c = stage(efficiency=.8)
        del c["max_current_ma"]
        r = run_tree(dict(sources=[source()], converters=[c],
                          loads=[dict(id="out", board="b", net="y", load_ma=80)]))
        self.assertEqual(domain(r, "x")["available_margin_ma"], 48)
        self.assertEqual(domain(r, "y")["supply_path"], "unconfirmed")
        self.assertEqual(r["overall_status"], "unknown")

    def test_two_independent_faults_and_repaired_controls(self):
        from eemind.powertree import export_power_tree
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from test_budget_bounds import GRAPH
        import csv
        for left, right in ((0, 0), (1, 0), (0, 1), (1, 1)):
            t = dict(sources=[source(limit=1000)], converters=[], loads=[])
            for name, fault in (("a", left), ("b", right), ("c", 0)):
                t["converters"].extend([dict(stage(name, end=name, efficiency=.8),
                                              max_current_ma=30 if fault else 100),
                                        stage(name+"2", name, name+"2", 5, 2, efficiency=.8)])
                t["loads"].append(dict(id="load"+name, board="b", net=name+"2", load_ma=100))
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                r = export_power_tree(root, GRAPH, power_tree_override=t, extended=True)
                rows = {x[0]: x[-1] for x in csv.reader((root/"power_tree.csv").read_text(
                    encoding="utf-8-sig").splitlines())}
                html = (root/"power_tree.html").read_text(encoding="utf8")
                for name, fault in (("a", left), ("b", right), ("c", 0)):
                    parent, d = domain(r, name), domain(r, name+"2")
                    self.assertEqual(d["status"], "ok")
                    self.assertEqual(d["local_margin_ma"], 400)
                    ids = [f["id"] for f in parent["findings"] if f["code"] == "PT-OVERLOAD"]
                    self.assertEqual(len(ids), fault)
                    self.assertEqual(d["upstream_finding_ids"], ids)
                    self.assertEqual(d["supply_path"], "error" if fault else "confirmed")
                    self.assertEqual(d["available_margin_ma"] is None, bool(fault))
                    if fault:
                        for content in (html, rows[d["id"]]):
                            self.assertIn(ids[0], content)
                            self.assertIn("供电路径存在错误", content)

    def test_alternate_feed_keeps_path_unconfirmed(self):
        t = dict(sources=[source(limit=1), dict(source("y", 5), id="backup")],
                 converters=[stage(efficiency=.9, reverse_blocking=True)],
                 loads=[dict(id="device", board="b", net="y", load_ma=10)])
        r = run_tree(t)
        self.assertEqual(domain(r, "x")["status"], "error")
        self.assertEqual(domain(r, "y")["supply_path"], "unconfirmed")
        self.assertIsNone(domain(r, "y")["available_margin_ma"])

    def test_bad_conversion_is_not_a_failed_sibling_path(self):
        for invalid in (dict(vout_v=14), dict(vin_range_v=[11, 13])):
            for overloaded in (False, True):
                t = dict(sources=[source(limit=1 if overloaded else 500)],
                         converters=[dict(stage("branch", efficiency=.8), **invalid),
                                     stage("parallel", end="z", efficiency=.9),
                                     stage("tail", "z", "leaf", 5, 2, efficiency=.7)],
                         loads=[dict(id="base", board="b", net="x", load_ma=2)])
                for _ in range(2):
                    t["converters"].reverse()
                    r = run_tree(t)
                    self.assertEqual(domain(r, "x")["status"], "error")
                    self.assertEqual(domain(r, "y")["supply_path"], "error")
                    for net in ("z", "leaf"):
                        d = domain(r, net)
                        self.assertEqual(d["status"], "ok")
                        self.assertEqual(d["supply_path"], "error" if overloaded else "unconfirmed")
                        self.assertIsNone(d["available_margin_ma"])
