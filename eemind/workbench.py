"""Local UI use cases. Only named examples or file contents enter the application."""
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from secrets import token_hex

from .replay import outcome_digest, pack, unpack
from .capture import capture, connector_options
from .bridge import available_projects
from .prepare import compact_draft, compact_snapshots
from .electrical import revise
from .harness import revise_harness
from .assembly import export_assembly, render_assembly
from .catalog import catalog_summary
from .selection import analyze_selection, export_selection
from .ampacity import analyze_ampacity, export_ampacity
from .routing import analyze_routing, export_routing
from .drawing import export_drawing
from .manufacturing import evaluate_manufacturing, export_manufacturing
from .testing import evaluate_test_plan, export_test_package
from .recognition import recognize_interfaces, export_recognition
from .datasheets import extract_datasheets, export_datasheets, apply_datasheet_decisions, write_datasheet_report
from .powertree import analyze_power_tree, export_power_tree, render_power_tree_svg
from .trace import topology_trace
from .diagnose import diagnose as run_diagnose, export_diagnosis
from .assistant import ask_assistant, export_assistant_reply, list_adapters
from .repair import RepairError, apply_repair, preview_repair, project_fingerprint, propose_repairs
from .compare import power_locks
from .contracts import check_replay, constraint_parts, parse_json, read_json, replay_source
from .eco import export_eco
from .review import review
from .solution import export_solution, _json
from .solver import solve, validate_scope
from .topology import build, projects
from .report import write_report
from .paths import output_root

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/phase2"
P8_EXAMPLES = EXAMPLES.parent / "p8"
CASES = [
    ("upgrade", "主控改版", "UART"),
    ("uart", "原版主控", "UART"),
    ("rewired", "线序修正", "UART"),
    ("uart-levels", "电平裕量", "UART"),
    ("i2c-addr-conflict", "地址冲突", "I²C"),
    ("i2c-addr-ok", "多总线寻址", "I²C"),
    ("i2c-addr-incomplete", "地址缺失", "I²C"),
    ("i2c", "总线直连", "I²C"),
    ("i2c-swap", "信号交叉", "I²C"),
    ("spi-swap", "数据线互换", "SPI"),
    ("spi", "四线直连", "SPI"),
    ("can", "双端终端", "CAN"),
    ("power-budget", "电流预算", "电源"),
    ("power-partial", "负载下限", "电源"),
    ("power-risk", "电压越界", "电源"),
    ("system", "五板拓扑", "系统"),
]
FILES = ("system.json", "boards.json", "assembly.html", "harness.csv", "eco.html", "eco.json", "changes.csv",
         "topology.html", "topology.json", "solution.html", "solution.json", "solved.json", "wiring.csv",
         "before.html", "before.json", "selection.json", "bom_draft.csv", "ampacity.json", "ampacity.csv",
         "routing.json", "routing.csv", "drawing.html", "drawing.json",
         "procurement_bom.csv", "cut_list.csv", "crimp_table.csv", "wire_labels.csv",
         "assembly_sop.html", "manufacturing.json",
         "continuity_table.csv", "miswire_matrix.csv", "test_record_template.json",
         "test_plan.json", "test_report.html",
         "muxrepair.json", "muxrepair.html", "repaired.ioc", "targets.json",
         "cubemx.json", "cubemx.csv", "cubemx.html", "pinmap.json",
         "pincheck.json", "pincheck.csv", "pincheck.html",
         "recognition.json", "recognition.csv", "recognition.html",
         "datasheet_extract.json", "datasheet_extract.csv", "datasheet_extract.html",
         "power_tree.json", "power_tree.csv", "power_tree.html",
         "diagnosis.json", "diagnosis.csv", "diagnosis.html",
         "assistant_reply.json", "assistant_reply.html",
         "repaired_system.json", "repair_diff.json", "repair_report.html")


def _input(text, name):
    if not isinstance(text, str):
        raise ValueError(f"请选择{name} JSON 文件")
    try:
        data = parse_json(text)
    except ValueError as exc:
        raise ValueError(f"{name}格式有误 · {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{name}必须是 JSON 对象")
    return data


def _optional_json(request, key, expected, label):
    if key not in request:
        return None
    value = request[key]
    if isinstance(value, str):
        try:
            value = parse_json(value)
        except ValueError as exc:
            raise ValueError(f"{label}格式有误 · {exc}") from exc
    if not isinstance(value, expected):
        kind = "对象" if expected is dict else "数组"
        raise ValueError(f"{label}必须是 JSON {kind}")
    return value


def _example(name):
    if name not in [c[0] for c in CASES]:
        raise ValueError("未知示例")
    return EXAMPLES / (name + ".json")


def manifest(request):
    if "case" in request:
        if "system" in request:
            raise ValueError("输入有歧义")
        return read_json(_example(request["case"]))
    return _input(request.get("system"), "系统清单")


def _constraints(request):
    value = request["constraints"]
    if isinstance(value, str):
        value = _input(value, "求解约束")
    constraint_parts(value)
    return value


def _inputs(request):
    spec = manifest(request)
    names = projects(spec)
    cfg = _constraints(request) if "constraints" in request else None
    check_replay(cfg, spec)
    return spec, names, cfg


def _graph(spec, snapshots, cfg):
    check_replay(cfg, spec, snapshots)
    graph = build(spec, snapshots)
    if cfg is not None:
        pins = {(p["board"], p["ref"], p["number"]) for p in graph["pins"]}
        validate_scope(cfg, pins, graph["wires"])
    return graph


@dataclass
class Session:
    spec: dict
    snapshots: dict
    directory: Path
    source: str
    replay_inputs: tuple | None = None


class Workbench:
    def __init__(self, config, artifacts=None):
        self.config = config
        self.artifacts = output_root() if artifacts is None else artifacts
        self.sessions = OrderedDict()
        self.pinned = None
        self.repair_previews = {}
        self.applied_previews = set()
        self.repair_undo = {}

    def pin(self, request):
        key = request.get("id")
        self._get(key)
        self.pinned = key
        return {"id": key}

    def _save(self, session):
        key = token_hex(16)
        self.sessions[key] = session
        if len(self.sessions) > 16:
            oldest = next(k for k in self.sessions if k != self.pinned)
            del self.sessions[oldest]
        return {"id": key, "source": session.source, "directory": str(session.directory.resolve()),
                "files": [f for f in FILES if (session.directory / f).is_file()]}

    def _get(self, key):
        if not isinstance(key, str) or key not in self.sessions:
            raise ValueError("结果已过期，请重新运行审查")
        self.sessions.move_to_end(key)
        return self.sessions[key]

    def _analysis_session(self, request):
        """Use the same detached power draft for analysis, previews and saved copies."""
        base = self._get(request.get("id"))
        if "power_tree" not in request:
            return base
        spec = dict(base.spec, power_tree=deepcopy(request["power_tree"]))
        return Session(spec, base.snapshots, base.directory, base.source)

    def artifact(self, key, filename):
        if filename not in FILES:
            raise ValueError("未知产物")
        folder = self._get(key).directory
        path = folder / filename
        if path.is_symlink() or not path.is_file():
            raise ValueError("产物不存在")
        return path

    def template(self, request):
        case = request.get("case")
        if case in ("p8-e2e-workbench", "p8-normal", "p8-conflict", "p8-incomplete"):
            return {"system": (P8_EXAMPLES / (case + ".json")).read_text(encoding="utf-8-sig"),
                    "snapshots": (P8_EXAMPLES / "p8-boards.json").read_text(encoding="utf-8-sig")}
        if case == "p7-e2e-harness":
            return {"system": (EXAMPLES / "p7-e2e-harness.json").read_text(encoding="utf-8-sig"),
                    "snapshots": (EXAMPLES / "p7-e2e-boards.json").read_text(encoding="utf-8-sig")}
        for prefix in ("debug", "pcb", "mating"):
            if case == prefix + "-layout":
                return {"system": (EXAMPLES / (prefix + "-layout.json")).read_text(encoding="utf-8-sig"),
                        "snapshots": (EXAMPLES / (prefix + "-boards.json")).read_text(encoding="utf-8-sig")}
        return {"system": _example(case).read_text(encoding="utf-8-sig"),
                "snapshots": (EXAMPLES / "boards.json").read_text(encoding="utf-8-sig")}

    def _wizard_data(self, request):
        source = request.get("source")
        if source == "sample":
            return read_json(EXAMPLES / "boards.json")
        if source == "offline":
            return _input(request.get("snapshots"), "网表快照")
        raise ValueError("请选择本地工程、快照或示例")

    def catalog(self, request):
        if request.get("source") != "eda":
            data = self._wizard_data(request)
            if not data or not all(isinstance(s, dict) and s.get("name") == n for n, s in data.items()):
                raise ValueError("请选择以工程名为键的 boards.json 快照")
            return sorted(data)
        # Only list names. Never launch the client or accept a browser-supplied path.
        return available_projects(self.config)

    def inspect_boards(self, request):
        spec = {"boards": request.get("boards")}
        names = projects(spec)
        if request.get("source") == "eda":
            if request.get("confirmed") != names or "snapshots" in request:
                raise ValueError("请核对并确认本次读取的嘉立创工程")
            if not set(names).issubset(self.catalog(request)):
                raise ValueError("本地工程列表已变化，请重新选择工程")
            snapshots, _ = capture(self.config, names, phase=7, **connector_options(spec))
        else:
            snapshots = self._wizard_data(request)
        graph, compact = compact_draft(spec, snapshots)
        summaries = {port: {k: value[k] for k in ("status", "source", "side", "rows", "cols", "message")
                            if k in value} for port, value in graph.get("layout_candidates", {}).items()}
        return {"snapshots": compact, "pad_summary": summaries, "boards": [
            {field: b[field] for field in ("id", "project", "selected", "drc_count")}
            for b in graph["boards"]]}

    def preflight(self, request):
        """Check the draft only. Never capture, save a session or write a report."""
        if set(request) == {"id", "constraints"}:
            session = self._get(request["id"])
            _graph(session.spec, session.snapshots, _constraints(request))
            return {"valid": True}
        spec, names, cfg = _inputs(request)
        if "snapshots" in request:
            _graph(spec, _input(request["snapshots"], "网表快照"), cfg)
        return dict(projects=names, wires=len(spec.get("wires", [])),
                    devices=len(spec.get("i2c_devices", [])),
                    declarations=len(spec.get("declarations", [])))

    def review(self, request):
        spec, names, cfg = _inputs(request)
        source = request.get("source")
        if source == "eda":
            if request.get("confirmed") != names:
                raise ValueError("请先核对并确认将要读取的嘉立创工程名")
            snapshots, folder = capture(self.config, names, phase=5, **connector_options(spec))
        elif source == "offline":
            snapshots = (read_json(EXAMPLES / "boards.json") if "case" in request
                         else _input(request.get("snapshots"), "网表快照"))
            folder = self.artifacts / datetime.now().strftime("ui-%Y%m%d-%H%M%S-%f")
        else:
            raise ValueError("请选择离线快照或嘉立创客户端")
        graph = _graph(spec, snapshots, cfg)
        if source == "offline":
            folder.mkdir(parents=True)
        graph["review"] = review(graph)
        write_report(_json(folder / "topology.json", graph))
        return dict(self._save(Session(spec, snapshots, folder, source)), graph=graph, evidence=topology_trace(graph),
                    power_locks=power_locks(graph))

    def electrical(self, request):
        """Preview is read-only. Saving creates an independent offline session."""
        if request.get("action") not in ("preview", "save"):
            raise ValueError("请选择预览或保存")
        base = self._get(request.get("id"))
        spec, graph = revise(base.spec, base.snapshots, request.get("changes"))
        if request["action"] == "preview":
            return {"review": graph["review"]}
        compact = compact_snapshots(graph, base.snapshots)
        replay = build(spec, compact)
        replay["review"] = review(replay)
        if (replay["pins"] != graph["pins"] or replay["review"] != graph["review"]
                or replay.get("layout_candidates") != graph.get("layout_candidates")):
            raise ValueError("快照回放结果与原审查不一致")
        folder = self.artifacts / datetime.now().strftime("electrical-%Y%m%d-%H%M%S-%f")
        folder.mkdir(parents=True)
        _json(folder / "system.json", spec)
        _json(folder / "boards.json", compact)
        write_report(_json(folder / "topology.json", replay))
        if replay["wires"]:
            export_assembly(folder, replay)
        return dict(self._save(Session(spec, compact, folder, "offline")), graph=replay, evidence=topology_trace(replay),
                    power_locks=power_locks(replay), system=json.dumps(spec, ensure_ascii=False, indent=2),
                    snapshots=json.dumps(compact, ensure_ascii=False))

    def harness(self, request):
        """Preview wire/spec edits read-only; saving creates an isolated verified offline copy."""
        if request.get("action") not in ("preview", "save"):
            raise ValueError("请选择预览或保存")
        base = self._get(request.get("id"))
        spec, graph = revise_harness(base.spec, base.snapshots,
                                     request.get("wires"), request.get("harness"))
        if request["action"] == "preview":
            return {"graph": graph, "power_locks": power_locks(graph)}
        compact = compact_snapshots(graph, base.snapshots)
        replay = build(spec, compact)
        replay["review"] = review(replay)
        if (replay["pins"] != graph["pins"] or replay["wires"] != graph["wires"]
                or replay["review"] != graph["review"]
                or replay.get("layout_candidates") != graph.get("layout_candidates")
                or replay.get("harness") != graph.get("harness")):
            raise ValueError("快照回放结果与原审查不一致")
        folder = self.artifacts / datetime.now().strftime("harness-%Y%m%d-%H%M%S-%f")
        folder.mkdir(parents=True)
        _json(folder / "system.json", spec)
        _json(folder / "boards.json", compact)
        write_report(_json(folder / "topology.json", replay))
        if replay["wires"]:
            export_assembly(folder, replay)
        return dict(self._save(Session(spec, compact, folder, "offline")), graph=replay, evidence=topology_trace(replay),
                    power_locks=power_locks(replay), system=json.dumps(spec, ensure_ascii=False, indent=2),
                    snapshots=json.dumps(compact, ensure_ascii=False))

    def assembly(self, request):
        """Generate printable assembly drawing and cut-list CSV for an active session."""
        base = self._get(request.get("id"))
        views = request.get("views")
        if views is not None and not isinstance(views, dict):
            raise ValueError("views 必须是连接器观察方向对象")
        graph = build(base.spec, base.snapshots)
        graph["review"] = review(graph)
        # Validate wires and views before touching the filesystem.
        render_assembly(graph, views)
        folder = base.directory / datetime.now().strftime("assembly-%Y%m%d-%H%M%S-%f")
        folder.mkdir()
        summary = export_assembly(folder, graph, views)
        return dict(self._save(Session(base.spec, base.snapshots, folder, base.source)), summary=summary)

    @staticmethod
    def _engineering_spec(base, request):
        """Build an isolated working copy shared by all engineering tabs."""
        spec = dict(base.spec)
        harness = dict(spec.get("harness") or {})
        for key in ("selection", "ampacity", "routing", "process"):
            if key not in request:
                continue
            if request[key] is None:
                harness.pop(key, None)
            else:
                harness[key] = request[key]
        if harness:
            spec["harness"] = harness
        else:
            spec.pop("harness", None)
        return spec

    def select(self, request):
        """Run P7.8 connector & wire selection and optional draft BOM export."""
        base = self._get(request.get("id"))
        spec = self._engineering_spec(base, request)
        graph = build(spec, base.snapshots)
        graph["review"] = review(graph)
        if request.get("export"):
            folder = base.directory / datetime.now().strftime("select-%Y%m%d-%H%M%S-%f")
            folder.mkdir()
            report = export_selection(folder, graph)
            return dict(self._save(Session(spec, base.snapshots, folder, base.source)),
                        selection=report, catalog=catalog_summary())
        return {"selection": analyze_selection(graph), "catalog": catalog_summary()}

    def ampacity(self, request):
        """Run P7.9 wire ampacity & voltage drop analysis and optional export."""
        base = self._get(request.get("id"))
        spec = self._engineering_spec(base, request)
        graph = build(spec, base.snapshots)
        graph["review"] = review(graph)
        if request.get("export"):
            folder = base.directory / datetime.now().strftime("ampacity-%Y%m%d-%H%M%S-%f")
            folder.mkdir()
            report = export_ampacity(folder, graph)
            return dict(self._save(Session(spec, base.snapshots, folder, base.source)), ampacity=report)
        return {"ampacity": analyze_ampacity(graph)}

    def route(self, request):
        """Run P7.10 spatial routing & length estimation with linked P7.9 voltage drop."""
        base = self._get(request.get("id"))
        spec = self._engineering_spec(base, request)
        graph = build(spec, base.snapshots)
        graph["review"] = review(graph)
        if request.get("export"):
            folder = base.directory / datetime.now().strftime("route-%Y%m%d-%H%M%S-%f")
            folder.mkdir()
            report = export_routing(folder, graph)
            return dict(self._save(Session(spec, base.snapshots, folder, base.source)), routing=report)
        return {"routing": analyze_routing(graph)}

    def drawing(self, request):
        """Generate P7.11 printable multi-branch harness engineering drawing."""
        base = self._get(request.get("id"))
        spec = self._engineering_spec(base, request)
        views = request.get("views")
        graph = build(spec, base.snapshots)
        graph["review"] = review(graph)
        folder = base.directory / datetime.now().strftime("drawing-%Y%m%d-%H%M%S-%f")
        folder.mkdir()
        model = export_drawing(folder, graph, views)
        return dict(self._save(Session(spec, base.snapshots, folder, base.source)), drawing=model)

    def manufacture(self, request):
        """Evaluate P7.12 manufacturing readiness and export verified production files."""
        base = self._get(request.get("id"))
        views = request.get("views")
        spec = self._engineering_spec(base, request)
        graph = build(spec, base.snapshots)
        graph["review"] = review(graph)
        mode = request.get("mode", "preview")
        if mode == "preview":
            return {"manufacturing": evaluate_manufacturing(graph, views)}
        if mode not in ("confirmed", "draft"):
            raise ValueError("未知生产包模式")
        confirmed_only = mode == "confirmed"
        # Validate gate before creating output directory!
        pkg = evaluate_manufacturing(graph, views)
        if confirmed_only and not pkg["confirmed_ready"]:
            raise ValueError(f"{pkg['release_label']}：{'；'.join(pkg['conflicts'] or pkg['incomplete'])}")
        folder = base.directory / datetime.now().strftime("mfg-%Y%m%d-%H%M%S-%f")
        folder.mkdir()
        exported = export_manufacturing(folder, graph, views, confirmed_only=confirmed_only, force_draft=mode == "draft")
        return dict(self._save(Session(spec, base.snapshots, folder, base.source)), manufacturing=exported)

    def testplan(self, request):
        """Generate P7.13 continuity & miswire test plan and evaluate actual/fixture records."""
        base = self._get(request.get("id"))
        records = request.get("records")
        spec = self._engineering_spec(base, request)
        graph = build(spec, base.snapshots)
        graph["review"] = review(graph)
        if request.get("export"):
            folder = base.directory / datetime.now().strftime("testplan-%Y%m%d-%H%M%S-%f")
            folder.mkdir()
            report = export_test_package(folder, graph, records)
            return dict(self._save(Session(spec, base.snapshots, folder, base.source)), testplan=report)
        return {"testplan": evaluate_test_plan(graph, records)}

    def muxrepair(self, request):
        from .muxrepair import preview, export_repair
        base = self._get(request.get("id"))
        action = request.get("action", "preview")
        if action not in ("preview", "apply"):
            raise ValueError("未知复用修复操作")
        hardware = request.get("hardware", False)
        if type(hardware) is not bool:
            raise ValueError("hardware 必须为 JSON 布尔值")
        graph = build(base.spec, base.snapshots) if hardware else None
        report, candidate = preview(request.get("ioc"), request.get("locks", []), graph=graph,
                                    snapshots=base.snapshots if hardware else None,
                                    controller=request.get("controller"), targets=_optional_json(request, "targets", dict, "目标配置"))
        if action == "preview":
            return {"muxrepair": report}
        folder = base.directory / datetime.now().strftime("muxrepair-%Y%m%d-%H%M%S-%f")
        saved = export_repair(folder, report, candidate, apply=True,
                              confirmed=request.get("confirmed"), preview_id=request.get("preview_id"),
                              graph=graph, snapshots=base.snapshots if hardware else None)
        return dict(self._save(Session(base.spec, base.snapshots, folder, base.source)), muxrepair=saved)

    def cubemx(self, request):
        from .cubemx import analyze_ioc, export_cubemx
        base = self._get(request.get("id"))
        if request.get("matrix_only") is True:
            result = analyze_ioc(request.get("ioc"), matrix_only=True)
        else:
            graph = build(base.spec, base.snapshots)
            result = analyze_ioc(request.get("ioc"), graph, base.snapshots, request.get("controller"),
                                 _optional_json(request, "targets", dict, "目标配置"))
        if request.get("export") is True:
            folder = base.directory / datetime.now().strftime("cubemx-%Y%m%d-%H%M%S-%f")
            export_cubemx(folder, result)
            return dict(self._save(Session(base.spec, base.snapshots, folder, base.source)), cubemx=result)
        return {"cubemx": result}

    def pincheck(self, request):
        from .pincheck import check_pins, export_pincheck
        base = self._get(request.get("id"))
        config = _input(request.get("pinmap"), "引脚配置")
        graph = build(base.spec, base.snapshots)
        result = check_pins(graph, base.snapshots, config, request.get("firmware"))
        if request.get("export") is True:
            folder = base.directory / datetime.now().strftime("pincheck-%Y%m%d-%H%M%S-%f")
            export_pincheck(folder, result)
            return dict(self._save(Session(base.spec, base.snapshots, folder, base.source)), pincheck=result)
        return {"pincheck": result}

    def recognize(self, request):
        """Run P8.1 intelligent interface recognition and optional export."""
        base = self._get(request.get("id"))
        graph = build(base.spec, base.snapshots)
        graph["review"] = review(graph)
        if request.get("export"):
            folder = base.directory / datetime.now().strftime("recognize-%Y%m%d-%H%M%S-%f")
            folder.mkdir()
            report = export_recognition(folder, graph, base.snapshots)
            return dict(self._save(Session(base.spec, base.snapshots, folder, base.source)), recognition=report)
        return {"recognition": recognize_interfaces(graph, base.snapshots)}

    def datasheet(self, request):
        """Run P8.2 datasheet extraction, accept/reject preview, save copy, or export."""
        base = self._analysis_session(request)
        extra_docs = _optional_json(request, "datasheets", list, "资料摘录")
        decisions = request.get("decisions", {})
        action = request.get("action", "preview")
        spec = dict(base.spec)
        if extra_docs is not None:
            spec["datasheets"] = extra_docs
        docs = spec.get("datasheets", [])
        if action == "apply":
            new_spec, new_graph, report, applied = apply_datasheet_decisions(
                spec, base.snapshots, decisions,
                overwrite_existing=request.get("overwrite_existing", False),
            )
            if new_spec == self._get(request.get("id")).spec:
                raise ValueError("没有需要写入的变更，未生成副本")
            compact = compact_snapshots(new_graph, base.snapshots)
            folder = self.artifacts / datetime.now().strftime("datasheet-%Y%m%d-%H%M%S-%f")
            folder.mkdir(parents=True)
            _json(folder / "system.json", new_spec)
            _json(folder / "boards.json", compact)
            write_report(_json(folder / "topology.json", new_graph))
            write_datasheet_report(folder, report)
            return dict(
                self._save(Session(new_spec, compact, folder, "offline")),
                graph=new_graph, evidence=topology_trace(new_graph),
                power_locks=power_locks(new_graph),
                datasheet=report,
                applied=applied,
                system=json.dumps(new_spec, ensure_ascii=False, indent=2),
                snapshots=json.dumps(compact, ensure_ascii=False),
            )
        graph = build(spec, base.snapshots)
        graph["review"] = review(graph)
        if request.get("export"):
            folder = base.directory / datetime.now().strftime("datasheet-%Y%m%d-%H%M%S-%f")
            folder.mkdir()
            report = export_datasheets(folder, graph, base.snapshots, docs, decisions=decisions)
            return dict(self._save(Session(spec, base.snapshots, folder, base.source)), datasheet=report)
        return {"datasheet": extract_datasheets(graph, base.snapshots, docs, decisions=decisions)}

    def powertree(self, request):
        """Run P8.3 cross-board power tree analysis with optional parameter override and export."""
        base = self._analysis_session(request)
        spec = base.spec
        graph = build(spec, base.snapshots)
        graph["review"] = review(graph)
        if request.get("export"):
            folder = base.directory / datetime.now().strftime("powertree-%Y%m%d-%H%M%S-%f")
            folder.mkdir()
            report = export_power_tree(folder, graph, spec, extended=True)
            return dict(self._save(Session(spec, base.snapshots, folder, base.source)),
                        powertree=report, svg=render_power_tree_svg(report))
        report = analyze_power_tree(graph, spec)
        return {"powertree": report, "svg": render_power_tree_svg(report)}

    def diagnose(self, request):
        """Run P8.4 fresh multi-source fault diagnosis and optional export."""
        base = self._analysis_session(request)
        spec = base.spec
        graph = build(spec, base.snapshots)
        graph["review"] = review(graph)
        if request.get("export"):
            folder = base.directory / datetime.now().strftime("diagnose-%Y%m%d-%H%M%S-%f")
            folder.mkdir()
            report = export_diagnosis(folder, graph, spec, base.snapshots)
            return dict(self._save(Session(spec, base.snapshots, folder, base.source)), diagnosis=report)
        return {"diagnosis": run_diagnose(graph, spec, base.snapshots)}

    def assistant(self, request):
        """Run P8.5 optional multi-model assistant (strictly read-only; secrets never stored)."""
        base = self._analysis_session(request)
        graph = build(base.spec, base.snapshots)
        graph["review"] = review(graph)
        if request.get("action") == "adapters":
            return {"adapters": list_adapters()}
        reply = ask_assistant(
            graph,
            request.get("query") or "总结当前工程审查与诊断结果",
            spec=base.spec,
            snapshots=base.snapshots,
            enabled=request.get("enabled", False),
            adapter=request.get("adapter") or "offline_rule",
            allow_external_upload=request.get("allow_external_upload", False),
            api_key=request.get("api_key"),
            endpoint=request.get("endpoint"),
            model=request.get("model"),
            timeout_s=float(request.get("timeout_s", 10.0)),
            external_text=request.get("external_text"),
        )
        if request.get("export"):
            folder = base.directory / datetime.now().strftime("ask-%Y%m%d-%H%M%S-%f")
            folder.mkdir()
            export_assistant_reply(folder, reply)
            return dict(self._save(Session(base.spec, base.snapshots, folder, base.source)),
                        reply=reply, adapters=list_adapters())
        return {"reply": reply, "adapters": list_adapters()}

    def repair(self, request):
        """P8.6 safe auto-repair workflow: propose -> preview -> apply -> undo (isolated copies only)."""
        action = request.get("action", "propose")
        base = self._analysis_session(request)
        if action == "propose":
            extra_locked = request.get("extra_locked")
            ds_dec = request.get("datasheet_decisions")
            bundle = propose_repairs(base.spec, base.snapshots, extra_locked=extra_locked, datasheet_decisions=ds_dec)
            return {
                "base_fingerprint": bundle["base_fingerprint"],
                "diagnosis_before": bundle["diagnosis_before"],
                "proposals": bundle["proposals"],
                "can_undo": request.get("id") in self.repair_undo,
            }
        if action == "preview":
            prev = preview_repair(
                base.spec, base.snapshots,
                proposal_id=request.get("proposal_id"),
                extra_locked=request.get("extra_locked"),
                datasheet_decisions=request.get("datasheet_decisions"),
            )
            self.repair_previews[prev["preview_id"]] = prev
            return {"preview": {k: v for k, v in prev.items() if not k.startswith("_")}}
        if action == "cancel":
            pid = request.get("preview_id")
            if pid:
                self.repair_previews.pop(pid, None)
            return {"cancelled": True, "original_untouched": True}
        if action == "apply":
            pid = request.get("preview_id")
            if not pid or pid not in self.repair_previews:
                raise ValueError("未找到对应的修复预览，请先生成预览")
            prev = self.repair_previews[pid]
            folder = self.artifacts / datetime.now().strftime("repair-%Y%m%d-%H%M%S-%f")
            applied = apply_repair(
                base.spec, base.snapshots, prev,
                confirmed=request.get("confirmed", False),
                applied_preview_ids=self.applied_previews,
                export_dir=folder,
            )
            saved_meta = self._save(Session(applied["repaired_spec"], applied["repaired_snapshots"], folder, "offline"))
            # Copy system.json alias so standard Exports download works seamlessly too
            _json(folder / "system.json", applied["repaired_spec"])
            saved_meta["files"] = [f for f in FILES if (folder / f).is_file()]
            self.repair_undo[saved_meta["id"]] = {
                "prev_spec": deepcopy(base.spec),
                "prev_snapshots": deepcopy(base.snapshots),
                "prev_source": base.source,
                "preview_id": pid,
            }
            return dict(
                saved_meta,
                graph=applied["repaired_graph"], evidence=topology_trace(applied["repaired_graph"]),
                power_locks=power_locks(applied["repaired_graph"]),
                record=applied["record"],
                can_undo=True,
                system=json.dumps(applied["repaired_spec"], ensure_ascii=False, indent=2),
                snapshots=json.dumps(applied["repaired_snapshots"], ensure_ascii=False),
            )
        if action == "undo":
            sid = request.get("id")
            if sid not in self.repair_undo:
                raise ValueError("当前副本没有可撤销的 P8.6 修复记录")
            entry = self.repair_undo.pop(sid)
            restored_spec = entry["prev_spec"]
            restored_snaps = entry["prev_snapshots"]
            graph = build(restored_spec, restored_snaps)
            graph["review"] = review(graph)
            folder = self.artifacts / datetime.now().strftime("undo-%Y%m%d-%H%M%S-%f")
            folder.mkdir(parents=True)
            _json(folder / "system.json", restored_spec)
            _json(folder / "boards.json", restored_snaps)
            write_report(_json(folder / "topology.json", graph))
            saved_meta = self._save(Session(restored_spec, restored_snaps, folder, "offline"))
            return dict(
                saved_meta,
                undone=True,
                graph=graph, evidence=topology_trace(graph),
                power_locks=power_locks(graph),
                system=json.dumps(restored_spec, ensure_ascii=False, indent=2),
                snapshots=json.dumps(restored_snaps, ensure_ascii=False),
            )
        raise ValueError(f"未知修复操作 {action!r}")

    def replay(self, request):
        if set(request) == {"id"}:
            inputs = self._get(request["id"]).replay_inputs
            if inputs is None:
                raise ValueError("请先求解再导出复现文件")
            return {"file": pack(*inputs)}
        if set(request) != {"file"}:
            raise ValueError("复现文件不能与其他输入混用")
        data, expected = unpack(request["file"])
        info = self.preflight(data)
        return dict(data, projects=info["projects"], expected=expected)

    def solve(self, request):
        original = self._get(request.get("id"))
        constraints = request.get("constraints")
        if isinstance(constraints, str):
            constraints = _input(constraints, "求解约束")
        result = solve(original.spec, original.snapshots, constraints)
        folder = original.directory / datetime.now().strftime("solve-%Y%m%d-%H%M%S-%f")
        folder.mkdir()
        export_solution(folder, original.spec, original.snapshots, result)
        spec = original.spec
        if result["status"] == "solved":
            spec = read_json(folder / "solved.json")
        session = Session(spec, original.snapshots, folder, original.source,
                          (original.spec, original.snapshots, result))
        response = dict(self._save(session), solution=result, outcome=outcome_digest(result),
                        replay=replay_source(original.spec, original.snapshots))
        if result["status"] == "solved":
            response["graph"] = read_json(folder / "topology.json")
            response["evidence"] = topology_trace(response["graph"])
        return response

    def compare(self, request):
        target = self._get(request.get("id"))
        choice = request.get("baseline")
        if not isinstance(choice, dict) or set(choice) not in ({"id"}, {"case"}):
            raise ValueError("请选择已审查的基线或内置示例")
        if "id" in choice:
            baseline = self._get(choice["id"])
            old, snaps, source = baseline.spec, baseline.snapshots, baseline.source
        else:
            old, snaps, source = manifest(choice), read_json(EXAMPLES / "boards.json"), "offline"
        constraints = _constraints(request) if "constraints" in request else None
        folder = target.directory / datetime.now().strftime("eco-%Y%m%d-%H%M%S-%f")
        folder.mkdir()
        data = export_eco(folder, old, snaps, target.spec, target.snapshots, constraints, (source, target.source))
        return dict(self._save(Session(target.spec, target.snapshots, folder, target.source)), eco=data)
