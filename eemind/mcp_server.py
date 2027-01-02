"""MCP stdio, no network listener, model-controlled file names or shell."""
import argparse
import json
from pathlib import Path
import sys

from .agent_tools import Project, TOOLS, describe
from .contracts import parse_json
from .protocol import VERSION


def tool_result(project, params):
    try:
        data = project.call(params["name"], params.get("arguments", {}))
        result = dict(protocol=VERSION, revision=project.revision, approval=False, data=data)
        text = json.dumps(result, ensure_ascii=False, allow_nan=False)
        return dict(content=[dict(type="text", text=text)], structuredContent=result, isError=False)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, RuntimeError, ArithmeticError):
        return dict(content=[dict(type="text", text="核对工具参数、诊断 ID、预绑定快照、基线及约束")], isError=True)


class Session:
    def __init__(self, project):
        self.project = project
        self.state = "new"

    def receive(self, msg):
        def error(code, message):
            return dict(jsonrpc="2.0", id=key, error=dict(code=code, message=message))

        key = None
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return error(-32600, "Invalid request")
        method = msg["method"]
        if "id" not in msg:
            if method == "notifications/initialized" and self.state == "pending":
                self.state = "ready"
            return
        if type(msg["id"]) not in (str, int):
            return error(-32600, "Invalid ID")
        key = msg["id"]
        params = msg.get("params", {})
        if not isinstance(params, dict):
            return error(-32602, "Invalid parameters")
        if method == "initialize" and self.state == "new":
            self.state = "pending"
            result = dict(protocolVersion="2025-06-18", capabilities={"tools": {"listChanged": False}},
                          serverInfo={"name": "eemind", "version": "1.0.0"})
        elif method == "ping":
            result = {}
        elif self.state != "ready":
            return error(-32002, "Initialize first")
        elif method == "tools/list":
            result = dict(tools=[describe(n) for n in TOOLS])
        elif method == "tools/call":
            result = tool_result(self.project, params)
        else:
            return error(-32601, "Unknown method")
        return dict(jsonrpc="2.0", id=key, result=result)


def serve(argv):
    parser = argparse.ArgumentParser(prog="eemind mcp")
    for arg in ("system", "snapshots", "constraints", "baseline", "baseline-snapshots"):
        parser.add_argument("--" + arg, type=Path, required=arg in ("system", "snapshots"))
    args = parser.parse_args(argv)
    if args.baseline_snapshots and not args.baseline:
        parser.error("Missing --baseline")
    try:
        session = Session(Project(args))
    except (ValueError, OSError, RecursionError):
        parser.error("Check offline input files")
    for line in sys.stdin.buffer:
        try:
            reply = session.receive(parse_json(line.decode("utf8")))
        except (ValueError, RecursionError):
            reply = dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="Parse error"))
        if reply is not None:
            print(json.dumps(reply, allow_nan=False), flush=True)
    return 0
