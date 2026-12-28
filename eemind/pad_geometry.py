"""Recognize orthogonal connector grids from measured PCB or project-library pads.

Board pad centers already include placement and rotation. Normalize to the
component side only. No mating-face assumption is written into the manifest.
"""
from math import isfinite
from .layout import validate_layout

# 0.5 micrometres for rounding at an axis, not a manufacturing tolerance.
EPS_MM = 0.0005
REASONS = {
    "ambiguous_component": "多个 PCB 器件共用该位号，无法确定归属",
    "missing_geometry": "未取得板上或工程库焊盘",
    "invalid_geometry": "焊盘数据、板层或角度无效",
    "unbound": "封装或料号与原理图不一致",
    "pins": "焊盘与网表针号不一一对应",
    "rotation": "器件未按直角放置，请核对图纸",
    "overlap": "多个焊盘占用同一格",
    "irregular": "焊盘间距不规则或无法确定行列",
    "bounds": "针位矩阵超出支持范围",
}


def _number(n):
    return type(n) in (int, float) and abs(n) <= 1e8 and isfinite(n)


def clean_geometry(raw):
    """Keep only replayable geometry. Omit editor ids, paths and other device metadata."""
    bad = {"source": "unavailable", "reason": "invalid_geometry"}
    if not isinstance(raw, dict):
        return bad
    src = raw.get("source")
    if src == "unavailable":
        reason = raw.get("reason")
        if reason in ("ambiguous_component", "missing_geometry"):
            return {"source": src, "reason": reason}
        return bad
    if src not in ("pcb", "library"):
        return bad
    out = {"source": src}
    for field in ("footprint", "supplier_part"):
        value = raw.get(field)
        if value is not None:
            if not isinstance(value, str) or len(value) > 256:
                return bad
            if value.strip():
                out[field] = value
    if src == "pcb":
        if raw.get("side") not in ("top", "bottom") or not _number(raw.get("rotation_deg")):
            return bad
        out.update(side=raw["side"], rotation_deg=raw["rotation_deg"])
    pads = raw.get("pads")
    if not isinstance(pads, list) or not 1 <= len(pads) <= 512:
        return bad
    out["pads"] = []
    for p in pads:
        if (not isinstance(p, dict) or not isinstance(p.get("number"), str)
                or not p["number"].strip() or not _number(p.get("x_mil")) or not _number(p.get("y_mil"))):
            return bad
        out["pads"].append({k: p[k] for k in ("number", "x_mil", "y_mil")})
    return out


def _axis(values):
    # Cluster near-equal components, then require a regular lattice. An entirely
    # missing interior row can only be inferred if one basic step was observed.
    levels = []
    for v in sorted(values):
        if not levels or v - levels[-1] > EPS_MM:
            levels.append(v)
    if len(levels) == 1:
        return [0] * len(values), None
    step = min(b-a for a, b in zip(levels, levels[1:]))
    if step < 0.01 or step > 1000:
        raise ValueError("irregular")
    indices = [round((v-levels[0])/step) for v in values]
    if max(indices) > 63:
        raise ValueError("bounds")
    pitch = round((levels[-1]-levels[0])/max(indices), 6)
    if any(abs(v-levels[0]-i*pitch) > EPS_MM for i, v in zip(indices, values)):
        raise ValueError("irregular")
    return indices, pitch


def recognize(raw, pins):
    data = clean_geometry(raw)
    source = data["source"]
    result = {k: v for k, v in data.items() if k != "pads"}

    def reject(reason):
        return dict(result, status="manual", reason=reason, message=REASONS[reason])

    if source == "unavailable":
        return reject(data["reason"])
    pads = data["pads"]
    result["pad_count"] = len(pads)
    result["pads"] = pads
    numbers = {p["number"] for p in pads}
    if len(numbers) != len(pads) or len(pads) != len(pins) or numbers != {p["number"] for p in pins}:
        return reject("pins")
    for field in ("footprint", "supplier_part"):
        if data.get(field) and pins[0].get(field) and data[field] != pins[0][field]:
            return reject("unbound")
    if source == "pcb" and abs(data["rotation_deg"]-90*round(data["rotation_deg"]/90)) > 1e-6:
        return reject("rotation")
    bottom = data.get("side") == "bottom"
    try:
        cols, dx = _axis([p["x_mil"] * (-0.0254 if bottom else 0.0254) for p in pads])
        rows, dy = _axis([-p["y_mil"] * 0.0254 for p in pads])
    except ValueError as exc:
        return reject(str(exc))
    width, height = max(cols)+1, max(rows)+1
    if width*height > 512:
        return reject("bounds")
    grid = [[None]*width for _ in range(height)]
    for x, y, p in zip(cols, rows, pads):
        if grid[y][x] is not None:
            return reject("overlap")
        grid[y][x] = p["number"]
    # A diagonal or staggered line can project onto two regular axes. Require
    # a pair of actual neighbours along each claimed direction.
    occupied = set(zip(cols, rows))
    if (len(pads) < 2 or
            (dx and not any((x+1, y) in occupied for x, y in occupied)) or
            (dy and not any((x, y+1) in occupied for x, y in occupied))):
        return reject("irregular")
    label = "工程库封装" if source == "library" else ("PCB 底层 · 已左右镜像" if bottom else "PCB 顶层")
    layout = {"grid": grid, "pitch_mm": [dx, dy], "source": label + " · 焊盘中心"}
    for field in ("footprint", "supplier_part"):
        if pins[0].get(field):
            layout[field] = pins[0][field]
    try:
        validate_layout(layout, "candidate")
    except ValueError:
        return reject("invalid_geometry")
    return dict(result, status="candidate", layout=layout, rows=height, cols=width,
                gaps=width*height-len(pads))


def recognize_board(snapshot, pins, board_id):
    if "geometry" not in snapshot:
        return {}
    records = snapshot["geometry"]
    if not isinstance(records, dict):
        raise ValueError("geometry 必须是以位号为键的焊盘对象")
    groups = {}
    for p in pins:
        if p["board"] == board_id and p["ref"] in records:
            groups.setdefault(p["ref"], []).append(p)
    return {board_id + "/" + ref: recognize(records[ref], group) for ref, group in groups.items()}
