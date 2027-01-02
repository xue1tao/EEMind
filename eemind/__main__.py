"""Read an EEMind sample or assemble a multi-board topology."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .bridge import Bridge, locate_project
from .netlist import pins_for, check_connections
from .capture import capture, connector_options
from .topology import build, projects
from .report import write_report
from .contracts import read_constraints, read_json
from .review import review
from .solver import solve
from .solution import export_solution
from .assembly import export_assembly
from .selection import analyze_selection, export_selection
from .ampacity import analyze_ampacity, export_ampacity
from .routing import analyze_routing, export_routing
from .drawing import build_drawing_model, export_drawing
from .manufacturing import evaluate_manufacturing, export_manufacturing
from .testing import evaluate_test_plan, export_test_package
from .recognition import recognize_interfaces, export_recognition
from .datasheets import extract_datasheets, export_datasheets
from .powertree import export_power_tree
from .trace import topology_trace
from .diagnose import diagnose as run_diagnose, export_diagnosis
from .assistant import ask_assistant, export_assistant_reply
from .repair import RepairError, apply_repair, preview_repair, propose_repairs
from .paths import output_root

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/phase1"
SYSTEM = EXAMPLE.parent / "phase2"


def cubemx_cli(args):
    from datetime import datetime
    from .cubemx import analyze_ioc, export_cubemx, read_ioc

    text = read_ioc(args.ioc)
    graph = snapshots = None
    if args.system:
        spec = read_json(args.system)
        default = "p8-boards.json" if args.system.resolve().parent == EXAMPLE.parent / "p8" else "boards.json"
        snapshots = read_json(args.snapshots or args.system.with_name(default))
        graph = build(spec, snapshots)
    targets = read_json(args.targets) if args.targets else None
    if args.targets and not isinstance(targets, dict):
        raise ValueError("目标配置必须是 JSON 对象")
    if args.repair_mux:
        from .muxrepair import preview, export_repair
        report, candidate = preview(text, args.lock_pin, graph=graph, snapshots=snapshots,
                                    controller=args.controller, targets=targets)
        folder = output_root() / datetime.now().strftime("muxrepair-%Y%m%d-%H%M%S-%f")
        export_repair(folder, report, candidate, apply=args.apply, confirmed=args.confirm,
                      preview_id=args.preview_id, graph=graph, snapshots=snapshots)
        print("STM32:", report["status"], report["reason"], (folder / "muxrepair.html").resolve())
        if report.get("preview_id"):
            print("Preview ID:", report["preview_id"])
        codes = {"ready": 0, "unchanged": 0, "blocked": 2, "unknown": 3}
        return codes[report["status"]] if args.strict else 0
    report = analyze_ioc(text, graph, snapshots, args.controller, targets, matrix_only=args.matrix_only)
    folder = output_root() / datetime.now().strftime("cubemx-%Y%m%d-%H%M%S-%f")
    export_cubemx(folder, report)
    print("CubeMX:", report["status"], report["counts"], (folder / "cubemx.html").resolve())
    return {"ok": 0, "conflict": 2, "unknown": 3}[report["status"]] if args.strict else 0


def analyze(args):
    spec = read_json(args.system)
    names = projects(spec)
    constraints = read_constraints(args.constraints) if args.mode == "solve" else None
    if args.from_eda:
        snapshots, output = capture(args.config, names, phase=4 if args.mode == "solve" else 2,
                                    **connector_options(spec))
    else:
        resolved_sys = args.system.resolve()
        if resolved_sys == SYSTEM / "p7-e2e-harness.json":
            default_name = "p7-e2e-boards.json"
        elif resolved_sys.parent == EXAMPLE.parent / "p8":
            default_name = "p8-boards.json"
        else:
            default_name = "boards.json"
        path = args.snapshots or args.system.with_name(default_name)
        snapshots = read_json(path)
        output = None
    if output is None:
        from datetime import datetime
        prefix = {"solve": "solve", "assembly": "assembly", "select": "select", "ampacity": "ampacity", "route": "route", "drawing": "drawing", "manufacture": "manufacture", "testplan": "testplan", "pincheck": "pincheck", "recognize": "recognize", "datasheet": "datasheet", "powertree": "powertree", "diagnose": "diagnose", "ask": "ask", "repair": "repair"}.get(args.mode, "replay")
        output = output_root() / datetime.now().strftime(prefix + "-%Y%m%d-%H%M%S-%f")
        if args.mode not in ("assembly", "select", "ampacity", "route", "drawing", "manufacture", "testplan", "pincheck", "recognize", "datasheet", "powertree", "diagnose", "ask", "repair"):
            output.mkdir(parents=True)
    if args.mode == "pincheck":
        from .pincheck import check_pins, export_pincheck
        firmware = args.firmware.read_text(encoding="utf-8-sig") if args.firmware else None
        report = check_pins(build(spec, snapshots), snapshots, read_json(args.pinmap), firmware)
        export_pincheck(output, report)
        print("Pincheck:", report["status"], report["counts"], (output / "pincheck.html").resolve())
        return {"ok": 0, "conflict": 2, "unknown": 3}[report["status"]] if args.strict else 0
    if args.mode == "repair":
        cfg = read_constraints(args.constraints) if args.constraints else None
        ds_dec = read_json(args.decisions) if args.decisions else None
        bundle = propose_repairs(spec, snapshots, constraints=cfg, datasheet_decisions=ds_dec)
        if not bundle["proposals"]:
            print("Status: no_proposals 当前工程无需自动修复")
            return 0
        prev = preview_repair(spec, snapshots, proposal_id=args.proposal,
                              constraints=cfg, datasheet_decisions=ds_dec)
        if args.apply:
            if not args.confirm:
                print("已取消：应用修复到副本必须显式传入 --confirm（原文件保持不变）。")
                return 3
            if not prev["can_apply"]:
                print(f"拒绝应用 ({prev['status']}): {prev['reason']}")
                return 2 if prev["status"] in ("lock_conflict", "blocked_new_risk", "unsolvable") else 3
            applied = apply_repair(spec, snapshots, prev, confirmed=True, export_dir=output)
            print("RepairedSystem:", (output / "repaired_system.json").resolve())
            print("Report:", (output / "repair_report.html").resolve())
            print("Diff:", (output / "repair_diff.json").resolve())
            print("Applied:", applied["record"]["preview_id"],
                  "resolved:", len(applied["record"]["resolved_risks"]),
                  "remaining:", len(applied["record"]["remaining_risks"]),
                  "invalidated:", len(applied["record"]["invalidated_records"]))
            if args.strict and applied["record"]["remaining_risks"]:
                return 2
            return 0
        output.mkdir(parents=True, exist_ok=True)
        pub = {k: v for k, v in prev.items() if not k.startswith("_")}
        pjson = output / "repair_preview.json"
        pjson.write_text(json.dumps(pub, ensure_ascii=False, indent=2), encoding="utf8")
        print("Preview:", pjson.resolve())
        print("Proposal:", prev["proposal_id"], "status:", prev["status"], "can_apply:", prev["can_apply"])
        print("Reason:", prev["reason"])
        if args.strict and not prev["can_apply"]:
            return 2 if prev["status"] in ("lock_conflict", "blocked_new_risk", "unsolvable") else 3
        return 0
    if args.mode == "ask":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        reply = ask_assistant(
            graph, args.query or "总结当前工程审查与诊断结果",
            spec=spec, snapshots=snapshots,
            enabled=args.enable_ai,
            adapter=args.adapter,
            allow_external_upload=args.allow_upload,
            endpoint=args.endpoint,
            model=args.model,
            timeout_s=args.timeout,
        )
        output.mkdir(parents=True, exist_ok=True)
        export_assistant_reply(output, reply)
        print("Assistant:", (output / "assistant_reply.json").resolve())
        print("Report:", (output / "assistant_reply.html").resolve())
        print("Mode:", reply["mode"], "actual:", reply["actual_adapter"],
              "kind:", reply["execution_kind"], "fallback:", reply["fallback_used"])
        print("Answer:", reply["result"]["answer"])
        return 0
    if args.mode == "diagnose":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        report = run_diagnose(graph, spec, snapshots)
        output.mkdir(parents=True, exist_ok=True)
        export_diagnosis(output, graph, spec, snapshots)
        print("Diagnosis:", (output / "diagnosis.json").resolve())
        print("Report:", (output / "diagnosis.html").resolve())
        print("Status:", report["overall_status"], "total:", report["counts"]["total"],
              "P0:", report["counts"]["P0"], "P1:", report["counts"]["P1"], "P2:", report["counts"]["P2"],
              "dedup_saved:", report["counts"]["dedup_saved"])
        if args.strict:
            if report["overall_status"] == "fault":
                return 2
            if report["overall_status"] != "healthy":
                return 3
        return 0
    if args.mode == "powertree":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        output.mkdir(parents=True, exist_ok=True)
        report = export_power_tree(output, graph, spec, extended=args.evidence)
        if args.evidence:
            for finding in report["findings"]:
                print(finding["id"], finding["reason"], finding["action"])
        print("PowerTree:", (output / "power_tree.json").resolve())
        print("Report:", (output / "power_tree.html").resolve())
        print("Status:", report["overall_status"], "domains:", report["counts"]["domains"],
              "converters:", report["counts"]["converters"],
              "overloads:", report["counts"]["overloads"],
              "backfeed:", report["counts"]["backfeed_risks"],
              "cycles:", report["counts"]["cycles"],
              "unknowns:", report["counts"]["unknowns"])
        if args.strict:
            if report["overall_status"] == "error":
                return 2
            if report["overall_status"] != "ok":
                return 3
        return 0
    if args.mode == "datasheet":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        docs = list(spec.get("datasheets") or [])
        if args.datasheet:
            loaded = read_json(args.datasheet)
            docs.extend(loaded if isinstance(loaded, list) else [loaded])
        decisions = read_json(args.decisions) if args.decisions else None
        report = extract_datasheets(graph, snapshots, docs, decisions=decisions)
        output.mkdir(parents=True, exist_ok=True)
        export_datasheets(output, graph, snapshots, docs, decisions=decisions)
        print("Datasheets:", (output / "datasheet_extract.json").resolve())
        print("Report:", (output / "datasheet_extract.html").resolve())
        print("Status:", report["overall_status"], "candidates:", report["counts"]["candidates"],
              "conflicts:", report["counts"]["conflicts"], "missing:", report["counts"]["missing_data"],
              "pending:", report["counts"]["pending"])
        if report["decision_errors"]:
            print("Decision errors:", len(report["decision_errors"]), report["decision_errors"][0])
        if args.strict:
            if report["overall_status"] == "conflict":
                return 2
            if report["overall_status"] != "verified":
                return 3
        return 0
    if args.mode == "recognize":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        report = recognize_interfaces(graph, snapshots)
        output.mkdir(parents=True, exist_ok=True)
        export_recognition(output, graph, snapshots)
        print("Recognition:", (output / "recognition.json").resolve())
        print("Report:", (output / "recognition.html").resolve())
        print("Status:", report["overall_status"], "interfaces:", report["counts"]["interfaces"],
              "conflicts:", report["counts"]["conflict_pins"],
              "incomplete:", report["counts"]["incomplete_interfaces"],
              "candidates:", report["counts"]["candidate_pins"])
        if args.strict:
            if report["overall_status"] == "conflict":
                return 2
            if report["overall_status"] != "confirmed_match":
                return 3
        return 0
    if args.mode == "testplan":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        records = read_json(args.records) if args.records else None
        report = evaluate_test_plan(graph, records)
        output.mkdir(parents=True, exist_ok=True)
        export_test_package(output, graph, records)
        print("TestPlan:", (output / "test_plan.json").resolve())
        print("Report:", (output / "test_report.html").resolve())
        print("Status:", report["overall_status"], "origin:", report["data_origin"],
              "defects:", report["counts"]["defects"], "untested:", report["counts"]["untested_total"])
        if args.strict:
            if report["overall_status"] == "fail":
                return 2
            if report["overall_status"] != "pass":
                return 3
        return 0
    if args.mode == "manufacture":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        pkg = evaluate_manufacturing(graph)
        if args.strict:
            if pkg["release_status"] == "blocked_conflict":
                print(f"严格模式拦截：{'；'.join(pkg['conflicts'])}")
                return 2
            if pkg["release_status"] != "confirmed":
                print(f"严格模式拦截：{'；'.join(pkg['incomplete'])}")
                return 3
        output.mkdir(parents=True, exist_ok=True)
        exported = export_manufacturing(output, graph, confirmed_only=args.strict)
        print("Manufacturing:", (output / "manufacturing.json").resolve())
        print("SOP:", (output / "assembly_sop.html").resolve())
        print("Status:", exported["release_status"], "verified:", exported["verification"]["passed"],
              "cut_mm:", exported["verification"]["cut_total_mm"])
        return 0
    if args.mode == "drawing":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        model = build_drawing_model(graph)
        if args.strict:
            if model["drawing_status"] == "error":
                print(f"严格模式拒绝：存在 {model['review_summary']['errors']} 项审查冲突。")
                return 2
            if model["drawing_status"] != "confirmed":
                print(f"严格模式拒绝：存在 {len(model['unconfirmed_items'])} 项工艺或审查待确认项。")
                return 3
        output.mkdir(parents=True, exist_ok=True)
        export_drawing(output, graph)
        print("Drawing:", (output / "drawing.html").resolve())
        print("Data:", (output / "drawing.json").resolve())
        print("Status:", model["drawing_status"], "branches:", len(model["branches"]),
              "unconfirmed:", len(model["unconfirmed_items"]))
        return 0
    if args.mode == "route":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        report = analyze_routing(graph)
        if args.strict:
            if report["counts"]["manual_short"] or report["linked_ampacity"]["counts"]["over_limit"]:
                print("严格模式拒绝：存在人工确认线长短于路径长度，或联动压降/载流超限。")
                return 2
            if report["counts"]["missing_placement"] or not report["wires"]:
                print(f"严格模式拒绝：缺少 {len(report['missing_boards'])} 块板卡的共同坐标系安装位置。")
                return 3
        output.mkdir(parents=True, exist_ok=True)
        export_routing(output, graph)
        print("Routing:", (output / "routing.json").resolve())
        print("CSV:", (output / "routing.csv").resolve())
        print("Status:", report["status"], "wires:", len(report["wires"]),
              "missing_boards:", len(report["missing_boards"]),
              "linked_ampacity:", report["linked_ampacity"]["status"])
        return 0
    if args.mode == "ampacity":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        report = analyze_ampacity(graph)
        if args.strict:
            if report["counts"]["over_limit"]:
                print(f"严格模式拒绝：存在 {report['counts']['over_limit']} 根导线载流或压降超限。")
                return 2
            if report["counts"]["insufficient"] or not report["wires"]:
                print(f"严格模式拒绝：存在 {report['counts']['insufficient']} 根导线缺少载流/压降核对资料。")
                return 3
        output.mkdir(parents=True, exist_ok=True)
        export_ampacity(output, graph)
        print("Ampacity:", (output / "ampacity.json").resolve())
        print("CSV:", (output / "ampacity.csv").resolve())
        print("Status:", report["status"], "wires:", len(report["wires"]),
              "over_limit:", report["counts"]["over_limit"], "insufficient:", report["counts"]["insufficient"])
        return 0
    if args.mode == "select":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        report = analyze_selection(graph)
        if args.strict:
            if report["counts"]["incompatible"]:
                print(f"严格模式拒绝：存在 {report['counts']['incompatible']} 个不兼容连接器选型。")
                return 2
            if report["counts"]["insufficient"] or report["counts"]["candidate"] or not report["ports"]:
                print(
                    f"严格模式拒绝：存在 {report['counts']['insufficient']} 个资料不足、"
                    f"{report['counts']['candidate']} 个候选未核实项。"
                )
                return 3
        output.mkdir(parents=True, exist_ok=True)
        export_selection(output, graph)
        print("Selection:", (output / "selection.json").resolve())
        print("BOM:", (output / "bom_draft.csv").resolve())
        print("Status:", report["status"], "ports:", len(report["ports"]), "bom_items:", len(report["bom"]))
        return 0
    if args.mode == "assembly":
        graph = build(spec, snapshots)
        graph["review"] = review(graph)
        errors = sum(r["status"] == "error" for r in graph["review"])
        unknown = sum(r["status"] == "unknown" for r in graph["review"])
        if args.strict:
            if errors:
                print(f"严格模式拒绝导出装配图：存在 {errors} 项审查冲突。")
                return 2
            if unknown or not graph["wires"] or not graph["review"]:
                print(f"严格模式拒绝导出装配图：存在 {unknown} 项待确认或未声明跨板导线。")
                return 3
        if not graph["wires"]:
            raise ValueError("清单中没有跨板导线，无法生成线束装配图")
        output.mkdir(parents=True, exist_ok=True)
        summary = export_assembly(output, graph)
        print("Assembly:", (output / "assembly.html").resolve())
        print("Cutlist:", (output / "harness.csv").resolve())
        print("Status:", summary["status"], "wires:", len(graph["wires"]),
              "errors:", summary["errors"], "unknown:", summary["unknown"])
        return 0
    if args.mode == "solve":
        result = solve(spec, snapshots, constraints)
        export_solution(output, spec, snapshots, result)
        print("Solution:", (output / "solution.json").resolve())
        print("Report:", (output / "solution.html").resolve())
        if result["status"] != "solved":
            print(result["status"], result["reason"])
            for code, reason in result.get("issues", {}).items():
                print(code, reason)
            return 2 if result["status"] == "unsatisfiable" else 3
        print("solved | changed:", result["changed"], "added:", result["added"])
        for row in result["mapping"]:
            print(row["action"], "/".join(row["left"]), "->", "/".join(row["right"]))
        print("Verified:", (output / "solved.json").resolve())
        return 0
    graph = build(spec, snapshots)
    graph["review"] = review(graph)
    if args.evidence:
        graph["evidence"] = topology_trace(graph)
        for item in graph["evidence"]:
            for check in item["checks"]:
                print(check["id"], check["action"] or check["reason"])
    path = output / "topology.json"
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf8")
    if json.loads(path.read_text(encoding="utf8")) != graph:
        raise OSError("Topology export verification failed")
    print("Topology:", path.resolve())
    print("Report:", write_report(path).resolve())
    print("Boards:", len(graph["boards"]), "pins:", len(graph["pins"]),
          "local nets:", len(graph["local_nets"]), "wires:", len(graph["wires"]),
          "groups:", len(graph["groups"]), "unresolved:", len(graph["unresolved"]))
    errors = sum(r["status"] == "error" for r in graph["review"])
    unknown = sum(r["status"] == "unknown" for r in graph["review"])
    print("Review items:", len(graph["review"]), "errors:", errors, "unknown:", unknown)
    if not graph["wires"]:
        print("未声明跨板导线，无法完成跨板检查。")
    for row in graph["review"]:
        prefix = (f"对插({row['rotation_deg']}°)" if row.get("kind") == "mating" else
                  f"I2C({'+'.join(f'G{g:02}' for g in row['groups'])})"
                  if row.get("kind") == "i2c_bus" else f"G{row['group']:02}")
        for item in row["findings"]:
            print(f"{prefix} {item['code']} {item['reason']}")
    if args.strict:
        if errors:
            return 2
        if unknown or not graph["wires"] or not graph["review"]:
            return 3
    return 0


def verify(snapshot, expected):
    pins = pins_for(snapshot["netlist"], list(expected))
    check_connections(pins, expected)
    for ref in expected:
        part = snapshot["source"][ref]
        names = sorted((p.number, p.name) for p in pins if p.ref == ref)
        if (sorted((p["pinNumber"], p["pinName"]) for p in part["pins"]) != names
                or part["mirror"] is not (ref == "J1")):
            raise ValueError(f"Source geometry differs for {ref}")
    if snapshot["drc"] != []:
        raise ValueError(f"Review DRC: {snapshot['drc']}")
    return pins


def prepare(args):
    from .prepare import draft, export_draft, from_netlists
    spec = draft(args.project, args.connector)
    if args.from_eda:
        snapshots, _ = capture(args.config, projects(spec), phase=7, **connector_options(spec))
    elif args.netlist:
        snapshots = from_netlists(spec, args.netlist)
        print("独立网表无法核实工程身份、图页和 DRC，请核对文件与板卡的对应关系。")
    else:
        if args.snapshots.resolve().suffix.lower() in {".eprj", ".eprj2", ".eprj3"}:
            raise ValueError("请使用 --from-eda 采集工程，--snapshots 仅接收快照 JSON")
        snapshots = read_json(args.snapshots)
    folder, graph = export_draft(spec, snapshots)
    for board in graph["boards"]:
        print(board["id"], board["project"], board["selection"], *board["selected"])
    print("Boards:", len(graph["boards"]), "pins:", len(graph["pins"]),
          "unresolved:", len(graph["unresolved"]))
    for filename in ("system.json", "boards.json", "connectors.csv"):
        print((folder / filename).resolve())
    if graph.get("layout_candidates"):
        for port, entry in graph["layout_candidates"].items():
            print(port, entry["source"], entry["status"], entry.get("message") or
                  f"{entry['rows']} × {entry['cols']}，缺位 {entry['gaps']}")
        print((folder / "layout-candidates.json").resolve())
        print("识别结果需核对插接面和键位，尚未写入装配布局。")
    print("仅生成草稿。请核实候选连接器，按实际线束填写 wires 后再审查。")
    return 0


def main():
    import sys
    if sys.argv[1:2] == ["mcp"]:
        from .mcp_server import serve
        return serve(sys.argv[2:])
    from . import protocol
    if sys.argv[1:2] and sys.argv[1] in protocol.OPERATIONS:
        return protocol.run(sys.argv[1:])
    parser = argparse.ArgumentParser(description=__doc__, epilog="Agent: capabilities, doctor, explain, verify (--json), mcp --help")
    parser.add_argument("mode", choices=["cubemx", "replay", "live", "topology", "solve", "compare", "ui", "check", "prepare", "assembly", "select", "ampacity", "route", "drawing", "manufacture", "testplan", "pincheck", "recognize", "datasheet", "powertree", "diagnose", "ask", "repair"])
    parser.add_argument("--project", action="append", default=[], metavar="ID=PROJECT",
                        help="Board instance for prepare (repeat for multiple boards)")
    parser.add_argument("--connector", action="append", default=[], metavar="ID=REF",
                        help="Select a connector for prepare (repeat to select more)")
    parser.add_argument("--baseline", type=Path, help="Previous system manifest for compare")
    parser.add_argument("--baseline-snapshots", type=Path, help="Separate baseline snapshot file")
    parser.add_argument("--port", type=int, help="Loopback port for ui (default: automatic)")
    parser.add_argument("--no-browser", action="store_true", help="Print UI address without opening a tab")
    parser.add_argument("--system", type=Path)
    parser.add_argument("--constraints", type=Path, help="Pin scope and fixed pairs for solve or compare")
    parser.add_argument("--records", type=Path, help="Measured continuity/miswire records JSON for testplan")
    parser.add_argument("--datasheet", type=Path, help="Structured datasheet excerpt JSON for datasheet mode")
    parser.add_argument("--decisions", type=Path, help="Per-candidate accept/reject decisions JSON for datasheet mode")
    parser.add_argument("--query", type=str, help="Natural language question for ask mode")
    parser.add_argument("--adapter", type=str, default="offline_rule", help="Adapter name for ask mode")
    parser.add_argument("--enable-ai", action="store_true", help="Explicitly opt into model adapter for ask mode")
    parser.add_argument("--allow-upload", action="store_true", help="Explicitly authorize uploading sanitized summary to external API")
    parser.add_argument("--endpoint", type=str, help="Optional custom endpoint URL for ask mode")
    parser.add_argument("--model", type=str, help="Optional model identifier for ask mode")
    parser.add_argument("--timeout", type=float, default=10.0, help="HTTP timeout in seconds for ask mode")
    parser.add_argument("--proposal", type=str, help="Proposal ID (e.g. REP-001) for repair mode")
    parser.add_argument("--apply", action="store_true", help="Apply previewed repair into an isolated output copy")
    parser.add_argument("--confirm", action="store_true", help="Explicit user confirmation required with --apply")
    parser.add_argument("--strict", action="store_true", help="Exit 2 on conflict, 3 on incomplete review")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--from-eda", action="store_true")
    source.add_argument("--snapshots", type=Path)
    source.add_argument("--netlist", action="append", default=[], metavar="ID=FILE",
                        help="JLCEDA 2.0.0 JSON netlist for prepare (one per project)")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--pinmap", type=Path, help="Pincheck role and endpoint bindings JSON")
    parser.add_argument("--firmware", type=Path, help="Override pinmap constants with a UTF-8 declarations file")
    parser.add_argument("--repair-mux", action="store_true", help="Preview STM32 pin reassignment")
    parser.add_argument("--lock-pin", action="append", default=[], help="Reserve a pin for --repair-mux")
    parser.add_argument("--preview-id", help="Confirm a specific STM32 reassignment preview")
    parser.add_argument("--matrix-only", action="store_true", help="Check STM32 package and alternate functions without board data")
    parser.add_argument("--ioc", type=Path, help="STM32CubeMX file or project directory")
    parser.add_argument("--controller", help="CubeMX board ID / MCU reference")
    parser.add_argument("--targets", type=Path, help="CubeMX explicit pin-to-endpoint JSON")
    parser.add_argument("--evidence", action="store_true", help="Export extended power-tree or topology JSON with evidence")
    args = parser.parse_args()
    if args.evidence and args.mode not in ("powertree", "topology"):
        parser.error("--evidence requires powertree or topology")
    if args.repair_mux and args.mode != "cubemx":
        parser.error("--repair-mux requires cubemx")
    if not args.repair_mux and (args.lock_pin or args.preview_id):
        parser.error("--lock-pin and --preview-id require --repair-mux")
    if args.mode == "cubemx":
        if args.repair_mux and args.matrix_only:
            parser.error("--repair-mux already checks the matrix")
        if (args.apply or args.confirm or args.preview_id) and not (
                args.repair_mux and args.apply and args.confirm and args.preview_id):
            parser.error("Use --repair-mux --apply --confirm --preview-id ID together")
        if not args.ioc or args.from_eda or args.netlist or args.project or args.connector or args.constraints:
            parser.error("cubemx requires --ioc and uses offline snapshots")
        if args.matrix_only and (args.system or args.snapshots or args.controller or args.targets):
            parser.error("--matrix-only uses only --ioc")
        if not args.system and (args.snapshots or args.controller or args.targets):
            parser.error("Hardware mapping requires --system")
        try:
            return cubemx_cli(args)
        except (OSError, ValueError, RuntimeError) as exc:
            parser.exit(1, f"CubeMX import failed: {exc}\n")
    if args.ioc or args.controller or args.targets or args.matrix_only:
        parser.error("--ioc / --controller / --targets require cubemx")
    if args.mode == "pincheck" and not (args.pinmap and args.system):
        parser.error("pincheck requires --system and --pinmap")
    if args.mode != "pincheck" and (args.pinmap or args.firmware):
        parser.error("--pinmap / --firmware require pincheck")
    if args.mode != "prepare" and (args.project or args.connector or args.netlist):
        parser.error("--project, --connector and --netlist require prepare")
    # Pure offline commands also run under a stripped Windows launcher environment.
    if args.config is None and (args.from_eda or args.mode in {"live", "check", "ui"}):
        try:
            args.config = Path.home() / "Documents/LCEDA-Pro/config.json"
        except RuntimeError:
            if args.from_eda or args.mode == "live":
                parser.exit(1, "Cannot locate the user profile. Provide --config for EDA access.\n")
    if args.mode == "check":
        if (args.system or args.baseline or args.baseline_snapshots or args.constraints or
                args.from_eda or args.snapshots or args.strict or args.port is not None or args.no_browser):
            parser.error("check only accepts --config")
        from .diagnostics import check
        return check(EXAMPLE.parents[1], args.config)
    if args.mode != "compare" and (args.baseline or args.baseline_snapshots):
        parser.error("--baseline and --baseline-snapshots require compare")
    if args.mode == "ui":
        if args.system or args.constraints or args.from_eda or args.snapshots or args.strict:
            parser.error("Use the UI to select data and constraints")
        if args.port is not None and not 0 <= args.port <= 65535:
            parser.error("Invalid port")
        from .ui import serve
        try:
            return serve(args.config, args.port or 0, args.no_browser)
        except OSError as exc:
            parser.exit(1, f"Cannot start EEMind UI: {exc}\n")
    if args.port is not None or args.no_browser:
        parser.error("--port and --no-browser require ui mode")
    if args.mode == "prepare":
        if (not args.project or not (args.from_eda or args.snapshots or args.netlist) or
                args.system or args.constraints or args.strict):
            parser.error("prepare requires --project ID=PROJECT and --from-eda, --netlist or --snapshots")
        try:
            return prepare(args)
        except (ValueError, OSError, RuntimeError) as exc:
            parser.exit(1, f"Preparation failed: {exc}\n")
    if args.mode == "compare":
        if not args.baseline or not args.system:
            parser.error("compare requires --baseline and --system")
        from .eco import compare_cli
        try:
            return compare_cli(args)
        except (ValueError, OSError, RuntimeError) as exc:
            parser.exit(1, f"Comparison failed: {exc}\n")
    if args.mode == "solve" and (not args.system or not args.constraints):
        parser.error("solve requires --system and --constraints")
    if args.constraints and args.mode not in ("solve", "repair"):
        parser.error("--constraints requires solve or repair")
    if args.mode in ("topology", "solve", "assembly", "select", "ampacity", "route", "drawing", "manufacture", "testplan", "pincheck", "recognize", "datasheet", "powertree", "diagnose", "ask", "repair"):
        args.system = args.system or SYSTEM / "system.json"
        try:
            return analyze(args)
        except (ValueError, OSError, RuntimeError) as exc:
            parser.exit(1, f"Input or capture failed: {exc}\n")
    if args.from_eda or args.snapshots or args.strict or args.system:
        parser.error("Source selection requires topology mode")
    expected = json.loads((EXAMPLE / "expected.json").read_text(encoding="utf8"))
    if args.mode == "replay":
        data = json.loads((EXAMPLE / "netlist.json").read_text(encoding="utf8"))
        pins = pins_for(data, list(expected))
        check_connections(pins, expected)
    else:
        root, project = locate_project(args.config)
        bridge = Bridge(root)
        snapshot = bridge.read(project)
        pins = verify(snapshot, expected)
        report = {"project": project.stem, "doc": snapshot["doc"], "drc": snapshot["drc"],
                  "pins": [asdict(p) for p in pins]}
        out = bridge.run / "verified.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        if json.loads(out.read_text(encoding="utf8")) != report:
            raise OSError("Export verification failed")
        print("Report:", out)
    for p in pins:
        print(f"{p.ref}.{p.number}  {p.name}  {p.net}  {p.supplier_part}")
    print(f"{args.mode} OK: {len(pins)} pins, {len({p.net for p in pins})} nets")


if __name__ == "__main__":
    raise SystemExit(main())
