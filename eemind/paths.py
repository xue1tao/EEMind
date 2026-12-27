"""Separate packaged resources from user-generated offline reports."""
import os
from pathlib import Path


def output_root():
    custom = os.environ.get("EEMIND_OUTPUT_DIR")
    if custom:
        return Path(custom).resolve()
    if os.environ.get("EEMIND_PACKAGED") == "1":
        base = os.environ.get("LOCALAPPDATA") or Path.home()
        return Path(base) / "EEMind" / "artifacts"
    return Path("artifacts")
