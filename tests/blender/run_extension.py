"""Open a clip in the clip editor, press the installed extension's buttons.

blender -b -P run_extension.py -- CLIP

Run it with BLENDER_USER_RESOURCES set to the user folder bin/install put
the extension in, so the extension loads from the repository install.
Presses Track and Solve, then Find
Surface, Set Surface, Set Scale on two of the surface's tracks, Drop
Cubes, and Planar Track on a quad of the ground in the first frame.
Prints "EXTRESULT " and the results of the operators, "EXTREPORT "
and the tracking report stored on the scene, and "EXTSTEPS " and JSON of
what the later steps stored.
"""

import json
import sys

import bpy

GROUND_QUAD = (160, 270, 480, 270, 520, 340, 120, 340)

clip_path = sys.argv[sys.argv.index("--") + 1]
addon = "bl_ext.blender_tools.track_solve"
assert addon in bpy.context.preferences.addons, "the extension is not enabled"

clip = bpy.data.movieclips.load(clip_path)
window = bpy.context.window_manager.windows[0]
area = window.screen.areas[0]
area.type = "CLIP_EDITOR"
area.spaces.active.clip = clip
region = next(r for r in area.regions if r.type == "WINDOW")
scene = bpy.context.scene


def select(names):
    for track in clip.tracking.tracks:
        track.select = track.name in names


with bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region):
    results = {"track": sorted(bpy.ops.tracksolve.track())}
    clip = area.spaces.active.clip
    results["find_surface"] = sorted(bpy.ops.tracksolve.find_surface())
    found = [t.name for t in clip.tracking.tracks if t.select]
    select(found[:2])
    results["set_surface_with_2"] = bpy.ops.tracksolve.set_surface.poll()
    select(found)
    results["set_surface"] = sorted(bpy.ops.tracksolve.set_surface())
    select([found[0], found[-1]])
    scene.tracksolve.scale_length = 2.0
    results["set_scale"] = sorted(bpy.ops.tracksolve.set_scale())
    scene.tracksolve.drop_count = 3
    results["drop_cubes"] = sorted(bpy.ops.tracksolve.drop_cubes())
    scene.tracksolve.planar_corners = GROUND_QUAD
    scene.tracksolve.planar_frame = 1
    results["planar_track"] = sorted(bpy.ops.tracksolve.planar_track())
print("EXTRESULT", json.dumps(results))
print("EXTREPORT " + scene["tracksolve_report"])
print(
    "EXTSTEPS "
    + json.dumps(
        {
            key: json.loads(scene[f"tracksolve_{key}"])
            for key in ("surface", "scale", "drop", "planar")
        }
    )
)
