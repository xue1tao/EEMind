"""Build an offline x64 bundle from tracked app resources and a pinned PSF runtime."""
import argparse
from hashlib import sha256
import io
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
VERSION = "3.14.11"
RUNTIME = f"python-{VERSION}-embed-amd64.zip"
URL = f"https://www.python.org/ftp/python/{VERSION}/{RUNTIME}"
DIGEST = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
NAME = "EEMind-Windows-x64"


def runtime_bytes(cache):
    if cache.exists():
        raw = cache.read_bytes()
    else:
        with urlopen(URL, timeout=90) as response:
            raw = response.read()
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError(f"Official runtime SHA-256 mismatch: {cache}")
    if not cache.exists():
        cache.write_bytes(raw)
    return raw


def resources():
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "eemind", "examples/phase1", "examples/phase2", "examples/p8", "examples/p95", "examples/p97"],
        cwd=ROOT).decode("utf8").split("\0")
    yield from app_resources(paths)


def app_resources(paths):
    allowed = {"eemind": {".py", ".js"}, "eemind/data": {".json", ".txt"}, "eemind/web": {".js", ".css", ".html"},
               "examples/phase1": {".json"}, "examples/phase2": {".json"}, "examples/p8": {".json", ".ioc"},
               "examples/p95": {".ioc"}, "examples/p97": {".ioc"}}
    for name in filter(None, paths):
        item = Path(name)
        if item.suffix in allowed.get(item.parent.as_posix(), ()):
            yield item


def stage(folder, runtime):
    with ZipFile(io.BytesIO(runtime)) as archive:
        archive.extractall(folder / "runtime")
    (folder / "runtime/python314._pth").write_bytes(b"python314.zip\r\n.\r\n..\r\n")
    for item in resources():
        dest = folder / item
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT / item).read_bytes())
    support = ROOT / "tools/windows"
    guide = (support / "快速开始.txt").read_text(encoding="utf8")
    (folder / "快速开始.txt").write_text(guide, encoding="utf-8-sig")
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(csc), "/nologo", "/codepage:65001", "/platform:x64", "/optimize+",
                    "/target:exe", "/out:EEMind.exe", str(support / "Launcher.cs")],
                   cwd=folder, check=True)
    subprocess.run([str(folder / "EEMind.exe"), "check"], check=True, cwd=folder.parent,
                   env={**os.environ, "EEMIND_OUTPUT_DIR": str(folder.parent / "probe")})


def build(out):
    cache = ROOT / "build"
    cache.mkdir(exist_ok=True)
    data = runtime_bytes(cache / RUNTIME)
    out.mkdir(parents=True, exist_ok=True)
    target = out / (NAME + ".zip")
    if target.exists() or target.with_suffix(".zip.sha256").exists():
        raise FileExistsError("Use --out with a fresh destination")
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        folder = Path(temp) / NAME
        stage(folder, data)
        draft = Path(temp) / target.name
        with ZipFile(draft, "w", ZIP_DEFLATED) as package:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    package.write(path, path.relative_to(temp))
        with ZipFile(draft) as package:
            if package.testzip() is not None:
                raise ValueError("ZIP readback failed")
        with target.open("xb") as stream:
            stream.write(draft.read_bytes())
    digest = sha256(target.read_bytes()).hexdigest()
    with target.with_suffix(".zip.sha256").open("x", encoding="ascii") as sidecar:
        sidecar.write(f"{digest}  {target.name}\n")
    print(target.resolve(), digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    build(parser.parse_args().out.resolve())
