"""Independent budget and propagation invariants for static converter networks."""
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from eemind.powertree import analyze_power_tree, export_power_tree
from eemind.review import review


GRAPH = {"pins": [], "boards": [{"id": "b"}]}


def source(net="x", voltage=10, limit=100):
    return dict(id="src" + str(voltage), board="b", net=net, voltage_v=voltage,
                max_current_ma=limit, reverse_blocking=True)


def stage(name="c", start="x", end="y", vin=10, vout=5, iq=2, **kw):
    return dict(id=name, board="b", topology="buck", input_net=start, output_net=end,
                vin_v=vin, vout_v=vout, iq_ma=iq, max_current_ma=500, **kw)


def tree(load=99):
    return dict(sources=[source()], converters=[stage()], loads=[
        dict(id="direct", board="b", net="x", load_ma=load),
        dict(id="leaf", board="b", net="y", load_ma=0)])


def run_tree(t):
    return analyze_power_tree(GRAPH, power_tree_override=t)


def domain(r, net):
    return next(d for d in r["domains"] if d["rails"][0]["net"] == net)


class BudgetTests(unittest.TestCase):
    def test_known_iq_is_a_lower_bound_not_a_complete_current(self):
        for load, gap in [(98, None), (99, -1), (101, -3)]:
            r = run_tree(tree(load))
            d = domain(r, "x")
            self.assertEqual(d["status"], "error" if gap else "unknown")
            self.assertEqual(d["margin_ma"], gap)
            self.assertEqual(d["downstream_reflected_ma"], 2)
            self.assertIsNone(d["total_current_ma"])
            self.assertIsNone(d["total_power_mw"])
            self.assertIsNone(r["converters"][0]["input_current_ma"])
            self.assertTrue(any("静态电流" in x for x in d["missing_reasons"]))

    def test_two_partial_branches_exact_power_limit(self):
        t = tree(99.7)
        t["sources"][0].update(max_current_ma=120, max_power_mw=1000)
        t["converters"][0]["iq_ma"] = 0.1
        t["converters"].append(stage("extra", end="z", iq=0.2))
        self.assertEqual(run_tree(t)["overall_status"], "unknown")
        t["converters"][1]["iq_ma"] = 0.200001
        for _ in range(2):
            t["converters"].reverse()
            self.assertEqual(domain(run_tree(t), "x")["margin_ma"], -0.000001)

    def test_partial_branch_reflects_once_through_parent(self):
        t = tree(0)
        t["converters"].append(stage("pre", "w", "x", 20, 10, 1, efficiency=0.5))
        t["sources"] = [source("w", 20, 2)]
        d = domain(run_tree(t), "w")
        self.assertEqual(d["margin_ma"], -1)
        self.assertIsNone(d["total_current_ma"])

    def test_complete_and_shared_outputs_do_not_duplicate_iq(self):
        t = tree()
        t["converters"][0]["efficiency"] = 0.8
        self.assertEqual(domain(run_tree(t), "x")["total_current_ma"], 101)
        t["converters"].append(stage("other", iq=4))
        d = domain(run_tree(t), "x")
        self.assertEqual(d["downstream_reflected_ma"], 6)
        self.assertEqual(d["demand_lower_bound_ma"], 105)
        self.assertIsNone(d["total_current_ma"])

    def test_conditional_estimate_never_enters_actual_budget(self):
        t = tree(0)
        t["sources"].append(source(voltage=12))
        t["loads"][1]["load_ma"] = 80
        t["converters"][0]["efficiency"] = 0.8
        for _ in range(2):
            t["sources"].reverse()
            r = run_tree(t)
            c = r["converters"][0]
            self.assertIn("52.0 mA", c["formula"])
            self.assertIn("条件估算", c["formula"])
            self.assertIsNone(c["input_current_ma"])
            self.assertIsNone(domain(r, "x")["total_current_ma"])
            self.assertIsNone(domain(r, "x")["margin_ma"])
        t["converters"][0]["vin_v"] = 7
        self.assertNotIn("条件估算", run_tree(t)["converters"][0]["formula"])

    def test_no_estimate_for_incomplete_or_invalid_child(self):
        t = tree()
        t["sources"].append(source(voltage=12))
        t["converters"][0]["efficiency"] = 0.9
        del t["loads"][1]["load_ma"]
        self.assertNotIn("条件估算", run_tree(t)["converters"][0]["formula"])

    def test_overlap_cycles_and_dependent_branch(self):
        t = dict(converters=[stage(a+b, a, b) for a, b in
                             ["ab", "ba", "ac", "cb", "cd"]])
        r = run_tree(t)
        for net in "abc":
            d = domain(r, net)
            self.assertTrue(d["in_cycle"])
            self.assertEqual(d["status"], "error")
        self.assertFalse(domain(r, "d")["in_cycle"])
        self.assertEqual(domain(r, "d")["status"], "unknown")

    def test_bad_ldo_propagates_only_to_dependents(self):
        t = tree()
        t["converters"][0].update(topology="ldo", vout_v=12)
        t["converters"].append(stage("next", "y", "z", 12, 3, efficiency=0.9))
        t["sources"].append(source("other", 9))
        r = run_tree(t)
        self.assertEqual(domain(r, "x")["status"], "error")
        for net in ["y", "z"]:
            self.assertEqual(domain(r, net)["status"], "unknown")
            self.assertIsNone(domain(r, net)["margin_ma"])
        self.assertEqual(domain(r, "other")["status"], "ok")

    def test_absent_source_cannot_confirm_output(self):
        t = tree()
        t["sources"].clear()
        t["converters"][0]["efficiency"] = 0.9
        r = run_tree(t)
        self.assertEqual(domain(r, "y")["status"], "unknown")
        self.assertIsNone(domain(r, "y")["margin_ma"])

    def test_export_distinguishes_lower_bound(self):
        with TemporaryDirectory() as folder:
            export_power_tree(Path(folder), GRAPH, power_tree_override=tree())
            for ext in ("html", "csv", "json"):
                text = (Path(folder) / ("power_tree." + ext)).read_text(encoding="utf-8-sig")
                self.assertIn("需求下限", text)
                self.assertIn("101.0 mA", text)

    def test_missing_contact_explains_blocked_checks(self):
        pair = [["a", "J1", "1"], ["b", "J1", "2"]]
        for protocol, signal, phrase in [("UART", "TX", "收发"), ("GPIO", "IN", "驱动"),
                                         ("I2C", "SDA", "上拉")]:
            pins = [dict(board=b, ref=j, number=p) for b, j, p in pair]
            pins[0]["declaration"] = dict(status="declared", protocol=protocol, signal=signal, net="n")
            row, = review(dict(pins=pins, wires=[pair], groups=[pair]))
            self.assertEqual(row["status"], "unknown")
            self.assertIn(phrase, row["findings"][0]["reason"])

    def test_source_voltage_is_not_inferred_as_proof(self):
        t = tree()
        t["sources"].clear()
        d = domain(run_tree(t), "x")
        self.assertTrue(any("仅取自下游" in f["reason"] for f in d["findings"]))

    def test_conditional_output_overload_is_not_hidden(self):
        t = tree()
        t["sources"].append(source(voltage=12))
        t["loads"][1]["load_ma"] = 501
        t["converters"][0]["efficiency"] = 0.9
        r = run_tree(t)
        self.assertEqual(domain(r, "y")["status"], "error")
        self.assertNotIn("条件估算", r["converters"][0]["formula"])

    def test_unknown_linear_voltage_keeps_load_and_static_draw(self):
        t = tree(90)
        t["loads"][1]["load_ma"] = 9
        c = t["converters"][0]
        c["topology"] = "ldo"
        del c["vout_v"]
        d = domain(run_tree(t), "x")
        self.assertIsNone(d["total_current_ma"])
        self.assertEqual(d["margin_ma"], -1)
