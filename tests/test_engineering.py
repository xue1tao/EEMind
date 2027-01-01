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


class SupplyPaths(unittest.TestCase):
    def test_shared_bound_not_a_sharing_promise(self):
        for load in (999, 1000, 1000.0001):
            t = circuit("buck", 10, 5, load)
            t["sources"].append(source("z", 12, 2000))
            t["converters"][0].update(reverse_blocking=True)
            t["converters"].append(stage("d", "z", "y", 12, 5, efficiency=.9, reverse_blocking=True))
            for reverse in (False, True):
                if reverse:
                    t["converters"].reverse()
                r = run_tree(t)
                d = domain(r, "y")
                self.assertEqual(d["capacity_ceiling_ma"], 1000)
                self.assertEqual(r["overall_status"], "error" if load > 1000 else "unknown")
                self.assertIsNone(d["available_margin_ma"])
                self.assertIsNone(d["local_margin_ma"])

    def test_path_bottleneck_and_independent_source(self):
        for cap, expected in [(100, None), (102, 0), (112, 18), (1000, 320)]:
            t = circuit("buck", 10, 5, 180)
            t["sources"][0]["max_current_ma"] = cap
            t["sources"].append(source("independent", 20, 30))
            r = run_tree(t)
            d = domain(r, "y")
            self.assertEqual(d["local_margin_ma"], 320)
            self.assertEqual(d["available_margin_ma"], expected)
            self.assertEqual(domain(r, "independent")["available_margin_ma"], 30)

    def test_unavailable_input_keeps_nameplate(self):
        t = circuit("buck", 12, 5, 75)
        t["sources"].clear()
        d = domain(run_tree(t), "y")
        self.assertIsNone(d["available_margin_ma"])
        self.assertEqual(d["local_margin_ma"], 425)

    def test_power_only_ceiling_uses_low_voltage(self):
        t = tree(201)
        t["loads"] = t["loads"][:1]
        t["converters"] = []
        t["sources"].append(dict(source(), id="backup", range_v=[8, 11], max_power_mw=880))
        del t["sources"][1]["max_current_ma"]
        d = domain(run_tree(t), "x")
        self.assertEqual(d["capacity_ceiling_ma"], 210)
        self.assertEqual(d["status"], "unknown")
        del t["sources"][1]["max_power_mw"]
        self.assertIsNone(domain(run_tree(t), "x")["capacity_ceiling_ma"])

    def test_single_backup_and_declared_sharing(self):
        t = tree(150)
        t["loads"] = t["loads"][:1]
        t["converters"] = []
        t["sources"].append(dict(source(), id="backup"))
        t["scenarios"] = [dict(name=str(n), voltage_v=10,
                               shares_ppm={"src10": n, "backup": 1000000-n})
                          for n in (0, 500000, 1000000)]
        d = domain(run_tree(t), "x")
        self.assertEqual(d["supply_path"], "unconfirmed")
        self.assertEqual([[a["rating"] for a in s["allocations"]] for s in d["scenarios"]],
                         [["exceeded"], ["within", "within"], ["exceeded"]])
        for shares in ({"src10": 1000000}, {"wrong": 1000000}, {"backup": True}, {"backup": -1}):
            t["scenarios"][0]["shares_ppm"] = shares
            with self.assertRaises(ValueError):
                run_tree(t)

    def test_closed_and_extended_exports(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from test_budget_bounds import GRAPH
        from eemind.powertree import export_power_tree
        with TemporaryDirectory() as tmp:
            for extended in (False, True):
                export_power_tree(Path(tmp), GRAPH, power_tree_override=circuit("buck", 5, 9),
                                  extended=extended)
                report = json.loads((Path(tmp) / "power_tree.json").read_bytes())
                self.assertEqual("supply_path" in report["domains"][0], extended)
                self.assertEqual("conditional_estimate" in report["converters"][0], extended)
                self.assertEqual("topology" in report["findings"][0], extended)
                self.assertEqual("topology" in report["domains"][0]["findings"][0], extended)


class FaultIsolation(unittest.TestCase):
    @staticmethod
    def group(*facts):
        from eemind.review import review
        eps = [[str(i), "J", "1"] for i in range(len(facts))]
        pins = []
        for e, fact in zip(eps, facts):
            pin = dict(board=e[0], ref="J", number="1")
            if fact:
                pin["declaration"] = dict(dict(status="declared", net="n"), **fact)
            pins.append(pin)
        return review(dict(pins=pins, groups=[eps], wires=[[eps[0], e] for e in eps[1:]]))[0]

    def codes(self, *facts):
        return {f["code"] for f in self.group(*facts)["findings"]}

    def test_voltage_limit_survives_protocol_error(self):
        tx = dict(protocol="UART", signal="TX", logic_mv=dict(vol_max=300, voh_min=4000, vout_max=5000))
        rx = dict(protocol="GPIO", signal="IN", logic_mv=dict(vil_max=700, vih_min=2000, vin_max=3600))
        for pair in [(tx, rx), (rx, tx)]:
            self.assertEqual(self.codes(*pair), {"LINK-01", "LVL-04"})
        self.assertNotIn("LVL-04", self.codes(tx, dict(rx, status="stale")))
        self.assertNotIn("LVL-04", self.codes(tx, rx, rx))
        rx["logic_mv"]["vin_max"] = 5100
        self.assertEqual(self.codes(tx, rx), {"LINK-01"})

    def test_protocol_fault_does_not_mask_subgroup(self):
        for protocol, roles, code in [
            ("GPIO", ["OUT", "OUT"], "GPIO-02"), ("UART", ["TX", "TX"], "UART-01"),
            ("POWER", ["SOURCE", "GND"], "PWR-01"), ("CAN", ["H", "L"], "CAN-01"),
            ("SPI", ["MISO", "MOSI"], "SPI-01"), ("I2C", ["SDA", "SCL"], "I2C-01")
        ]:
            facts = [dict(protocol=protocol, signal=s, drive="push_pull") for s in roles]
            other = dict(protocol="UART", signal="RX") if protocol == "GPIO" else dict(protocol="GPIO", signal="IN")
            self.assertTrue({"LINK-01", code} <= self.codes(other, *facts))

    def test_incomplete_pullups_only_prove_one_direction(self):
        a = dict(protocol="I2C", signal="SDA", pullup=dict(window_ohm=[2000, 5000], ohm=1800, rail="A"))
        for n in (1800, 2000, 4700, 6000, None):
            a["pullup"]["ohm"] = n
            result = self.codes(a, None)
            self.assertTrue({"I2C-08", "DATA-01"} <= result)
            self.assertEqual("I2C-10" in result, n == 1800)
            self.assertFalse({"I2C-09", "I2C-11"} & result)

    def test_shared_capacity_and_missing_load(self):
        src = dict(protocol="POWER", signal="SOURCE", max_current_ma=35)
        sink = dict(protocol="POWER", signal="SINK", load_ma=71)
        self.assertIn("PWR-08", self.codes(src, src, sink))
        self.assertNotIn("PWR-08", self.codes(src, src, sink, None))


class Traceability(unittest.TestCase):
    def test_blocked_path_has_valid_references(self):
        t = circuit("buck", 10, 5, 200)
        t["sources"][0]["max_current_ma"] = 50
        t["sources"].append(source("z", 15, 60))
        r = run_tree(t)
        ids = [f["id"] for f in r["findings"]]
        self.assertTrue(ids)
        self.assertEqual(ids, domain(r, "y")["upstream_finding_ids"])
        self.assertEqual([], domain(r, "z")["upstream_finding_ids"])
        self.assertEqual(ids, [f["id"] for f in run_tree(t)["findings"]])

    def test_short_is_not_missing_data(self):
        a = dict(protocol="POWER", signal="SOURCE", max_current_ma=15, range_v=[4, 6])
        b = dict(protocol="POWER", signal="SINK", load_ma=16, range_v=[3, 4])
        g = dict(protocol="POWER", signal="GND")
        codes = {f["code"] for f in FaultIsolation.group(a, b, g)["findings"]}
        self.assertEqual(codes, {"PWR-01", "PWR-05", "PWR-08"})

    def test_absolute_limit_and_conditional_threshold(self):
        a = dict(protocol="UART", signal="TX", logic_mv=dict(vol_max=500, voh_min=1500, vout_max=4500))
        b = dict(protocol="GPIO", signal="IN", logic_mv=dict(vil_max=300, vih_min=2400, vin_max=3300))
        r = FaultIsolation.group(a, b)
        self.assertEqual({f["code"]: f["level"] for f in r["findings"]},
                         {"LINK-01": "error", "LVL-04": "error", "LVL-02": "unknown", "LVL-03": "unknown"})

    def test_closed_schema_and_csv_links(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json
        from test_budget_bounds import GRAPH
        from eemind.powertree import export_power_tree
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            r = export_power_tree(path, GRAPH, power_tree_override=circuit("boost", 10, 4))
            fid = r["findings"][0]["id"]
            for ext in ("csv", "html"):
                self.assertIn(fid, (path / ("power_tree." + ext)).read_text(encoding="utf8"))
            legacy = json.loads((path / "power_tree.json").read_bytes())
            self.assertNotIn("id", legacy["findings"][0])
            self.assertNotIn("action", legacy["domains"][0]["findings"][0])


class PowerUnits(unittest.TestCase):
    def test_disagreeing_load_is_not_a_valid_budget(self):
        for power in (749.9999, 750, 750.0001):
            t = circuit("buck", 10, 5, 150)
            t["loads"][-1]["load_mw"] = power
            report = run_tree(t)
            if power == 750:
                self.assertEqual(report["overall_status"], "ok")
                self.assertEqual(domain(report, "y")["total_current_ma"], 150)
            else:
                self.assertEqual(report["overall_status"], "error")
                self.assertIn("PT-LOAD-CONFLICT", {f["code"] for f in report["findings"]})
                for net in ("x", "y"):
                    self.assertIsNone(domain(report, net)["total_current_ma"])

    def test_power_bound_without_selected_voltage(self):
        for power in (1999.9999, 2000, 2000.0001):
            sources = [source("x", 9), source("x", 12)]
            for s in sources:
                s.pop("max_current_ma")
                s["max_power_mw"] = 1000
            t = dict(sources=sources, loads=[dict(board="b", net="x", id="lamp", load_mw=power)])
            r = run_tree(t)
            self.assertEqual(r["overall_status"], "error" if power > 2000 else "unknown")
            self.assertIsNone(domain(r, "x")["total_current_ma"])
            sources[1].pop("max_power_mw")
            self.assertEqual(run_tree(t)["overall_status"], "unknown")
