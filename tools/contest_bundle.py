"""Combine a committed source snapshot and the validated Windows ZIP for offline review."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile, ZIP_DEFLATED

from tools.build_windows import app_resources

ROOT = Path(__file__).resolve().parents[1]


BOARD_SHA256 = "dd962d5c746dfaf6a3519ce98d230cdef4c1aa00da95a93a5154916e79a18925"


def check_board(archive, prefix=""):
    boards = [name for name in archive.namelist()
              if name.startswith(prefix + "examples/p97/") and name.endswith(".ioc")]
    if len(boards) != 1 or sha256(archive.read(boards[0])).hexdigest() != BOARD_SHA256:
        raise ValueError(f"ST board template checksum mismatch: {prefix or 'source'}")
    if not archive.read(prefix + "eemind/data/STM32-LICENSE.txt").strip():
        raise ValueError("Empty ST license")


def check_inventory(source, binary):
    prefix = "EEMind-Windows-x64/"
    expected = {prefix + path.as_posix() for path in app_resources(source.namelist())}
    actual = {p for p in binary.namelist() if p.startswith((prefix+"eemind/", prefix+"examples/"))
              and not p.endswith("/")}
    if expected != actual:
        raise ValueError(f"Portable resources differ: {sorted(expected ^ actual)}")
    check_board(source)
    check_board(binary, prefix)
    for path in ("EEMind.exe", "runtime/python.exe", "runtime/python314.zip", "runtime/python314._pth",
                 "runtime/python314.dll", "runtime/LICENSE.txt"):
        if not binary.getinfo(prefix + path).file_size:
            raise ValueError(f"Empty runtime file: {path}")


def bundle(portable, out):
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    snapshot = subprocess.check_output(["git", "archive", "--format=zip", revision], cwd=ROOT)
    raw = portable.read_bytes()
    if sha256(raw).hexdigest() != portable.with_suffix(".zip.sha256").read_text().split()[0]:
        raise ValueError("Windows ZIP checksum mismatch")
    out.mkdir(exist_ok=True, parents=True)
    target = out / f"EEMind-contest-{revision[:7]}.zip"
    sidecar = target.with_suffix(".zip.sha256")
    if target.exists() or sidecar.exists():
        raise FileExistsError(target)
    name = "EEMind/"
    with ZipFile(io.BytesIO(snapshot)) as source, ZipFile(io.BytesIO(raw)) as binary:
        for item in ["docs/demo/contest.mp4", "docs/demo/contest.srt", "docs/demo/contest-cover.jpg",
                     "评审入口.html", "docs/demo/EEMind.mp4", "docs/demo/EEMind.srt", "docs/demo/cover.png",
                     "docs/demo/route.mp4", "docs/demo/route.srt", "tools/demo/route.cjs", "tools/demo/route_mix.py", "tools/demo/route-voice.txt", "docs/demo/route-cover.png",
                     "docs/demo/pins.mp4", "docs/demo/pins.srt", "docs/p10.md",
                     "README.md", "ACCEPTANCE.md", "docs/contest.md", "docs/judges.md", "docs/levels.md",
                     "tools/judge.py", "tools/judge.html", "一键验收.cmd", "启动工作台.cmd"]:
            if not source.getinfo(item).file_size:
                raise ValueError(f"Empty review material: {item}")
        check_inventory(source, binary)
        for item in binary.namelist():
            if not item.startswith("EEMind-Windows-x64/"):
                raise ValueError(item)
            if item.startswith(("EEMind-Windows-x64/eemind/", "EEMind-Windows-x64/examples/")):
                committed = source.read(item.split("/", 1)[1])
                if committed.replace(b"\r\n", b"\n") != binary.read(item).replace(b"\r\n", b"\n"):
                    raise ValueError(f"Portable package differs from the checkout: {item}")
        with ZipFile(target, "x", ZIP_DEFLATED) as dest:
            hashes = {}
            for archive in (source, binary):
                for item in archive.namelist():
                    if item.endswith("/"):
                        continue
                    blocked = {".git", ".local", "__pycache__", "artifacts", "build", "dist"}
                    if (set(item.split("/")) & (blocked | {"..", ""}) or ":" in item or "\\" in item
                            or item.endswith((".log", ".eprj3")) or Path(item).name.startswith(".env")):
                        raise ValueError(item)
                    content = archive.read(item)
                    hashes[item] = sha256(content).hexdigest()
                    dest.writestr(name + item, content)
            revision_bytes = f"https://github.com/xue1tao/EEMind/tree/{revision}\n".encode("ascii")
            hashes["REVISION.txt"] = sha256(revision_bytes).hexdigest()
            dest.writestr(name + "REVISION.txt", revision_bytes)
            inventory = dict(commit=revision, files=hashes)
            dest.writestr(name + "BUNDLE.json", json.dumps(inventory, ensure_ascii=False, indent=2).encode("utf8"))
    with ZipFile(target) as check:
        if check.testzip() is not None:
            raise ValueError("Corrupt bundle")
    digest = sha256(target.read_bytes()).hexdigest()
    sidecar.write_text(f"{digest}  {target.name}\n", encoding="ascii")
    print(target, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--portable", type=Path, default=ROOT / "dist/P6.3/EEMind-Windows-x64.zip")
    parser.add_argument("--out", type=Path, default=ROOT / "dist/P6.3")
    args = parser.parse_args()
    bundle(args.portable, args.out)
