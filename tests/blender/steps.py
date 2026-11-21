"""Run the surface steps on a solved .blend and print what each did.

blender -b SOLVED.blend -P steps.py -- STEPS_JSON

STEPS_JSON is a list of [name, *arguments]. Prints "STEPS " and a list
with, for each step, its result or the message it refused with. The
"state" step records everything the steps may change, "cameras" the
scene camera's world matrix on every frame, and "detach" stops the scene
camera following the solve, "unsolved_click" moves the stored clicked
scale to a frame the solve has no camera for, "tilt" turns the stored
surface about its X axis, and "save" writes a copy beside the file.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tracksolve.densify import densify  # noqa: E402
from tracksolve.drop import drop_cubes  # noqa: E402
from tracksolve.scene import SCALE_KEY, SURFACE_KEY, store, stored  # noqa: E402
from tracksolve.surface import (  # noqa: E402
    clear_setup,
    clicked_scale,
    find_surface,
    orient,
    pick_surface,
    rectangle_surface,
    set_scale,
    set_surface,
)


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
        "tracks": sorted(t.name for t in clip.tracking.tracks),
        "frame": scene.frame_current,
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


def unsolved_click(scene, clip):
    """Move the stored clicked scale to a frame with no solved camera, so
    the next refit cannot cast its points again."""
    store(scene, SCALE_KEY, {**stored(scene, SCALE_KEY), "frame": scene.frame_end + 100})


def tilt(scene, clip, degrees):
    """Turn the stored surface degrees about its X axis and orient the scene
    on it, as a plane fitted that far off would."""
    surface = stored(scene, SURFACE_KEY)
    a = np.radians(degrees)
    turn = np.eye(4)
    turn[1:3, 1:3] = [[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]
    matrix = turn @ np.array(surface["measured"]["matrix"])
    measured = {**surface["measured"], "matrix": matrix.tolist()}
    store(scene, SURFACE_KEY, {**surface, "measured": measured})
    return orient(scene, clip)["surface"]


def rect(scene, clip, clicks, size):
    """rectangle_surface on corners given in pixels from the top left."""
    height = clip.size[1]
    clicks = {int(f): [(x, height - y) for x, y in c] for f, c in clicks.items()}
    return rectangle_surface(scene, clip, clicks, size)


def save(scene, clip, name):
    path = str(Path(bpy.data.filepath).with_name(name))
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    return path


STEPS = {
    "surface": lambda s, c, names: set_surface(s, c, names),
    "scale": lambda s, c, a, b, length: set_scale(s, c, [a, b], length),
    "drop": lambda s, c, count, size, height, seed: drop_cubes(s, c, count, size, height, seed),
    "find": lambda s, c, pick=None: find_surface(s, c, pick),
    "pick": lambda s, c, index: pick_surface(s, c, index),
    "densify": lambda s, c: densify(s, c, log=lambda line: None)[0],
    "clicked": lambda s, c, frame, pixels, length, preset=None: clicked_scale(
        s, c, frame, pixels, length, preset
    ),
    "clear": lambda s, c: clear_setup(s),
    "detach": detach,
    "unsolved_click": unsolved_click,
    "tilt": tilt,
    "rect": rect,
    "save": save,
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
