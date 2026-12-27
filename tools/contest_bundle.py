"""Combine a committed source snapshot and the validated Windows ZIP for offline review."""
import argparse
from hashlib import sha256
import io
from pathlib import Path
import subprocess
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]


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
        for item in ["评审入口.html", "docs/demo/EEMind.mp4", "docs/contest.md", "tools/judge.py"]:
            source.getinfo(item)
        binary.getinfo("EEMind-Windows-x64/EEMind.exe")
        for item in binary.namelist():
            if not item.startswith("EEMind-Windows-x64/"):
                raise ValueError(item)
            if item.startswith(("EEMind-Windows-x64/eemind/", "EEMind-Windows-x64/examples/")):
                committed = source.read(item.split("/", 1)[1])
                if committed.replace(b"\r\n", b"\n") != binary.read(item).replace(b"\r\n", b"\n"):
                    raise ValueError(f"Portable package differs from the checkout: {item}")
        with ZipFile(target, "x", ZIP_DEFLATED) as dest:
            for archive in (source, binary):
                for item in archive.namelist():
                    if item.endswith("/"):
                        continue
                    blocked = {".git", ".local", "__pycache__", "artifacts", "build", "dist"}
                    if (set(item.split("/")) & (blocked | {"..", ""}) or ":" in item or "\\" in item
                            or item.endswith((".log", ".eprj3")) or Path(item).name.startswith(".env")):
                        raise ValueError(item)
                    dest.writestr(name + item, archive.read(item))
            dest.writestr(name + "REVISION.txt", f"https://github.com/xue1tao/EEMind/tree/{revision}\n")
    with ZipFile(target) as check:
        if check.testzip() is not None:
            raise ValueError("Corrupt bundle")
    digest = sha256(target.read_bytes()).hexdigest()
    sidecar.write_text(f"{digest}  {target.name}\n", encoding="ascii")
    print(target, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--portable", type=Path, default=ROOT / "dist/P5.3/EEMind-Windows-x64.zip")
    parser.add_argument("--out", type=Path, default=ROOT / "dist/P5.4")
    args = parser.parse_args()
    bundle(args.portable, args.out)
