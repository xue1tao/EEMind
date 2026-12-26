"""Capture unique projects sequentially. Never reuse a user's open session."""
from pathlib import Path

from .bridge import Bridge, locate_project


def capture(config, names, *, phase=2):
    targets = {name: locate_project(config, name) for name in dict.fromkeys(names)}
    if not targets:
        raise ValueError("No boards requested")
    bridge = Bridge(next(iter(targets.values()))[0], phase=phase)
    bridge.probe()
    results = {}
    for name, (_, project) in targets.items():
        with bridge.isolated(project) as sid:
            result = bridge.invoke(sid, Path(__file__).with_name("read_board.js"), name=name)
            if result.get("name") != name or not result.get("pages"):
                raise RuntimeError(f"Unexpected response for {name}")
            results[name] = result
        print(name, "pages", len(result["pages"]), "DRC issues", len(result["drc"]))
    return results, bridge.run
