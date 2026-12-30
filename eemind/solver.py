"""Constrained one-to-one repinning. Never edit a board or the input manifest."""
from .contracts import check_replay, constraint_parts
from .harness import sync_harness
from .review import review
from .topology import build


def _label(ep):
    return "/".join(ep)


def validate_scope(config, pins, wires):
    left, right, locks = constraint_parts(config)
    for ep in left + right:
        if ep not in pins:
            raise ValueError(f"求解约束引用了未选中或不存在的端点 {_label(ep)}")
    selected = set(left + right)
    old, fixed = {}, []
    for wire in wires:
        a, b = map(tuple, wire)
        if a not in selected and b not in selected:
            fixed.append(wire)
            continue
        if b in left:
            a, b = b, a
        if a not in left or b not in right:
            raise ValueError("A selected pin is wired outside the requested scope: " + str(wire))
        old[a] = b
    return left, right, old, fixed, locks


def _compatible(f, g):
    """Necessary pair conditions only. The entire graph is reviewed afterwards."""
    proto, a, b = f["protocol"], f["signal"], g["signal"]
    if proto != g["protocol"]:
        return False
    if proto == "UART":
        return {a, b} in ({"TX", "RX"}, {"CTS", "RTS"})
    if proto == "POWER":
        return a == b == "GND" or {a, b} == {"SOURCE", "SINK"}
    if proto == "GPIO":
        return "BIDIR" in (a, b) or {a, b} == {"IN", "OUT"}
    return a == b


def _problems(rows):
    return [f for row in rows for f in row["findings"] if f["level"] != "info"]


def _shortage(choices):
    """Return a Hall witness when even a role-only matching is impossible."""
    owner = {}

    def augment(a, reached, targets):
        reached.add(a)
        for b in choices[a]:
            if b in targets:
                continue
            targets.add(b)
            if b not in owner or augment(owner[b], reached, targets):
                owner[b] = a
                return True
        return False

    for a in choices:
        reached, targets = set(), set()
        if not augment(a, reached, targets):
            # All visited right pins are taken by other visited left pins.
            return {"left": [list(ep) for ep in sorted(reached)],
                    "right": [list(ep) for ep in sorted(targets)],
                    "missing": len(reached) - len(targets)}
    return None


def solve(spec, snapshots, config, *, max_nodes=20000, max_reviews=512):
    check_replay(config, spec, snapshots)
    graph = build(spec, snapshots)
    pins = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    left, right, old, fixed, locks = validate_scope(config, pins, graph["wires"])
    stats = {"nodes": 0, "reviews": 0}
    base = {"constraints": config, "stats": stats, "fixed_wires": len(fixed),
            "before": _problems(review(graph))}

    def stop(status, reason, **detail):
        return dict(base, status=status, reason=reason, **detail)

    facts = {}
    for ep in left + right:
        fact = pins[ep].get("declaration")
        if not fact or fact["status"] != "declared":
            return stop("unknown", f"{_label(ep)} 缺少有效端子声明，请核实网名和信号角色")
        facts[ep] = fact

    conflicts = []
    for a, b in locks.items():
        if not _compatible(facts[a], facts[b]):
            conflicts.append({"left": list(a), "right": list(b),
                              "signals": [facts[p]["protocol"] + " " + facts[p]["signal"] for p in (a, b)]})
    if conflicts:
        reasons = [f"锁定 {_label(c['left'])} ({c['signals'][0]}) 与 "
                   f"{_label(c['right'])} ({c['signals'][1]}) 不兼容" for c in conflicts]
        return stop("unsatisfiable", "；".join(reasons), blocked_endpoint=conflicts[0]["left"],
                    lock_conflicts=conflicts)

    choices = {}
    taken = set(locks.values())
    for a in left:
        pool = [locks[a]] if a in locks else [b for b in right if b not in taken]
        valid = [b for b in pool if _compatible(facts[a], facts[b])]
        choices[a] = sorted(valid, key=lambda b: (old.get(a) != b, b))

    shortage = _shortage(choices)
    if shortage:
        group, targets = shortage["left"], shortage["right"]
        names = "、".join(map(_label, group))
        ends = "、".join(map(_label, targets)) or "无"
        reason = f"兼容端子不足。{len(group)} 个端点（{names}）只能使用 {len(targets)} 个对端（{ends}）"
        return stop("unsatisfiable", reason, shortage=shortage, blocked_endpoint=group[0],
                    candidates=[{"left": list(a), "right": [list(b) for b in choices[a]]} for a in left])

    best = None
    best_cost = len(left) + 1
    alternate = None
    exhausted = False
    rejected = {}
    pending = {}
    unknown_cost = len(left) + 1
    mapping = {}
    used = set()

    def search(cost):
        nonlocal best, best_cost, alternate, exhausted, unknown_cost
        if exhausted or cost > best_cost:
            return
        if stats["nodes"] >= max_nodes:
            exhausted = True
            return
        stats["nodes"] += 1
        remaining = {a: [b for b in choices[a] if b not in used] for a in left if a not in mapping}
        # Every previous destination already unavailable implies one unavoidable change.
        bound = cost + sum(a in old and old[a] not in options for a, options in remaining.items())
        if bound > best_cost or (alternate is not None and bound == best_cost):
            return
        if remaining:
            a = min(remaining, key=lambda ep: (len(remaining[ep]), ep))
            for b in remaining[a]:
                mapping[a] = b
                used.add(b)
                search(cost + int(a in old and old[a] != b))
                used.remove(b)
                del mapping[a]
                if exhausted:
                    break
            return
        if stats["reviews"] >= max_reviews:
            exhausted = True
            return
        stats["reviews"] += 1
        wires = fixed + [[list(a), list(mapping[a])] for a in left]
        issues = _problems(review(build(sync_harness(spec, wires, keep_specs=False), snapshots)))
        errors = [f for f in issues if f["level"] == "error"]
        if errors:
            for item in errors:
                rejected.setdefault(item["code"], item["reason"])
        elif issues:
            unknown_cost = min(unknown_cost, cost)
            for item in issues:
                pending.setdefault(item["code"], item["reason"])
        elif cost < best_cost:
            best, best_cost, alternate = mapping.copy(), cost, None
        else:
            alternate = mapping.copy()

    search(0)
    if exhausted:
        return stop("unknown", "达到搜索上限，未能证明最优性，请缩小范围或增加锁定")
    if pending and unknown_cost <= best_cost:
        return stop("unknown", "候选存在待确认项，不能确定唯一最优映射", issues=pending)
    if best is None:
        if rejected:
            return stop("unsatisfiable", "所有完整配对均存在审查冲突", issues=rejected)
        return stop("unsatisfiable", "兼容端子不足，无法一一配对",
                    candidates=[{"left": list(a), "right": [list(b) for b in choices[a]]} for a in left])
    if alternate is not None:
        # Provide one question for the user, never an unconfirmed wiring list.
        differences = [a for a in left if best[a] != alternate[a]]
        pivot = differences[0]
        options = [list(best[pivot]), list(alternate[pivot])]
        ambiguity = dict(endpoint=list(pivot), options=options, minimum_changes=best_cost,
                         differing_pins=len(differences))
        reason = (f"存在多个同成本最优配对，最少改动 {best_cost} 条旧线。"
                  f"请先核实 {_label(pivot)} 的用途，两个示例对端为 "
                  f"{_label(options[0])} 和 {_label(options[1])}。")
        return stop("unknown", reason, ambiguity=ambiguity)
    rows = []
    for a in left:
        b = best[a]
        rows.append({"left": list(a), "previous": list(old[a]) if a in old else None, "right": list(b),
                     "locked": a in locks, "action": "add" if a not in old else "keep" if old[a] == b else "move",
                     "signals": [facts[ep]["protocol"] + " " + facts[ep]["signal"] for ep in (a, b)]})
    wires = fixed + [[row["left"], row["right"]] for row in rows]
    return dict(base, status="solved", changed=best_cost, added=len(left) - len(old), mapping=rows, wires=wires)
