"""Open a clip in the clip editor, press the installed extension's buttons.

blender -b -P run_extension.py -- CLIP BLEND

Run it with BLENDER_USER_RESOURCES set to the user folder bin/install put
the extension in, so the extension loads from the repository install.
Presses Track and Solve, then Find Surface and Set Surface, checks that
Densify is enabled without pressing it, then presses Click 2 Points on two
of the surface's markers, Click 4 Corners on four of them as a 1 x 0.5 m
rectangle, Set Scale on two of the surface's tracks, Set Proxies with the
first wall kept, Outline Wall on a patch of the back wall, Click Room Floor
on a corner of the rectangle and a point
40 pixels below it, Add Holdout over three of those corners at a typed height,
Click Shadow Pair on the holdout's top and a point on the surface in front
of it, Clear Light, saves the scene as BLEND and presses Bake Environment
in Shadow Pairs mode with no pair, clicks the shadow pair again, moves the
key light and presses Set Scale again, which rebuilds it, then Drop Cubes,
Click Pour on the rectangle's second corner with the Draft preset,
and Planar Track on a quad of the ground in the first frame. Prints
"EXTRESULT " and the results of the operators, "EXTREPORT " and the
tracking report stored on the scene, and "EXTSTEPS " and JSON of what the
later steps stored.
"""

import json
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

GROUND_QUAD = (160, 270, 480, 270, 520, 340, 120, 340)
# The back wall from Y = 34, X = -2 to 4, Z = 5.5 to 8 on the first frame, in
# pixels from the bottom left.
WALL_QUAD = ((398, 305), (500, 306), (502, 350), (398, 348))

clip_path, blend_path = sys.argv[sys.argv.index("--") + 1 :][:2]
ADDONS = ("track_solve", "set_from_footage", "light_match", "drop", "planar_insert", "sand")
for addon in ADDONS:
    enabled = f"bl_ext.blender_tools.{addon}" in bpy.context.preferences.addons
    assert enabled, f"{addon} is not enabled"

clip = bpy.data.movieclips.load(clip_path)
window = bpy.context.window_manager.windows[0]
area = window.screen.areas[0]
area.type = "CLIP_EDITOR"
area.spaces.active.clip = clip
region = next(r for r in area.regions if r.type == "WINDOW")
scene = bpy.context.scene


def shown(point):
    """point as the scene camera sees it on the current frame, in pixels
    from the bottom left."""
    u, v, _ = world_to_camera_view(scene, scene.camera, Vector(point))
    return (u * clip.size[0], v * clip.size[1])


def shadow_pair(name):
    """The middle of holdout name's top face, and the point on the surface
    in front of it, toward the camera, by half its height."""
    obj = bpy.data.objects[name]
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    height = max(c.z for c in corners)
    top = sum((c for c in corners if c.z > height - 1e-6), Vector()) / 4
    toward = scene.camera.matrix_world.translation - top
    toward.z = 0
    cast = top + toward.normalized() * height / 2
    cast.z = 0
    return [{"name": str(i), "co": shown(p)} for i, p in enumerate((top, cast))]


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
    results["densify_ready"] = bpy.ops.tracksolve.densify.poll()
    scene.tracksolve.scale_length = 2.0
    frame = scene.frame_start
    markers = [clip.tracking.tracks[n].markers.find_frame(frame) for n in found]
    live = [m.co for m in markers if m and not m.mute]
    points = [
        {"name": str(i), "co": (co[0] * clip.size[0], co[1] * clip.size[1])}
        for i, co in enumerate((live[0], live[-1]))
    ]
    results["click_scale"] = sorted(bpy.ops.tracksolve.click_scale(frame=frame, points=points))
    results["clicked_frame"] = json.loads(scene["tracksolve_scale"])["frame"]
    scene.tracksolve.click_shape = "rectangle"
    scene.tracksolve.rect_preset = "custom"
    scene.tracksolve.rect_size = (1.0, 0.5)
    ring = [
        max(live, key=lambda co, sx=sx, sy=sy: sx * co[0] + sy * co[1])
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]
    corners = [
        {"name": str(i), "co": (co[0] * clip.size[0], co[1] * clip.size[1])}
        for i, co in enumerate(ring)
    ]
    results["click_rectangle"] = sorted(bpy.ops.tracksolve.click_scale(frame=frame, points=corners))
    known = json.loads(scene["tracksolve_scale"])["known_rectangle"]
    results["rectangle"] = [sorted(known["clicks"]), known["size_m"]]
    scene.tracksolve.click_shape = "points"
    select([found[0], found[-1]])
    results["set_scale"] = sorted(bpy.ops.tracksolve.set_scale())
    planes = json.loads(scene["tracksolve_found"])["planes"]
    wall = next(i for i, p in enumerate(planes) if p["facing"] == "wall")
    scene.tracksolve.layout_keep[wall] = True
    results["set_proxies"] = sorted(bpy.ops.tracksolve.set_proxies())
    outline = [{"name": str(i), "co": co} for i, co in enumerate(WALL_QUAD)]
    results["outline_wall"] = sorted(bpy.ops.tracksolve.outline_wall(frame=frame, points=outline))
    results["outlined_selected"] = sorted(t.name for t in clip.tracking.tracks if t.select)
    edge = corners[0]["co"]
    below = {"name": "1", "co": (edge[0], edge[1] - 40)}
    results["click_room_floor"] = sorted(
        bpy.ops.tracksolve.click_room_floor(frame=frame, points=[corners[0], below])
    )
    results["room_floor_depth"] = scene.tracksolve.layout_floor_depth
    scene.tracksolve.holdout_height = 0.3
    results["add_holdout"] = sorted(bpy.ops.tracksolve.add_holdout(frame=frame, points=corners[:3]))
    scene.frame_set(frame)
    pair = shadow_pair("Holdout 1")
    bpy.ops.tracksolve.click_shadow_pair(frame=frame, points=pair)
    results["clear_light"] = sorted(bpy.ops.tracksolve.clear_light())
    results["light_after_clear"] = scene.get("tracksolve_light")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    scene.tracksolve_light.light_mode = "shadows"
    try:
        results["bake_in_shadows_mode"] = sorted(bpy.ops.tracksolve.bake_environment())
    except RuntimeError as e:
        results["bake_in_shadows_mode"] = str(e)
    results["light_after_bake"] = scene.get("tracksolve_light")
    results["click_shadow_pair"] = sorted(
        bpy.ops.tracksolve.click_shadow_pair(frame=frame, points=pair)
    )
    key = next(o for o in bpy.data.objects if o.get("tracksolve_role") == "light")
    fitted = key.matrix_world.translation.copy()
    key.location.x += 5.0
    select([found[0], found[-1]])
    results["set_scale_again"] = sorted(bpy.ops.tracksolve.set_scale())
    results["light_rebuilt"] = (key.matrix_world.translation - fitted).length
    results["light_preset"] = sorted(bpy.ops.lightmatch.preset(name="grey-card"))
    results["preset_albedo"] = scene.tracksolve_light.light_albedo
    results["drop_preset"] = sorted(bpy.ops.drop.preset(name="dice"))
    scene.tracksolve_drop.drop_count = 3
    results["drop_cubes"] = sorted(bpy.ops.tracksolve.drop_cubes())
    results["sand_preset"] = sorted(bpy.ops.sand.preset(name="draft"))
    results["click_pour"] = sorted(bpy.ops.sand.click_pour(frame=frame, point=corners[1]["co"]))
    scene.tracksolve_planar.planar_corners = GROUND_QUAD
    scene.tracksolve_planar.planar_frame = 1
    results["planar_track"] = sorted(bpy.ops.tracksolve.planar_track())
print("EXTRESULT", json.dumps(results))
print("EXTREPORT " + scene["tracksolve_report"])
STEPS = ("surface", "scale", "proxies", "holdouts", "light", "drop", "sand", "planar")
print("EXTSTEPS " + json.dumps({key: json.loads(scene[f"tracksolve_{key}"]) for key in STEPS}))
