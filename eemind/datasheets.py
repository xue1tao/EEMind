"""P8.2 traceable datasheet & electrical attribute extraction with accept/reject review.

Extracts voltage, current, and pin capability candidates from traceable structured
excerpts (built-in redistributable reference excerpts or user-supplied manifests/files).
Strictly distinguishes recommended operating conditions from absolute maximum ratings,
verifies unit conversions, detects same-series package mismatches, missing pages/tables,
and contradictory values, and supports per-item accept/reject without auto-mutating
existing manifests.
"""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
from html import escape
from hashlib import sha256
import json
from math import isfinite
import re

from .datasheet_library import BUILTIN_DATASHEETS, LIBRARY_VERSION
from .netlist import require_text
from .review import review
from .solution import write_csv
from .topology import build

RATING_CLASSES = {"recommended_operating", "absolute_maximum"}

CANDIDATE_STATUS_LABELS = {
    "ready": "可接受候选（推荐工作条件）",
    "absolute_maximum_only": "绝对最大额定值（禁止写入工作范围）",
    "package_mismatch": "封装不匹配（禁止写入）",
    "component_mismatch": "器件绑定不符（禁止写入）",
    "pin_mismatch": "引脚号不匹配（禁止写入）",
    "contradiction": "参数矛盾（禁止自动采用）",
    "missing_data": "缺页或缺关键表项（待补充）",
    "invalid_unit": "单位或数值无效（禁止写入）",
    "precision_limit": "保留原精度（无法写入整数声明）",
}

DECISION_LABELS = {
    "pending": "待人工逐项确认",
    "accepted": "已接受（可写入副本）",
    "rejected": "已拒绝（原工程保持不变）",
    "blocked": "已拦截（错误/高风险候选禁止写入）",
}

# Unit conversion factors to canonical base unit:
# voltage -> V (and mV), current -> mA, power -> mW, resistance -> ohm
_UNIT_MAP = {
    "V": ("voltage", 1.0, "V"), "mV": ("voltage", 1e-3, "V"),
    "uV": ("voltage", 1e-6, "V"), "kV": ("voltage", 1e3, "V"),
    "A": ("current", 1e3, "mA"), "mA": ("current", 1.0, "mA"),
    "uA": ("current", 1e-3, "mA"),
    "W": ("power", 1e3, "mW"), "mW": ("power", 1.0, "mW"),
    "uW": ("power", 1e-3, "mW"),
    "Ω": ("resistance", 1.0, "ohm"), "mΩ": ("resistance", 1e-3, "ohm"),
    "kΩ": ("resistance", 1e3, "ohm"), "MΩ": ("resistance", 1e6, "ohm"),
}


_FIELD_EXPECTED_DIM = {
    "range_v": "voltage",
    "voh_min_mv": "voltage",
    "vol_max_mv": "voltage",
    "vih_min_mv": "voltage",
    "vil_max_mv": "voltage",
    "vin_max_mv": "voltage",
    "max_current_ma": "current",
    "load_ma": "current",
    "pin_max_current_ma": "current",
    "pullup_ohm": "resistance",
    "power_mw": "power",
}

_DATASHEET_ENTRY_FIELDS = {
    "doc_id", "part_number", "series", "manufacturer", "package", "expected_package",
    "doc_version", "endpoint", "board", "ref", "pin", "expected_pin",
    "protocol", "signal", "missing_pages", "parameters", "pins", "raw_lines",
}


def _finite_num(value):
    return type(value) is not bool and (type(value) is int or (type(value) is float and isfinite(value)))


def normalize_unit_value(value, unit, target_field=None):
    """Convert raw numeric value + unit into canonical engineering unit with audit string.

    Returns dict(ok, dimension, normalized_value, normalized_unit, conversion_note, error).
    """
    if not _finite_num(value):
        return {"ok": False, "error": f"非有限数值 {value!r}"}
    if not isinstance(unit, str) or not unit.strip():
        return {"ok": False, "error": "缺少单位"}
    raw_u = unit.strip()
    # SI prefixes are case-sensitive. Normalize the symbol, never the prefix.
    key = raw_u.replace("μ", "u").replace("µ", "u").replace("Ω", "Ω")
    key = re.sub(r"(?i:ohm)$", "Ω", key)
    if re.fullmatch(r"[muKk]?[vVaAwW]", key):
        key = key[:-1] + key[-1].upper()
    if key.startswith("K"):
        key = "k" + key[1:]
    info = _UNIT_MAP.get(key)

    if not info:
        return {"ok": False, "error": f"未知或不受支持的单位 {raw_u!r}"}

    dim, factor, base_unit = info
    if target_field and target_field in _FIELD_EXPECTED_DIM:
        exp_dim = _FIELD_EXPECTED_DIM[target_field]
        if dim != exp_dim:
            return {"ok": False, "error": f"字段 {target_field} 需要 {exp_dim} 单位，收到 {raw_u!r} ({dim})"}

    logic = target_field and target_field.endswith("_mv") and dim == "voltage"
    out_unit = "mV" if logic else base_unit
    scaled = Decimal(str(value)) * Decimal(str(factor)) * (1000 if logic else 1)
    out_val = float(scaled)
    if not isfinite(out_val) or (out_val == 0 and scaled != 0):
        return {"ok": False, "error": "单位换算超出可表示范围"}
    note = f"{value} {raw_u} → {out_val} {out_unit}" if raw_u != out_unit else f"{value} {raw_u}（无需换算）"

    return {
        "ok": True,
        "dimension": dim,
        "normalized_value": out_val,
        "normalized_unit": out_unit,
        "conversion_note": note,
        "error": None,
    }


def parse_structured_excerpt_lines(lines):
    """Parse human-readable structured table excerpt lines into parameter dicts.

    Format: 'name | rating_class | target_field | min=.. max=.. typ=.. unit=.. | page=.. | table=.. | condition=..'
    """
    params = []
    for index, raw in enumerate(lines or []):
        where = f"raw_lines[{index}]"
        if not isinstance(raw, str):
            raise ValueError(f"{where} 必须为字符串")
        if not raw.strip():
            continue
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) < 4 or not all(parts[:3]):
            raise ValueError(f"{where} 需要名称、额定类别、目标字段和参数")
        entry = {
            "name": parts[0],
            "rating_class": parts[1],
            "target_field": parts[2],
            "min": None, "typ": None, "max": None, "unit": "",
            "page": "", "table": "", "condition": "",
        }
        seen = set()
        # Only split before known keys. Conditions can contain commas and '='.
        separator = r"(?:\s*,\s*|\s+)(?=(?:min|max|typ|unit|page|table|condition)\s*=)"
        for seg in parts[3:]:
            for tok in re.split(separator, seg, flags=re.I):
                key, eq, value = tok.partition("=")
                key, value = key.strip().lower(), value.strip()
                if not eq or key not in ("min", "max", "typ", "unit", "page", "table", "condition"):
                    raise ValueError(f"{where} 无法识别字段 {key!r}")
                if key in seen:
                    raise ValueError(f"{where} 重复字段 {key}")
                seen.add(key)
                if key in ("min", "max", "typ"):
                    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", value):
                        raise ValueError(f"{where} {key} 需要十进制数")
                    number = float(value)
                    if not isfinite(number) or (number == 0 and re.search("[1-9]", value.lower().split("e")[0])):
                        raise ValueError(f"{where} {key} 数值超出范围")
                    entry[key] = number
                else:
                    entry[key] = value
        params.append(entry)
    return params


def validate_datasheets_spec(items):
    """Validate optional top-level `datasheets` list in a system manifest."""
    if not isinstance(items, list):
        raise ValueError("datasheets 必须是器件资料摘录列表")
    cleaned = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"datasheets[{idx}] 必须是 JSON 对象")
        extra = set(item) - _DATASHEET_ENTRY_FIELDS
        if extra:
            raise ValueError(f"datasheets[{idx}] 含未知字段 {sorted(extra)}")
        part = require_text(item.get("part_number"), f"datasheets[{idx}].part_number")
        entry = dict(item, part_number=part)
        for field in ("board", "ref", "package", "expected_package"):
            if field in item and item[field] is not None:
                entry[field] = require_text(item[field], f"datasheets[{idx}].{field}")
        if "endpoint" in item and item["endpoint"] is not None:
            ep = item["endpoint"]
            if not isinstance(ep, list) or len(ep) != 3 or not all(isinstance(x, str) and x.strip() for x in ep):
                raise ValueError(f"datasheets[{idx}].endpoint 需要 [板卡, 连接器, 针号]")
        if "missing_pages" in item and item["missing_pages"] is not None:
            if not isinstance(item["missing_pages"], list) or not all(isinstance(x, str) for x in item["missing_pages"]):
                raise ValueError(f"datasheets[{idx}].missing_pages 必须是字符串列表")
        if "parameters" in item and item["parameters"] is not None and not isinstance(item["parameters"], list):
            raise ValueError(f"datasheets[{idx}].parameters 必须是列表")
        if "pins" in item and item["pins"] is not None and not isinstance(item["pins"], dict):
            raise ValueError(f"datasheets[{idx}].pins 必须是对象")
        if any(not isinstance(p, dict) for p in item.get("parameters") or []):
            raise ValueError(f"datasheets[{idx}].parameters 每项必须是对象")
        if any(not isinstance(p, dict) for p in (item.get("pins") or {}).values()):
            raise ValueError(f"datasheets[{idx}].pins 每个引脚都需要对象")
        if "raw_lines" in item and (not isinstance(item["raw_lines"], list)
                                    or not all(isinstance(line, str) for line in item["raw_lines"])):
            raise ValueError(f"datasheets[{idx}].raw_lines 必须是字符串数组")
        cleaned.append(entry)
    return cleaned


def _norm_pkg(pkg):
    if not pkg or not isinstance(pkg, str):
        return ""
    return re.sub(r"[\s_\-]+", "", pkg.strip().upper())


def _infer_package_from_footprint(footprint):
    if not footprint or not isinstance(footprint, str):
        return None
    up = footprint.upper()
    for pat in (
        r"LQFP[-_]?\d+", r"QFN[-_]?\d+", r"SOIC[-_]?\d+E?", r"TSSOP[-_]?\d+", r"SOP[-_]?\d+",
        r"SOT[-_]?\d+", r"TO[-_]?\d+(?:[-_]\d+)?", r"LGA[-_]?\d+",
        r"DIP[-_]?\d+", r"MODULE[-_]?\d+P?",
    ):
        m = re.search(pat, up)
        if m:
            return m.group(0).replace("_", "-")
    return None


def _collect_board_parts(graph, snapshots):
    """Collect board components and their attached connector endpoints from snapshots."""
    if not snapshots:
        return []
    proj_by_board = {b["id"]: b["project"] for b in graph["boards"]}
    selected_by_board = {b["id"]: set(b["selected"]) for b in graph["boards"]}
    ep_by_board_net = defaultdict(list)
    for p in graph["pins"]:
        if p.get("net"):
            ep_by_board_net[(p["board"], p["net"])].append([p["board"], p["ref"], p["number"]])

    found = []
    for board_id, proj_name in proj_by_board.items():
        snap = snapshots.get(proj_name)
        if not isinstance(snap, dict):
            continue
        comps = (snap.get("netlist") or {}).get("components") or {}
        sel = selected_by_board.get(board_id, set())
        for comp in comps.values():
            props = (comp or {}).get("props") or {}
            ref = props.get("Designator") or ""
            if not ref or ref in sel:
                continue
            mpn = (props.get("Manufacturer Part") or props.get("Value") or "").strip()
            fp = (props.get("FootprintName") or "").strip()
            pkg = (props.get("Package") or _infer_package_from_footprint(fp) or "").strip()
            pin_map = comp.get("pinInfoMap") or {}
            connected_eps = []
            for pinfo in pin_map.values():
                net = (pinfo or {}).get("net")
                if net and (board_id, net) in ep_by_board_net:
                    for ep in ep_by_board_net[(board_id, net)]:
                        connected_eps.append({
                            "endpoint": ep,
                            "net": net,
                            "ic_pin": str(pinfo.get("number") or ""),
                            "ic_pin_name": str(pinfo.get("name") or ""),
                        })
            found.append({
                "board": board_id, "ref": ref, "part_number": mpn,
                "footprint": fp, "package": pkg, "connected": connected_eps,
            })
    return found


def _binding_issue(doc, parts, pins):
    """Verify explicit component bindings independently of user-provided expected values."""
    ep = doc.get("endpoint")
    board = doc.get("board") or (ep[0] if ep else None)
    ref = doc.get("ref")
    if ep and (ep[0] != board or tuple(ep) not in pins):
        return "component_mismatch", f"端点 {'/'.join(ep)} 与板卡或网表不符"
    if not ref and not doc.get("board"):
        return None  # Standalone excerpts have no component identity claim.
    if not ref or not board:
        return "missing_data", "绑定器件需同时指定板卡和位号"
    matches = parts.get((board, ref), [])
    if len(matches) != 1:
        return "component_mismatch", f"快照中无法唯一定位 {board}/{ref}"
    actual = matches[0]
    if not actual["part_number"] or not actual["package"]:
        return "missing_data", f"{board}/{ref} 缺少可核实的料号或封装"
    if actual["part_number"].casefold() != doc["part_number"].casefold():
        return "component_mismatch", f"{board}/{ref} 实际料号 {actual['part_number']} 与摘录不符"
    if _norm_pkg(actual["package"]) != _norm_pkg(doc.get("package")):
        return "package_mismatch", f"{board}/{ref} 实际封装 {actual['package']} 与摘录不符"
    if ep and not any(c["endpoint"] == ep for c in actual["connected"]):
        return "pin_mismatch", f"{board}/{ref} 未连接端点 {'/'.join(ep)} 所在网络"
    return None


def _write_plan(candidates, pins):
    """Separate extraction decisions from proposed edits to the current declarations."""
    plan = []
    for row in candidates:
        if row["decision"] != "accepted":
            continue
        ep = row["endpoint"] or []
        pin = pins.get(tuple(ep), {})
        decl = pin.get("declaration") or {}
        field = row["target_field"]
        logical = field in ("voh_min_mv", "vol_max_mv", "vih_min_mv", "vil_max_mv", "vin_max_mv")
        current = ((decl.get("logic_mv") or {}) if logical else decl).get(field)
        value, unit = row["normalized_value"], row["normalized_unit"]
        if not ep or pin.get("net") is None:
            action, note = "invalid", "缺少绑定端点或网络，仅供参考"
        elif decl.get("status") in ("stale", "conflict"):
            action, note = "invalid", "原声明与网络或角色不符，请先核实端点"
        elif not logical and field not in ("range_v", "max_current_ma", "load_ma"):
            action, note = "invalid", f"声明不支持字段 {field}"
        elif current is None:
            action, note = "fill", "补全缺失值"
        elif current != value:
            action, note = "conflict", "与已有声明不同，默认保留原值"
        elif row["source_citation"] in (decl.get("source") or ""):
            action, note = "unchanged", "值与来源均已记录"
        else:
            action, note = "cite", "数值一致，补充来源"
        original = "未填写" if current is None else f"{current} {unit}"
        target = "/".join(ep) or "未绑定"
        plan.append(dict(candidate_id=row["id"], action=action, current=current, proposed=value,
                         field=field, unit=unit, endpoint=ep,
                         summary=f"{row['label']} · {target} · {field} · {original} → {value} {unit} · {note}"))
    return plan


def extract_datasheets(graph, snapshots=None, extra_docs=None, decisions=None, *, include_builtin=True):
    """Extract and validate electrical attribute candidates from traceable datasheet excerpts.

    Args:
        graph: topology graph from build()
        snapshots: optional boards snapshot dict for auto-matching board ICs
        extra_docs: optional list of datasheet excerpt dicts (e.g. from spec['datasheets'] or --datasheet)
        decisions: optional dict mapping candidate_id -> 'accept' | 'reject'
    """
    if decisions is not None and not isinstance(decisions, dict):
        raise ValueError("资料决策必须是 JSON 对象")
    decisions = dict(decisions or {})
    pins_by_ep = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}

    docs = []
    if extra_docs:
        docs.extend(validate_datasheets_spec(extra_docs))

    explicit_count = len(docs)
    # Also auto-match built-in curated excerpts for components present in snapshots (without duplicating explicit docs)
    explicit_keys = {(d["part_number"].upper(), (d.get("board") or ""), (d.get("ref") or "")) for d in docs}
    board_parts = _collect_board_parts(graph, snapshots)
    parts = defaultdict(list)
    for bp in board_parts:
        parts[bp["board"], bp["ref"]].append(bp)
        if not include_builtin:
            continue
        pn_up = bp["part_number"].upper()
        if (pn_up, bp["board"], bp["ref"]) in explicit_keys or (pn_up, "", "") in explicit_keys:
            continue
        matches = [d for d in BUILTIN_DATASHEETS if d["part_number"].upper() == pn_up]
        if not matches:
            continue
        # Prefer exact package match; if none, pick first and let package_mismatch catch it!
        chosen = next((d for d in matches if bp["package"] and _norm_pkg(d["package"]) == _norm_pkg(bp["package"])), matches[0])
        doc_copy = deepcopy(chosen)
        doc_copy["board"] = bp["board"]
        doc_copy["ref"] = bp["ref"]
        if bp["package"]:
            doc_copy["expected_package"] = bp["package"]
        if bp["connected"]:
            # Attach primary connected endpoint (power/signal) for traceability
            doc_copy["_connected"] = bp["connected"]
        docs.append(doc_copy)

    candidates = []
    pin_capabilities = []
    cid_counter = 0

    sources = []
    for index, doc in enumerate(docs):
        sources.append((len(candidates), index))
        part = doc["part_number"]
        doc_pkg = doc.get("package") or ""
        exp_pkg = doc.get("expected_package") or ""
        doc_ver = doc.get("doc_version") or ""
        doc_id = doc.get("doc_id") or f"USER-{part}"
        missing_pages = list(doc.get("missing_pages") or [])
        endpoint = doc.get("endpoint")
        board = doc.get("board") or (endpoint[0] if endpoint else None)
        ref = doc.get("ref") or (endpoint[1] if endpoint else None)

        pkg_mismatch = bool(exp_pkg and doc_pkg and _norm_pkg(exp_pkg) != _norm_pkg(doc_pkg))
        pkg_missing = not doc_pkg
        binding_issue = _binding_issue(doc, parts, pins_by_ep)

        # Check pin number mapping against expected_pin or board component pins
        pins_table = doc.get("pins") or {}
        if doc.get("expected_pin") is not None:
            exp_pin_str = str(doc["expected_pin"])
            exp_pin_name = doc.get("pin")
            if pins_table and exp_pin_str not in pins_table:
                cid_counter += 1
                candidates.append({
                    "id": f"DS-{cid_counter:03d}",
                    "doc_id": doc_id,
                    "part_number": part,
                    "package": doc_pkg or "缺失",
                    "expected_package": exp_pkg or None,
                    "doc_version": doc_ver or "缺失",
                    "board": board, "ref": ref, "endpoint": endpoint,
                    "parameter": f"pin_{exp_pin_str}",
                    "target_field": "pin_capability",
                    "rating_class": "recommended_operating",
                    "raw_value": exp_pin_name or exp_pin_str,
                    "raw_unit": "pin",
                    "normalized_value": None,
                    "normalized_unit": None,
                    "conversion_note": "",
                    "page": "引脚定义表",
                    "table": "Pin Configuration",
                    "condition": f"实际原理图针号 {exp_pin_str}",
                    "status": "pin_mismatch",
                    "status_label": CANDIDATE_STATUS_LABELS["pin_mismatch"],
                    "eligible_for_declaration": False,
                    "issues": [f"资料封装 {doc_pkg} 的引脚表中不存在针号 {exp_pin_str}（请核对同系列不同封装的引脚定义）"],
                    "source_citation": f"{part} ({doc_pkg or '未注封装'}) | {doc_id} {doc_ver or '未注版本'}",
                })
        for pnum, pinfo in sorted(pins_table.items()):
            pin_capabilities.append({
                "doc_id": doc_id,
                "part_number": part,
                "package": doc_pkg or "缺失",
                "doc_version": doc_ver or "缺失",
                "board": board, "ref": ref,
                "pin_number": str(pnum),
                "pin_name": pinfo.get("name", ""),
                "direction": pinfo.get("direction", "unknown"),
                "max_current_ma": pinfo.get("max_current_ma"),
                "abs_max_v": pinfo.get("abs_max_v"),
                "five_v_tolerant": bool(pinfo.get("five_v_tolerant", False)),
                "package_mismatch": pkg_mismatch,
            })

        params = list(doc.get("parameters") or [])
        if doc.get("raw_lines"):
            params.extend(parse_structured_excerpt_lines(doc["raw_lines"]))

        # If missing pages declared or no parameters at all -> emit explicit missing_data candidate
        if missing_pages or not params:
            cid_counter += 1
            miss_reasons = []
            if missing_pages:
                miss_reasons.append(f"资料缺少关键页/表项：{', '.join(missing_pages)}")
            if not params:
                miss_reasons.append("未提取到推荐工作条件或电气参数表项")
            candidates.append({
                "id": f"DS-{cid_counter:03d}",
                "doc_id": doc_id,
                "part_number": part,
                "package": doc_pkg or "缺失",
                "expected_package": exp_pkg or None,
                "doc_version": doc_ver or "缺失",
                "board": board, "ref": ref, "endpoint": endpoint,
                "parameter": "missing_excerpt_section",
                "target_field": "none",
                "rating_class": "recommended_operating",
                "raw_value": None, "raw_unit": None,
                "normalized_value": None, "normalized_unit": None,
                "conversion_note": "",
                "page": ", ".join(missing_pages) or "缺失",
                "table": "缺失",
                "condition": "资料不完整，不得编造或推定参数",
                "status": "missing_data",
                "status_label": CANDIDATE_STATUS_LABELS["missing_data"],
                "eligible_for_declaration": False,
                "issues": miss_reasons,
                "source_citation": f"{part} ({doc_pkg or '未注封装'}) | {doc_id} {doc_ver or '未注版本'}",
            })

        for prm in params:
            cid_counter += 1
            pname = str(prm.get("name") or f"param_{cid_counter}")
            tfield = str(prm.get("target_field") or "other")
            rclass = str(prm.get("rating_class") or "")
            page = str(prm.get("page") or "").strip()
            table = str(prm.get("table") or "").strip()
            cond = str(prm.get("condition") or "").strip()
            raw_unit = prm.get("unit")
            vmin, vtyp, vmax = prm.get("min"), prm.get("typ"), prm.get("max")
            # Support single scalar 'value' shorthand too
            if "value" in prm and vmin is None and vtyp is None and vmax is None:
                vtyp = prm["value"]

            issues = []
            status = "ready"
            norm_val = None
            norm_unit = None
            conv_notes = []
            raw_display = None

            if not rclass:
                issues.append("缺少额定类别，无法确定是否为推荐工作条件")
                status = "missing_data"
            elif rclass not in RATING_CLASSES:
                issues.append(f"未知额定类别 {rclass!r}（仅允许 recommended_operating 或 absolute_maximum）")
                status = "invalid_unit"

            # Validate & convert numeric fields
            if tfield == "range_v":
                raw_display = [vmin, vmax]
                if vmin is None or vmax is None:
                    issues.append("电压范围缺少下限 min 或上限 max")
                    status = "missing_data"
                else:
                    c_lo = normalize_unit_value(vmin, raw_unit, "range_v")
                    c_hi = normalize_unit_value(vmax, raw_unit, "range_v")
                    if not c_lo["ok"] or not c_hi["ok"]:
                        issues.append(c_lo["error"] or c_hi["error"])
                        status = "invalid_unit"
                    elif c_lo["normalized_value"] > c_hi["normalized_value"]:
                        issues.append(f"电压下限 {c_lo['normalized_value']} V 大于上限 {c_hi['normalized_value']} V")
                        status = "invalid_unit"
                    else:
                        norm_val = [c_lo["normalized_value"], c_hi["normalized_value"]]
                        norm_unit = "V"
                        conv_notes.append(f"[{c_lo['conversion_note']}; {c_hi['conversion_note']}]")
            else:
                # Scalar limit (prefer max for current/vol/vil/vin_max, min for voh/vih, fallback typ)
                if tfield in ("voh_min_mv", "vih_min_mv"):
                    chosen_raw = vmin if vmin is not None else vtyp
                elif tfield in ("max_current_ma", "load_ma", "vol_max_mv", "vil_max_mv", "vin_max_mv", "pin_max_current_ma"):
                    chosen_raw = vmax if vmax is not None else (vtyp if vtyp is not None else vmin)
                else:
                    chosen_raw = vtyp if vtyp is not None else (vmax if vmax is not None else vmin)
                raw_display = chosen_raw
                if chosen_raw is None:
                    issues.append(f"参数 {pname} 缺少有效数值")
                    status = "missing_data"
                else:
                    conv = normalize_unit_value(chosen_raw, raw_unit, tfield)
                    if not conv["ok"]:
                        issues.append(conv["error"])
                        status = "invalid_unit"
                    else:
                        if conv["normalized_value"] < 0 and tfield in ("max_current_ma", "load_ma", "pin_max_current_ma"):
                            issues.append(f"电流参数 {pname} 不能为负值")
                            status = "invalid_unit"
                        else:
                            norm_val = conv["normalized_value"]
                            norm_unit = conv["normalized_unit"]
                            conv_notes.append(conv["conversion_note"])

            # Check traceability completeness
            if not page or not table or not doc_ver or pkg_missing:
                missing_meta = [
                    lbl for lbl, ok in (("封装", not pkg_missing), ("资料版本", bool(doc_ver)),
                                        ("页码", bool(page)), ("表项", bool(table))) if not ok
                ]
                issues.append(f"缺少可追溯元数据：{', '.join(missing_meta)}")
                if status == "ready":
                    status = "missing_data"

            # Check package mismatch (same series, different package)
            if pkg_mismatch:
                issues.append(f"器件实际封装为 {exp_pkg}，但摘录属于 {doc_pkg}，同系列不同封装禁止直接套用")
                status = "package_mismatch"

            # Strictly block absolute_maximum from becoming a recommended operating declaration!
            if rclass == "absolute_maximum":
                issues.append("该条目属于绝对最大额定值（Absolute Maximum Ratings），严禁写入推荐工作条件或端口声明")
                if status == "ready":
                    status = "absolute_maximum_only"

            # Check pin mismatch if parameter explicitly references an IC pin
            if prm.get("ic_pin") is not None and pins_table:
                ic_p = str(prm["ic_pin"])
                if ic_p not in pins_table:
                    issues.append(f"参数引用引脚 {ic_p} 不在 {doc_pkg} 封装引脚表中")
                    status = "pin_mismatch"

            if binding_issue:
                issues.append(binding_issue[1])
                if status == "ready":
                    status = binding_issue[0]

            if (status == "ready" and rclass == "recommended_operating"
                    and tfield in ("max_current_ma", "load_ma", "voh_min_mv", "vol_max_mv",
                                   "vih_min_mv", "vil_max_mv", "vin_max_mv")
                    and not norm_val.is_integer()):
                issues.append(f"声明要求整数 {norm_unit}，不能将 {norm_val} 自动取整")
                status = "precision_limit"

            citation = f"{part} ({doc_pkg or '未注封装'}) | {doc_id} {doc_ver or '未注版本'} | {page or '缺页'} {table or '缺表'}"
            if cond:
                citation += f" | {cond}"

            candidates.append({
                "id": f"DS-{cid_counter:03d}",
                "doc_id": doc_id,
                "part_number": part,
                "package": doc_pkg or "缺失",
                "expected_package": exp_pkg or None,
                "doc_version": doc_ver or "缺失",
                "board": board,
                "ref": ref,
                "endpoint": list(endpoint) if endpoint else None,
                "protocol": doc.get("protocol"),
                "signal": doc.get("signal"),
                "parameter": pname,
                "target_field": tfield,
                "rating_class": rclass,
                "raw_value": raw_display,
                "raw_unit": raw_unit,
                "normalized_value": norm_val,
                "normalized_unit": norm_unit,
                "conversion_note": " ".join(conv_notes),
                "page": page or "缺失",
                "table": table or "缺失",
                "condition": cond or "未注明测试条件",
                "status": status,
                "status_label": CANDIDATE_STATUS_LABELS[status],
                "eligible_for_declaration": status == "ready",
                "issues": issues,
                "source_citation": citation,
            })

    # Compact copies can omit unrelated auto-matched parts. Keep explicit
    # excerpts bound to their ordered input and each automatic row to its source.
    def fingerprint(value):
        payload = json.dumps(value, sort_keys=True, ensure_ascii=True,
                             separators=(",", ":"), allow_nan=False)
        return sha256(payload.encode("ascii")).hexdigest()

    batch = fingerprint(["datasheet-decisions-v1", LIBRARY_VERSION, docs[:explicit_count]])
    end = len(candidates)
    for start, index in reversed(sources):
        source = batch if index < explicit_count else fingerprint([batch, docs[index]])
        for c in candidates[start:end]:
            net = pins_by_ep.get(tuple(c["endpoint"] or ()), {}).get("net")
            digest = fingerprint([source, c, net])
            c["label"] = c["id"]
            c["id"] += "-" + digest
        end = start

    # Detect contradictions across valid traceable candidates for the same (part_number, package, target_field, endpoint)
    by_key = defaultdict(list)
    for c in candidates:
        if c["status"] == "ready" and c["rating_class"] == "recommended_operating" and c["normalized_value"] is not None and c["target_field"] not in ("none", "pin_capability"):
            ep_key = tuple(c["endpoint"]) if c["endpoint"] else (c["board"] or "", c["ref"] or "")
            by_key[(c["part_number"].upper(), _norm_pkg(c["package"]), c["target_field"], ep_key)].append(c)

    contradictions = []
    for key, group in by_key.items():
        if len(group) < 2:
            continue
        distinct_vals = []
        for item in group:
            if item["normalized_value"] not in distinct_vals:
                distinct_vals.append(item["normalized_value"])
        if len(distinct_vals) > 1:
            desc = (f"器件 {group[0]['part_number']} ({group[0]['package']}) 的 {group[0]['target_field']} "
                    f"存在矛盾值：" + " vs ".join(
                        f"{g['normalized_value']} {g['normalized_unit']} ({g['page']} {g['table']})"
                        for g in group
                    ))
            contradictions.append({"key": list(map(str, key)), "candidate_ids": [g["id"] for g in group], "detail": desc})
            for g in group:
                g["status"] = "contradiction"
                g["status_label"] = CANDIDATE_STATUS_LABELS["contradiction"]
                g["eligible_for_declaration"] = False
                if desc not in g["issues"]:
                    g["issues"].append(desc)

    # Apply per-item accept / reject decisions safely
    unknown_ids = set(decisions) - {c["id"] for c in candidates}
    decision_errors = [f"不存在的候选编号或资料已变更，请重新提取并确认：{key}" for key in sorted(unknown_ids)]
    for c in candidates:
        dec = decisions.get(c["id"], "pending")
        if dec not in ("pending", "accept", "reject", "accepted", "rejected"):
            decision_errors.append(f"候选 {c['id']} 决策 {dec!r} 无效，仅允许 accept 或 reject")
            dec = "pending"
        if dec in ("accept", "accepted"):
            if not c["eligible_for_declaration"]:
                c["decision"] = "blocked"
                c["decision_label"] = DECISION_LABELS["blocked"]
                msg = f"拦截写入 {c['id']} ({c['part_number']} {c['parameter']})：{'；'.join(c['issues'])}"
                decision_errors.append(msg)
            else:
                c["decision"] = "accepted"
                c["decision_label"] = DECISION_LABELS["accepted"]
        elif dec in ("reject", "rejected"):
            c["decision"] = "rejected"
            c["decision_label"] = DECISION_LABELS["rejected"]
        else:
            c["decision"] = "pending"
            c["decision_label"] = DECISION_LABELS["pending"]

    # Distinct parts can feed the same declaration. Only co-approved rows compete
    # for that slot. A user can resolve the conflict by rejecting one source.
    writes = defaultdict(list)
    for c in candidates:
        if c["decision"] == "accepted" and c["endpoint"]:
            writes[tuple(c["endpoint"]), c["target_field"]].append(c)
    for (ep, field), group in writes.items():
        if all(c["normalized_value"] == group[0]["normalized_value"] for c in group):
            continue
        values = "、".join(f"{c['label']} {c['normalized_value']} {c['normalized_unit']}" for c in group)
        reason = f"同一端点 {'/'.join(ep)} 的 {field} 不能同时写入不同值（{values}），请核实并只接受一致的值"
        decision_errors.append(reason)
        contradictions.append({"key": [*ep, field], "candidate_ids": [c["id"] for c in group],
                               "detail": reason})
        for c in group:
            c["status"] = "contradiction"
            c["status_label"] = CANDIDATE_STATUS_LABELS["contradiction"]
            c["eligible_for_declaration"] = False
            c["decision"] = "blocked"
            c["decision_label"] = DECISION_LABELS["blocked"]
            c["issues"].append(reason)

    conflict_statuses = {"component_mismatch", "package_mismatch", "pin_mismatch", "contradiction", "invalid_unit"}
    counts = {
        "documents": len(docs),
        "candidates": len(candidates),
        "ready": sum(1 for c in candidates if c["status"] == "ready"),
        "absolute_maximum": sum(1 for c in candidates if c["status"] == "absolute_maximum_only"),
        "conflicts": sum(1 for c in candidates if c["status"] in conflict_statuses),
        "missing_data": sum(1 for c in candidates if c["status"] == "missing_data"),
        "accepted": sum(1 for c in candidates if c["decision"] == "accepted"),
        "rejected": sum(1 for c in candidates if c["decision"] == "rejected"),
        "blocked": sum(1 for c in candidates if c["decision"] == "blocked"),
        "precision_limit": sum(1 for c in candidates if c["status"] == "precision_limit" and c["endpoint"]),
        "pending": sum(1 for c in candidates if c["decision"] == "pending" and c["eligible_for_declaration"]),
    }

    overall_status = (
        "conflict" if (counts["conflicts"] or decision_errors)
        else "incomplete" if (counts["missing_data"] or counts["precision_limit"] or counts["pending"] or not candidates)
        else "verified"
    )

    return {
        "schema": "p8.2-datasheets-v1",
        "library_version": LIBRARY_VERSION,
        "overall_status": overall_status,
        "overall_label": "资料决定已过期或编号不存在，请重新提取并确认" if unknown_ids else {
            "verified": "提取核对完成（无矛盾，有效候选均已明确处理）",
            "conflict": "检出参数矛盾、封装/引脚不符或非法单位（已拦截写入）",
            "incomplete": "存在缺页/缺表项或待逐项确认的候选",
        }[overall_status],
        "counts": counts,
        "contradictions": contradictions,
        "decision_errors": decision_errors,
        "write_plan": _write_plan(candidates, pins_by_ep),
        "candidates": candidates,
        "pin_capabilities": pin_capabilities,
    }


def apply_datasheet_decisions(spec, snapshots, decisions, extra_docs=None, *, overwrite_existing=False):
    """Apply ONLY eligible & explicitly accepted datasheet candidates to an isolated copy of spec.

    Rejected, pending, absolute-maximum, contradictory, package-mismatched, missing-data,
    or invalid-unit candidates are NEVER written. Returns (new_spec, new_graph, report, applied_changes).
    """
    if type(overwrite_existing) is not bool:
        raise ValueError("overwrite_existing 必须为 JSON 布尔值")
    base_graph = build(spec, snapshots)
    docs = list(spec.get("datasheets") or [])
    if extra_docs:
        docs.extend(extra_docs)
    report = extract_datasheets(base_graph, snapshots, docs, decisions=decisions)

    if report["decision_errors"]:
        raise ValueError("；".join(report["decision_errors"]))

    blocked = [item["summary"] for item in report["write_plan"]
               if item["action"] == "invalid" or (item["action"] == "conflict" and not overwrite_existing)]
    if blocked:
        raise ValueError("整批未写入。请核实或拒绝以下候选。" + "；".join(blocked))

    new_spec = deepcopy(spec)
    decls = new_spec.setdefault("declarations", [])
    decl_by_ep = {tuple(d["endpoint"]): d for d in decls}
    pins_by_ep = {(p["board"], p["ref"], p["number"]): p for p in base_graph["pins"]}
    applied = []

    for c in report["candidates"]:
        if c["decision"] != "accepted":
            continue
        ep = c.get("endpoint")
        key = tuple(ep)
        pin = pins_by_ep[key]
        field = c["target_field"]
        val = c["normalized_value"]

        existing = decl_by_ep.get(key)
        if existing is None:
            proto = c.get("protocol") or "POWER"
            sig = c.get("signal") or ("SOURCE" if field == "max_current_ma" else "SINK" if field == "load_ma" else "SINK")
            existing = {
                "endpoint": list(ep),
                "net": pin["net"],
                "protocol": proto,
                "signal": sig,
                "source": c["source_citation"],
            }
            decls.append(existing)
            decl_by_ep[key] = existing

        if field == "range_v":
            existing[field] = val
        elif field in ("max_current_ma", "load_ma"):
            existing[field] = int(val)
        else:
            existing.setdefault("logic_mv", {})[field] = int(val)

        if c["source_citation"] not in existing["source"]:
            existing["source"] = existing["source"] + " ; " + c["source_citation"]
        applied.append({
            "candidate_id": c["id"],
            "endpoint": list(ep),
            "field": field,
            "value": val,
            "unit": c["normalized_unit"],
            "citation": c["source_citation"],
        })

    new_graph = build(new_spec, snapshots)
    new_graph["review"] = review(new_graph)
    return new_spec, new_graph, report, applied


def render_datasheets_html(report):
    st = report["overall_status"]
    b_cls = "ok" if st == "verified" else "err" if st == "conflict" else "warn"
    rows = "".join(
        f"<tr><td class=\"mono\">{escape(c.get('label', c['id']))}</td>"
        f"<td class=\"mono\"><strong>{escape(c['part_number'])}</strong><div class=\"sub\">{escape(c['package'])} · {escape(c['doc_version'])}</div></td>"
        f"<td class=\"mono\">{escape('/'.join(c['endpoint']) if c['endpoint'] else (c['board'] or '—'))}</td>"
        f"<td>{escape(c['parameter'])}<div class=\"sub\">{escape(c['rating_class'])} → {escape(c['target_field'])}</div></td>"
        f"<td class=\"mono\">{escape(str(c['raw_value']))} {escape(str(c['raw_unit'] or ''))}</td>"
        f"<td class=\"mono\">{escape(str(c['normalized_value']))} {escape(str(c['normalized_unit'] or ''))}<div class=\"sub\">{escape(c['conversion_note'])}</div></td>"
        f"<td>{escape(c['page'])} / {escape(c['table'])}<div class=\"sub\">{escape(c['condition'])}</div></td>"
        f"<td><span class=\"badge {c['status']}\">{escape(c['status_label'])}</span><div class=\"sub\">{escape(c['decision_label'])}</div></td>"
        f"<td>{escape('；'.join(c['issues']) if c['issues'] else '—')}</td></tr>"
        for c in report["candidates"]
    ) or '<tr><td colspan="9">未提取到器件资料摘录候选</td></tr>'

    pin_rows = "".join(
        f"<tr><td class=\"mono\">{escape(p['part_number'])} ({escape(p['package'])})</td>"
        f"<td class=\"mono\">{escape(p['pin_number'])}</td><td class=\"mono\">{escape(p['pin_name'])}</td>"
        f"<td>{escape(p['direction'])}</td><td class=\"mono\">{escape(str(p['max_current_ma']) if p['max_current_ma'] is not None else '—')} mA</td>"
        f"<td class=\"mono\">{escape(str(p['abs_max_v']) if p['abs_max_v'] is not None else '—')} V</td>"
        f"<td>{'是' if p['five_v_tolerant'] else '否'}</td></tr>"
        for p in report["pin_capabilities"]
    ) or '<tr><td colspan="7">无引脚能力明细</td></tr>'

    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EEMind P8.2 · 器件资料与电气属性提取报告</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6fa;color:#14283e;font:13.5px/1.6 'Segoe UI','Microsoft YaHei',sans-serif}}
main{{overflow-wrap:anywhere;max-width:1200px;margin:auto;padding:24px 3% 40px}}
header{{background:#142d46;color:#fff;padding:18px 24px;border-radius:12px}}
h1{{margin:4px 0 0;font-size:21px}}h2{{font-size:16px;color:#142d46;margin:20px 0 8px}}
.banner{{margin:14px 0;padding:12px 16px;border-radius:10px;border:1px solid #cbd5e1}}
.banner.ok{{background:#e6f7f2;border-color:#99e0cd;color:#065f46}}
.banner.warn{{background:#fff7e6;border-color:#f3d28e;color:#8a4f07}}
.banner.err{{background:#fff1f2;border-color:#f6b8c0;color:#9f1239}}
.card{{background:#fff;border:1px solid #d5e0ec;border-radius:10px;overflow:auto;margin-bottom:14px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}th,td{{padding:8px 10px;border-bottom:1px solid #e6edf5;text-align:left;vertical-align:top}}
th{{background:#f4f7fb;color:#334e68;white-space:nowrap}}.mono{{font-family:Consolas,monospace}}.sub{{color:#5a6e84;font-size:11px}}
.badge{{display:inline-block;padding:2px 8px;border-radius:6px;font-size:11.5px;font-weight:700;white-space:nowrap}}
.badge.ready{{background:#e6f7f2;color:#066d5c}}
.badge.missing_data,.badge.absolute_maximum_only{{background:#fff3d6;color:#8a4f07}}
.badge.component_mismatch,.badge.package_mismatch,.badge.pin_mismatch,.badge.contradiction,.badge.invalid_unit{{background:#ffe4e6;color:#9f1239}}
</style>
<main>
<header><small>EEMind P8.2 / DATASHEET EXTRACTION</small><h1>器件资料与电气属性提取报告</h1></header>
<div class="banner {b_cls}"><strong>{escape(report['overall_label'])}</strong>
  <div>资料 {report['counts']['documents']} 份 · 候选 {report['counts']['candidates']} 项（合规 {report['counts']['ready']} · 绝对最大额定 {report['counts']['absolute_maximum']} · 冲突/错封装/矛盾 {report['counts']['conflicts']} · 缺页缺项 {report['counts']['missing_data']}）</div>
</div>
<div>{escape("；".join(report.get("decision_errors", [])))}</div>
<div>{'<strong>副本写入预览（按默认保留原值策略）</strong>' if report.get('write_plan') else ''}{''.join('<p>' + escape(item['summary']) + '</p>' for item in report.get('write_plan', []))}</div>
<h2>1. 电气属性提取候选（区分推荐工作条件与绝对最大额定值）</h2>
<div class="card"><table><thead><tr><th>编号</th><th>料号 / 封装 / 版本</th><th>绑定端点</th><th>参数与类别</th><th>原始值</th><th>换算值</th><th>页码 / 表项 / 条件</th><th>核查与决策</th><th>说明</th></tr></thead><tbody>{rows}</tbody></table></div>
<h2>2. 器件引脚能力表（按封装区分）</h2>
<div class="card"><table><thead><tr><th>料号 (封装)</th><th>针号</th><th>引脚名</th><th>方向</th><th>最大电流</th><th>绝对最大耐压</th><th>5V 容忍</th></tr></thead><tbody>{pin_rows}</tbody></table></div>
</main></html>"""


def export_datasheets(folder, graph, snapshots=None, extra_docs=None, decisions=None):
    """Export datasheet_extract.json, datasheet_extract.csv, and datasheet_extract.html."""
    report = extract_datasheets(graph, snapshots, extra_docs, decisions)

    return write_datasheet_report(folder, report)


def write_datasheet_report(folder, report):
    """Persist the exact reviewed evidence, including pre-compaction matches."""
    csv_rows = [["编号", "料号", "封装", "资料版本", "端点", "参数", "额定类别", "目标字段", "原始值", "原始单位", "换算值", "换算单位", "页码", "表项", "条件", "状态", "决策", "问题说明"]]
    for c in report["candidates"]:
        csv_rows.append([
            c["id"], c["part_number"], c["package"], c["doc_version"],
            "/".join(c["endpoint"]) if c["endpoint"] else "",
            c["parameter"], c["rating_class"], c["target_field"],
            "" if c["raw_value"] is None else str(c["raw_value"]), c["raw_unit"] or "",
            "" if c["normalized_value"] is None else str(c["normalized_value"]), c["normalized_unit"] or "",
            c["page"], c["table"], c["condition"], c["status_label"], c["decision_label"],
            " | ".join(c["issues"]),
        ])
    write_csv(folder / "datasheet_extract.csv", csv_rows)

    json_path = folder / "datasheet_extract.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(json_path.read_text(encoding="utf8")) != report:
        raise OSError("Datasheet extract JSON verification failed")

    html = render_datasheets_html(report)
    html_path = folder / "datasheet_extract.html"
    html_path.write_text(html, encoding="utf8")
    if html_path.read_text(encoding="utf8") != html:
        raise OSError("Datasheet extract HTML verification failed")
    return report
