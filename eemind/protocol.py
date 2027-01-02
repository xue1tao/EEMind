"""Versioned offline discovery and evidence inspection for agents."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from .contracts import read_json

VERSION = "eemind-agent/1"
COMMANDS = {
    "topology": ["--system", "--snapshots", "--strict", "--evidence"],
    "powertree": ["--system", "--snapshots", "--strict", "--evidence"],
    "solve": ["--system", "--snapshots", "--constraints", "--strict"],
    "compare": ["--baseline", "--baseline-snapshots", "--system", "--snapshots", "--strict"],
}
OPERATIONS = ("capabilities", "doctor", "verify", "explain")
TYPES = {"protocol": {"const": VERSION}, "operation": {"enum": list(OPERATIONS)},
         "ok": {"type": "boolean"}, "data": {"type": "object"}}


def capabilities():
    return {
        "commands": COMMANDS, "scope": "offline snapshots only",
        "strict_exit": {"0": "within declared scope", "1": "execution or input failure",
                        "2": "conflict or infeasible; also check argument errors",
                        "3": "unconfirmed; request evidence"},
        "approval": False, "evidence": "filename#/JSON/Pointer",
        "input_schema": {"oneOf": [
            {"type": "object", "properties": {"operation": {"const": op},
             **{key: {"type": "string", "minLength": 1} for key in fields}},
             "required": ["operation", *fields], "additionalProperties": False}
            for op, fields in zip(OPERATIONS, ([], [], ["package"], ["report"]))]},
        "output_schema": {"type": "object", "properties": TYPES, "required": list(TYPES),
                          "additionalProperties": False},
    }


def verify(path):
    if path.suffix.lower() != ".zip":
        raise ValueError("Expected candidate ZIP")
    manifest = read_json(path.with_name("manifest.json"))
    item, = [r for r in manifest["archives"] if r["filename"] == path.name]
    with path.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    if path.stat().st_size != item["bytes"] or digest != item["sha256"]:
        raise ValueError("Candidate differs from manifest")
    return {"commit": manifest["commit"], "sha256": digest, "scope": "local manifest only"}


def explain(report):
    if not isinstance(report, dict):
        raise ValueError("Object required")
    keys = ("review", "findings", "domains", "evidence", "issues", "reason", "status",
            "overall_status", "target", "plan")
    facts = {"#/" + key: report[key] for key in keys if key in report}
    if not facts:
        raise ValueError("No supported evidence")
    return {"facts": facts, "approval": False,
            "action": "先复核错误与缺项。仅在 supply_path 为 confirmed 时读取 available_margin_ma，禁止累加旁支余量。"}


def run(argv):
    op = argv[0]
    parser = argparse.ArgumentParser(prog="eemind " + op)
    parser.add_argument("--json", action="store_true")
    if op in ("explain", "verify"):
        parser.add_argument("--report" if op == "explain" else "--package", type=Path, required=True)
    args = parser.parse_args(argv[1:])
    try:
        if op == "doctor":
            base = Path(__file__).resolve().parents[1] / "examples/phase2"
            from .topology import build
            graph = build(read_json(base / "uart.json"), read_json(base / "boards.json"))
            data = {"python": sys.version.split()[0], "offline": True, "sample_pins": len(graph["pins"])}
        elif op == "verify":
            data = verify(args.package)
        elif op == "explain":
            data = explain(read_json(args.report))
        else:
            data = capabilities()
        ok = True
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
        data, ok = {"error": type(exc).__name__, "action": "核对输入文件、格式和同目录清单"}, False
    print(json.dumps(dict(protocol=VERSION, operation=op, ok=ok, data=data), allow_nan=False))
    return 0 if ok else 1
