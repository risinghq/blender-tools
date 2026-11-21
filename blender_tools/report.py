"""Report JSON: what every step and command writes for the next one to
read. Plain Python, no bpy."""

import json
from pathlib import Path


def write(path, report):
    """Write report to path as indented JSON with a final newline."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
