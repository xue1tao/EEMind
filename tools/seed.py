"""Explicit opt-in creator for new EEMind interface samples."""
import argparse
from pathlib import Path

from eemind.bridge import Bridge, project_roots, locate_project


HERE = Path(__file__).resolve().parent
SAMPLES = {
    "Main": ["GND", "UART_TX", "UART_RX", "VCC_3V3"],
    "Main-V2": ["GND", "UART_RX", "UART_TX", "VCC_3V3"],
    "Comm": ["GND", "UART_RX", "UART_TX", "VCC_3V3"],
    "Sensor": ["GND", "I2C_SDA", "I2C_SCL", "VCC_3V3"],
    "Motor": ["GND", "CAN_H", "CAN_L", "VCC_5V"],
    "Power": ["GND", "VCC_12V", "VCC_5V", "VCC_3V3"],
}


def seed(config, names):
    roots = project_roots(config)
    bridge = Bridge(roots[0], phase=2)
    bridge.probe()
    for key in names:
        name = "EEMind-" + key
        if any((root / name).exists() for root in roots):
            raise FileExistsError(f"Refusing to replace {name}")
        layouts = [SAMPLES[key]]
        if key == "Main-V2":
            layouts.append(["SPI1_MOSI", "SPI1_MISO", "SPI1_SCK", "SPI1_CS"])
        with bridge.isolated() as sid:
            info = bridge.invoke(sid, HERE / "create.js", name=name, root=roots[0].as_posix())
            if info["name"] != name or not info["id"]:
                raise RuntimeError("Wrong project")
            root, project = locate_project(config, name)
            if root != roots[0]:
                raise RuntimeError("Unexpected root")
        with bridge.isolated(project) as sid:
            for index, nets in enumerate(layouts):
                result = bridge.invoke(sid, HERE / "populate.js", mapping=dict(enumerate(nets, 1)),
                                       index=index, **info)
                if ([w["net"] for w in result["written"]] != nets
                        or result["persisted"]["pendingDocs"] or result["drc"] != []):
                    raise RuntimeError(f"Inspect sample {name} and logs in {bridge.run}")
        pages = list(project.parent.rglob("*.esch2"))
        if len(pages) != len(layouts) or not all(p.stat().st_size for p in pages):
            raise RuntimeError("Missing schematic")
        print(name, [p.stat().st_size for p in pages], "bytes", layouts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="+", choices=list(SAMPLES))
    parser.add_argument("--config", type=Path, default=Path.home() / "Documents/LCEDA-Pro/config.json")
    args = parser.parse_args()
    seed(args.config, args.names)
