"""Read-only tools bound to one operator-selected revision at startup."""
from .compare import compare
from .contracts import input_digest, read_constraints, read_json
from .harness import sync_harness
from .powertree import analyze_power_tree
from .review import review
from .solver import solve
from .topology import build
from .trace import topology_trace

TOOLS = {
    "inspect_project": "列出预绑定工程的板、针脚与约束可用性",
    "review_topology": "审查原接线并返回逐条证据",
    "analyze_power_tree": "核算供电路径、未知值和可增载量",
    "solve_harness": "仅按预绑定约束求解，不解除锁定",
    "compare_revision": "对照基线与当前清单，分别复核旧线和新线",
    "explain_finding": "用审查或电源报告的诊断 ID 查询原始证据",
    "verify_wiring": "重新求解并独立审查候选线束，未求解时不生成候选",
    "export_report": "返回内存 JSON 报告，包含原接线和供电证据，不写磁盘",
}


def describe(name):
    fields = {"id": {"type": "string", "minLength": 1}} if name == "explain_finding" else {}
    return dict(name=name, description=TOOLS[name], annotations={"readOnlyHint": True, "openWorldHint": False},
                inputSchema=dict(type="object", properties=fields, required=list(fields), additionalProperties=False))


def inspect_wires(spec, boards):
    graph = build(spec, boards)
    rows = graph["review"] = review(graph)
    states = {r["status"] for r in rows}
    status = ("error" if "error" in states else "no_conflict"
              if states == {"no_conflict"} and graph["wires"] else "unknown")
    return graph, dict(status=status, review=rows, evidence=topology_trace(graph))


class Project:
    def __init__(self, args):
        self.spec, self.boards = read_json(args.system), read_json(args.snapshots)
        self.cfg = read_constraints(args.constraints) if args.constraints else None
        self.old = read_json(args.baseline) if args.baseline else None
        self.old_boards = read_json(args.baseline_snapshots) if args.baseline_snapshots else self.boards
        self.revision = input_digest([self.spec, self.boards, self.cfg, self.old, self.old_boards])

    def call(self, name, args):
        if name not in TOOLS or not isinstance(args, dict) or set(args) != set(describe(name)["inputSchema"]["required"]):
            raise ValueError("Invalid tool or arguments")
        graph, top = inspect_wires(self.spec, self.boards)
        if name == "inspect_project":
            return dict(boards=[b["id"] for b in graph["boards"]],
                        pins=[{k: p[k] for k in ("board", "ref", "number", "net")} for p in graph["pins"]],
                        constraints=self.cfg is not None, baseline=self.old is not None)
        if name == "review_topology":
            return top
        if name == "compare_revision":
            if self.old is None:
                raise ValueError("Missing --baseline")
            return compare(self.old, self.old_boards, self.spec, self.boards, self.cfg)
        if name in ("solve_harness", "verify_wiring"):
            if self.cfg is None:
                raise ValueError("Missing --constraints")
            result = solve(self.spec, self.boards, self.cfg)
            if name == "solve_harness" or result["status"] != "solved":
                return result
            trial = sync_harness(self.spec, result["wires"], result["mapping"])
            return inspect_wires(trial, self.boards)[1]
        power = analyze_power_tree(graph, self.spec)
        if name == "analyze_power_tree":
            return power
        if name == "explain_finding":
            entries = [c for row in top["evidence"] for c in row["checks"]] + power["findings"]
            matches = [c for c in entries if c["id"] == args["id"]]
            if not matches:
                raise ValueError("Unknown ID")
            return {"matches": matches}
        return dict(topology=top, power=power, approval=False)
