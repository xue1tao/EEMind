"""Build the offline pin matrix from the pinned ST XML files in a local directory."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET

REVISION = "45c04599e2e0a788c5ed9b6218dc5a28a36041f7"
SOURCE = "https://github.com/STMicroelectronics/STM32_open_pin_data"
FILES = {
    "mcu/STM32F103C(8-B)Tx.xml": "f3ba50d99567684e1aebcf644e6e9e4e09fcd3e96e8270a3f533d0072ccfbdcd",
    "mcu/IP/GPIO-STM32F103x8_gpio_v1_0_Modes.xml": "756d917c0a3a49faa88f768432d98ec9feb1ee81e392a62bf6efaf90ff75a8dd",
    "mcu/STM32G071R(6-8-B)Tx.xml": "29321817242ab5554194ceb1c92ebe0ee4c341bf8cb97ff5bf58d92371d63380",
    "mcu/IP/GPIO-STM32G07x_gpio_v1_0_Modes.xml": "2c5caab212834f5bc6f204362d4a29d33b3210ed3983f18fbc7972c07a2f6db1",
    "LICENSE": "2e80479026d27db007f8bdd190860e4b0452ca30d622ef4c04084b064418a096",
}
MODELS = {
    "STM32F103C(8-B)Tx": ["STM32F103C8T", "STM32F103CBT"],
    "STM32G071R(6-8-B)Tx": ["STM32G071R6T", "STM32G071R8T", "STM32G071RBT"],
}


def extract(directory):
    roots = {}
    for path, digest in FILES.items():
        raw = (directory / Path(path).name).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError(f"Unexpected source digest for {path}")
        if path.endswith(".xml"):
            roots[Path(path).stem] = ET.fromstring(raw)
    devices = {}
    for ref, models in MODELS.items():
        mcu = roots[ref]
        gpio, = [p for p in mcu.findall("{*}IP") if p.get("Name") == "GPIO"]
        modes = roots["GPIO-" + gpio.get("Version") + "_Modes"]
        functions = {p.get("Name"): {s.get("Name"): s for s in p.findall("{*}PinSignal")}
                     for p in modes.findall("{*}GPIO_Pin")}
        pins = {}
        for node in mcu.findall("{*}Pin"):
            name = node.get("Name")
            match = re.match(r"P[A-K]\d+", name)
            if not match:
                continue
            key = name if "[" in name else match[0]
            if key in pins:
                raise ValueError(f"Duplicate pin {key}")
            options = functions[name if name in functions else match[0]]
            signals = {}
            for signal in node.findall("{*}Signal"):
                fn = signal.get("Name")
                mapping = options.get(fn)
                choices = []
                if mapping is not None:
                    choices = [block.get("Name") for block in mapping.findall("{*}RemapBlock")]
                    choices.extend(v.text for v in mapping.findall(
                        "{*}SpecificParameter[@Name='GPIO_AF']/{*}PossibleValue"))
                signals[fn] = choices
            pins[key] = dict(pad=node.get("Position"), signals=signals)
        devices[ref] = dict(models=models, package=mcu.get("Package"), pins=pins)
    return dict(source=SOURCE, revision=REVISION, files=FILES, devices=devices)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    data = extract(args.directory)
    with args.out.open("x", encoding="utf8") as file:
        print(json.dumps(data, sort_keys=True, indent=2), file=file)
