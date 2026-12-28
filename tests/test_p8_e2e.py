"""End-to-end offline tests covering P8.1–P8.6 and all four P8 example manifests."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from eemind.assistant import ask_assistant
from eemind.contracts import read_json
from eemind.datasheets import apply_datasheet_decisions, extract_datasheets
from eemind.diagnose import diagnose
from eemind.powertree import analyze_power_tree
from eemind.recognition import recognize_interfaces
from eemind.repair import RepairError, apply_repair, preview_repair
from eemind.review import review
from eemind.testing import evaluate_test_plan
from eemind.topology import build

ROOT = Path(__file__).resolve().parents[1]
P8 = ROOT / "examples/p8"


class P8EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(P8 / "p8-boards.json")

    def _run_cli(self, tmp, *args):
        env = {**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": str(tmp)}
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "eemind", *args],
            cwd=tmp, env=env, capture_output=True, encoding="utf8",
        )

    def test_case1_normal_all_strict_zero(self):
        with TemporaryDirectory() as tmp:
            sys_file = P8 / "p8-normal.json"
            for mode in ("topology", "recognize", "powertree", "diagnose"):
                with self.subTest(mode=mode):
                    p = self._run_cli(tmp, mode, "--system", str(sys_file), "--strict")
                    self.assertEqual(p.returncode, 0, f"{mode}: {p.stdout}\n{p.stderr}")
            # Verify offline assistant works with AI off
            pa = self._run_cli(tmp, "ask", "--system", str(sys_file), "--query", "总结电源树与接口识别状态")
            self.assertEqual(pa.returncode, 0, pa.stdout + pa.stderr)
            self.assertIn("offline_rule", pa.stdout)

    def test_case2_conflict_all_strict_two_and_partial_repair(self):
        with TemporaryDirectory() as tmp:
            sys_file = P8 / "p8-conflict.json"
            for mode in ("topology", "recognize", "datasheet", "powertree", "diagnose"):
                with self.subTest(mode=mode):
                    p = self._run_cli(tmp, mode, "--system", str(sys_file), "--strict")
                    self.assertEqual(p.returncode, 2, f"{mode}: {p.stdout}\n{p.stderr}")
            # Apply auto-repair for UART swap on isolated copy -> UART resolved, 5V overload & datasheet conflict REMAIN!
            pr = self._run_cli(tmp, "repair", "--system", str(sys_file), "--apply", "--confirm")
            self.assertEqual(pr.returncode, 0, pr.stdout + pr.stderr)
            rep_dir = next(Path(tmp).glob("repair-*"))
            pd = self._run_cli(tmp, "diagnose", "--system", str(rep_dir / "repaired_system.json"),
                               "--snapshots", str(rep_dir / "boards.json"), "--strict")
            self.assertEqual(pd.returncode, 2, pd.stdout + pd.stderr)
            diag_dir = sorted(Path(tmp).glob("diagnose-*"))[-1]
            diag_data = read_json(diag_dir / "diagnosis.json")
            cats = {d["category"] for d in diag_data["diagnoses"]}
            self.assertNotIn("uart_swap", cats)
            self.assertIn("power_overload", cats)
            self.assertIn("datasheet_conflict", cats)

    def test_case3_incomplete_all_strict_three(self):
        with TemporaryDirectory() as tmp:
            sys_file = P8 / "p8-incomplete.json"
            for mode in ("topology", "recognize", "datasheet", "powertree", "diagnose"):
                with self.subTest(mode=mode):
                    p = self._run_cli(tmp, mode, "--system", str(sys_file), "--strict")
                    self.assertEqual(p.returncode, 3, f"{mode}: {p.stdout}\n{p.stderr}")

    def test_unified_workbench_case_end_to_end_ai_off(self):
        """Walk one single offline multi-board case through P8.1 -> P8.6 with AI OFF:
        - P8.1: recognizes UART, CAN, SPI, I2C + flags UART wiring conflict
        - P8.2: accepts valid recommended operating candidate + rejects/blocks absolute maximum candidate
        - P8.3: computes 2-stage 5V->3.3V power tree (320 mA <= 500 mA), then parameter change triggers overload
        - P8.4: diagnoses UART swap + missing max_current_ma before datasheet completion
        - P8.5: AI OFF offline rule assistant answers read-only without network
        - P8.6: previews repair, cancels once (no mutation), applies confirmed repair, re-verifies 0 errors & stale test_records!
        """
        orig_spec = read_json(P8 / "p8-e2e-workbench.json")
        orig_json = json.dumps(orig_spec, sort_keys=True)
        g0 = build(orig_spec, self.boards)

        # P8.1 Recognition: all 4 protocols found, UART swap conflict flagged
        rec = recognize_interfaces(g0, self.boards)
        for proto in ("UART", "CAN", "SPI", "I2C"):
            self.assertGreaterEqual(rec["counts"]["by_protocol"][proto], 2)
        self.assertEqual(rec["overall_status"], "conflict")

        # P8.2 Datasheets: accept DS-001 (recommended 1.0A -> 1000mA), reject/block DS-002 (abs max 30V)
        ds = extract_datasheets(g0, self.boards, orig_spec["datasheets"])
        rec_c = next(c for c in ds["candidates"] if c["target_field"] == "max_current_ma" and c["status"] == "ready")
        abs_c = next(c for c in ds["candidates"] if c["status"] == "absolute_maximum_only")
        with self.assertRaisesRegex(ValueError, "绝对最大额定值"):
            apply_datasheet_decisions(orig_spec, self.boards, {abs_c["id"]: "accept"})
        spec1, g1, _, applied_ds = apply_datasheet_decisions(
            orig_spec, self.boards, {rec_c["id"]: "accept", abs_c["id"]: "reject"}
        )
        self.assertEqual(len(applied_ds), 1)
        self.assertEqual(applied_ds[0]["value"], 1000.0)

        # P8.3 Power Tree: initial 320 mA <= 500 mA (ok), parameter change (limit 310 mA) -> overload!
        pt_ok = analyze_power_tree(g1, spec1)
        self.assertEqual(pt_ok["overall_status"], "ok")
        spec_over = deepcopy(spec1)
        spec_over["power_tree"]["sources"][0]["max_current_ma"] = 310.0
        pt_over = analyze_power_tree(build(spec_over, self.boards), spec_over)
        self.assertEqual(pt_over["overall_status"], "error")
        self.assertEqual(pt_over["counts"]["overloads"], 1)

        # P8.4 Diagnosis on spec1: only UART swap remains!
        diag1 = diagnose(g1, spec1, self.boards)
        self.assertEqual(diag1["overall_status"], "fault")
        self.assertEqual([d["category"] for d in diag1["diagnoses"]], ["uart_swap"])

        # P8.5 AI OFF offline query
        reply = ask_assistant(g1, "为什么存在冲突？如何预览修复？", spec=spec1, snapshots=self.boards, enabled=False)
        self.assertEqual(reply["actual_adapter"], "offline_rule")
        self.assertFalse(reply["network_attempted"])
        self.assertTrue(reply["read_only_enforced"])

        # P8.6 Preview -> Cancel once -> Confirm & Apply -> Re-verify!
        prev = preview_repair(spec1, self.boards)
        self.assertTrue(prev["can_apply"])
        self.assertTrue(any(x["type"] == "test_records" for x in prev["invalidated_records"]))

        with self.assertRaises(RepairError) as cancel_ctx:
            apply_repair(spec1, self.boards, prev, confirmed=False)
        self.assertEqual(cancel_ctx.exception.code, "cancelled")

        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "final"
            res = apply_repair(spec1, self.boards, prev, confirmed=True, export_dir=out)
            rep_spec = read_json(out / "repaired_system.json")
            rep_snaps = read_json(out / "boards.json")
            rep_g = build(rep_spec, rep_snaps)
            rep_g["review"] = review(rep_g)
            self.assertEqual(sum(r["status"] != "no_conflict" for r in rep_g["review"]), 0)
            self.assertEqual(diagnose(rep_g, rep_spec, rep_snaps)["overall_status"], "healthy")
            # Old test record invalidated after design modification!
            tp = evaluate_test_plan(rep_g)
            self.assertTrue(tp["stale"])
            self.assertFalse(tp["field_accepted"])
            self.assertEqual(tp["overall_status"], "incomplete")

        # Original manifest never mutated!
        self.assertEqual(json.dumps(orig_spec, sort_keys=True), orig_json)


if __name__ == "__main__":
    unittest.main()
