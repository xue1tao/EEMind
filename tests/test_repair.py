"""Unit tests for P8.6 engineering auto-repair, guards, invalidation, and rollback."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from eemind.contracts import read_json
from eemind.manufacturing import evaluate_manufacturing
from eemind.repair import RepairError, apply_repair, preview_repair, propose_repairs
from eemind.review import review
from eemind.testing import evaluate_test_plan
from eemind.topology import build
from eemind.workbench import Workbench

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/phase2"


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.boards = read_json(EX / "boards.json")
        self.upgrade = read_json(EX / "upgrade.json")

    def test_preview_apply_reimport_preserves_metadata_and_invalidates_old_test_pass(self):
        # Start from p7-e2e-harness (rich harness metadata + test_records pass), inject UART swap on W02/W03!
        p7_boards = read_json(EX / "p7-e2e-boards.json")
        spec = read_json(EX / "p7-e2e-harness.json")
        # Inject UART swap (main/J1/2 -> comm/J1/2, main/J1/3 -> comm/J1/3)
        spec["wires"][1] = [["main", "J1", "2"], ["comm", "J1", "2"]]
        spec["wires"][2] = [["main", "J1", "3"], ["comm", "J1", "3"]]
        spec["harness"]["wires"][1]["endpoints"] = [["main", "J1", "2"], ["comm", "J1", "2"]]
        spec["harness"]["wires"][2]["endpoints"] = [["main", "J1", "3"], ["comm", "J1", "3"]]
        # Attach a field_measured test record whose plan_id matches the broken state (or any historical pass!)
        orig_json = json.dumps(spec, sort_keys=True)

        prev = preview_repair(spec, p7_boards)
        self.assertEqual(prev["status"], "ready")
        self.assertTrue(prev["can_apply"])
        self.assertFalse(prev["introduces_new_risk"])
        self.assertGreaterEqual(len(prev["resolved_risks"]), 2)
        # Invalidated test records explicitly flagged in preview!
        self.assertTrue(any(x["type"] == "test_records" for x in prev["invalidated_records"]))
        # Preserved locks, manual declarations, views, selection, ampacity, routing, process!
        diff = prev["diff"]
        self.assertEqual(diff["locks_checked"], 2)
        self.assertEqual(diff["declarations"]["preserved_count"], len(spec["declarations"]))
        self.assertEqual(diff["wires"]["wire_specs_after"], diff["wires"]["wire_specs_before"])

        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "repaired"
            applied = apply_repair(spec, p7_boards, prev, confirmed=True, export_dir=out)
            # Original in-memory spec completely untouched!
            self.assertEqual(json.dumps(spec, sort_keys=True), orig_json)

            # Re-import from disk files!
            disk_spec = read_json(out / "repaired_system.json")
            disk_snaps = read_json(out / "boards.json")
            disk_graph = build(disk_spec, disk_snaps)
            disk_graph["review"] = review(disk_graph)
            self.assertTrue(all(r["status"] == "no_conflict" for r in disk_graph["review"]))
            # Engineering parameters preserved
            for key in ("views", "selection", "ampacity", "routing", "process"):
                self.assertIn(key, disk_spec["harness"])
            # Old test_records MUST be invalidated (stale=True, field_accepted=False, overall_status=incomplete)!
            tplan = evaluate_test_plan(disk_graph)
            self.assertTrue(tplan["stale"])
            self.assertFalse(tplan["field_accepted"])
            self.assertEqual(tplan["overall_status"], "incomplete")
            # Invalidated records explicitly flag test_records, ampacity overrides, and manual_lengths of rewired pins!
            inv_types = {x["type"] for x in applied["record"]["invalidated_records"]}
            self.assertIn("test_records", inv_types)
            self.assertIn("ampacity_wire_overrides", inv_types)
            self.assertIn("manual_lengths", inv_types)
            # Manufacturing gate truthfully blocks confirmed export until rewired wires' ampacity overrides are re-confirmed
            mfg = evaluate_manufacturing(disk_graph)
            self.assertEqual(mfg["release_status"], "blocked_incomplete")
            self.assertEqual(mfg["conflicts"], [])
            # Once rewired wires' ampacity loads are re-confirmed on the repaired copy, manufacturing gate passes!
            disk_spec["harness"]["ampacity"]["wires"]["W02"] = {"load_ma": 15, "voltage_v": 3.3, "path_mode": "one_way", "source": "改线后复核"}
            disk_spec["harness"]["ampacity"]["wires"]["W03"] = {"load_ma": 15, "voltage_v": 3.3, "path_mode": "one_way", "source": "改线后复核"}
            g_reconfirmed = build(disk_spec, disk_snaps)
            g_reconfirmed["review"] = review(g_reconfirmed)
            self.assertEqual(evaluate_manufacturing(g_reconfirmed)["release_status"], "confirmed")

    def test_cancel_stale_preview_and_duplicate_apply_guards(self):
        spec = deepcopy(self.upgrade)
        prev = preview_repair(spec, self.boards)
        self.assertTrue(prev["can_apply"])

        # 1. Cancel (confirmed=False)
        with self.assertRaises(RepairError) as ctx_c:
            apply_repair(spec, self.boards, prev, confirmed=False)
        self.assertEqual(ctx_c.exception.code, "cancelled")

        # 2. Stale preview (modify spec after generating preview!)
        modified = deepcopy(spec)
        modified["declarations"][0]["source"] = "修改后版本"
        with self.assertRaises(RepairError) as ctx_s:
            apply_repair(modified, self.boards, prev, confirmed=True)
        self.assertEqual(ctx_s.exception.code, "stale_preview")

        # 3. Duplicate apply
        applied_ids = set()
        apply_repair(spec, self.boards, prev, confirmed=True, applied_preview_ids=applied_ids)
        with self.assertRaises(RepairError) as ctx_d:
            apply_repair(spec, self.boards, prev, confirmed=True, applied_preview_ids=applied_ids)
        self.assertEqual(ctx_d.exception.code, "duplicate_apply")

    def test_lock_conflict_and_unsolvable_blocked(self):
        blocked_cfg = read_json(EX / "uart-blocked.json")
        prev = preview_repair(self.upgrade, self.boards, constraints=blocked_cfg)
        self.assertFalse(prev["can_apply"])
        self.assertEqual(prev["status"], "lock_conflict")
        with self.assertRaises(RepairError) as ctx:
            apply_repair(self.upgrade, self.boards, prev, confirmed=True)
        self.assertEqual(ctx.exception.code, "lock_conflict")

        # Pure power overload has no software auto-fix -> honest unsolvable
        pb = read_json(EX / "power-budget.json")
        bundle = propose_repairs(pb, self.boards)
        self.assertTrue(bundle["proposals"])
        self.assertTrue(all(not p["can_apply"] for p in bundle["proposals"]))
        self.assertTrue(all(p["status"] == "unsolvable" for p in bundle["proposals"]))

    def test_introduces_new_risk_blocked(self):
        # Craft a custom patch that fixes UART swap on W02/W03 BUT simultaneously shorts VCC to GND on W01/W04!
        bad_patch = deepcopy(self.upgrade)
        bad_patch["wires"][1] = [["main", "J1", "2"], ["comm", "J1", "3"]]
        bad_patch["wires"][2] = [["main", "J1", "3"], ["comm", "J1", "2"]]
        # Swap power & ground (introducing PWR-01!)
        bad_patch["wires"][0] = [["main", "J1", "1"], ["comm", "J1", "4"]]
        bad_patch["wires"][3] = [["main", "J1", "4"], ["comm", "J1", "1"]]
        prev = preview_repair(
            self.upgrade, self.boards,
            extra_locked=[],  # unlock power to isolate the new-risk gate!
            custom_candidate_spec=bad_patch,
        )
        self.assertTrue(prev["introduces_new_risk"])
        self.assertEqual(prev["status"], "blocked_new_risk")
        self.assertFalse(prev["can_apply"])
        self.assertTrue(any("PWR-01" in r for r in prev["new_risks"]))
        with self.assertRaises(RepairError) as ctx:
            apply_repair(self.upgrade, self.boards, prev, confirmed=True)
        self.assertEqual(ctx.exception.code, "blocked_new_risk")

    def test_atomic_rollback_on_export_failure(self):
        prev = preview_repair(self.upgrade, self.boards)
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "dest"
            def fail_after_staging(stage):
                raise OSError("Simulated disk write/verify failure")
            with self.assertRaisesRegex(OSError, "Simulated"):
                apply_repair(self.upgrade, self.boards, prev, confirmed=True,
                             export_dir=out, verify_hook=fail_after_staging)
            # Destination folder must have ZERO leaked partial files!
            self.assertEqual(list(out.iterdir()), [])

    def test_workbench_apply_and_undo_restores_previous_state(self):
        with TemporaryDirectory() as tmp:
            wb = Workbench(Path(tmp) / "config.json", Path(tmp))
            base = wb.review({"case": "upgrade", "source": "offline"})
            self.assertEqual(sum(r["status"] == "error" for r in base["graph"]["review"]), 2)

            prop = wb.repair({"id": base["id"], "action": "propose"})
            self.assertTrue(prop["proposals"][0]["can_apply"])

            prev = wb.repair({"id": base["id"], "action": "preview", "proposal_id": prop["proposals"][0]["id"]})
            pid = prev["preview"]["preview_id"]

            # Apply
            applied = wb.repair({"id": base["id"], "action": "apply", "preview_id": pid, "confirmed": True})
            self.assertEqual(sum(r["status"] == "error" for r in applied["graph"]["review"]), 0)
            self.assertTrue(applied["can_undo"])

            # Duplicate apply rejected
            with self.assertRaisesRegex(ValueError, "重复应用"):
                wb.repair({"id": base["id"], "action": "apply", "preview_id": pid, "confirmed": True})

            # Undo restores exact original conflicted state!
            undone = wb.repair({"id": applied["id"], "action": "undo"})
            self.assertTrue(undone["undone"])
            self.assertEqual(sum(r["status"] == "error" for r in undone["graph"]["review"]), 2)
            self.assertEqual(undone["graph"]["wires"], base["graph"]["wires"])

    def test_cli_repair_preview_cancel_apply_original_unchanged(self):
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env = {**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": tmp}
            orig_file = tmp_path / "upgrade_copy.json"
            orig_bytes = (EX / "upgrade.json").read_bytes()
            orig_file.write_bytes(orig_bytes)
            orig_sha = sha256(orig_bytes).hexdigest()

            # 1. Preview only
            p1 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "repair",
                 "--system", str(orig_file), "--snapshots", str(EX / "boards.json")],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)

            # 2. --apply without --confirm -> cancelled (exit 3)
            p2 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "repair",
                 "--system", str(orig_file), "--snapshots", str(EX / "boards.json"), "--apply"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p2.returncode, 3, p2.stdout + p2.stderr)

            # 3. --apply --confirm -> exports repaired copy cleanly
            p3 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "repair",
                 "--system", str(orig_file), "--snapshots", str(EX / "boards.json"), "--apply", "--confirm", "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p3.returncode, 0, p3.stdout + p3.stderr)
            # Original input file MUST remain byte-identical!
            self.assertEqual(sha256(orig_file.read_bytes()).hexdigest(), orig_sha)
            # Repaired copy can be re-imported with topology --strict exit 0!
            repaired_dir = next(d for d in tmp_path.glob("repair-*") if (d / "repaired_system.json").is_file())
            p4 = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "eemind", "topology",
                 "--system", str(repaired_dir / "repaired_system.json"),
                 "--snapshots", str(repaired_dir / "boards.json"), "--strict"],
                cwd=tmp, env=env, capture_output=True, encoding="utf8",
            )
            self.assertEqual(p4.returncode, 0, p4.stdout + p4.stderr)


if __name__ == "__main__":
    unittest.main()
