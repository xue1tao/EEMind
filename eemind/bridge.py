"""Small, read-only Windows bridge for the phase-one sample."""
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess


def checked_json(raw):
    obj = json.loads(raw)
    if not isinstance(obj, dict) or obj.get("ok") is not True or "value" not in obj:
        raise RuntimeError(f"CLI rejected command: {str(obj)[:350]}")
    return obj["value"]


def check_doctor(status):
    if not isinstance(status, dict) or not all(status.get(k) is True for k in
                                               ("connected", "versionMatch", "resultChannel")):
        raise RuntimeError(f"Endpoint not ready: {status}")


def is_active(session):
    return session.get("status") != "closed"


def guard_target(project, sessions):
    for s in sessions:
        if not is_active(s):
            continue
        path = s.get("path")
        if ((path and Path(path).resolve() == project) or
                (not path and project.stem in (s.get("title") or ""))):
            raise RuntimeError("Project is in use; close it manually before this isolated test")


def locate_project(config):
    roots = json.loads(config.read_text(encoding="utf-8-sig"))["APP_PROJECT_DIR"]
    if not isinstance(roots, list):
        raise ValueError("Invalid APP_PROJECT_DIR")
    matches = []
    for item in roots:
        root = Path(item).resolve(strict=True)
        path = (root / "EEMind-Main" / "EEMind-Main.eprj3").resolve()
        if path.is_relative_to(root) and path.is_file() and path.stat().st_size > 0:
            matches.append((root, path))
    if len(matches) != 1:
        raise ValueError("Expected exactly one EEMind-Main project in APP_PROJECT_DIR")
    return matches[0]


class Bridge:
    def __init__(self, root):
        local = Path(os.environ["LOCALAPPDATA"]) / "Programs/lceda-pro/lceda-pro.exe"
        self.exe = str(local) if local.is_file() else shutil.which("lceda-pro.exe")
        if not self.exe:
            raise FileNotFoundError("Install the JLCEDA Pro desktop CLI")
        self.run = (root / ".eemind-phase1" / datetime.now().strftime("run-%Y%m%d-%H%M%S-%f")).resolve()
        if not self.run.is_relative_to(root):
            raise ValueError("Unsafe log directory")
        self.run.mkdir(parents=True)
        self.index = 0
        print("Evidence:", self.run)

    def call(self, *args):
        self.index += 1
        proc = subprocess.run([self.exe, *args], capture_output=True, timeout=145,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        help_text = "--help" in args
        suffix = "txt" if help_text else "json"
        path = self.run / f"{self.index:02d}-{args[0]}.{suffix}"
        path.write_bytes(proc.stdout)
        if not proc.stdout or path.read_bytes() != proc.stdout:
            raise RuntimeError(f"No verified output: {path}")
        raw = proc.stdout.decode("utf-8-sig")
        if help_text and not proc.returncode and "Usage:" in raw:
            return raw
        value = checked_json(raw)
        if proc.returncode or help_text:
            raise RuntimeError(f"Unexpected CLI exit or help, see {path}")
        return value

    def probe(self):
        self.call("--help")
        self.call("doctor", "--help")
        status = self.call("doctor")
        check_doctor(status)
        print("Connected:", status["bridgeVersion"])
        for cmd in ("session list", "session close", "open", "invoke", "doc api"):
            self.call(*cmd.split(), "--help")

    @contextmanager
    def isolated(self, project):
        before = self.call("session", "list")
        guard_target(project, before)
        opened = self.call("open", "--mode", "half_offline", "--headless", "--path", project.as_posix())
        sid = opened.get("sessionId")
        if not sid or any(s["sessionId"] == sid for s in before):
            raise RuntimeError("No fresh session ID; refusing to close an unowned session")
        try:
            if opened.get("mode") != "HALF_OFFLINE" or opened.get("headless") is not True:
                raise RuntimeError("Unexpected session mode")
            if Path(opened.get("path") or "").resolve() != project:
                raise RuntimeError("Unexpected project path")
            yield sid
        finally:
            closed = self.call("session", "close", "--session", sid, "--destroy")
            after = self.call("session", "list")
            if (closed.get("sessionId") != sid or closed.get("status") != "closed"
                    or any(s["sessionId"] == sid and is_active(s) for s in after)):
                raise RuntimeError(f"Closure not confirmed: {sid}")
            print("Closed:", sid)

    def read(self, project):
        self.probe()
        with self.isolated(project) as sid:
            script = Path(__file__).with_name("read_main.js").resolve()
            return self.call("invoke", "--session", sid, "--timeout", "120000",
                             "--args", json.dumps({"path": project.as_posix()}, ensure_ascii=False),
                             "--code-file", script.as_posix())
