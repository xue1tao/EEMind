"""Seeded static DC properties. Reproduce a failing seed with unittest -k seed_NNN."""
from copy import deepcopy
from fractions import Fraction
from random import Random
import unittest

from test_budget_bounds import domain, run_tree, source, stage


def network(rng, size):
    # Parent indices precede their children. Vary depth and fan-out independently.
    volts, loads, parents, edges = [24], [], [], []
    for i in range(size):
        loads.append(dict(id=f"L{i}", board="b", net=f"r{i}", load_ma=rng.randrange(1, 100)))
        if not i:
            continue
        p = rng.randrange(i)
        parents.append(p)
        v = rng.choice((3, 5, 9, 12, 15, 24))
        kind = rng.choice(["buck_boost", "buck" if volts[p] >= v else "boost"])
        if v <= volts[p] and rng.randrange(3) == 0:
            kind = rng.choice(["ldo", "load_switch", "ideal_diode"])
        e = stage(f"e{i}", f"r{p}", f"r{i}", volts[p], v, rng.randrange(5))
        e.update(topology=kind, max_current_ma=1000000)
        if kind in ("buck", "boost", "buck_boost"):
            e["efficiency"] = rng.choice([.75, .8, .9, .95, 1])
        edges.append(e)
        volts.append(v)
    return dict(sources=[source("r0", 24, 1000000)], converters=edges, loads=loads), parents


def expected(t, parents):
    # Independent path-sum: push each load and each Iq separately to its ancestors.
    totals = [Fraction(0) for _ in t["loads"]]
    for i, load in enumerate(t["loads"]):
        amount = Fraction(load["load_ma"])
        totals[i] += amount
        while i:
            e = t["converters"][i - 1]
            if "efficiency" in e:
                amount *= Fraction(e["vout_v"], e["vin_v"]) / Fraction(str(e["efficiency"]))
            i = parents[i - 1]
            totals[i] += amount
    for i, e in enumerate(t["converters"]):
        amount = Fraction(e["iq_ma"])
        p = parents[i]
        totals[p] += amount
        while p:
            edge = t["converters"][p - 1]
            if "efficiency" in edge:
                amount *= Fraction(edge["vout_v"], edge["vin_v"]) / Fraction(str(edge["efficiency"]))
            p = parents[p - 1]
            totals[p] += amount
    return totals


class GeneratedNetworks(unittest.TestCase):
    def check_network(self, rng, size):
        t, parents = network(rng, size)
        totals = expected(t, parents)
        r = run_tree(t)
        self.assertEqual(r["overall_status"], "ok")
        for i, current in enumerate(totals):
            d = domain(r, f"r{i}")
            self.assertAlmostEqual(d["total_current_ma"], float(current), delta=.000051)
            self.assertLessEqual(d["available_margin_ma"], d["local_margin_ma"])
        self.assertTrue(all(c["loss_mw"] >= 0 for c in r["converters"]))
        variant = deepcopy(t)
        for items in variant.values():
            rng.shuffle(items)
            for x in items:
                x["id"] = "alt_" + x["id"]
        again = run_tree(variant)
        self.assertEqual(again["overall_status"], "ok")
        self.assertEqual({d["label"]: d["total_current_ma"] for d in r["domains"]},
                         {d["label"]: d["total_current_ma"] for d in again["domains"]})
        t["loads"][-1]["load_ma"] += 10
        self.assertGreater(domain(run_tree(t), "r0")["total_current_ma"], float(totals[0]))

    def check_faults(self, rng, kind):
        t, _ = network(rng, rng.randrange(3, 8))
        target = t["converters"][-1]
        target.update(topology=kind, vout_v=target["vin_v"] * (2 if kind == "buck" else .5))
        target.pop("efficiency", None)
        target.pop("max_current_ma")
        t["sources"][0]["max_current_ma"] = .5
        t["sources"].append(source("healthy", 15, 200))
        r = run_tree(t)
        self.assertTrue({"PT-TOPOLOGY", "PT-MISSING-EFFICIENCY", "PT-MISSING-CAPACITY", "PT-OVERLOAD"}
                        <= {f["code"] for f in r["findings"]})
        self.assertEqual(r["overall_status"], "error")
        self.assertEqual(domain(r, "healthy")["available_margin_ma"], 200)
        self.assertIsNone(domain(r, target["output_net"])["available_margin_ma"])


def trial(seed):
    def check(self):
        rng = Random(seed)
        for size in range(2, 10):
            with self.subTest(size=size):
                self.check_network(rng, size)
        for kind in ("buck", "boost"):
            with self.subTest(kind=kind):
                self.check_faults(rng, kind)
    return check


for seed in range(160):
    setattr(GeneratedNetworks, f"test_seed_{seed:03}", trial(seed))
