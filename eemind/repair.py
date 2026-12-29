"""P8.6 safe engineering auto-repair on isolated copies with preview, diff, guards, and rollback.

Executes proposal -> preview -> diff -> user confirmation -> atomic apply -> re-verify -> undo
exclusively on isolated copies, never modifying original files or EDA projects.

Preserves locks, manual declarations, pin layouts, wire specs, and unaffected engineering
parameters. Explicitly flags and invalidates stale test/measurement records after any design
modification so modified designs can never inherit prior field-pass verdicts.

Guards against cancellation, stale previews, lock conflicts, unsolvable problems, new-risk
introduction, duplicate application, and partial-write failures (atomic staging + rollback).
"""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .compare import power_locks
from .datasheets import apply_datasheet_decisions
from .diagnose import diagnose
from .harness import sync_harness, wire_key
from .manufacturing import evaluate_manufacturing
from .powertree import analyze_power_tree
from .prepare import compact_snapshots
from .report import write_report
from .review import review as run_review
from .routing import analyze_routing
from .solution import _json
from .solver import solve
from .testing import evaluate_test_plan
from .topology import build

PROPOSAL_STATUS_LABELS = {
    "ready": "可应用（预演复查无新增风险）",
    "blocked_new_risk": "已拦截（预演引入新风险，禁止应用）",
    "lock_conflict": "锁定冲突（无法在不破坏锁定前提下修复）",
    "unsolvable": "无安全自动解（需人工调整硬件或锁定）",
}


class RepairError(ValueError):
    """Structured error carrying a machine-readable guard code."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def project_fingerprint(spec, snapshots):
    """Stable SHA-256 fingerprint of a manifest + snapshots pair (for stale-preview detection)."""
    body = json.dumps({"spec": spec, "snapshots": snapshots}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(body.encode("utf8")).hexdigest()


def _preserve_wire_order(old_wires, solved_wires, mapping):
    """Keep unaffected wires in their original wire numbers and replace repinned wires in place."""
    if not old_wires or not mapping:
        return solved_wires
    by_left = {tuple(row["left"]): [list(row["left"]), list(row["right"])] for row in mapping}
    used = set()
    ordered = []
    for w in old_wires:
        ta, tb = tuple(w[0]), tuple(w[1])
        if ta in by_left and ta not in used:
            ordered.append(by_left[ta])
            used.add(ta)
        elif tb in by_left and tb not in used:
            # Preserve original endpoint orientation (main -> comm) when matching the right endpoint.
            nw = by_left[tb]
            ordered.append([nw[1], nw[0]])
            used.add(tb)
        else:
            ordered.append([list(w[0]), list(w[1])])
    for row in mapping:
        tl = tuple(row["left"])
        if tl not in used:
            ordered.append([list(row["left"]), list(row["right"])])
            used.add(tl)
    if len(ordered) == len(solved_wires) and {wire_key(w) for w in ordered} == {wire_key(w) for w in solved_wires}:
        return ordered
    return solved_wires


def _connector_pairs(graph):
    """Group cross-board wires into connector pairs (left_port, right_port)."""
    pairs = defaultdict(list)
    for w in graph.get("wires", []):
        pa = (w[0][0], w[0][1])
        pb = (w[1][0], w[1][1])
        if pa <= pb:
            pairs[(pa, pb)].append([list(w[0]), list(w[1])])
        else:
            pairs[(pb, pa)].append([list(w[1]), list(w[0])])
    return pairs


def _error_signatures(graph, spec):
    """Extract normalized set of error signatures for before/after new-risk comparison."""
    sigs = set()
    fresh_rev = run_review(graph)
    for row in fresh_rev:
        for f in row["findings"]:
            if f["level"] == "error":
                if row.get("kind") == "mating":
                    target = tuple(sorted(row.get("ports") or []))
                elif row.get("kind") == "i2c_bus":
                    target = tuple(sorted(row.get("devices") or []))
                else:
                    target = tuple(sorted("/".join(e) for e in row.get("endpoints") or []))
                sigs.add(("review", f["code"], target))
    pt = analyze_power_tree(graph, spec)
    for f in pt["findings"]:
        if f["level"] == "error":
            sigs.add(("powertree", f["code"], f.get("domain") or ""))
    # Also check routing/ampacity if configured
    harness = graph.get("harness") or {}
    if harness.get("routing") and graph.get("wires"):
        rt = analyze_routing(graph)
        for w in rt["wires"]:
            if w["status"] == "manual_short":
                sigs.add(("routing", "manual_short", w["wire_id"]))
        for w in rt["linked_ampacity"]["wires"]:
            if w["status"] == "over_limit":
                sigs.add(("ampacity", "over_limit", w["wire_id"]))
    return sigs


def _format_sig(sig):
    src, code, target = sig
    t = ", ".join(target) if isinstance(target, tuple) else str(target)
    return f"[{src}:{code}] {t}"


def _build_diff(old_spec, new_spec, old_graph, new_graph, locked_pairs):
    """Produce a transparent, itemized diff and verify preservation of unaffected parameters."""
    old_wires = old_spec.get("wires", [])
    new_wires = new_spec.get("wires", [])
    old_wk = {wire_key(w): w for w in old_wires}
    new_wk = {wire_key(w): w for w in new_wires}

    wires_kept = [w for w in new_wires if wire_key(w) in old_wk]
    wires_removed = [w for w in old_wires if wire_key(w) not in new_wk]
    wires_added = [w for w in new_wires if wire_key(w) not in old_wk]

    old_decls = {tuple(d["endpoint"]): d for d in old_spec.get("declarations", [])}
    new_decls = {tuple(d["endpoint"]): d for d in new_spec.get("declarations", [])}
    decls_added = [d for k, d in new_decls.items() if k not in old_decls]
    decls_modified = [
        {"endpoint": list(k), "before": old_decls[k], "after": new_decls[k]}
        for k in old_decls.keys() & new_decls.keys() if old_decls[k] != new_decls[k]
    ]
    decls_preserved_count = sum(1 for k in old_decls if k in new_decls and old_decls[k] == new_decls[k])

    old_i2c = {(d.get("board", d["sda"][0]), d["id"]): d for d in old_spec.get("i2c_devices", [])}
    new_i2c = {(d.get("board", d["sda"][0]), d["id"]): d for d in new_spec.get("i2c_devices", [])}
    i2c_changes = [
        {"device": f"{k[0]}/{k[1]}", "before_addr": old_i2c[k].get("address"), "after_addr": new_i2c[k].get("address")}
        for k in sorted(old_i2c.keys() & new_i2c.keys()) if old_i2c[k] != new_i2c[k]
    ]

    old_h = old_spec.get("harness") or {}
    new_h = new_spec.get("harness") or {}
    preserved_sections = {}
    for sec in ("views", "layouts", "mates", "selection", "ampacity", "routing", "process"):
        if sec in old_h:
            preserved_sections[sec] = (old_h.get(sec) == new_h.get(sec))
    for top in ("power_tree", "datasheets"):
        if top in old_spec:
            preserved_sections[top] = (old_spec.get(top) == new_spec.get(top))

    # Check wire specs preserved (color/gauge/note)
    old_specs = {wire_key(w["endpoints"]): w for w in old_h.get("wires", [])}
    new_specs = {wire_key(w["endpoints"]): w for w in new_h.get("wires", [])}

    # Check lock preservation
    lock_violations = []
    for lp in locked_pairs or []:
        lk = wire_key(lp)
        if lk not in new_wk:
            lock_violations.append(f"锁定配对 {'/'.join(lp[0])} ↔ {'/'.join(lp[1])} 被改动或删除")

    # Detect invalidated historical records!
    invalidated = []
    design_changed = (old_spec != new_spec)
    old_tr = old_h.get("test_records")
    if design_changed and old_tr:
        invalidated.append({
            "type": "test_records",
            "severity": "critical",
            "detail": (
                f"既有测试记录（来源: {old_tr.get('data_origin', '未知')}, plan_id: {str(old_tr.get('plan_id') or '未绑定')[:16]}）"
                "已随设计变更自动失效，禁止沿用旧实测通过结论，须重新生成空白模板并完成复测。"
            ),
        })
    # Check ampacity wire overrides dropped or return_wire unresolved after rewire
    old_amp_w = (old_h.get("ampacity") or {}).get("wires") or {}
    new_amp_w = (new_h.get("ampacity") or {}).get("wires") or {}
    if old_amp_w and len(new_amp_w) < len(old_amp_w):
        dropped_n = len(old_amp_w) - len(new_amp_w)
        invalidated.append({
            "type": "ampacity_wire_overrides",
            "severity": "warning",
            "detail": f"改线导致 {dropped_n} 根已改接导线的旧载流参数绑定失效（未受影响的 {len(new_amp_w)} 根已保留），投产前须重新核对改接导线的载流与压降。",
        })
    for wid, entry in new_amp_w.items():
        if entry.get("return_wire") == "UNRESOLVED":
            invalidated.append({
                "type": "ampacity_return_wire",
                "severity": "warning",
                "detail": f"载流配置中 {wid} 的回流线索引在改线后变为 UNRESOLVED，请重新指定回流线号。",
            })
    # Check manual_lengths dropped if an endpoint pair changed
    old_ml = (old_h.get("routing") or {}).get("manual_lengths") or {}
    new_ml = (new_h.get("routing") or {}).get("manual_lengths") or {}
    if old_ml and len(new_ml) < len(old_ml):
        invalidated.append({
            "type": "manual_lengths",
            "severity": "warning",
            "detail": f"原人工确认线长共 {len(old_ml)} 项，改线后保留未变端点对 {len(new_ml)} 项，已改接导线的人工确认长度需重新核实。",
        })

    return {
        "design_changed": design_changed,
        "wires": {
            "before_count": len(old_wires),
            "after_count": len(new_wires),
            "kept": len(wires_kept),
            "removed": [["/".join(a), "/".join(b)] for a, b in wires_removed],
            "added": [["/".join(a), "/".join(b)] for a, b in wires_added],
            "wire_specs_before": len(old_specs),
            "wire_specs_after": len(new_specs),
        },
        "declarations": {
            "before_count": len(old_decls),
            "after_count": len(new_decls),
            "preserved_count": decls_preserved_count,
            "added_count": len(decls_added),
            "modified_count": len(decls_modified),
            "added": decls_added,
            "modified": decls_modified,
        },
        "i2c_devices": i2c_changes,
        "preserved_sections": preserved_sections,
        "locks_checked": len(locked_pairs or []),
        "lock_violations": lock_violations,
        "invalidated_records": invalidated,
    }


def _invalidate_test_records_in_copy(candidate_spec, base_fp):
    """Ensure ANY design modification explicitly invalidates prior test_records."""
    harness = candidate_spec.get("harness")
    if isinstance(harness, dict) and isinstance(harness.get("test_records"), dict):
        tr = deepcopy(harness["test_records"])
        tr["plan_id"] = f"invalidated-by-p8.6-repair-{base_fp[:12]}"
        prev_note = tr.get("note") or ""
        marker = "[已随 P8.6 设计变更失效，须重新复测]"
        if marker not in prev_note:
            tr["note"] = (prev_note + " " + marker).strip()[:120]
        harness["test_records"] = tr


def propose_repairs(
    spec,
    snapshots,
    *,
    constraints=None,
    extra_locked=None,
    datasheet_decisions=None,
):
    """Generate safe, structured repair proposals for the current manifest without modifying spec."""
    graph = build(spec, snapshots)
    graph["review"] = run_review(graph)
    base_fp = project_fingerprint(spec, snapshots)
    diag = diagnose(graph, spec, snapshots)
    base_power_locks = power_locks(graph)
    proposals = []
    pid = 0

    def next_id():
        nonlocal pid
        pid += 1
        return f"REP-{pid:03d}"

    # 1. Rewire proposals via deterministic solver (either explicit constraints or auto-detected conflicted pairs)
    if constraints is not None:
        res = solve(spec, snapshots, constraints)
        locked = [list(p) for p in constraints.get("locked", [])]
        if res["status"] == "solved":
            ordered_wires = _preserve_wire_order(spec.get("wires", []), res["wires"], res["mapping"])
            cand = sync_harness(spec, ordered_wires, res["mapping"])
            proposals.append({
                "id": next_id(),
                "kind": "rewire_pins",
                "title": f"按指定约束自动改线（改动 {res['changed']} 根，保留 {len(locked)} 对锁定）",
                "status": "ready",
                "status_label": PROPOSAL_STATUS_LABELS["ready"],
                "can_apply": True,
                "reason": "求解器在锁定约束内找到唯一最少改线方案并通过整图复验。",
                "locked_pairs": locked,
                "candidate_spec": cand,
                "solver_summary": {"status": res["status"], "changed": res["changed"], "added": res["added"]},
            })
        else:
            is_lock = "锁定" in (res.get("reason") or "")
            st = "lock_conflict" if is_lock else "unsolvable"
            proposals.append({
                "id": next_id(),
                "kind": "rewire_pins",
                "title": "按指定约束自动改线（不可行）",
                "status": st,
                "status_label": PROPOSAL_STATUS_LABELS[st],
                "can_apply": False,
                "reason": res.get("reason") or "当前锁定约束下无可行解",
                "issues": res.get("issues") or {},
                "locked_pairs": locked,
                "candidate_spec": None,
                "solver_summary": {"status": res["status"]},
            })
    else:
        # Auto-discover connector pairs that participate in wire-level review errors
        errored_eps = set()
        for row in graph["review"]:
            if row["status"] == "error" and row.get("kind") not in ("mating", "i2c_bus"):
                for ep in row.get("endpoints") or []:
                    errored_eps.add(tuple(ep))

        pairs = _connector_pairs(graph)
        extra_lock_keys = {wire_key(p) for p in (extra_locked or [])}
        pow_lock_keys = {wire_key(p) for p in base_power_locks}

        for (pa, pb), pwires in sorted(pairs.items()):
            if not any(tuple(a) in errored_eps or tuple(b) in errored_eps for a, b in pwires):
                continue
            left = [a for a, _ in pwires]
            right = [b for _, b in pwires]
            locked = [w for w in pwires if wire_key(w) in pow_lock_keys or wire_key(w) in extra_lock_keys]
            cfg = {"left": left, "right": right, "locked": locked}
            try:
                res = solve(spec, snapshots, cfg)
            except ValueError as exc:
                proposals.append({
                    "id": next_id(),
                    "kind": "rewire_pins",
                    "title": f"连接器对 {pa[0]}/{pa[1]} ↔ {pb[0]}/{pb[1]} 自动换线",
                    "status": "unsolvable",
                    "status_label": PROPOSAL_STATUS_LABELS["unsolvable"],
                    "can_apply": False,
                    "reason": str(exc),
                    "locked_pairs": locked,
                    "candidate_spec": None,
                })
                continue
            if res["status"] == "solved":
                ordered_wires = _preserve_wire_order(spec.get("wires", []), res["wires"], res["mapping"])
                cand = sync_harness(spec, ordered_wires, res["mapping"])
                proposals.append({
                    "id": next_id(),
                    "kind": "rewire_pins",
                    "title": f"修正 {pa[0]}/{pa[1]} ↔ {pb[0]}/{pb[1]} 线序（改动 {res['changed']} 根，锁定 {len(locked)} 对）",
                    "status": "ready",
                    "status_label": PROPOSAL_STATUS_LABELS["ready"],
                    "can_apply": True,
                    "reason": f"保留全部 {len(locked)} 对锁定配对、人工声明及线材属性，交换冲突信号针脚。",
                    "locked_pairs": locked,
                    "candidate_spec": cand,
                    "solver_summary": {"status": res["status"], "changed": res["changed"], "added": res["added"]},
                })
            else:
                is_lock = "锁定" in (res.get("reason") or "")
                st = "lock_conflict" if is_lock else "unsolvable"
                proposals.append({
                    "id": next_id(),
                    "kind": "rewire_pins",
                    "title": f"连接器对 {pa[0]}/{pa[1]} ↔ {pb[0]}/{pb[1]} 自动换线（受阻）",
                    "status": st,
                    "status_label": PROPOSAL_STATUS_LABELS[st],
                    "can_apply": False,
                    "reason": res.get("reason") or "当前锁定约束下无安全改线解",
                    "issues": res.get("issues") or {},
                    "locked_pairs": locked,
                    "candidate_spec": None,
                    "solver_summary": {"status": res["status"]},
                })

    # 2. I2C duplicate address reassignment proposal
    for row in graph["review"]:
        if row.get("kind") != "i2c_bus":
            continue
        if not any(f["code"] == "I2C-03" for f in row["findings"]):
            continue
        devices = list(spec.get("i2c_devices") or [])
        used_addrs = {d.get("address") for d in devices if isinstance(d.get("address"), int)}
        # Find duplicate pair
        by_addr = defaultdict(list)
        for i, d in enumerate(devices):
            if isinstance(d.get("address"), int):
                by_addr[d["address"]].append(i)
        for addr, idxs in sorted(by_addr.items()):
            if len(idxs) < 2:
                continue
            target_idx = idxs[1]
            cand_addr = next((a for a in (addr + 1, addr ^ 1, *range(0x08, 0x78))
                              if 0x08 <= a <= 0x77 and a not in used_addrs), None)
            if cand_addr is None:
                proposals.append({
                    "id": next_id(),
                    "kind": "reassign_i2c_address",
                    "title": f"I²C 地址 0x{addr:02X} 冲突无可用备用地址",
                    "status": "unsolvable",
                    "status_label": PROPOSAL_STATUS_LABELS["unsolvable"],
                    "can_apply": False,
                    "reason": "总线上无可用 7 位非保留备用地址，请拆分总线或增加 I²C 复用器。",
                    "locked_pairs": base_power_locks,
                    "candidate_spec": None,
                })
                continue
            cand = deepcopy(spec)
            dev = cand["i2c_devices"][target_idx]
            old_hex, new_hex = f"0x{addr:02X}", f"0x{cand_addr:02X}"
            dev["address"] = cand_addr
            dev["source"] = dev["source"] + f"（P8.6 建议改址 {old_hex}→{new_hex}，须同步核对硬件 ADDR 引脚）"
            proposals.append({
                "id": next_id(),
                "kind": "reassign_i2c_address",
                "title": f"将 I²C 设备 {dev['id']} 地址由 {old_hex} 调整为 {new_hex}",
                "status": "ready",
                "status_label": PROPOSAL_STATUS_LABELS["ready"],
                "can_apply": True,
                "reason": f"解除 {old_hex} 地址冲突，不修改任何线束或人工端子声明（实际硬件须同步改动 ADDR 引脚）。",
                "locked_pairs": base_power_locks,
                "candidate_spec": cand,
            })

    # 3. Direct-mating mirror layout proposal (FIT-09)
    for row in graph["review"]:
        if row.get("kind") != "mating":
            continue
        if not any(f["code"] == "FIT-09" for f in row["findings"]):
            continue
        ports = row.get("ports") or []
        layouts = (spec.get("harness") or {}).get("layouts") or {}
        if len(ports) == 2 and ports[1] in layouts:
            cand = deepcopy(spec)
            ly = cand["harness"]["layouts"][ports[1]]
            ly["grid"] = [r[::-1] for r in ly["grid"]]
            proposals.append({
                "id": next_id(),
                "kind": "mirror_mating_layout",
                "title": f"左右镜像修正对插端口 {ports[1]} 针位图纸方向",
                "status": "ready",
                "status_label": PROPOSAL_STATUS_LABELS["ready"],
                "can_apply": True,
                "reason": f"解除 {ports[0]} ↔ {ports[1]} 镜像错位（FIT-09），保留键位与所有电气声明；仅用于修正图纸观察方向写反。",
                "locked_pairs": base_power_locks,
                "candidate_spec": cand,
            })

    # 4. Datasheet accepted-candidates补全 proposal (only when explicitly accepted by user!)
    if datasheet_decisions:
        try:
            cand, _, ds_rep, applied = apply_datasheet_decisions(
                spec, snapshots, datasheet_decisions, overwrite_existing=False
            )
            if applied:
                proposals.append({
                    "id": next_id(),
                    "kind": "apply_datasheet_candidates",
                    "title": f"应用已核实并接受的 {len(applied)} 项器件资料属性补全",
                    "status": "ready",
                    "status_label": PROPOSAL_STATUS_LABELS["ready"],
                    "can_apply": True,
                    "reason": "仅补全缺失字段，保留全部既有人工声明；所有写入携带资料版本、页码与表项溯源。",
                    "locked_pairs": base_power_locks,
                    "candidate_spec": cand,
                })
        except ValueError as exc:
            proposals.append({
                "id": next_id(),
                "kind": "apply_datasheet_candidates",
                "title": "器件资料属性补全（已拦截）",
                "status": "unsolvable",
                "status_label": PROPOSAL_STATUS_LABELS["unsolvable"],
                "can_apply": False,
                "reason": str(exc),
                "locked_pairs": base_power_locks,
                "candidate_spec": None,
            })

    # 5. Honest non-auto-fixable hardware issues (overload / cycle / backfeed)
    for d in diag["diagnoses"]:
        if d["repair_hint"] == "manual_hardware" and d["priority"] in ("P0", "P1"):
            proposals.append({
                "id": next_id(),
                "kind": "manual_hardware_required",
                "title": f"{d['title']}（无软件自动改线解）",
                "status": "unsolvable",
                "status_label": PROPOSAL_STATUS_LABELS["unsolvable"],
                "can_apply": False,
                "reason": f"{d['id']} 涉及硬件供电能力/反供/环路或资料矛盾，软件禁止篡改器件额定值冒充修复，请按诊断建议修改硬件设计。",
                "locked_pairs": base_power_locks,
                "candidate_spec": None,
            })

    # Strip internal candidate_spec from public list summary while keeping deterministic IDs
    public = [{k: v for k, v in p.items() if k != "candidate_spec"} for p in proposals]
    return {
        "schema": "p8.6-proposals-v1",
        "base_fingerprint": base_fp,
        "diagnosis_before": diag["counts"],
        "proposals": public,
        "_internal": proposals,
    }


def preview_repair(
    spec,
    snapshots,
    *,
    proposal_id=None,
    constraints=None,
    extra_locked=None,
    datasheet_decisions=None,
    custom_candidate_spec=None,
    custom_title=None,
):
    """Build a complete read-only repair preview with diff, before/after checks, and new-risk guard."""
    base_graph = build(spec, snapshots)
    base_graph["review"] = run_review(base_graph)
    base_fp = project_fingerprint(spec, snapshots)
    before_sigs = _error_signatures(base_graph, spec)
    before_diag = diagnose(base_graph, spec, snapshots)

    if custom_candidate_spec is not None:
        locked = [list(p) for p in (extra_locked if extra_locked is not None else power_locks(base_graph))]
        chosen = {
            "id": proposal_id or "REP-CUSTOM",
            "kind": "custom_patch",
            "title": custom_title or "自定义副本修复预览",
            "status": "ready",
            "status_label": PROPOSAL_STATUS_LABELS["ready"],
            "can_apply": True,
            "reason": "预演自定义副本补丁并校验锁定、复查与新风险门禁。",
            "locked_pairs": locked,
            "candidate_spec": deepcopy(custom_candidate_spec),
        }
    else:
        bundle = propose_repairs(
            spec, snapshots, constraints=constraints,
            extra_locked=extra_locked, datasheet_decisions=datasheet_decisions,
        )
        internal = bundle["_internal"]
        if not internal:
            raise RepairError("no_proposals", "当前工程无需自动修复，或未生成可用修复提案")
        if proposal_id is None:
            chosen = next((p for p in internal if p["can_apply"]), internal[0])
        else:
            chosen = next((p for p in internal if p["id"] == proposal_id), None)
            if chosen is None:
                raise RepairError("unknown_proposal", f"未知修复提案 {proposal_id}")

    if not chosen["can_apply"] or chosen["candidate_spec"] is None:
        return {
            "schema": "p8.6-preview-v1",
            "preview_id": sha256(f"{base_fp}:{chosen['id']}:blocked".encode()).hexdigest()[:16],
            "proposal_id": chosen["id"],
            "kind": chosen["kind"],
            "title": chosen["title"],
            "base_fingerprint": base_fp,
            "status": chosen["status"],
            "status_label": chosen["status_label"],
            "can_apply": False,
            "reason": chosen["reason"],
            "introduces_new_risk": False,
            "new_risks": [],
            "resolved_risks": [],
            "remaining_risks": sorted(_format_sig(s) for s in before_sigs),
            "before_summary": before_diag["counts"],
            "after_summary": before_diag["counts"],
            "diff": None,
            "invalidated_records": [],
            "_candidate_spec": None,
            "_locked_pairs": chosen.get("locked_pairs") or [],
        }

    cand_spec = deepcopy(chosen["candidate_spec"])
    if cand_spec != spec:
        _invalidate_test_records_in_copy(cand_spec, base_fp)

    # Validate & re-verify candidate copy completely!
    cand_graph = build(cand_spec, snapshots)
    cand_graph["review"] = run_review(cand_graph)
    after_sigs = _error_signatures(cand_graph, cand_spec)
    after_diag = diagnose(cand_graph, cand_spec, snapshots)

    diff = _build_diff(spec, cand_spec, base_graph, cand_graph, chosen.get("locked_pairs") or [])
    new_risks = sorted(_format_sig(s) for s in (after_sigs - before_sigs))
    resolved_risks = sorted(_format_sig(s) for s in (before_sigs - after_sigs))
    remaining_risks = sorted(_format_sig(s) for s in (after_sigs & before_sigs))

    # Re-check manufacturing & testplan readiness on the repaired copy (if applicable)
    mfg_after = None
    test_after = None
    if cand_graph.get("wires"):
        mfg_after = {
            "release_status": evaluate_manufacturing(cand_graph)["release_status"],
            "confirmed_ready": evaluate_manufacturing(cand_graph)["confirmed_ready"],
        }
        tr_eval = evaluate_test_plan(cand_graph)
        test_after = {
            "overall_status": tr_eval["overall_status"],
            "stale": tr_eval["stale"],
            "field_accepted": tr_eval["field_accepted"],
            "data_origin": tr_eval["data_origin"],
        }

    # Gate checks: lock violations or new risks block apply!
    if diff["lock_violations"]:
        status = "lock_conflict"
        can_apply = False
        reason = "；".join(diff["lock_violations"])
    elif new_risks:
        status = "blocked_new_risk"
        can_apply = False
        reason = f"预演检测到引入 {len(new_risks)} 项新风险，已拦截自动应用：" + "；".join(new_risks)
    else:
        status = "ready"
        can_apply = True
        reason = chosen["reason"]

    cand_fp = project_fingerprint(cand_spec, snapshots)
    preview_id = sha256(f"{base_fp}:{chosen['id']}:{cand_fp}".encode()).hexdigest()[:16]

    return {
        "schema": "p8.6-preview-v1",
        "preview_id": preview_id,
        "proposal_id": chosen["id"],
        "kind": chosen["kind"],
        "title": chosen["title"],
        "base_fingerprint": base_fp,
        "candidate_fingerprint": cand_fp,
        "status": status,
        "status_label": PROPOSAL_STATUS_LABELS[status],
        "can_apply": can_apply,
        "reason": reason,
        "introduces_new_risk": bool(new_risks),
        "new_risks": new_risks,
        "resolved_risks": resolved_risks,
        "remaining_risks": remaining_risks,
        "before_summary": before_diag["counts"],
        "after_summary": after_diag["counts"],
        "manufacturing_after": mfg_after,
        "testplan_after": test_after,
        "diff": diff,
        "invalidated_records": diff["invalidated_records"],
        "_candidate_spec": cand_spec,
        "_locked_pairs": chosen.get("locked_pairs") or [],
    }


def apply_repair(
    spec,
    snapshots,
    preview,
    *,
    confirmed=False,
    applied_preview_ids=None,
    export_dir=None,
    verify_hook=None,
):
    """Apply a verified repair preview to an isolated copy with strict guards and atomic export.

    Never mutates `spec` or `snapshots` in place.
    Guards:
      - confirmed=False -> raises RepairError('cancelled')
      - preview_id in applied_preview_ids -> raises RepairError('duplicate_apply')
      - current fingerprint != preview['base_fingerprint'] -> raises RepairError('stale_preview')
      - lock_conflict / blocked_new_risk / unsolvable -> raises RepairError(preview['status'])
      - export or read-back failure -> cleans up staging atomically and leaves export_dir untouched!
    """
    if confirmed is not True:
        raise RepairError("cancelled", "用户未确认或已取消应用，原工程与当前会话均未改动")

    pid = preview.get("preview_id")
    if applied_preview_ids is not None and pid in applied_preview_ids:
        raise RepairError("duplicate_apply", f"预览 {pid} 已应用过，禁止重复应用")

    current_fp = project_fingerprint(spec, snapshots)
    if current_fp != preview.get("base_fingerprint"):
        raise RepairError("stale_preview", "工程在生成预览后已发生变化，当前预览已过期，请重新生成预览")

    if not preview.get("can_apply") or preview.get("_candidate_spec") is None:
        raise RepairError(preview.get("status") or "unsolvable", preview.get("reason") or "该方案不允许应用")

    # Second-line lock verification before applying
    cand_spec = deepcopy(preview["_candidate_spec"])
    if project_fingerprint(cand_spec, snapshots) != preview.get("candidate_fingerprint"):
        raise RepairError("stale_preview", "候选副本已变化，请重新生成预览")
    new_wk = {wire_key(w) for w in cand_spec.get("wires", [])}
    for lp in preview.get("_locked_pairs") or []:
        if wire_key(lp) not in new_wk:
            raise RepairError("lock_conflict", f"锁定校验失败：{'/'.join(lp[0])} ↔ {'/'.join(lp[1])} 未保留")

    # Full replay & re-verification on compact copy
    cand_graph = build(cand_spec, snapshots)
    cand_graph["review"] = run_review(cand_graph)
    compact = compact_snapshots(cand_graph, snapshots)
    reimported = build(cand_spec, compact)
    reimported["review"] = run_review(reimported)
    if (reimported["pins"] != cand_graph["pins"]
            or reimported["wires"] != cand_graph["wires"]
            or reimported["review"] != cand_graph["review"]):
        raise RepairError("reimport_mismatch", "修复副本重导入复验与预演结果不一致，已中止应用")

    after_diag = diagnose(reimported, cand_spec, compact)
    public_preview = {k: v for k, v in preview.items() if not k.startswith("_")}
    applied_record = {
        "schema": "p8.6-applied-v1",
        "preview_id": pid,
        "proposal_id": preview["proposal_id"],
        "title": preview["title"],
        "base_fingerprint": preview["base_fingerprint"],
        "repaired_fingerprint": project_fingerprint(cand_spec, compact),
        "original_untouched": True,
        "diff": preview["diff"],
        "invalidated_records": preview["invalidated_records"],
        "resolved_risks": preview["resolved_risks"],
        "remaining_risks": preview["remaining_risks"],
        "after_diagnosis": after_diag["counts"],
        "manufacturing_after": preview.get("manufacturing_after"),
        "testplan_after": preview.get("testplan_after"),
    }

    if export_dir is not None:
        export_repaired_copy(Path(export_dir), cand_spec, compact, reimported, applied_record,
                             verify_hook=verify_hook)

    if applied_preview_ids is not None:
        applied_preview_ids.add(pid)

    return {
        "repaired_spec": cand_spec,
        "repaired_snapshots": compact,
        "repaired_graph": reimported,
        "record": applied_record,
        "preview": public_preview,
    }


def render_repair_html(record):
    diff = record["diff"]
    inv_html = ""
    if record["invalidated_records"]:
        inv_html = (
            '<div class="banner warn"><strong>失效记录显式提示（禁止沿用旧通过结论）</strong><ul>'
            + "".join(f"<li>[{escape(x['type'])}] {escape(x['detail'])}</li>"
                      for x in record["invalidated_records"])
            + "</ul></div>"
        )
    rem_w = "".join(f"<li>移除：<code>{escape(a)} ↔ {escape(b)}</code></li>" for a, b in diff["wires"]["removed"])
    add_w = "".join(f"<li>新增：<code>{escape(a)} ↔ {escape(b)}</code></li>" for a, b in diff["wires"]["added"])
    wire_ul = f"<ul>{rem_w}{add_w}</ul>" if (rem_w or add_w) else "<p>跨板导线未变更。</p>"
    pres_li = "".join(
        f"<li><code>{escape(k)}</code>：{'完整保留' if ok else '已按修复方案更新'}</li>"
        for k, ok in diff["preserved_sections"].items()
    ) or "<li>无附加工程段</li>"
    res_li = "".join(f"<li>{escape(x)}</li>" for x in record["resolved_risks"]) or "<li>—</li>"
    left_li = "".join(f"<li>{escape(x)}</li>" for x in record["remaining_risks"]) or "<li>0 项残留错误</li>"
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EEMind P8.6 · 工程自动修复与复验报告</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6fa;color:#14283e;font:13.5px/1.6 'Segoe UI','Microsoft YaHei',sans-serif}}
main{{max-width:1100px;margin:auto;padding:24px 3% 40px}}
header{{background:#142d46;color:#fff;padding:18px 24px;border-radius:12px}}
h1{{margin:4px 0 0;font-size:21px}}h2{{font-size:15.5px;color:#142d46;margin:16px 0 6px}}
.banner{{margin:12px 0;padding:12px 16px;border-radius:10px;border:1px solid #cbd5e1}}
.banner.ok{{background:#e6f7f2;border-color:#99e0cd;color:#065f46}}
.banner.warn{{background:#fff7e6;border-color:#f3d28e;color:#8a4f07}}
.card{{background:#fff;border:1px solid #d5e0ec;border-radius:10px;padding:14px 18px;margin-bottom:12px}}
code{{font-family:Consolas,monospace;background:#f1f5f9;padding:1px 5px;border-radius:4px}}
</style>
<main>
<header><small>EEMind P8.6 / SAFE AUTO-REPAIR &amp; RE-VERIFICATION</small><h1>{escape(record['title'])}</h1></header>
<div class="banner ok"><strong>已在独立副本完成应用与重导入复验（原文件未改动）</strong>
  <div>预览号: <code>{escape(record['preview_id'])}</code> · 保留锁定 {diff['locks_checked']} 对 · 保留人工声明 {diff['declarations']['preserved_count']} 条 · 线材记录 {diff['wires']['wire_specs_before']} → {diff['wires']['wire_specs_after']}</div>
</div>
{inv_html}
<div class="card"><h2>1. 导线与参数差异清单</h2>{wire_ul}
<h2>2. 工程段保留核对</h2><ul>{pres_li}</ul>
<h2>3. 复查对比（修复前 → 修复后）</h2>
<div>已消除错误：</div><ul>{res_li}</ul>
<div>剩余未消除错误：</div><ul>{left_li}</ul>
</div>
</main></html>"""


def export_repaired_copy(folder, cand_spec, compact_snaps, reimported_graph, record, *, verify_hook=None):
    """Atomically stage, read-back verify, and move repaired copy files into folder (rollback on any failure)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp)
        _json(stage / "repaired_system.json", cand_spec)
        _json(stage / "boards.json", compact_snaps)
        write_report(_json(stage / "topology.json", reimported_graph))
        _json(stage / "repair_diff.json", record)
        html = render_repair_html(record)
        hpath = stage / "repair_report.html"
        hpath.write_text(html, encoding="utf8")
        if hpath.read_text(encoding="utf8") != html:
            raise OSError("Repair report HTML readback verification failed")

        # Independent round-trip re-import verification from staged disk files!
        disk_spec = json.loads((stage / "repaired_system.json").read_text(encoding="utf8"))
        disk_snaps = json.loads((stage / "boards.json").read_text(encoding="utf8"))
        disk_graph = build(disk_spec, disk_snaps)
        disk_graph["review"] = run_review(disk_graph)
        if disk_graph["wires"] != reimported_graph["wires"] or disk_graph["review"] != reimported_graph["review"]:
            raise OSError("Staged repaired copy failed round-trip re-import verification")

        if verify_hook is not None:
            verify_hook(stage)

        files = list(stage.iterdir())
        if any((folder / f.name).exists() for f in files):
            raise FileExistsError("目标目录已存在修复产物，请使用新目录")
        for f in files:
            f.rename(folder / f.name)
    return folder
