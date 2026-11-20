"""The Blender side of bin/track.

blender -b --factory-startup --python-exit-code 1 \
    --python-expr "import tracksolve.headless as h; h.main()" -- JOB_JSON

JOB_JSON holds clip, blend, report, sheet and options. Lines meant for the
user start with PREFIX; bin/track shows those and hides Blender's own log.
"""

import json
import sys

import bpy

from .command import PREFIX
from .pipeline import track_clip
from .sheet import contact_sheet


def say(message):
    print(PREFIX + message, flush=True)


def main():
    job = json.loads(sys.argv[sys.argv.index("--") + 1])
    report = track_clip(job["clip"], job["options"], save=job["blend"], log=say)
    scene = bpy.context.scene
    frames = contact_sheet(scene, scene.active_clip, job["sheet"])
    report["contact_sheet"] = {"path": job["sheet"], "frames": frames}
    with open(job["report"], "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    say(f"report {job['report']}")
