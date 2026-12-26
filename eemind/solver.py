"""Constrained one-to-one repinning. Never edit a board or the input manifest."""
from .review import review
from .topology import build


def _label(ep):
    return "/".join(ep)


def _scope(config, pins, wires):
    if not isinstance(config, dict) or set(config) - {"left", "right", "locked"}:
        raise ValueError("Invalid constraints fields")

    def endpoint(ep):
        if (not isinstance(ep, list) or len(ep) != 3 or not all(isinstance(x, str) for x in ep)
                or tuple(ep) not in pins):
            raise ValueError(f"Invalid endpoint {ep}")
        return tuple(ep)

    def side(key):
        seq = config.get(key)
        if not isinstance(seq, list) or not 1 <= len(seq) <= 64:
            raise ValueError(f"Expected 1 to 64 endpoints in {key}")
        ends = [endpoint(ep) for ep in seq]
        if len(set(ends)) != len(ends) or len({ep[:2] for ep in ends}) != 1:
            raise ValueError(f"Select distinct pins on a single {key} connector")
        return ends

    left, right = side("left"), side("right")
    if len(left) != len(right) or left[0][0] == right[0][0]:
        raise ValueError("Expected equal pin counts on different boards")
    selected = set(left + right)
    old, fixed, locks = {}, [], {}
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
    locked = config.get("locked", [])
    if not isinstance(locked, list):
        raise ValueError("Expected locked list")
    for pair in locked:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Invalid locked pair")
        a, b = map(endpoint, pair)
        if a not in left or b not in right or a in locks or b in locks.values():
            raise ValueError(f"Duplicate or out-of-scope lock {pair}")
        locks[a] = b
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


def solve(spec, snapshots, config, *, max_nodes=20000, max_reviews=512):
    graph = build(spec, snapshots)
    pins = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    left, right, old, fixed, locks = _scope(config, pins, graph["wires"])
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

    choices = {}
    taken = set(locks.values())
    for a in left:
        pool = [locks[a]] if a in locks else [b for b in right if b not in taken]
        valid = [b for b in pool if _compatible(facts[a], facts[b])]
        if not valid:
            if a in locks:
                b = locks[a]
                msg = (f"锁定 {_label(a)} ({facts[a]['protocol']} {facts[a]['signal']}) 与 "
                       f"{_label(b)} ({facts[b]['protocol']} {facts[b]['signal']}) 不兼容")
            else:
                msg = f"{_label(a)} ({facts[a]['protocol']} {facts[a]['signal']}) 在未锁定端子中无兼容对端"
            return stop("unsatisfiable", msg, blocked_endpoint=list(a))
        choices[a] = sorted(valid, key=lambda b: (old.get(a) != b, b))

    best = None
    best_cost = len(left) + 1
    tied = exhausted = False
    rejected = {}
    pending = {}
    unknown_cost = len(left) + 1
    mapping = {}
    used = set()

    def search(cost):
        nonlocal best, best_cost, tied, exhausted, unknown_cost
        if exhausted or cost > best_cost:
            return
        if stats["nodes"] >= max_nodes:
            exhausted = True
            return
        stats["nodes"] += 1
        remaining = {a: [b for b in choices[a] if b not in used] for a in left if a not in mapping}
        # Every previous destination already unavailable implies one unavoidable change.
        bound = cost + sum(a in old and old[a] not in options for a, options in remaining.items())
        if bound > best_cost or (tied and bound == best_cost):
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
        issues = _problems(review(build(dict(spec, wires=wires), snapshots)))
        errors = [f for f in issues if f["level"] == "error"]
        if errors:
            for item in errors:
                rejected.setdefault(item["code"], item["reason"])
        elif issues:
            unknown_cost = min(unknown_cost, cost)
            for item in issues:
                pending.setdefault(item["code"], item["reason"])
        elif cost < best_cost:
            best, best_cost, tied = mapping.copy(), cost, False
        else:
            tied = True

    search(0)
    if exhausted:
        return stop("unknown", "达到搜索上限，未能证明最优性，请缩小范围或增加锁定")
    if pending and unknown_cost <= best_cost:
        return stop("unknown", "候选存在待确认项，不能确定唯一最优映射", issues=pending)
    if best is None:
        if rejected:
            return stop("unsatisfiable", "所有完整配对均存在电气冲突", issues=rejected)
        return stop("unsatisfiable", "兼容端子不足，无法一一配对",
                    candidates=[{"left": list(a), "right": [list(b) for b in choices[a]]} for a in left])
    if tied:
        return stop("unknown", "存在多个同成本最优配对，请锁定更多针脚以明确用途")
    rows = []
    for a in left:
        b = best[a]
        rows.append({"left": list(a), "previous": list(old[a]) if a in old else None, "right": list(b),
                     "locked": a in locks, "action": "add" if a not in old else "keep" if old[a] == b else "move",
                     "signals": [facts[ep]["protocol"] + " " + facts[ep]["signal"] for ep in (a, b)]})
    wires = fixed + [[row["left"], row["right"]] for row in rows]
    return dict(base, status="solved", changed=best_cost, added=len(left) - len(old), mapping=rows, wires=wires)
