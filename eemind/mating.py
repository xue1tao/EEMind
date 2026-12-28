"""Compare explicitly declared face-to-face connectors. Never infer mates from a cable."""
from collections import defaultdict

EDGES = ("top", "right", "bottom", "left")
CONTACTS = {"pin": "插针", "socket": "插孔"}


def validate_mates(items, port_key):
    if not isinstance(items, list):
        raise ValueError("harness.mates 必须是数组")
    taken = set()
    for i, item in enumerate(items):
        path = f"harness.mates[{i}]"
        if not isinstance(item, dict) or set(item) - {"ports", "rotation_deg", "families", "contacts", "source"}:
            raise ValueError(f"{path} 直接对插记录无效或包含未知字段")
        ports = item.get("ports")
        if not isinstance(ports, list) or len(ports) != 2:
            raise ValueError(f"{path}.ports 需要两个连接器")
        a, b = map(port_key, ports)
        if a[0] == b[0] or taken.intersection(ports):
            raise ValueError(f"{path} 直接对插必须跨板，每个连接器仅能对插一次")
        taken.update(ports)
        angle = item.get("rotation_deg")
        if type(angle) is not int or angle not in (0, 90, 180, 270):
            raise ValueError(f"{path}.rotation_deg 需要 0、90、180 或 270")
        for field in ("families", "contacts"):
            values = item.get(field, [None, None])
            if not isinstance(values, list) or len(values) != 2:
                raise ValueError(f"{path}.{field} 需要两个值，未知填 null")
            for v in values:
                if v is None:
                    continue
                if not isinstance(v, str) or not v or v != v.strip() or len(v) > 80:
                    raise ValueError(f"{path}.{field} 需要 1 至 80 字符")
                if field == "contacts" and v not in CONTACTS:
                    raise ValueError(f"{path}.contacts 仅支持 pin 或 socket")
        if "source" in item:
            s = item["source"]
            if not isinstance(s, str) or not s.strip() or len(s) > 256:
                raise ValueError(f"{path}.source 需要 1 至 256 字符")
    return items


def align(layout, angle):
    """Look through A at B: mirror the B front horizontally, then rotate clockwise."""
    grid = [row[::-1] for row in layout["grid"]]
    edge = layout.get("key_edge")
    pitch = layout.get("pitch_mm", [None, None])
    if edge:
        edge = EDGES[(-EDGES.index(edge) + angle // 90) % 4]
    for _ in range(angle // 90):
        grid = [list(row) for row in zip(*grid[::-1])]
        pitch = pitch[::-1]
    return grid, pitch, edge


def _shape(grid):
    return len(grid), len(grid[0])


def _mask(grid):
    return [[n is not None for n in row] for row in grid]


def _pair(item, layouts, peers, members, groups):
    pa, pb = item["ports"]
    angle = item["rotation_deg"]
    endpoints = members[pa] + members[pb]
    issues, mapping, alternatives = [], [], []
    label = f"{pa} ↔ {pb}"

    def add(code, message, level="error"):
        issues.append(dict(level=level, code=code, reason=f"{label} · {message}"))

    families = item.get("families", [None, None])
    contacts = item.get("contacts", [None, None])
    if None in families:
        add("FIT-01", "缺少配接系列代号，请核对配套表", "unknown")
    elif families[0] != families[1]:
        add("FIT-01", f"配接系列不一致（{families[0]} / {families[1]}）")
    if None in contacts:
        add("FIT-02", "缺少插针或插孔声明", "unknown")
    elif contacts[0] == contacts[1]:
        add("FIT-02", "两端均为" + CONTACTS[contacts[0]])
    for port, other in ((pa, pb), (pb, pa)):
        for ep in members[port]:
            partner = peers.get(tuple(ep))
            if partner and "/".join(partner[:2]) != other:
                # Mark both ends so an external-first wire cannot look cleared.
                endpoints.append(partner)
                add("FIT-03", f"{port}/{ep[2]} 已接到其他连接器 {'/'.join(partner)}")
    a, b = layouts.get(pa), layouts.get(pb)
    if not a or not b:
        missing = "、".join(p for p in (pa, pb) if p not in layouts)
        add("FIT-04", f"{missing} 缺少已确认的插接面，请核对针位", "unknown")
    else:
        left = a["grid"]
        right, pitch, edge = align(b, angle)
        key = a.get("key_edge")
        if key and edge:
            if key != edge:
                names = dict(zip(EDGES, "上右下左"))
                add("FIT-05", f"对齐后键位不一致（{names[key]} / {names[edge]}）")
        else:
            add("FIT-05", "键位未完整标注，无法确认防反插", "unknown")
        h, w = _shape(left)
        rh, rw = _shape(right)
        if (h, w) != (rh, rw):
            add("FIT-06", f"对齐后行列不符（{h}×{w} / {rh}×{rw}）")
        else:
            first_pitch = a.get("pitch_mm", [None, None])
            for i, (name, count) in enumerate((("列距", w), ("行距", h))):
                if count == 1:
                    continue
                x, y = first_pitch[i], pitch[i]
                if x is None or y is None:
                    add("FIT-07", name + "未完整标注", "unknown")
                elif x != y:
                    add("FIT-07", f"{name}不符（{x} / {y} mm）")
            unlisted = []
            for r, row in enumerate(left):
                for c, n in enumerate(row):
                    m = right[r][c]
                    slot = f"R{r+1}C{c+1}"
                    if n is None or m is None:
                        if n != m:
                            add("FIT-08", f"{slot} 缺位不一致（{n or '空'} / {m or '空'}）")
                        continue
                    ep = [*pa.split("/", 1), n]
                    target = [*pb.split("/", 1), m]
                    actual = peers.get(tuple(ep))
                    mapping.append(dict(slot=slot, left=ep, expected=target, declared=actual))
                    if actual is None:
                        unlisted.append(slot)
                    elif actual != target and actual[:2] == target[:2]:
                        add("FIT-09", f"{slot} 针 {n} 应接 {m}，清单接到 {actual[2]}，请核对镜像与线序")
            if unlisted:
                add("FIT-10", "实际对位但未声明连接的格位 " + "、".join(unlisted), "unknown")
            # Other angles are hypothetical. A matching mask alone cannot prove insertion.
            if not (key and edge) and _mask(left) == _mask(right):
                for alt in (0, 90, 180, 270):
                    if alt == angle:
                        continue
                    grid, other_pitch, _ = align(b, alt)
                    if _mask(grid) != _mask(left) or grid == right:
                        continue
                    if any(size > 1 and x and y and x != y
                           for size, x, y in zip((w, h), first_pitch, other_pitch)):
                        continue
                    alternatives.append(alt)
                if alternatives:
                    angles = "、".join(f"{alt}°" for alt in alternatives)
                    add("FIT-11", f"{angles} 的针位轮廓也能对齐，但针序不同，请核实防误插结构", "unknown")
    status = ("error" if any(f["level"] == "error" for f in issues) else
              "unknown" if issues else "no_conflict")
    if not issues:
        add("FIT-00", f"已核对 {len(mapping)} 个对位及声明的配接条件", "info")
    issues.sort(key=lambda f: f["level"] != "error")
    return dict(kind="mating", ports=item["ports"], rotation_deg=angle,
                groups=sorted({groups[tuple(ep)] for ep in endpoints}), endpoints=endpoints,
                status=status, findings=issues, mapping=mapping, alternative_angles=alternatives)


def _lookalikes(mates, layouts):
    """Compare known direct ports on one board with the key normalized to the top."""
    same = defaultdict(list)
    for item in mates:
        for index, port in enumerate(item["ports"]):
            layout = layouts.get(port, {})
            family = item.get("families", [None, None])[index]
            contact = item.get("contacts", [None, None])[index]
            edge = layout.get("key_edge")
            if not (family and contact and edge):
                continue
            grid, pitch, _ = align(layout, EDGES.index(edge) * 90)
            h, w = _shape(grid)
            steps = tuple(p if size > 1 else 0 for p, size in zip(pitch, (w, h)))
            if None in steps:
                continue
            shape = tuple(map(tuple, _mask(grid)))
            same[(port.split("/", 1)[0], family, contact, shape, steps)].append(port)
    return {port: ports for ports in same.values() if len(ports) > 1 for port in ports}


def review_mates(graph):
    harness = graph.get("harness", {})
    if not harness.get("mates"):
        return []
    members = defaultdict(list)
    groups, peers = {}, {}
    for i, group in enumerate(graph["groups"], 1):
        for ep in group:
            members["/".join(ep[:2])].append(ep)
            groups[tuple(ep)] = i
    for a, b in graph["wires"]:
        peers[tuple(a)] = b
        peers[tuple(b)] = a
    layouts = harness.get("layouts", {})
    similar = _lookalikes(harness["mates"], layouts)
    rows = []
    for item in harness["mates"]:
        row = _pair(item, layouts, peers, members, groups)
        for port in item["ports"]:
            if port not in similar:
                continue
            if row["status"] == "no_conflict":
                row["status"] = "unknown"
                row["findings"].clear()
            others = [p for p in similar[port] if p != port]
            names = "、".join(others[:5]) + (" 等" if len(others) > 5 else "")
            row["findings"].append(dict(level="unknown", code="FIT-12",
                reason=f"{port} 与同板 {names} 的配接特征相同，请核查是否可能插错接口"))
        rows.append(row)
    return rows
