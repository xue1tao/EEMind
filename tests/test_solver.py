from copy import deepcopy
from itertools import permutations
from pathlib import Path
import unittest

from eemind.contracts import read_json
from eemind.review import review
from eemind.solver import _shortage, solve
from eemind.topology import build
from tools.solver_benchmark import run as compare_orders


EX = Path(__file__).resolve().parents[1] / "examples/phase2"


def read(name):
    return read_json(EX / (name + ".json"))


def scope(spec):
    return dict(left=[w[0] for w in spec["wires"]], right=[w[1] for w in spec["wires"]])


class SolverTests(unittest.TestCase):
    def setUp(self):
        self.boards = read("boards")
        self.spec = read("upgrade")
        self.config = read("uart-pins")

    def run_case(self, **kw):
        return solve(self.spec, self.boards, self.config, **kw)

    def test_upgrade(self):
        before = deepcopy((self.spec, self.config, self.boards))
        result = self.run_case()
        self.assertEqual(result["wires"], read("rewired")["wires"])
        self.assertEqual((result["changed"], result["added"]), (2, 0))
        self.assertEqual([m["locked"] for m in result["mapping"]], [True, False, False, True])
        self.assertEqual({f["code"] for f in result["before"]}, {"UART-01", "UART-02"})
        self.assertEqual(before, (self.spec, self.config, self.boards))

    def test_exhaustive_minimum_and_ambiguity_oracle(self):
        report = compare_orders()
        self.assertEqual([r for r in report["cases"] if not r["ok"]], [])
        self.assertEqual(report["counts"], dict(solved=87, unsatisfiable=48, unknown=9, failed=0))

    def test_range_cannot_hide_failure_elsewhere(self):
        self.config = {k: v[1:3] for k, v in self.config.items() if k != "locked"}
        self.spec["declarations"][3]["range_v"] = [11, 12]
        result = self.run_case()
        self.assertEqual(result["status"], "unsatisfiable")
        self.assertIn("PWR-05", result["issues"])

    def test_partial_harness_preserves_compatible_destination(self):
        self.spec["wires"] = read("rewired")["wires"][:2]
        result = self.run_case()
        self.assertEqual(result["wires"], read("rewired")["wires"])
        self.assertEqual((result["added"], result["changed"]), (2, 0))

    def test_hall_deficiency_lists_competing_pins(self):
        self.spec["declarations"][1]["signal"] = "TX"
        self.spec["declarations"][1]["net"] = "UART_TX"
        board = self.boards["EEMind-Main-V2"]
        board["netlist"]["components"]["gge1"]["pinInfoMap"]["2"]["net"] = "UART_TX"
        result = self.run_case()
        self.assertEqual(result["status"], "unsatisfiable")
        self.assertEqual(result["candidates"][1]["right"], result["candidates"][2]["right"])
        self.assertEqual(result["stats"]["reviews"], 0)

        limited = self.run_case(max_nodes=1)
        self.assertEqual(limited["status"], "unsatisfiable")
        self.assertEqual(limited["stats"]["nodes"], 0)
        self.assertEqual(limited["shortage"], dict(left=self.config["left"][1:3],
                                                   right=self.config["right"][1:2], missing=1))

    def test_all_three_by_three_role_graphs_against_permutations(self):
        ends = [(str(i),) for i in range(3)]
        for mask in range(512):
            choices = {a: [b for j, b in enumerate(ends) if mask & (1 << (3*i + j))]
                       for i, a in enumerate(ends)}
            possible = any(all(b in choices[a] for a, b in zip(ends, order))
                           for order in permutations(ends))
            witness = _shortage(choices)
            self.assertEqual(witness is None, possible, mask)
            if witness:
                targets = {b for a in witness["left"] for b in choices[tuple(a)]}
                self.assertEqual(targets, set(map(tuple, witness["right"])))
                self.assertLess(len(targets), len(witness["left"]))

    def test_large_competing_group(self):
        ends = [(str(i),) for i in range(64)]
        result = _shortage({a: ends[:-1] for a in ends})
        self.assertEqual((len(result["left"]), len(result["right"])), (64, 63))

    def test_bad_lock_takes_priority_over_consequences(self):
        self.config = read("uart-blocked")
        self.config["left"].reverse()
        result = self.run_case()
        self.assertEqual(result["lock_conflicts"][0]["signals"], ["UART RX", "UART RX"])
        self.assertEqual(result["blocked_endpoint"], ["main", "J1", "2"])
        self.config["locked"].append(self.spec["wires"][2])
        result = self.run_case()
        self.assertEqual(len(result["lock_conflicts"]), 2)
        self.assertNotIn("wires", result)

    def test_locked_rx_pair_cannot_be_overridden(self):
        self.config = read("uart-blocked")
        result = self.run_case()
        self.assertEqual(result["status"], "unsatisfiable")
        self.assertNotIn("wires", result)
        self.assertIn("main/J1/2", result["reason"])
        self.assertIn("comm/J1/2", result["reason"])

    def test_from_empty(self):
        self.spec["wires"] = []
        result = self.run_case()
        self.assertEqual(result["added"], 4)
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["wires"], read("rewired")["wires"])

    def test_fixed_wires_preserved_and_orientation_irrelevant(self):
        self.config = {k: v[1:3] for k, v in self.config.items() if k != "locked"}
        self.spec["wires"][1].reverse()
        result = self.run_case()
        self.assertEqual(result["fixed_wires"], 2)
        self.assertEqual(result["wires"][:2], self.spec["wires"][::3])
        self.assertEqual(result["changed"], 2)

    def test_cannot_drop_out_of_scope_connection(self):
        self.config["left"].pop()
        self.config["right"].pop(2)
        with self.assertRaisesRegex(ValueError, "outside"):
            self.run_case()
        # Removing a conflicting lock must not allow dropping the existing wire.
        self.config["locked"] = []
        with self.assertRaisesRegex(ValueError, "wired outside"):
            self.run_case()

    def test_invalid_scope(self):
        for key, value in (("locks", []), ("locked", None), ("right", []),
                           ("left", [["main", "J1", 1]]), ("right", self.config["left"]),
                           ("locked", [self.config["locked"][0]] * 2)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                solve(self.spec, self.boards, dict(self.config, **{key: value}))

    def test_untrusted_declaration(self):
        self.spec["declarations"][2]["net"] = "OLD"
        result = self.run_case()
        self.assertEqual(result["status"], "unknown")
        self.assertNotIn("wires", result)

    def test_bound_is_inconclusive(self):
        for limits in (dict(max_nodes=2), dict(max_reviews=0)):
            self.assertEqual(self.run_case(**limits)["status"], "unknown")

    def test_whole_graph_is_rechecked(self):
        for name, code, status in (("i2c-addr-conflict", "I2C-03", "unsatisfiable"),
                                   ("i2c-addr-incomplete", "I2C-06", "unknown"),
                                   ("power-risk", "PWR-05", "unsatisfiable")):
            spec = read(name)
            result = solve(spec, self.boards, scope(spec))
            self.assertEqual(result["status"], status)
            self.assertIn(code, result["issues"])
            self.assertNotIn("wires", result)

    def test_all_pin_permutations(self):
        for name in ("uart", "i2c", "spi", "can"):
            original = read(name)
            cfg = scope(original)
            for perm in permutations(range(4)):
                with self.subTest(name=name, perm=perm):
                    spec = deepcopy(original)
                    for i, j in enumerate(perm):
                        spec["wires"][i][1] = cfg["right"][j]
                    result = solve(spec, self.boards, cfg)
                    self.assertEqual(result["wires"], original["wires"])
                    self.assertEqual(result["changed"], sum(i != j for i, j in enumerate(perm)))
                    graph = build(dict(spec, wires=result["wires"]), self.boards)
                    self.assertTrue(all(r["status"] == "no_conflict" for r in review(graph)))

    def make_repeated_ground(self):
        self.config = {k: v[:2] for k, v in self.config.items() if k != "locked"}
        self.spec["wires"] = self.spec["wires"][:2]
        for board in self.spec["boards"]:
            p = self.boards[board["project"]]["netlist"]["components"]["gge1"]["pinInfoMap"]
            p["2"]["net"] = "GND"
        for i in (1, 5):
            self.spec["declarations"][i].update(net="GND", protocol="POWER", signal="GND")

    def test_cost_prefers_existing_wires_over_lexical_order(self):
        self.make_repeated_ground()
        a, b = self.spec["wires"]
        a[1], b[1] = b[1], a[1]
        result = self.run_case()
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["wires"], self.spec["wires"])

    def test_tied_optima_need_lock(self):
        self.make_repeated_ground()
        self.spec["wires"] = []
        result = self.run_case()
        self.assertEqual(result["status"], "unknown")
        self.assertIn("多个", result["reason"])
        info = result["ambiguity"]
        self.assertEqual(info["endpoint"], self.config["left"][0])
        self.assertCountEqual(info["options"], self.config["right"])
        self.assertEqual((info["minimum_changes"], info["differing_pins"]), (0, 2))
        self.assertNotIn("mapping", result)
        self.assertNotIn("ambiguity", self.run_case(max_reviews=1))
        from eemind.solution import render_solution
        page = render_solution(result)
        self.assertIn("一处差异", page)
        self.assertNotIn("wiring.csv", page)
        for option in info["options"]:
            self.config["locked"] = [[info["endpoint"], option]]
            resolved = self.run_case()
            self.assertEqual(resolved["status"], "solved")
            self.assertNotIn("ambiguity", resolved)
            self.assertEqual(resolved["wires"][0][1], option)
        self.assertNotIn("wires", result)
        self.config["locked"] = [read("uart-pins")["locked"][0]]
        self.assertEqual(self.run_case()["status"], "solved")
