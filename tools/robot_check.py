"""P9.2 offline robot audit. Input facts and hypothetical harnesses stay separate."""
import argparse
from datetime import datetime
from html import escape
import json
from pathlib import Path

from eemind.contracts import read_json
from eemind.topology import build
from eemind.pincheck import check_pins, export_pincheck
from eemind.diagnose import diagnose

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/p92/evidence.json"


def connected(parts, net):
    return sorted(f"{ref}.{pin}" for ref, p in parts.items()
                  for pin, name in p["nets"].items() if name == net)


def inputs(data):
    spec = dict(boards=[], wires=[], declarations=[])
    snapshots = {}
    for board, source in data["boards"].items():
        j = source["parts"]["J1"]
        project = "LFR-" + board
        spec["boards"].append(dict(id=board, project=project, connectors=["J1"]))
        pins = {k: dict(number=k, name="Pin_" + k, net=v) for k, v in j["nets"].items()}
        component = dict(props=dict(Designator="J1", FootprintName=j["footprint"]), pinInfoMap=pins)
        snapshots[project] = dict(name=project, schematic="KiCad PCB J1", geometry={"J1": j["geometry"]},
                                  netlist=dict(version="2.0.0", components={"J1": component}))
        for num, signal in (("1", "SOURCE" if board == "main" else "SINK"), ("2", "GND")):
            spec["declarations"].append(dict(endpoint=[board, "J1", num], net=j["nets"][num],
                                             protocol="POWER", signal=signal,
                                             source="P9.2 假设 · 依据上游供电说明和 PCB 网络名，未实测"))
    return spec, snapshots


def pinmap(data):
    channels = data["firmware"]["channels"]
    return dict(firmware="const int sensorPins[] = {" + ", ".join(map(str, channels)) + "};",
                bindings=[dict(role=f"CH{i+1}", controller=["main", "A1"],
                               symbol=f"sensorPins[{i}]", target=["sensor", "J1", str(i+4)])
                          for i in range(len(channels))])


def audit(data, order=tuple(range(1, 17))):
    if sorted(order) != list(range(1, 17)):
        raise ValueError("Expected a permutation of 16 pins")
    spec, snapshots = inputs(data)
    boards = data["boards"]
    main, sensor = (boards[k]["parts"] for k in ("main", "sensor"))
    fw = data["firmware"]
    pico = main["A1"]
    snapshots["LFR-main"]["netlist"]["components"]["A1"] = {
        "props": {"Designator": "A1", "FootprintName": pico["footprint"]},
        "pinInfoMap": {num: dict(number=num, name=pico["functions"][num], net=net)
                       for num, net in pico["nets"].items()},
    }
    gpio = {int(f[4:].split("_")[0]): pico["nets"][p] for p, f in pico["functions"].items() if f.startswith("GPIO")}
    if len(fw["channels"]) != 12 or len(set(fw["channels"])) != 12:
        raise ValueError("Expected 12 distinct sensor inputs")
    expected = {"/" + str(i): gpio[g] for i, g in enumerate(fw["channels"], 1)}
    expected.update({"+3.3V": "/3V3_OUT", "GND": "GND", "/E": "/G12", "/SW": "/G13"})
    rows = []
    for i, j in enumerate(order, 1):
        left = main["J1"]["nets"][str(i)]
        right = sensor["J1"]["nets"][str(j)]
        spec["wires"].append([["main", "J1", str(i)], ["sensor", "J1", str(j)]])
        state = "match" if expected.get(right) == left else "mismatch"
        rows.append(dict(main=i, sensor=j, left=left, right=right, state=state))
    graph = build(spec, snapshots)
    diag = diagnose(graph, spec, snapshots)
    grids = {}
    for port, value in graph["layout_candidates"].items():
        if value["status"] != "candidate":
            raise ValueError(f"{port} geometry unavailable")
        grids[port] = value["layout"]
    drift = {}
    for name, board in boards.items():
        pcb, sch = board["parts"], board["schematic"]
        drift[name] = dict(pcb_only=sorted(pcb.keys() - sch.keys()), sch_only=sorted(sch.keys() - pcb.keys()),
                           footprint=sorted(k for k in pcb.keys() & sch.keys() if pcb[k]["footprint"] != sch[k]))
    routes = {}
    for group in ("encoder", "motor"):
        for role, number in fw[group].items():
            net = gpio[number]
            routes[role] = dict(gpio=number, net=net, endpoints=connected(main, net))
    pin_report = check_pins(graph, snapshots, pinmap(data))
    result = dict(pin_counts=pin_report["counts"], revision=data["revision"], assumption="J1 pin permutation, unverified",
                  pcb_counts={k: len(b["parts"]) for k, b in boards.items()}, drift=drift, routes=routes,
                  cathodes=connected(sensor, "/E"), rows=rows, grids=grids,
                  mismatches=[r["main"] for r in rows if r["state"] != "match"],
                  status=diag["overall_status"], codes=sorted({c for d in diag["diagnoses"] for c in d["rule_codes"]}))
    return result, spec, snapshots

def check(data):
    report, spec, boards = audit(data)
    cases = {"swap_supply": [2, 1, *range(3, 17)], "swap_channels": [1, 2, 3, 5, 4, *range(6, 17)],
             "reverse": list(range(16, 0, -1))}
    report["injected"] = {}
    for key, order in cases.items():
        row = audit(data, order)[0]
        report["injected"][key] = {k: row[k] for k in ("status", "codes", "mismatches", "pin_counts")}
    routes = report["routes"]
    sensor = data["boards"]["sensor"]["parts"]
    detectors = [p for p in sensor.values() if p["value"] == "TCRT5000"]
    if len(detectors) != 12 or any(p["nets"].get("CATH") != "/E" for p in detectors):
        raise ValueError("Unexpected TCRT5000 array")
    for i in range(1, 13):
        cap = sensor[f"C{i}"]["nets"]
        if cap["2"] != f"/{i}" or cap["1"] != sensor[f"U{i}"]["nets"]["COLL"]:
            raise ValueError(f"Channel {i} RC mapping changed")
    if report["drift"] != {
        "main": dict(pcb_only=[], sch_only=[], footprint=[]),
        "sensor": dict(pcb_only=["SW"], sch_only=["H3", "H4", "SW2"], footprint=[]),
    }:
        raise ValueError("Unexpected schematic/board differences")
    if (report["mismatches"] or report["status"] != "incomplete"
            or "PT-MISSING-LOAD" not in report["codes"]
            or report["pcb_counts"] != {"main": 20, "sensor": 40}
            or len(report["grids"]) != 2
            or len(report["cathodes"]) != 13
            or "J1.3" not in routes["ENCODER_LEFT_A"]["endpoints"]
            or "TB6612FNG_R1.8" not in routes["ENCODER_RIGHT_A"]["endpoints"]
            or "Motor2.3" not in routes["BIN1"]["endpoints"]
            or "Motor4.3" not in routes["BIN2"]["endpoints"]
            or routes["STBY"]["endpoints"] != ["A1.29"]):
        raise ValueError("Robot evidence has changed; review the pinned reference")
    for port, grid in report["grids"].items():
        row = [str(i) for i in range(1, 17)]
        if grid["grid"] != [row if port == "main/J1" else row[::-1]] or grid["pitch_mm"] != [2.54, None]:
            raise ValueError("Unexpected connector geometry")
    injected = report["injected"]
    if (report["pin_counts"]["ok"] != 12 or injected["swap_channels"]["pin_counts"]["conflict"] != 2
            or injected["reverse"]["pin_counts"]["conflict"] != 12
            or "PT-GND-SHORT" not in injected["swap_supply"]["codes"]
            or injected["swap_supply"]["status"] != "fault"
            or injected["swap_channels"]["mismatches"] != [4, 5]
            or injected["reverse"]["mismatches"] != list(range(1, 17))):
        raise ValueError("Fault injection mismatch")
    return report, spec, boards


def render(report):
    pins = "".join(f"<tr><td>{r['main']}</td><td>{escape(r['left'])}</td><td>{escape(r['right'])}</td></tr>"
                   for r in report["rows"])
    routes = "".join(f"<tr><td>{escape(role)}</td><td>{r['gpio']}</td><td>{escape(' · '.join(r['endpoints']))}</td></tr>"
                     for role, r in report["routes"].items())
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EEMind · 循迹机器人复验</title>
<style>
body{{margin:auto;padding:4vw;max-width:1060px;background:#f1f5fa;color:#172c46;font:16px/1.6 'Microsoft YaHei',sans-serif}}
header,section{{padding:20px;background:white;border-radius:16px}}header{{background:#112741;color:white}}
h1{{font-size:clamp(23px,3vw,32px)}}h2{{font-size:19px}}strong,header a{{color:#64efcf}}
main{{display:grid;grid-template-columns:2fr 3fr;gap:16px;margin:16px 0}}
table{{border-collapse:collapse;width:100%;text-align:left;font-size:14px}}td,th{{padding:6px;border-bottom:1px solid #dbe4ee;overflow-wrap:anywhere}}
p{{overflow-wrap:anywhere}}@media(max-width:800px){{main{{grid-template-columns:100%}}section{{padding:12px}}}}
</style><header><strong>EEMind　/　P9.2　·　离线审查</strong>
<h1>循迹机器人　主控板与传感阵列</h1>
<p>两块 PCB 共 60 个封装。J1 为单排 16 针，间距 2.54 mm。主板顶层与阵列底层的器件面针序相反。实际线束待核对，负载未知，不能据此放行。</p>
<a href="report.json">核验数据</a>　<a href="system.json">假设接线清单</a>　<a href="boards.json">接口快照</a></header>
<main><section><h2>J1 同号直连假设</h2><table><tr><th>针号</th><th>主板</th><th>阵列</th></tr>{pins}</table>
<p>按固件数组顺序，GPIO0 至 GPIO11 对应通道 1 至 12。/E 与 /SW 的用途和线序需另行核对。</p></section>
<section><h2>固件常量与主板焊盘网络</h2>
<table><tr><th>固件名称</th><th>GPIO</th><th>同网端点</th></tr>{routes}</table>
<p>左编码器输入指向 J1.3。若同号直连，该针连接阵列的 12 个 CATH 端。右编码器输入指向驱动排针。请核实是否另有跳线或固件版本差异。</p>
<p>BIN1、BIN2 指向 Motor2、Motor4，STBY 仅见主控焊盘。阵列原理图独有 H3、H4、SW2，PCB 独有 SW，需核对版本和位号。</p>
<h2>通用引脚审查</h2><p><a href="pincheck.html">查看 12 路 GPIO 路径</a> · <a href="pinmap.json">下载绑定配置</a></p>
<p>按同号直连假设，12 路映射一致。通道互换时通用引脚检查定位 2 处偏差，整排反接时为 12 处。其余 4 针由专项检查覆盖。</p>
<h2>三个构造反例</h2><p>互换 1、2 针触发 PT-GND-SHORT。互换 4、5 针出现两处通道偏差。整排反向出现 16 处偏差。后两项使用本案例的预期线序核对，通用诊断仍为资料不足。</p></section></main>
<p>来源　bsce26023/Line-Following-Robot · {escape(report['revision'])} · MIT。仅核对工程文件和假设接线，未测量实物、未运行固件。</p></html>"""


def export(folder):
    data = read_json(DATA)
    report, system, boards = check(data)
    folder.mkdir(parents=True)
    for name, value in (("report", report), ("system", system), ("boards", boards), ("pinmap", pinmap(data))):
        path = folder / (name + ".json")
        path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf8")
        if read_json(path) != value:
            raise ValueError(f"Read-back failed for {name}")
    graph = build(read_json(folder / "system.json"), read_json(folder / "boards.json"))
    if len(graph["pins"]) != 32 or len(graph["wires"]) != 16:
        raise ValueError("Unexpected J1 round trip")
    export_pincheck(folder, check_pins(graph, boards, read_json(folder / "pinmap.json")))
    page = folder / "index.html"
    page.write_text(render(report), encoding="utf8")
    if page.read_text(encoding="utf8") != render(report):
        raise ValueError("HTML read-back failed")
    return page


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / datetime.now().strftime("robot-%Y%m%d-%H%M%S-%f"))
    print(export(parser.parse_args().out))
