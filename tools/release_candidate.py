"""Build and exercise a Windows release candidate from a clean Git checkout."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from tools import build_windows, contest_bundle, judge, verify_windows

ROOT = Path(__file__).resolve().parents[1]


def clean_revision():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT).strip()

    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Commit or move pending changes before building a candidate")
    return git("rev-parse", "HEAD").decode("ascii")


def fingerprint(path):
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    expected = path.with_suffix(".zip.sha256").read_text(encoding="ascii").split()
    if expected != [digest, path.name]:
        raise ValueError(f"Checksum or filename mismatch: {path.name}")
    return {"filename": path.name, "bytes": len(raw), "sha256": digest}


def check_reports(folder):
    """Verify the extracted launcher's actual outputs independently of its exit code."""
    extra = judge.read(folder / "extended.json")
    if (extra.get("passed") is not True or extra.get("production") != {"code": 2, "files": 0}
            or extra["six_board"]["cases"]["preview"]["codes"] != ["PT-MISSING-LOAD"]
            or "PT-OVERLOAD" not in (folder / "production.log").read_text(encoding="utf8")
            or any(p.is_file() for p in (folder / "strict-production").rglob("*"))):
        raise ValueError("Extended offline checks failed")
    if extra.get("cubemx") != {"normal": 4, "swapped": 2}:
        raise ValueError("Missing CubeMX replay")
    if extra.get("units") != judge.check_units(folder / "units"):
        raise ValueError("Invalid datasheet replay")
    maps = []
    for name, status in (("normal", "ok"), ("swapped", "conflict")):
        directory = folder / "cubemx" / name / "report"
        report = judge.read(directory / "cubemx.json")
        mapping = judge.read(directory / "pinmap.json")
        if (report["status"] != status or mapping != report["pinmap"] or len(mapping["bindings"]) != 4
                or not all((directory / f"cubemx.{ext}").stat().st_size for ext in ("csv", "html"))):
            raise ValueError("Invalid CubeMX report")
        maps.append(mapping)
    if maps[0] != maps[1]:
        raise ValueError("Inconsistent CubeMX mappings")
    remap = folder / "cubemx/remap/report"
    matrix = judge.read(remap / "cubemx.json")["matrix"]
    if (matrix["counts"] != {"conflict": 2} or (remap / "pinmap.json").exists()
            or not all((remap / f"cubemx.{ext}").stat().st_size for ext in ("csv", "html"))):
        raise ValueError("Invalid STM32 remap report")
    repair = folder / "cubemx/repair"
    preview = judge.read(repair / "preview/report/muxrepair.json")
    saved = judge.read(repair / "applied/report/muxrepair.json")
    locked = judge.read(repair / "locked/report/muxrepair.json")
    copy = repair / "applied/report/repaired.ioc"
    replay = judge.read(repair / "recheck/report/cubemx.json")
    if (preview["applied"] or not saved["applied"] or preview["preview_id"] != saved["preview_id"]
            or saved["scope"] != "hardware" or saved["moved"] != 1 or locked["status"] != "blocked"
            or saved["wiring"] != preview["wiring"] or saved["wiring"]["controller"] != "host/U1"
            or saved["wiring"]["targets"] != judge.read(repair / "applied/report/targets.json")
            or saved["targets_sha256"] != sha256((repair / "applied/report/targets.json").read_bytes()).hexdigest()
            or saved["wiring_replay"] != dict(status="ok", counts={"ok": 2}, bindings=replay["pinmap"]["bindings"])
            or sha256(copy.read_bytes()).hexdigest() != saved["output_sha256"]
            or len(list(repair.rglob("*.ioc"))) != 1 or replay["counts"] != {"ok": 2}):
        raise ValueError("Invalid STM32 reassignment review")
    judge.validate_crossed(replay, judge.read(repair / "crossed/report/cubemx.json"))
    official = judge.read(repair / "board/report/cubemx.json")
    original = judge.read(repair / "board-original/report/muxrepair.json")
    if (official["counts"] != {"ok": 9} or len(original["locked"]) != 9
            or original["status"] != "unchanged" or original["applied"]):
        raise ValueError("Incomplete ST board configuration replay")
    if not extra.get("robot_revision"):
        raise ValueError("Missing robot revision")
    robot = folder / "robot"
    audit = judge.read(robot / "report.json")
    if (audit["revision"] != extra["robot_revision"] or audit["status"] != "incomplete"
            or audit["injected"]["swap_channels"]["mismatches"] != [4, 5]
            or judge.read(robot / "pincheck.json")["counts"] != {"ok": 12, "unknown": 0, "conflict": 0}
            or not all((robot / name).stat().st_size for name in (
                "index.html", "system.json", "boards.json", "pinmap.json", "pincheck.csv", "pincheck.html"))):
        raise ValueError("Incomplete robot replay")
    records = judge.read(folder / "summary.json")
    if [r["case"] for r in records] != [case[0] for case in judge.CASES]:
        raise ValueError("Unexpected judge case list")
    if not (folder / "index.html").stat().st_size:
        raise ValueError("Empty judge index")
    total = 0
    for row, (key, _, _, code) in zip(records, judge.CASES):
        if row["passed"] is not True or row["exit_code"] != code:
            raise ValueError(f"Failed judge case: {key}")
        run, = (folder / key).iterdir()
        files = judge.verify_files(key, run)
        if row["files"] != files:
            raise ValueError(f"Incorrect export inventory: {key}")
        total += len(files)
    return {"cases": len(records), "exports": total}


def compare_cube_reports(source, portable):
    """Include every report, mapping and confirmed copy in the comparison."""
    def inventory(root):
        return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*") if p.is_file()}

    expected, actual = inventory(source), inventory(portable)
    differences = sorted(k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k))
    if differences or not expected:
        raise ValueError(f"CubeMX report mismatch: {differences or 'empty inventory'}")
    return len(expected)


def verify_launcher(package, revision, output):
    # Only used on the ZIP just built by contest_bundle from this checkout.
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp) / "离线 评审"
        with ZipFile(package) as archive:
            expected = f"https://github.com/xue1tao/EEMind/tree/{revision}\n"
            if archive.read("EEMind/REVISION.txt") != expected.encode("ascii"):
                raise ValueError("Contest bundle revision mismatch")
            expected_files = {item[len("EEMind/"):] for item in archive.namelist()
                              if item != "EEMind/BUNDLE.json" and not item.endswith("/")}
            manifest = json.loads(archive.read("EEMind/BUNDLE.json"))
            if manifest["commit"] != revision or set(manifest["files"]) != expected_files:
                raise ValueError("Bundle inventory does not match ZIP")
            archive.extractall(dest)
        system = Path(os.environ["SystemRoot"]) / "System32"
        env = {k: os.environ[k] for k in ("SystemRoot", "TEMP", "TMP", "COMSPEC") if k in os.environ}
        env.update(PATH=str(system), EEMIND_OUTPUT_DIR=str(output))
        process = subprocess.run([str(system / "cmd.exe"), "/d", "/c", "一键验收.cmd", "--no-browser"],
                                 cwd=dest / "EEMind", env=env, timeout=360)
        if process.returncode:
            for log in sorted(output.glob("judge-*/*.log")):
                if "ValueError:" in log.read_text(encoding="utf8"):
                    print(log.name, log.read_text(encoding="utf8")[-1500:])
                    break
            process.check_returncode()
    report, = output.glob("judge-*")
    result = check_reports(report)
    if judge.read(report / "extended.json").get("bundle") != dict(commit=revision, checked_files=len(expected_files)):
        raise ValueError("Missing extracted bundle verification")
    result["bundle_files"] = len(expected_files)
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp)
        judge.cube_replay([sys.executable, "-X", "utf8", "-m", "eemind"], ROOT / "examples/phase2", source)
        result["cubemx_matching_files"] = compare_cube_reports(source / "cubemx", report / "cubemx")
    return result


def candidate(out):
    revision = clean_revision()
    if out.exists():
        raise FileExistsError(f"Use a new destination: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "candidate"
        build_windows.build(stage)
        portable = stage / (build_windows.NAME + ".zip")
        with tempfile.TemporaryDirectory() as temp:
            verify_windows.verify(portable, Path(temp))
        contest_bundle.bundle(portable, stage)
        package = stage / f"EEMind-contest-{revision[:7]}.zip"
        files = [fingerprint(path) for path in (portable, package)]
        result = verify_launcher(package, revision, stage / "verification")
        if clean_revision() != revision:
            raise ValueError("Git revision changed during build")
        manifest = {"commit": revision, "runtime": build_windows.VERSION,
                    "acceptance": result, "archives": files}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
        stage.rename(out)
    print("PASS", out, result)
    print("验收报告", next((out / "verification").glob("judge-*/index.html")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    candidate(parser.parse_args().out.resolve())
