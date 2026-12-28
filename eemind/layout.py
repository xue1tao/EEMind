"""Connector faces. The source grid always describes the mating face, top edge up."""
from math import isfinite

FIELDS = {"grid", "key_edge", "pitch_mm", "source", "footprint", "supplier_part"}
EDGES = {"top", "bottom", "left", "right"}


def validate_layout(layout, port):
    path = f"harness.layouts[{port}]"
    if not isinstance(layout, dict) or set(layout) - FIELDS:
        raise ValueError(f"{path} 必须是布局对象且不能包含未知字段")
    grid = layout.get("grid")
    if not isinstance(grid, list) or not 1 <= len(grid) <= 64:
        raise ValueError(f"{path}.grid 需要 1 至 64 行")
    numbers = set()
    for row in grid:
        if (not isinstance(row, list) or not 1 <= len(row) <= 64
                or len(row) != len(grid[0]) or len(grid) * len(row) > 512):
            raise ValueError(f"{path}.grid 需要等宽行，最多 64 列、512 个位置")
        for number in row:
            if number is None:
                continue
            if not isinstance(number, str) or not number.strip():
                raise ValueError(f"{path} 针号须为非空字符串，缺针位置请填 null")
            if number in numbers:
                raise ValueError(f"{path} 针号重复 {number!r}")
            numbers.add(number)
    if not numbers:
        raise ValueError(f"{path} 至少需要一个针号")
    if "key_edge" in layout:
        edge = layout["key_edge"]
        if not isinstance(edge, str) or edge not in EDGES:
            raise ValueError(f"{path}.key_edge 仅支持 top、bottom、left、right")
    if "pitch_mm" in layout:
        pitch = layout["pitch_mm"]
        sizes = [len(grid[0]), len(grid)]
        if (not isinstance(pitch, list) or len(pitch) != 2 or pitch == [None, None] or
                not all((n is None and size == 1) or
                        (type(n) in (int, float) and 0 < n <= 1000 and isfinite(n) and round(n, 6) == n)
                        for n, size in zip(pitch, sizes))):
            raise ValueError(f"{path}.pitch_mm 需要正数 [列距, 行距]，仅单列或单行对应的间距可留空")
    for field in ("source", "footprint", "supplier_part"):
        if field in layout:
            text = layout[field]
            if not isinstance(text, str) or not text.strip() or len(text) > 256:
                raise ValueError(f"{path}.{field} 需要 1 至 256 字符")
    return layout


def check_binding(layout, port, pins):
    if not pins:
        raise ValueError(f"布局引用了未知连接器 {port}")
    actual = {p["number"] for p in pins}
    supplied = {n for row in layout["grid"] for n in row if n is not None}
    if actual != supplied:
        raise ValueError(f"{port} 布局与网表不符，缺少 {sorted(actual - supplied)}，多出 {sorted(supplied - actual)}")
    for field in ("footprint", "supplier_part"):
        if field in layout and layout[field] != pins[0].get(field):
            raise ValueError(f"{port} 的 {field} 已变化或缺失，请重新核对连接器布局")


def face(layout, view):
    """Rear is seen after turning around a vertical axis, with top still up."""
    if view not in ("front", "rear"):
        raise ValueError("未知连接器视角")
    rear = view == "rear"
    grid = [row[::-1] if rear else row[:] for row in layout["grid"]]
    edge = layout.get("key_edge")
    if rear:
        edge = {"left": "right", "right": "left"}.get(edge, edge)
    positions = {}
    pitch = layout.get("pitch_mm")
    for y, row in enumerate(grid):
        for x, number in enumerate(row):
            if number is not None:
                pos = {"row": y + 1, "col": x + 1}
                if pitch:
                    pos.update(x_mm=round(x * (pitch[0] or 0), 6), y_mm=round(y * (pitch[1] or 0), 6))
                positions[number] = pos
    return {"grid": grid, "edge": edge, "positions": positions}
