from copy import deepcopy
from pathlib import Path
import unittest

from eemind.compare import compare
from eemind.contracts import read_json

EX = Path(__file__).resolve().parents[1] / "examples/phase2"


def read(name):
    return read_json(EX / (name + ".json"))


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.snap = read("boards")
        self.base = read("uart")

    def diff(self, target, **kw):
        return compare(self.base, self.snap, target, self.snap, **kw)

    def test_upgrade(self):
        new = read("upgrade")
        copy = deepcopy((self.base, new, self.snap))
        change = self.diff(new)
        self.assertEqual([change[k]["errors"] for k in ("baseline", "reuse", "target")], [0, 2, 2])
        self.assertEqual({x["code"] for x in change["delta"]["introduced"]}, {"UART-01", "UART-02"})
        self.assertEqual([b["key"] for b in change["boards"]], [["main"]])
        self.assertEqual(sum(p["kind"] == "added" for p in change["pins"]), 8)
        self.assertEqual(sum(p["kind"] == "modified" for p in change["pins"]), 4)
        self.assertEqual(len(change["wires"]["affected"]), 2)
        self.assertEqual(change["wires"]["added"], [])
        plan = change["plan"]
        self.assertEqual(plan["wires"], read("rewired")["wires"])
        self.assertEqual(plan["verified"]["status"], "no_conflict")
        self.assertEqual(plan["changed"], 2)
        self.assertEqual(copy, (self.base, new, self.snap))

    def test_already_fixed_is_not_current_conflict(self):
        r = self.diff(read("rewired"))
        self.assertEqual(r["reuse"]["errors"], 2)
        self.assertEqual(r["target"]["errors"], 0)
        self.assertEqual(r["plan"]["status"], "unchanged")
        self.assertEqual(len(r["wires"]["added"]), 2)
        self.assertEqual(len(r["wires"]["removed"]), 2)

    def test_removed_endpoint_prevents_partial_replay(self):
        new = deepcopy(self.base)
        new["wires"] = new["wires"][:3]
        new["boards"][0]["connectors"] = ["J2"]
        new["declarations"] = new["declarations"][4:]
        for a, b in new["wires"]:
            a[1] = "J2"
        r = self.diff(new)
        self.assertEqual(r["reuse"]["status"], "missing")
        self.assertEqual(len(r["reuse"]["missing"]), 4)
        self.assertNotIn("errors", r["reuse"])
        self.assertTrue(all(w["reuse_codes"] is None for w in r["wires"]["affected"]))

    def test_locks_override_automatic_proposal(self):
        plan = self.diff(read("upgrade"), constraints=read("uart-blocked"))["plan"]
        self.assertEqual(plan["status"], "unsatisfiable")
        self.assertNotIn("wires", plan)

    def test_unordered_input_no_spurious_changes(self):
        new = deepcopy(self.base)
        for name in ("boards", "wires", "declarations"):
            new[name].reverse()
        for w in new["wires"]:
            w.reverse()
        new["declarations"][0]["source"] = "reconfirmed"
        r = self.diff(new)
        for rows in (r["pins"], r["boards"], *r["wires"].values(), *r["delta"].values()):
            self.assertEqual(rows, [])

    def test_same_named_project_different_snapshot(self):
        snapshots = deepcopy(self.snap)
        p = snapshots["EEMind-Main"]["netlist"]["components"]["gge1"]["pinInfoMap"]["2"]
        p["net"] = "UART_TX_NEW"
        r = compare(self.base, self.snap, self.base, snapshots)
        self.assertEqual(len(r["pins"]), 1)
        self.assertEqual(r["reuse"]["status"], "unknown")
        self.assertEqual(r["plan"]["status"], "unknown")
        self.assertIn("DATA-02", r["wires"]["affected"][0]["reuse_codes"])

    def test_identity_does_not_depend_on_group_number(self):
        self.base = read("upgrade")
        new = deepcopy(self.base)
        new["boards"].append(dict(id="aaa", project="EEMind-Sensor"))
        diff = self.diff(new)["delta"]
        self.assertEqual(len(diff["persistent"]), 2)
        self.assertFalse(diff["introduced"] or diff["absent"])

    def test_device_address_without_pin_changes(self):
        self.base = read("i2c-addr-conflict")
        new = deepcopy(self.base)
        new["i2c_devices"][1]["address"] = 73
        r = self.diff(new)
        self.assertFalse(r["pins"])
        self.assertEqual(r["devices"][0]["fields"], ["address"])
        self.assertEqual(len(r["wires"]["affected"]), 2)
        self.assertEqual(r["delta"]["absent"][0]["code"], "I2C-03")

    def test_shared_rail_impacts_both_branches(self):
        self.base = read("power-budget")
        new = deepcopy(self.base)
        new["declarations"][3]["load_ma"] = 150
        r = self.diff(new)
        self.assertEqual(len(r["wires"]["affected"]), 2)
        self.assertTrue(any("network" in a["reasons"] for a in r["wires"]["affected"]))
        self.assertEqual(r["reuse"]["status"], "no_conflict")

    def test_empty_harness_is_not_clearance(self):
        new = dict(self.base, wires=[])
        r = self.diff(new)
        self.assertEqual(len(r["wires"]["removed"]), 4)
        self.assertEqual(r["target"]["status"], "unknown")
        self.assertEqual(r["plan"]["status"], "unknown")

    def test_non_object_constraints_rejected_while_none_keeps_default(self):
        for bad in ([], "null", 0, 1.5, True, False):
            with self.subTest(constraints=bad), self.assertRaisesRegex(ValueError, "JSON object"):
                self.diff(read("upgrade"), constraints=bad)
        self.assertEqual(self.diff(read("upgrade"), constraints=None)["plan"]["status"], "solved")
        self.assertEqual(self.diff(self.base, constraints=None)["plan"]["status"], "unchanged")
