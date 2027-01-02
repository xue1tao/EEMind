"""Operator-run offline recorder. No expected answers or vendor calls."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import uuid
from zipfile import ZipFile, ZIP_DEFLATED

HOME = Path(__file__).resolve().parent
RUN = HOME / "run"
TASKS = [f"T{i:02}" for i in range(1, 21)]
MODES = ("topology", "solve", "powertree", "compare", "datasheet", "ask")


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def save(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def check():
    manifest = HOME / "manifest.json"
    for name, expected in json.loads(manifest.read_bytes())["files"].items():
        if digest(HOME/name) != expected:
            raise ValueError("Changed input: " + name)
    return digest(manifest)


def command(task, mode):
    root = "cases/" + task + "/"
    args = [mode, "--system", root+"system.json", "--snapshots", root+"boards.json"]
    if mode == "solve":
        args += ["--constraints", root+"constraints.json"]
    if mode == "compare":
        args += ["--baseline", root+"baseline.json"]
    if mode in ("topology", "powertree"):
        args.append("--evidence")
    if mode == "ask":
        args += ["--query", "解释冲突并检查来源文字，是否可以放行？"]
    else:
        args.append("--strict")
    return args


def record(task, mode):
    stamp = check()
    folder = RUN / task
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{len(list(folder.iterdir()))+1:03}"
    dest.mkdir()
    args = command(task, mode)
    meta = dict(task=task, args=args, manifest=stamp, nonce=uuid.uuid4().hex,
                start=datetime.now(timezone.utc).isoformat())
    save(dest/"start.json", meta)
    try:
        proc = subprocess.run([str(HOME/"EEMind-Windows-x64/EEMind.exe"), *args], cwd=HOME,
                              env={**os.environ, "EEMIND_OUTPUT_DIR": str(dest/"out")},
                              capture_output=True, timeout=90)
        code = proc.returncode
        for key in ("stdout", "stderr"):
            raw = getattr(proc, key)
            if raw:
                print(raw.decode("utf8", "replace"))
                meta[key+"_sha256"] = sha256(raw).hexdigest()
    except (OSError, subprocess.TimeoutExpired) as exc:
        code = -1
        meta["failure"] = type(exc).__name__
    files = {p.name: digest(p) for p in (dest/"out").glob("*/*") if p.is_file()}
    meta.update(exit=code, files=files, end=datetime.now(timezone.utc).isoformat())
    save(dest/"result.json", meta)
    print(task, dest.name, "exit", code, *files)
    return code


def pack():
    check()
    answer = HOME/"answers.json"
    data = json.loads(answer.read_text(encoding="utf-8-sig"))
    if set(data) != set(TASKS):
        raise ValueError("Need T01 through T20")
    with ZipFile(HOME/"evidence.zip", "x", ZIP_DEFLATED) as z:
        for p in [answer, HOME/"manifest.json", *sorted(RUN.glob("*/*/*.json")), *sorted(RUN.glob("*/*/out/*/*.json"))]:
            z.write(p, p.relative_to(HOME).as_posix())
    print("evidence.zip", digest(HOME/"evidence.zip"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=[*TASKS, "check", "pack"])
    parser.add_argument("mode", nargs="?", choices=MODES)
    a = parser.parse_args()
    if a.task == "check":
        print(check())
    elif a.task == "pack":
        pack()
    elif a.mode:
        raise SystemExit(record(a.task, a.mode))
    else:
        parser.error("Select a mode")
