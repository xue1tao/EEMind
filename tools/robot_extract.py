"""Extract a small auditable evidence set from the pinned upstream KiCad 9 design."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess

REV = "7a53e61e777b7cfa1d810d95e8bca8118666190a"
SOURCE = "https://github.com/bsce26023/Line-Following-Robot"
BOARDS = {"main": "PCB/PCB", "sensor": "Sensor Array/Sensor Array"}


def parse(text):
    """Read the subset of KiCad S-expressions needed here, never evaluating code."""
    stack = [[]]
    for token in re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+', text):
        if token == "(":
            node = []
            stack[-1].append(node)
            stack.append(node)
        elif token == ")":
            if len(stack) == 1:
                raise ValueError("Unbalanced expression")
            stack.pop()
        else:
            stack[-1].append(token[1:-1] if token.startswith('"') else token)
    if len(stack) != 1 or len(stack[0]) != 1:
        raise ValueError("Incomplete KiCad file")
    return stack[0][0]


def children(node, key):
    return [n for n in node if isinstance(n, list) and n and n[0] == key]


def one(node, key):
    item, = children(node, key)
    return item


def props(node):
    return {item[1]: item[2] for item in children(node, "property")}


def board(pcb, sch):
    if pcb[0] != "kicad_pcb" or sch[0] != "kicad_sch":
        raise ValueError("Not a KiCad PCB/schematic pair")
    symbols = {props(s).get("Reference"): s for s in children(sch, "symbol")}
    parts = {}
    for fp in children(pcb, "footprint"):
        ref = props(fp)["Reference"]
        if ref in parts:
            raise ValueError(f"Duplicate reference {ref}")
        symbol = symbols.get(ref)
        pads = {}
        for pad in children(fp, "pad"):
            key = pad[1]
            if not key:
                continue
            net = children(pad, "net")
            name = net[0][-1] if net else None
            if key in pads and pads[key] != name:
                raise ValueError(f"Ambiguous {ref}.{key}")
            pads[key] = name
        parts[ref] = dict(value=props(fp)["Value"], nets=pads, footprint=fp[1])
        if ref == "A1":
            parts[ref]["functions"] = {pad[1]: one(pad, "pinfunction")[1] for pad in children(fp, "pad")}
        if ref != "J1":
            continue
        at = one(fp, "at")
        x, y = map(float, at[1:3])
        angle = float(at[3]) if len(at) > 3 else 0
        rad = math.radians(angle)
        coords = []
        for pad in children(fp, "pad"):
            dx, dy = map(float, one(pad, "at")[1:3])
            px = x + dx*math.cos(rad) + dy*math.sin(rad)
            py = y - dx*math.sin(rad) + dy*math.cos(rad)
            coords.append(dict(number=pad[1], x_mil=round(px/.0254, 6), y_mil=round(-py/.0254, 6)))
        if (not symbol or one(fp, "layer")[1] not in ("F.Cu", "B.Cu") or props(symbol)["Footprint"] != fp[1]
                or sorted(pads) != sorted(p[1] for p in children(symbol, "pin"))
                or len(coords) != len(pads)):
            raise ValueError("Unexpected J1 footprint, side or pin mapping")
        parts[ref]["geometry"] = dict(source="pcb", side="top" if one(fp, "layer")[1] == "F.Cu" else "bottom",
                                      rotation_deg=angle,
                                      footprint=fp[1], pads=coords)
    footprints = {r: props(s).get("Footprint") for r, s in symbols.items() if not r.startswith("#")}
    return dict(parts=parts, schematic=footprints)


def extract(repo):
    hashes = {}

    def read(path):
        raw = subprocess.check_output(["git", "show", f"{REV}:{path}"], cwd=repo)
        hashes[path] = hashlib.sha256(raw).hexdigest()
        return raw.decode("utf-8-sig")

    boards = {name: board(parse(read(stem + ".kicad_pcb")), parse(read(stem + ".kicad_sch")))
              for name, stem in BOARDS.items()}
    code = read("LFR_Code/Sensors.h")
    size, numbers = re.findall(r"const int sensorPins\[(\d+)\]\s*=\s*\{([\d, ]+)\}", code)[0]
    channels = [int(n) for n in numbers.split(",")]
    if len(channels) != int(size):
        raise ValueError("Unexpected sensor count")

    def assignments(file):
        return {k: int(v) for k, v in re.findall(r"^const int (\w+) = (\d+);", read("LFR_Code/" + file), re.M)}

    firmware = dict(channels=channels, encoder=assignments("encoders.h"), motor=assignments("motors.h"))
    read("README.md")
    read("LICENSE")
    return dict(repository=SOURCE, revision=REV, sha256=hashes, boards=boards, firmware=firmware)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    evidence = extract(args.repo)
    with args.out.open("x", encoding="utf8") as file:
        print(json.dumps(evidence, ensure_ascii=False, sort_keys=True, indent=2), file=file)
