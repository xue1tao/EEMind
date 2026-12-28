"""Self-authored redistributable structured datasheet excerpts for P8.2.

Every entry is an original structured summary citing public reference document identifiers,
package variants, page/table markers, test conditions, and explicit separation between
recommended operating conditions and absolute maximum ratings. No copyrighted third-party
PDF binaries are stored in this repository.
"""

LIBRARY_VERSION = "2026.12-p8-excerpts-r1"

# Keyed by (part_number_upper, package_upper)
BUILTIN_DATASHEETS = (
    {
        "doc_id": "DS-REF-AMS1117-SOT223",
        "part_number": "AMS1117-3.3",
        "series": "AMS1117",
        "manufacturer": "Advanced Monolithic Systems (结构化参考摘录)",
        "package": "SOT-223",
        "doc_version": "Rev. 2024-Excerpt",
        "redistributable": True,
        "parameters": [
            {
                "name": "output_voltage",
                "target_field": "range_v",
                "rating_class": "recommended_operating",
                "min": 3.234, "typ": 3.3, "max": 3.366, "unit": "V",
                "page": "p.3", "table": "Table 2 · Electrical Characteristics",
                "condition": "VIN=4.75–12V, IOUT=10mA, Tj=25°C",
            },
            {
                "name": "output_current_limit",
                "target_field": "max_current_ma",
                "rating_class": "recommended_operating",
                "min": None, "typ": None, "max": 0.8, "unit": "A",
                "page": "p.3", "table": "Table 2 · SOT-223 Thermal Limited Output",
                "condition": "SOT-223 封装, VIN=5.0V, Ta=25°C, 推荐持续输出上限",
            },
            {
                "name": "input_voltage_abs_max",
                "target_field": "range_v",
                "rating_class": "absolute_maximum",
                "min": -0.3, "typ": None, "max": 15.0, "unit": "V",
                "page": "p.2", "table": "Table 1 · Absolute Maximum Ratings",
                "condition": "绝对最大额定值（不可作为推荐工作电压范围）",
            },
        ],
        "pins": {
            "1": {"name": "GND", "direction": "power", "max_current_ma": None, "abs_max_v": 0.3},
            "2": {"name": "VOUT", "direction": "power_out", "max_current_ma": 800, "abs_max_v": 5.0},
            "3": {"name": "VIN", "direction": "power_in", "max_current_ma": 800, "abs_max_v": 15.0},
        },
    },
    {
        "doc_id": "DS-REF-AMS1117-TO252",
        "part_number": "AMS1117-3.3",
        "series": "AMS1117",
        "manufacturer": "Advanced Monolithic Systems (结构化参考摘录)",
        "package": "TO-252",
        "doc_version": "Rev. 2024-Excerpt",
        "redistributable": True,
        "parameters": [
            {
                "name": "output_voltage",
                "target_field": "range_v",
                "rating_class": "recommended_operating",
                "min": 3.234, "typ": 3.3, "max": 3.366, "unit": "V",
                "page": "p.3", "table": "Table 2 · Electrical Characteristics",
                "condition": "VIN=4.75–12V, IOUT=10mA, Tj=25°C",
            },
            {
                "name": "output_current_limit",
                "target_field": "max_current_ma",
                "rating_class": "recommended_operating",
                "min": None, "typ": None, "max": 1000, "unit": "mA",
                "page": "p.3", "table": "Table 2 · TO-252 Output Current",
                "condition": "TO-252 封装（大散热焊盘）, VIN=5.0V, Ta=25°C",
            },
            {
                "name": "input_voltage_abs_max",
                "target_field": "range_v",
                "rating_class": "absolute_maximum",
                "min": -0.3, "typ": None, "max": 15.0, "unit": "V",
                "page": "p.2", "table": "Table 1 · Absolute Maximum Ratings",
                "condition": "绝对最大额定值（不可作为推荐工作电压范围）",
            },
        ],
        "pins": {
            "1": {"name": "GND", "direction": "power", "max_current_ma": None, "abs_max_v": 0.3},
            "2": {"name": "VOUT", "direction": "power_out", "max_current_ma": 1000, "abs_max_v": 5.0},
            "3": {"name": "VIN", "direction": "power_in", "max_current_ma": 1000, "abs_max_v": 15.0},
        },
    },
    {
        "doc_id": "DS-REF-MP1584EN-SOIC8E",
        "part_number": "MP1584EN",
        "series": "MP1584",
        "manufacturer": "Monolithic Power Systems (结构化参考摘录)",
        "package": "SOIC-8E",
        "doc_version": "Rev. 1.0-Excerpt",
        "redistributable": True,
        "parameters": [
            {
                "name": "input_voltage_operating",
                "target_field": "range_v",
                "rating_class": "recommended_operating",
                "min": 4.5, "typ": 12.0, "max": 28.0, "unit": "V",
                "page": "p.4", "table": "Table 3 · Recommended Operating Conditions",
                "condition": "Ta=-40..85°C",
            },
            {
                "name": "output_current_limit",
                "target_field": "max_current_ma",
                "rating_class": "recommended_operating",
                "min": None, "typ": None, "max": 3.0, "unit": "A",
                "page": "p.4", "table": "Table 3 · Recommended Operating Conditions",
                "condition": "连续输出电流上限, 散热满足结温要求",
            },
            {
                "name": "input_voltage_abs_max",
                "target_field": "range_v",
                "rating_class": "absolute_maximum",
                "min": -0.3, "typ": None, "max": 30.0, "unit": "V",
                "page": "p.3", "table": "Table 1 · Absolute Maximum Ratings",
                "condition": "绝对最大输入电压（禁止作为工作区间）",
            },
        ],
        "pins": {
            "7": {"name": "VIN", "direction": "power_in", "max_current_ma": 3000, "abs_max_v": 30.0},
            "1": {"name": "SW", "direction": "power_out", "max_current_ma": 3000, "abs_max_v": 30.0},
            "5": {"name": "GND", "direction": "power", "max_current_ma": None, "abs_max_v": 0.3},
        },
    },
    {
        "doc_id": "DS-REF-STM32F103C8-LQFP48",
        "part_number": "STM32F103C8T6",
        "series": "STM32F103",
        "manufacturer": "STMicroelectronics (结构化参考摘录)",
        "package": "LQFP48",
        "doc_version": "DS5319 Rev. 18-Excerpt",
        "redistributable": True,
        "parameters": [
            {
                "name": "supply_voltage",
                "target_field": "range_v",
                "rating_class": "recommended_operating",
                "min": 2000, "typ": 3300, "max": 3600, "unit": "mV",
                "page": "p.35", "table": "Table 9 · General Operating Conditions",
                "condition": "VDD 推荐工作电压, Ta=-40..85°C",
            },
            {
                "name": "supply_voltage_abs_max",
                "target_field": "range_v",
                "rating_class": "absolute_maximum",
                "min": -0.3, "typ": None, "max": 4.0, "unit": "V",
                "page": "p.33", "table": "Table 6 · Voltage Characteristics (Abs Max)",
                "condition": "VDD - VSS 绝对最大额定值",
            },
            {
                "name": "operating_current",
                "target_field": "load_ma",
                "rating_class": "recommended_operating",
                "min": None, "typ": 36, "max": 50, "unit": "mA",
                "page": "p.39", "table": "Table 13 · Run Mode Current",
                "condition": "72 MHz, 全外设使能, VDD=3.3V, Ta=25°C",
            },
            {
                "name": "io_voh_min",
                "target_field": "voh_min_mv",
                "rating_class": "recommended_operating",
                "min": 2900, "typ": None, "max": None, "unit": "mV",
                "page": "p.66", "table": "Table 37 · Output Voltage Characteristics",
                "condition": "VDD=3.3V, IIO=8mA (VDD - 0.4V)",
            },
            {
                "name": "io_vol_max",
                "target_field": "vol_max_mv",
                "rating_class": "recommended_operating",
                "min": None, "typ": None, "max": 400, "unit": "mV",
                "page": "p.66", "table": "Table 37 · Output Voltage Characteristics",
                "condition": "VDD=3.3V, IIO=8mA",
            },
            {
                "name": "io_vih_min",
                "target_field": "vih_min_mv",
                "rating_class": "recommended_operating",
                "min": 2000, "typ": None, "max": None, "unit": "mV",
                "page": "p.65", "table": "Table 36 · I/O Static Characteristics",
                "condition": "VDD=3.3V, 标准 TTL/CMOS 输入门限",
            },
            {
                "name": "io_vil_max",
                "target_field": "vil_max_mv",
                "rating_class": "recommended_operating",
                "min": None, "typ": None, "max": 800, "unit": "mV",
                "page": "p.65", "table": "Table 36 · I/O Static Characteristics",
                "condition": "VDD=3.3V",
            },
            {
                "name": "io_vin_abs_max",
                "target_field": "vin_max_mv",
                "rating_class": "absolute_maximum",
                "min": None, "typ": None, "max": 5.5, "unit": "V",
                "page": "p.33", "table": "Table 6 · 5V-Tolerant Pin Abs Max",
                "condition": "FT 引脚极限耐压（不可直接作为常规电平预算替代推荐值）",
            },
        ],
        "pins": {
            "30": {"name": "PA9/USART1_TX", "direction": "io", "max_current_ma": 20, "five_v_tolerant": True, "abs_max_v": 5.5},
            "31": {"name": "PA10/USART1_RX", "direction": "io", "max_current_ma": 20, "five_v_tolerant": True, "abs_max_v": 5.5},
            "42": {"name": "PB6/I2C1_SCL", "direction": "io_od", "max_current_ma": 20, "five_v_tolerant": True, "abs_max_v": 5.5},
            "43": {"name": "PB7/I2C1_SDA", "direction": "io_od", "max_current_ma": 20, "five_v_tolerant": True, "abs_max_v": 5.5},
        },
    },
    {
        "doc_id": "DS-REF-STM32F103RB-LQFP64",
        "part_number": "STM32F103RBT6",
        "series": "STM32F103",
        "manufacturer": "STMicroelectronics (结构化参考摘录)",
        "package": "LQFP64",
        "doc_version": "DS5319 Rev. 18-Excerpt",
        "redistributable": True,
        "parameters": [
            {
                "name": "supply_voltage",
                "target_field": "range_v",
                "rating_class": "recommended_operating",
                "min": 2.0, "typ": 3.3, "max": 3.6, "unit": "V",
                "page": "p.35", "table": "Table 9 · General Operating Conditions",
                "condition": "VDD 推荐工作电压, Ta=-40..85°C",
            },
            {
                "name": "operating_current",
                "target_field": "load_ma",
                "rating_class": "recommended_operating",
                "min": None, "typ": 42, "max": 58, "unit": "mA",
                "page": "p.39", "table": "Table 13 · Run Mode Current (LQFP64)",
                "condition": "72 MHz, VDD=3.3V, Ta=25°C",
            },
        ],
        "pins": {
            "42": {"name": "PA9/USART1_TX", "direction": "io", "max_current_ma": 20, "five_v_tolerant": True, "abs_max_v": 5.5},
            "43": {"name": "PA10/USART1_RX", "direction": "io", "max_current_ma": 20, "five_v_tolerant": True, "abs_max_v": 5.5},
            "58": {"name": "PB6/I2C1_SCL", "direction": "io_od", "max_current_ma": 20, "five_v_tolerant": True, "abs_max_v": 5.5},
            "59": {"name": "PB7/I2C1_SDA", "direction": "io_od", "max_current_ma": 20, "five_v_tolerant": True, "abs_max_v": 5.5},
        },
    },
    {
        "doc_id": "DS-REF-SN65HVD230-SOIC8",
        "part_number": "SN65HVD230",
        "series": "SN65HVD23x",
        "manufacturer": "Texas Instruments (结构化参考摘录)",
        "package": "SOIC-8",
        "doc_version": "SLOS346P-Excerpt",
        "redistributable": True,
        "parameters": [
            {
                "name": "supply_voltage",
                "target_field": "range_v",
                "rating_class": "recommended_operating",
                "min": 3.0, "typ": 3.3, "max": 3.6, "unit": "V",
                "page": "p.5", "table": "Section 6.3 · Recommended Operating Conditions",
                "condition": "VCC 供电范围, Ta=-40..85°C",
            },
            {
                "name": "supply_voltage_abs_max",
                "target_field": "range_v",
                "rating_class": "absolute_maximum",
                "min": -0.3, "typ": None, "max": 6.0, "unit": "V",
                "page": "p.4", "table": "Section 6.1 · Absolute Maximum Ratings",
                "condition": "绝对最大供电电压（不可作为推荐工作条件）",
            },
            {
                "name": "supply_current_dominant",
                "target_field": "load_ma",
                "rating_class": "recommended_operating",
                "min": None, "typ": 10, "max": 17, "unit": "mA",
                "page": "p.6", "table": "Section 6.5 · Electrical Characteristics",
                "condition": "显性态（60Ω 负载）, VCC=3.3V",
            },
        ],
        "pins": {
            "3": {"name": "VCC", "direction": "power_in", "max_current_ma": 17, "abs_max_v": 6.0},
            "6": {"name": "CANL", "direction": "bus_io", "max_current_ma": 70, "abs_max_v": 16.0},
            "7": {"name": "CANH", "direction": "bus_io", "max_current_ma": 70, "abs_max_v": 16.0},
        },
    },
    {
        "doc_id": "DS-REF-BMP280-LGA8",
        "part_number": "BMP280",
        "series": "BMP280",
        "manufacturer": "Bosch Sensortec (结构化参考摘录)",
        "package": "LGA-8",
        "doc_version": "BST-BMP280-DS001-26-Excerpt",
        "redistributable": True,
        "parameters": [
            {
                "name": "supply_voltage",
                "target_field": "range_v",
                "rating_class": "recommended_operating",
                "min": 1710, "typ": 3300, "max": 3600, "unit": "mV",
                "page": "p.8", "table": "Table 2 · Operating Conditions",
                "condition": "VDD 推荐供电范围",
            },
            {
                "name": "supply_voltage_abs_max",
                "target_field": "range_v",
                "rating_class": "absolute_maximum",
                "min": -0.3, "typ": None, "max": 4.25, "unit": "V",
                "page": "p.8", "table": "Table 1 · Absolute Maximum Ratings",
                "condition": "绝对最大额定值",
            },
            {
                "name": "measurement_current",
                "target_field": "load_ma",
                "rating_class": "recommended_operating",
                "min": None, "typ": 720, "max": 1120, "unit": "uA",
                "page": "p.9", "table": "Table 2 · Peak Current During Pressure Measurement",
                "condition": "VDD=3.3V, 峰值采样电流（1120 µA = 1.12 mA）",
            },
        ],
        "pins": {
            "3": {"name": "SDI/SDA", "direction": "io_od", "max_current_ma": 10, "abs_max_v": 4.25},
            "4": {"name": "SCK/SCL", "direction": "in", "max_current_ma": 10, "abs_max_v": 4.25},
        },
    },
)


def lookup_builtin(part_number, package=None):
    """Find matching built-in excerpts by part number (and optional package)."""
    if not part_number:
        return []
    pn = part_number.strip().upper()
    pkg = package.strip().upper() if package else None
    exact = [d for d in BUILTIN_DATASHEETS if d["part_number"].upper() == pn]
    if pkg:
        pkg_exact = [d for d in exact if d["package"].upper() == pkg]
        if pkg_exact:
            return pkg_exact
    return exact
