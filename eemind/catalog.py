"""Curated offline connector and wire catalog backed by manufacturer datasheets.

Every mating entry cites an explicit manufacturer datasheet/mating table and version.
Same series or same pitch alone is never treated as proof of mating compatibility.
Stock and unit price are intentionally omitted (never fabricated offline).
"""
import re

CATALOG_VERSION = "2026.12-offline-r1"
UNQUERIED_COMMERCIAL = "未查询（离线目录不含实时库存与单价，请向授权供应商核实）"

# Standard copper wire table (ASTM B258 / IEC 60228 nominal cross-section + UL 758 ratings).
# Ampacity limits are NOT inferred from gauge text alone; see eemind/ampacity.py for cited tables.
WIRE_CATALOG = (
    {
        "part_number": "UL1007-30AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 1007",
        "awg": 30,
        "area_mm2": 0.0509,
        "stranding": "7/0.10 mm 镀锡铜",
        "insulation": "PVC 80°C",
        "rated_voltage_v": 300,
        "max_temp_c": 80,
        "basis": "UL 758 Style 1007 / ASTM B258",
        "version": "Rev. 2024",
    },
    {
        "part_number": "UL1007-28AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 1007",
        "awg": 28,
        "area_mm2": 0.0810,
        "stranding": "7/0.127 mm 镀锡铜",
        "insulation": "PVC 80°C",
        "rated_voltage_v": 300,
        "max_temp_c": 80,
        "basis": "UL 758 Style 1007 / ASTM B258",
        "version": "Rev. 2024",
    },
    {
        "part_number": "UL1007-26AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 1007",
        "awg": 26,
        "area_mm2": 0.1288,
        "stranding": "7/0.16 mm 镀锡铜",
        "insulation": "PVC 80°C",
        "rated_voltage_v": 300,
        "max_temp_c": 80,
        "basis": "UL 758 Style 1007 / ASTM B258",
        "version": "Rev. 2024",
    },
    {
        "part_number": "UL1007-24AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 1007",
        "awg": 24,
        "area_mm2": 0.2047,
        "stranding": "11/0.16 mm 镀锡铜",
        "insulation": "PVC 80°C",
        "rated_voltage_v": 300,
        "max_temp_c": 80,
        "basis": "UL 758 Style 1007 / ASTM B258",
        "version": "Rev. 2024",
    },
    {
        "part_number": "UL1007-22AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 1007",
        "awg": 22,
        "area_mm2": 0.3255,
        "stranding": "17/0.16 mm 镀锡铜",
        "insulation": "PVC 80°C",
        "rated_voltage_v": 300,
        "max_temp_c": 80,
        "basis": "UL 758 Style 1007 / ASTM B258",
        "version": "Rev. 2024",
    },
    {
        "part_number": "UL1007-20AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 1007",
        "awg": 20,
        "area_mm2": 0.5176,
        "stranding": "21/0.18 mm 镀锡铜",
        "insulation": "PVC 80°C",
        "rated_voltage_v": 300,
        "max_temp_c": 80,
        "basis": "UL 758 Style 1007 / ASTM B258",
        "version": "Rev. 2024",
    },
    {
        "part_number": "UL1015-18AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 1015",
        "awg": 18,
        "area_mm2": 0.8231,
        "stranding": "34/0.18 mm 镀锡铜",
        "insulation": "PVC 105°C",
        "rated_voltage_v": 600,
        "max_temp_c": 105,
        "basis": "UL 758 Style 1015 / ASTM B258",
        "version": "Rev. 2024",
    },
    {
        "part_number": "UL1015-16AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 1015",
        "awg": 16,
        "area_mm2": 1.3087,
        "stranding": "26/0.254 mm 镀锡铜",
        "insulation": "PVC 105°C",
        "rated_voltage_v": 600,
        "max_temp_c": 105,
        "basis": "UL 758 Style 1015 / ASTM B258",
        "version": "Rev. 2024",
    },
    {
        "part_number": "UL3135-14AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 3135",
        "awg": 14,
        "area_mm2": 2.0809,
        "stranding": "400/0.08 mm 镀锡铜硅胶线",
        "insulation": "Silicone 200°C",
        "rated_voltage_v": 600,
        "max_temp_c": 200,
        "basis": "UL 758 Style 3135 / ASTM B258",
        "version": "Rev. 2024",
    },
    {
        "part_number": "UL3135-12AWG",
        "manufacturer": "通用 UL758 标准件",
        "standard": "UL 758 Style 3135",
        "awg": 12,
        "area_mm2": 3.3088,
        "stranding": "680/0.08 mm 镀锡铜硅胶线",
        "insulation": "Silicone 200°C",
        "rated_voltage_v": 600,
        "max_temp_c": 200,
        "basis": "UL 758 Style 3135 / ASTM B258",
        "version": "Rev. 2024",
    },
)

WIRE_BY_AWG = {w["awg"]: w for w in WIRE_CATALOG}
WIRE_BY_PART = {w["part_number"].upper(): w for w in WIRE_CATALOG}


def _jst_ph_parts():
    entries = {}
    for n in range(2, 9):
        for prefix in (f"B{n}B-PH-K-S", f"S{n}B-PH-K-S", f"B{n}B-PH-SM4-TB"):
            entries[prefix] = {"pins": n, "rows": 1, "housing": f"PHR-{n}"}
    return entries


def _jst_xh_parts():
    entries = {}
    for n in range(2, 9):
        for prefix in (f"B{n}B-XH-A", f"S{n}B-XH-A"):
            entries[prefix] = {"pins": n, "rows": 1, "housing": f"XHP-{n}"}
    return entries


def _jst_gh_parts():
    entries = {}
    for n in range(2, 9):
        for prefix in (f"BM0{n}B-GHS-TBT", f"SM0{n}B-GHS-TB"):
            entries[prefix] = {"pins": n, "rows": 1, "housing": f"GHR-0{n}V-S"}
    return entries


def _molex_picoblade_parts():
    entries = {}
    for n in range(2, 9):
        for prefix in (f"53047-0{n}10", f"53261-0{n}71"):
            entries[prefix] = {"pins": n, "rows": 1, "housing": f"51021-0{n}00"}
    return entries


def _molex_microfit_parts():
    entries = {}
    for n in (4, 6, 8):
        for prefix in (f"43045-0{n}12", f"43045-0{n}00"):
            entries[prefix] = {"pins": n, "rows": 2, "housing": f"43025-0{n}00"}
    return entries


def _harwin_m20_parts():
    entries = {}
    for n in (2, 3, 4, 5, 6, 8):
        entries[f"M20-9990{n}45"] = {"pins": n, "rows": 1, "housing": f"M20-1060{n}00"}
    # Dual-row 2x4 / 2x5 verified headers
    entries["M20-9980445"] = {"pins": 8, "rows": 2, "housing": "M20-1070400"}
    entries["M20-9980545"] = {"pins": 10, "rows": 2, "housing": "M20-1070500"}
    return entries


# Verified connector families with explicit manufacturer datasheets & mating tables.
CONNECTOR_CATALOG = (
    {
        "family_id": "JST-PH-2.0",
        "name": "JST PH 2.0mm 线对板连接器",
        "manufacturer": "JST Mfg. Co., Ltd.",
        "pitch_mm": 2.0,
        "rows": (1,),
        "pin_counts": (2, 3, 4, 5, 6, 7, 8),
        "rated_current_a": 2.0,
        "rated_voltage_v": 100.0,
        "temp_range_c": (-25, 85),
        "locking": "摩擦防呆（无锁扣）",
        "basis": "JST PH Connector Datasheet (E-PH-2023) 配套表",
        "version": "Rev. 2023.11",
        "board_parts": _jst_ph_parts(),
        "footprint_hints": (r"JST[-_]?PH", r"PH[-_]?2\.0"),
        "housing_pattern": "PHR-{pins}",
        "terminals": (
            {
                "part_number": "SPH-002T-P0.5S",
                "awg_min": 30,
                "awg_max": 24,
                "strip_mm": "2.0–2.5",
                "crimp_basis": "JST PH Datasheet (E-PH-2023) · 推荐压接工具 WC-240",
                "recommended_awg": 24,
            },
            {
                "part_number": "SPH-002T-P0.5L",
                "awg_min": 28,
                "awg_max": 24,
                "strip_mm": "2.0–2.5",
                "crimp_basis": "JST PH Datasheet (E-PH-2023) · 大绝缘外径端子",
                "recommended_awg": 26,
            },
        ),
    },
    {
        "family_id": "JST-XH-2.5",
        "name": "JST XH 2.5mm 线对板连接器",
        "manufacturer": "JST Mfg. Co., Ltd.",
        "pitch_mm": 2.5,
        "rows": (1,),
        "pin_counts": (2, 3, 4, 5, 6, 7, 8),
        "rated_current_a": 3.0,
        "rated_voltage_v": 250.0,
        "temp_range_c": (-25, 85),
        "locking": "防呆导向槽",
        "basis": "JST XH Connector Datasheet (E-XH-2023) 配套表",
        "version": "Rev. 2023.11",
        "board_parts": _jst_xh_parts(),
        "footprint_hints": (r"JST[-_]?XH", r"XH[-_]?2\.5"),
        "housing_pattern": "XHP-{pins}",
        "terminals": (
            {
                "part_number": "SXH-001T-P0.6",
                "awg_min": 28,
                "awg_max": 22,
                "strip_mm": "2.5–3.0",
                "crimp_basis": "JST XH Datasheet (E-XH-2023) · 推荐压接工具 YC-110R",
                "recommended_awg": 22,
            },
            {
                "part_number": "SXH-002T-P0.6",
                "awg_min": 30,
                "awg_max": 26,
                "strip_mm": "2.5–3.0",
                "crimp_basis": "JST XH Datasheet (E-XH-2023) · 细线径端子",
                "recommended_awg": 26,
            },
        ),
    },
    {
        "family_id": "JST-GH-1.25",
        "name": "JST GH 1.25mm 带锁扣连接器",
        "manufacturer": "JST Mfg. Co., Ltd.",
        "pitch_mm": 1.25,
        "rows": (1,),
        "pin_counts": (2, 3, 4, 5, 6, 7, 8),
        "rated_current_a": 1.0,
        "rated_voltage_v": 50.0,
        "temp_range_c": (-25, 85),
        "locking": "正向机械锁扣",
        "basis": "JST GH Connector Datasheet (E-GH-2023) 配套表",
        "version": "Rev. 2023.09",
        "board_parts": _jst_gh_parts(),
        "footprint_hints": (r"JST[-_]?GH", r"GH[-_]?1\.25"),
        "housing_pattern": "GHR-0{pins}V-S",
        "terminals": (
            {
                "part_number": "SSHL-002T-P0.2",
                "awg_min": 30,
                "awg_max": 26,
                "strip_mm": "1.5–2.0",
                "crimp_basis": "JST GH Datasheet (E-GH-2023) · 推荐压接工具 WC-SH2630",
                "recommended_awg": 28,
            },
        ),
    },
    {
        "family_id": "MOLEX-PICOBLADE-1.25",
        "name": "Molex PicoBlade 1.25mm 线对板连接器",
        "manufacturer": "Molex, LLC",
        "pitch_mm": 1.25,
        "rows": (1,),
        "pin_counts": (2, 3, 4, 5, 6, 7, 8),
        "rated_current_a": 1.0,
        "rated_voltage_v": 125.0,
        "temp_range_c": (-40, 85),
        "locking": "摩擦防呆卡点",
        "basis": "Molex PicoBlade Product Spec PS-51021-024",
        "version": "Rev. K",
        "board_parts": _molex_picoblade_parts(),
        "footprint_hints": (r"PICOBLADE", r"MOLEX[-_]?1\.25", r"53047", r"53261"),
        "housing_pattern": "51021-0{pins}00",
        "terminals": (
            {
                "part_number": "50079-8000",
                "awg_min": 28,
                "awg_max": 26,
                "strip_mm": "1.4–1.8",
                "crimp_basis": "Molex Application Spec AS-50058-001",
                "recommended_awg": 28,
            },
            {
                "part_number": "50058-8000",
                "awg_min": 32,
                "awg_max": 28,
                "strip_mm": "1.4–1.8",
                "crimp_basis": "Molex Application Spec AS-50058-001",
                "recommended_awg": 28,
            },
        ),
    },
    {
        "family_id": "MOLEX-MICROFIT-3.0",
        "name": "Molex Micro-Fit 3.0 双排带锁扣连接器",
        "manufacturer": "Molex, LLC",
        "pitch_mm": 3.0,
        "rows": (2,),
        "pin_counts": (4, 6, 8),
        "rated_current_a": 5.0,  # conservative 4-8 circuit derated baseline per PS-43045
        "rated_voltage_v": 600.0,
        "temp_range_c": (-40, 105),
        "locking": "正向机械锁扣 + 腔体键位",
        "basis": "Molex Micro-Fit 3.0 Product Spec PS-43045 (按 4–8 芯降额基准)",
        "version": "Rev. AM",
        "board_parts": _molex_microfit_parts(),
        "footprint_hints": (r"MICRO[-_]?FIT", r"43045"),
        "housing_pattern": "43025-0{pins}00",
        "terminals": (
            {
                "part_number": "43030-0001",
                "awg_min": 24,
                "awg_max": 20,
                "strip_mm": "2.54–2.92",
                "crimp_basis": "Molex Application Spec AS-43045-001",
                "recommended_awg": 20,
            },
            {
                "part_number": "43030-0007",
                "awg_min": 30,
                "awg_max": 26,
                "strip_mm": "2.54–2.92",
                "crimp_basis": "Molex Application Spec AS-43045-001",
                "recommended_awg": 26,
            },
        ),
    },
    {
        "family_id": "HARWIN-M20-2.54",
        "name": "Harwin M20 2.54mm 排针/排母压接系统",
        "manufacturer": "Harwin Plc",
        "pitch_mm": 2.54,
        "rows": (1, 2),
        "pin_counts": (2, 3, 4, 5, 6, 8, 10),
        "rated_current_a": 3.0,
        "rated_voltage_v": 250.0,
        "temp_range_c": (-40, 105),
        "locking": "无锁扣（可选极化键插销）",
        "basis": "Harwin M20 2.54mm Pitch Connector Spec C005XX",
        "version": "Issue 27",
        "board_parts": _harwin_m20_parts(),
        "footprint_hints": (r"HDR[-_].*2\.54", r"PINHEADER.*2\.54", r"M20[-_]?99"),
        "housing_pattern": "M20-1060{pins}00",
        "terminals": (
            {
                "part_number": "M20-1180042",
                "awg_min": 28,
                "awg_max": 22,
                "strip_mm": "3.0–3.5",
                "crimp_basis": "Harwin M20 Component Spec C005XX · 推荐压接工具 Z20-320",
                "recommended_awg": 24,
            },
        ),
    },
    {
        "family_id": "PHOENIX-MC-3.81",
        "name": "Phoenix Contact MC 1,5 3.81mm 插拔式端子台",
        "manufacturer": "Phoenix Contact GmbH",
        "pitch_mm": 3.81,
        "rows": (1,),
        "pin_counts": (2, 3, 4, 6, 8),
        "rated_current_a": 8.0,
        "rated_voltage_v": 160.0,
        "temp_range_c": (-40, 100),
        "locking": "螺钉压框夹紧（免压接端子）",
        "basis": "Phoenix Contact MC 1,5/4-ST-3,81 Datasheet",
        "version": "Rev. 2024-05",
        "board_parts": {
            "1803277": {"pins": 2, "rows": 1, "housing": "1803578"},
            "1803280": {"pins": 3, "rows": 1, "housing": "1803581"},
            "1803293": {"pins": 4, "rows": 1, "housing": "1803594"},
            "MC 1,5/4-G-3,81": {"pins": 4, "rows": 1, "housing": "MC 1,5/4-ST-3,81"},
        },
        "footprint_hints": (r"MC[-_]?1\.5.*3\.81", r"TERM.*3\.81", r"PHOENIX.*3\.81"),
        "housing_pattern": "MC 1,5/{pins}-ST-3,81",
        "terminals": (
            {
                "part_number": "内置螺钉压框（无需单独端子）",
                "awg_min": 28,
                "awg_max": 16,
                "strip_mm": "7.0",
                "crimp_basis": "Phoenix Contact MC 1,5 Datasheet · 拧紧力矩 0.22–0.25 Nm",
                "recommended_awg": 20,
                "integrated": True,
            },
        ),
    },
    {
        "family_id": "AMASS-XT30",
        "name": "Amass XT30 2芯大电流电源连接器",
        "manufacturer": "Changzhou Amass Electronics",
        "pitch_mm": 5.0,
        "rows": (1,),
        "pin_counts": (2,),
        "rated_current_a": 15.0,
        "rated_voltage_v": 500.0,
        "temp_range_c": (-20, 120),
        "locking": "防反插异形壳体（焊杯式）",
        "basis": "Amass XT30 Series Datasheet",
        "version": "V2.1",
        "board_parts": {
            "XT30PW-M": {"pins": 2, "rows": 1, "housing": "XT30U-F"},
            "XT30PB-M": {"pins": 2, "rows": 1, "housing": "XT30U-F"},
        },
        "footprint_hints": (r"XT30",),
        "housing_pattern": "XT30U-F",
        "terminals": (
            {
                "part_number": "一体式焊杯（无需单独压接端子）",
                "awg_min": 20,
                "awg_max": 16,
                "strip_mm": "4.0",
                "crimp_basis": "Amass XT30 V2.1 · 焊接并套 Ø3.5mm 热缩管",
                "recommended_awg": 18,
                "integrated": True,
            },
        ),
    },
)

FAMILY_BY_ID = {f["family_id"]: f for f in CONNECTOR_CATALOG}


def parse_awg(gauge_text):
    """Parse an explicit AWG integer or mm² string into (awg_int_or_None, area_mm2_or_None)."""
    if not gauge_text or not isinstance(gauge_text, str):
        return None, None
    text = gauge_text.strip()
    m_awg = re.fullmatch(r"(?:AWG\s*(\d{1,2})|(\d{1,2})\s*AWG)", text, re.I)
    if m_awg:
        awg = int(m_awg.group(1) or m_awg.group(2))
        wire = WIRE_BY_AWG.get(awg)
        return awg, wire["area_mm2"] if wire else None
    m_mm2 = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:mm2|mm²)", text, re.I)
    if m_mm2:
        area = float(m_mm2.group(1))
        if not 0 < area < float("inf"):
            return None, None
        # Find nearest catalog AWG only if within 8% tolerance; otherwise return area without guessing AWG.
        best_awg = None
        for w in WIRE_CATALOG:
            if abs(w["area_mm2"] - area) / w["area_mm2"] <= 0.08:
                best_awg = w["awg"]
                break
        return best_awg, area
    return None, None


def extract_pitch_from_footprint(footprint):
    if not footprint or not isinstance(footprint, str):
        return None
    m = re.search(r"(?:P|PITCH[-_]?|[_-])(\d+(?:\.\d+)?)\s*(?:MM)?(?:[_-]|$)", footprint, re.I)
    if m:
        val = float(m.group(1))
        if 0.5 <= val <= 15.0:
            return val
    for known in (1.25, 2.0, 2.54, 2.5, 3.0, 3.81, 5.08, 5.0):
        if str(known) in footprint:
            return known
    return None


def catalog_summary():
    """Return a serializable catalog overview for UI and documentation."""
    return {
        "version": CATALOG_VERSION,
        "commercial_notice": UNQUERIED_COMMERCIAL,
        "families": [
            {
                "family_id": f["family_id"],
                "name": f["name"],
                "manufacturer": f["manufacturer"],
                "pitch_mm": f["pitch_mm"],
                "pin_counts": list(f["pin_counts"]),
                "rated_current_a": f["rated_current_a"],
                "rated_voltage_v": f["rated_voltage_v"],
                "locking": f["locking"],
                "basis": f["basis"],
                "version": f["version"],
                "board_parts": sorted(f["board_parts"]),
                "terminals": list(f["terminals"]),
            }
            for f in CONNECTOR_CATALOG
        ],
        "wires": list(WIRE_CATALOG),
    }
