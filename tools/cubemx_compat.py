"""Reproduce the P9.7 ST examples and optionally round-trip copies through CubeMX."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from eemind.contracts import read_json
from eemind.cubemx import analyze_ioc, read_ioc
from eemind.muxrepair import export_repair, preview
from eemind.solution import _json

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "examples/p97"
MSP = "Src/stm32g0xx_hal_msp.c"
FAULTS = {"UART_TwoBoards_ComPolling": "PA9", "I2C_TwoBoards_ComPolling": "PB6",
          "SPI_FullDuplex_ComPolling_Master": "PB3", "TIM_PWMOutput": "PA8"}


def verify_source(path, digest):
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Source mismatch: {path.name}")


def hal_assignments(source):
    """Read explicit HAL GPIO initializers in the pinned examples, without running C."""
    result = {}
    source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
    for section, port in re.findall(r"(.*?)HAL_GPIO_Init\(\s*GPIO([A-K])\s*,\s*&GPIO_InitStruct\s*\)", source, re.S):
        pins = re.findall(r"GPIO_InitStruct\.Pin\s*=\s*([^;]+);", section)
        af = re.findall(r"GPIO_InitStruct\.Alternate\s*=\s*(GPIO_AF\d+_\w+)\s*;", section)
        if len(pins) != 1 or len(af) != 1:
            raise ValueError("Ambiguous GPIO initializer")
        for token in pins[0].split("|"):
            match = re.fullmatch(r"GPIO_PIN_(\d+)", token.strip())
            if not match or "P" + port + match[1] in result:
                raise ValueError("Unexpected GPIO initializer")
            result["P" + port + match[1]] = af[0]
    return result


def verify_hal(matrix, text):
    actual = hal_assignments(text)
    expected = {}
    for pin in matrix["pins"]:
        choices = pin["choices"]
        if len(choices) != 1 or not choices[0].startswith("GPIO_AF"):
            raise ValueError("Expected an explicit AF in the ST matrix")
        expected[pin["pin"]] = choices[0]
    if not actual or actual != expected:
        raise ValueError(f"HAL GPIO / AF mismatch: {actual} vs {expected}")
    return actual


def saved_settings(text):
    """Ignore ordering, comments and application-specific project paths."""
    result = {}
    for line in text.splitlines():
        key, sep, value = line.strip().partition("=")
        if not sep or key.startswith(("#", "!")):
            continue
        key = key.replace("\\ ", " ")
        if key in result:
            raise ValueError(f"Repeated configuration key {key}")
        result[key] = value
    return result


def compare_saved(before, after):
    a, b = (analyze_ioc(text, matrix_only=True) for text in (before, after))
    if b["status"] != "ok":
        raise ValueError("Saved configuration failed the pin matrix")
    if (a["matrix"]["device"], a["package"]) != (b["matrix"]["device"], b["package"]):
        raise ValueError("Device or package changed")
    if sorted(a["virtual"]) != sorted(b["virtual"]):
        raise ValueError("Virtual resources changed")
    def assignments(report):
        return {pin["pin"]: (pin["pad"], pin["functions"]) for pin in report["matrix"]["pins"]}
    if assignments(a) != assignments(b):
        raise ValueError("GPIO assignments or pin functions changed")
    original, saved = saved_settings(before), saved_settings(after)
    keys = [key for key in original.keys() | saved.keys() if key.startswith(("RCC.", "NVIC.", "DMA.", "SH.", "USART",
                                                        "SPI", "TIM", "I2C", "ADC", "DAC", "LPUART",
                                                        "VP_", "SYS.")) or key.endswith((
                                                            ".Locked", ".GPIO_Label", ".GPIO_PuPd",
                                                            ".GPIO_Speed", ".GPIO_Mode", ".Mode", ".GPIO_AF"))]
    changes = sorted(k for k in keys if original.get(k) != saved.get(k))
    if a["model"].upper() != b["model"].upper():
        changes.append("Mcu.model")
    differences = {key: {"before": original.get(key), "after": saved.get(key)}
                   for key in changes if key != "Mcu.model"}
    if "Mcu.model" in changes:
        differences["Mcu.model"] = {"before": a["model"], "after": b["model"]}
    return dict(differences=differences, status="review" if changes else "ok", changed_keys=changes, pins=len(a["pins"]),
                version=saved.get("MxCube.Version"))


def cube_command(directory, script):
    exe = directory / "STM32CubeMX.exe"
    java = directory / "jre/bin/java.exe"
    if not exe.is_file() or not java.is_file():
        raise ValueError("需要 STM32CubeMX 6.x 安装目录及随附 JRE")
    return [str(java), "-jar", str(exe), "-q", str(script)]


def round_trip(directory, folder, name, text):
    """CubeMX runs on isolated copies. No project generation or user scripts."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Unexpected project name")
    if any(c in str(folder) for c in '"\n\r'):
        raise ValueError("Unsafe project path")
    settings = saved_settings(text)
    if any(settings.get(k) for k in ("ProjectManager.UAScriptAfterPath", "ProjectManager.UAScriptBeforePath")):
        raise ValueError("External project hooks are unsupported")
    source = folder / "input" / (name + ".ioc")
    target = folder / "saved" / (name + ".ioc")
    source.parent.mkdir(parents=True)
    target.parent.mkdir()
    source.write_bytes(text.encode("utf8"))
    script = folder / "commands.txt"
    script.write_text(f'config load "{source}"\nconfig save "{target}"\nexit\n', encoding="utf8")
    try:
        result = subprocess.run(cube_command(directory, script), cwd=directory, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired as exc:
        (folder / "cubemx.log").write_bytes((exc.stdout or b"") + (exc.stderr or b""))
        raise ValueError(f"CubeMX timed out for {name}, see {folder / 'cubemx.log'}") from exc
    (folder / "cubemx.log").write_bytes(result.stdout + result.stderr)
    if result.returncode or not target.is_file() or not target.stat().st_size:
        raise ValueError(f"CubeMX did not save {name}, exit {result.returncode}")
    if source.read_bytes() != text.encode("utf8"):
        raise ValueError("CubeMX changed the input copy")
    return compare_saved(text, read_ioc(target))


def run(source, out, cube=None):
    manifest = read_json(SAMPLES / "manifest.json")
    out.mkdir(parents=True)
    items = []
    for name, entry in manifest["examples"].items():
        path = source / entry["ioc"]
        verify_source(path, entry["sha256"])
        text = read_ioc(path)
        report = analyze_ioc(text, matrix_only=True)
        expected = "unknown" if name in ("GPIO_Demo", "GPIO_EXTI") else "ok"
        if report["status"] != expected or (expected == "unknown" and report["pins"]):
            raise ValueError(f"Unexpected matrix result: {name}")
        row = dict(project=name, status=report["status"], physical=len(report["pins"]),
                   virtual=len(report["virtual"]), source_sha256=entry["sha256"])
        if "msp_sha256" in entry:
            msp = path.parent / MSP
            verify_source(msp, entry["msp_sha256"])
            row["hal"] = verify_hal(report["matrix"], msp.read_text(encoding="utf-8-sig"))
        if name in FAULTS:
            pin = FAULTS[name]
            if "PC13" in text or pin not in text:
                raise ValueError("Cannot inject a unique pin conflict")
            injected = text.replace(pin, "PC13")
            if analyze_ioc(injected, matrix_only=True)["status"] != "conflict":
                raise ValueError("Expected a pin conflict")
            plan, candidate = preview(injected)
            if plan.get("moved") != 1 or not candidate:
                raise ValueError(f"No single-pin repair for {name}")
            changed = plan["changes"][0]["proposed"]
            if candidate.replace(changed, "PC13") != injected:
                raise ValueError(f"Unrelated settings changed: {name}")
            folder = out / name
            export_repair(folder / "repair", plan, candidate, apply=True, confirmed=True,
                          preview_id=plan["preview_id"])
            copy = folder / "repair/repaired.ioc"
            if analyze_ioc(read_ioc(copy), matrix_only=True)["status"] != "ok":
                raise ValueError("Invalid repaired copy")
            row["repair"] = dict(injected="PC13", original=pin, proposed=changed, sha256=plan["output_sha256"])
            if cube:
                row["cube_original"] = round_trip(cube, folder / "baseline", name, text)
                row["cube_copy"] = round_trip(cube, folder / "candidate", name, candidate)
        verify_source(path, entry["sha256"])
        items.append(row)
    summary = dict(revision=manifest["revision"], projects=items, counts=dict(Counter(r["status"] for r in items)),
                   physical=sum(r["physical"] for r in items), hal_pins=sum(len(r.get("hal", {})) for r in items),
                   repairs=sum("repair" in r for r in items), cube_run=bool(cube))
    _json(out / "summary.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="STM32CubeG0 source tree")
    parser.add_argument("--out", type=Path, required=True, help="New evidence directory")
    parser.add_argument("--cube", type=Path, help="Installed STM32CubeMX 6.x directory")
    args = parser.parse_args()
    result = run(args.source.resolve(), args.out.resolve(), args.cube.resolve() if args.cube else None)
    print(result["counts"], "physical", result["physical"], "HAL", result["hal_pins"], "repairs", result["repairs"])
    if any(v["status"] != "ok" for row in result["projects"] for k, v in row.items() if k.startswith("cube_")):
        raise SystemExit(3)
