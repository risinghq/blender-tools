"""Run the surface steps on a solved .blend and print what each did.

blender -b SOLVED.blend -P steps.py -- STEPS_JSON

STEPS_JSON is a list of [name, *arguments]. Prints "STEPS " and a list
with, for each step, its result or the message it refused with. The
"state" step records everything the steps may change, "cameras" the
scene camera's world matrix on every frame, and "detach" stops the scene
camera following the solve. Nothing is saved.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tracksolve.drop import drop_cubes  # noqa: E402
from tracksolve.surface import clear_setup, set_scale, set_surface  # noqa: E402


def state(scene, clip):
    return {
        "objects": {
            o.name: {
                "parent": o.parent.name if o.parent else None,
                "matrix": np.round(np.array(o.matrix_world), 6).tolist(),
            }
            for o in bpy.data.objects
        },
        "counts": {
            kind: len(getattr(bpy.data, kind))
            for kind in ("meshes", "materials", "collections", "lights", "node_groups")
        },
        "properties": {
            k: str(scene[k]) for k in sorted(scene.keys()) if k.startswith("tracksolve_")
        },
        "units": scene.unit_settings.system,
        "rigid_body": scene.rigidbody_world is not None,
        "engine": scene.render.engine,
        "selected": sorted(t.name for t in clip.tracking.tracks if t.select),
    }


def cameras(scene, clip):
    rows = []
    for frame in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(frame)
        rows.append(np.array(scene.camera.matrix_world).tolist())
    return rows


def detach(scene, clip):
    for con in list(scene.camera.constraints):
        if con.type == "CAMERA_SOLVER":
            scene.camera.constraints.remove(con)


STEPS = {
    "surface": lambda s, c, names: set_surface(s, c, names),
    "scale": lambda s, c, a, b, length: set_scale(s, c, [a, b], length),
    "drop": lambda s, c, count, size, height, seed: drop_cubes(s, c, count, size, height, seed),
    "clear": lambda s, c: clear_setup(s),
    "detach": detach,
    "state": state,
    "cameras": cameras,
}


def main():
    steps = json.loads(sys.argv[sys.argv.index("--") + 1])
    scene = bpy.context.scene
    clip = scene.active_clip
    out = []
    for name, *args in steps:
        try:
            out.append({"step": name, "result": STEPS[name](scene, clip, *args)})
        except ValueError as e:
            out.append({"step": name, "refused": str(e)})
    print("STEPS " + json.dumps(out))


main()
