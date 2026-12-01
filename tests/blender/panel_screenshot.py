"""Press the installed extensions' buttons in Blender's window and screenshot it.

bin/blender tests/blender/panel_screenshot.py --window --user [--windows]
    --send CLIP [--send TRUTH_JSON] [--send LIBRARY_BLEND] --out DIR
    [-- [--densify] [--preset KEY --frame F --points X,Y X,Y [--corners X,Y X,Y]]
        [--rect KEY --rect-at F X,Y X,Y X,Y X,Y ...] [--cube-size METRES]
        [--keep N ...] [--wall-tracks NAME,NAME,...] [--margin METRES]
        [--holdout KIND NAME FRAME TOP_FRAME TOP_X,Y X,Y X,Y [X,Y] ...]
        [--light-type KIND] [--light-pair F X,Y X,Y ...] [--light-penumbra F X,Y X,Y]
        [--light-reference F X,Y X,Y X,Y ...] [--bake]
        [--light-mode soft|shadows] [--soft-key SHARE]
        [--collection NAME] [--drop-count N] [--drop-scale MIN,MAX]
        [--camera-frames F ...] [--render-frames F ...]]

CLIP is a frame, a movie or a plate folder bin/ingest wrote; a plate opens
with Open Plate. --user starts Blender with the user's extensions, so the
buttons are the ones bin/install put there. Removes the startup objects,
opens the clip in a Movie Clip Editor over the whole window and presses
Track and Solve, then Find Surface, Set Surface, Densify with --densify,
the scale button, Set Proxies and Add Holdout when asked, and Drop,
stopping at the first that does not finish.

With --preset the scale is Click 2 Points, given the points and the
sheet's other corners in pixels from the top left of frame F. With --rect
it is Click 4 Corners of the rectangle preset KEY, once for each
--rect-at, a frame and the corners in pixels from its top left. Otherwise
it is Set Scale on the two tracks nearest the markers in TRUTH_JSON, the
ground clip's truth, and their true distance; without it, the first and
last found tracks at 1 m.

Set Proxies keeps the found planes --keep numbers and, with --wall-tracks,
a wall through those tracks. Each --holdout is Add Holdout of KIND
rectangle, quad or cylinder named NAME, its top edge clicked on TOP_FRAME
at TOP and its footprint on FRAME at the points after it, all in pixels
from the top left. The Light section's buttons follow, in the
--light-mode it sets: shadows when there is a --light-pair, else soft.
In shadows mode: Click Shadow Pair for each --light-pair, a frame, a
point on a real object and its shadow, as --light-type picks; Click
Penumbra; Click Reference around a white or grey region; and with
--bake, Bake Environment after saving the file as panel.blend. In soft
mode, with the soft key's share --soft-key: Bake Environment first,
then Click Reference. --collection drops copies of that collection of the
LIBRARY_BLEND sent.

Writes panel.png of the editor with its panel, camera.png of the 3D view
through the camera on the last frame, or camera-F.png on each of
--camera-frames, render-F.png, a half-size render through the camera of
each of --render-frames, and steps.json with each button's result and
what the steps stored.
"""

import argparse
import json
import sys

import bpy
import numpy as np

from blender_tools.core import plate as plates
from blender_tools.core import session
from blender_tools.core.window import biggest_area, fill_window, screenshot, scroll_to_end

DROP_COUNT = 8
DROP_SIZE = 0.15
MARGIN = 0.05


def select(clip, names):
    for track in clip.tracking.tracks:
        track.select = track.name in names


def marker_tracks(clip, truth):
    """The solved tracks nearest, on the first frame, the true image of
    each marker."""
    m = np.array(truth["frames"]["1"])
    size = np.array(clip.size, float)
    focal = truth["lens"] / truth["sensor"] * size[0]
    names = []
    for x, y in truth["markers"]:
        local = m[:3, :3].T @ (np.array([x, y, 0.0]) - m[:3, 3])
        pixel = focal * local[:2] / -local[2] + size / 2
        names.append(
            min(
                (t for t in clip.tracking.tracks if t.has_bundle and t.markers.find_frame(1)),
                key=lambda t: np.linalg.norm(np.array(t.markers.find_frame(1).co) * size - pixel),
            ).name
        )
    return names


def open_clip(space, path):
    if plates.is_plate(path):
        bpy.ops.tracksolve.open_plate("EXEC_DEFAULT", filepath=str(path))
    else:
        space.clip = bpy.data.movieclips.load(str(path))


def options():
    def point(text):
        return tuple(float(v) for v in text.split(","))

    parser = argparse.ArgumentParser(prog="panel_screenshot")
    parser.add_argument("--densify", action="store_true")
    parser.add_argument("--preset")
    parser.add_argument("--frame", type=int, default=1)
    parser.add_argument("--points", type=point, nargs=2, default=[])
    parser.add_argument("--corners", type=point, nargs=2, default=[])
    parser.add_argument("--rect")
    parser.add_argument("--rect-at", nargs=5, action="append", default=[])
    parser.add_argument("--cube-size", type=float, default=DROP_SIZE)
    parser.add_argument("--keep", type=int, nargs="+", default=[])
    parser.add_argument("--wall-tracks")
    parser.add_argument("--margin", type=float, default=MARGIN)
    parser.add_argument("--holdout", nargs="+", action="append", default=[])
    parser.add_argument("--collection")
    parser.add_argument("--drop-count", type=int, default=DROP_COUNT)
    parser.add_argument("--drop-scale", type=point, default=(1.0, 1.0))
    parser.add_argument("--camera-frames", type=int, nargs="+", default=[])
    parser.add_argument("--render-frames", type=int, nargs="+", default=[])
    parser.add_argument("--light-type", default="auto")
    parser.add_argument("--light-pair", nargs=3, action="append", default=[])
    parser.add_argument("--light-penumbra", nargs=3)
    parser.add_argument("--light-reference", nargs="+")
    parser.add_argument("--bake", action="store_true")
    parser.add_argument("--light-mode", choices=("soft", "shadows"))
    parser.add_argument("--soft-key", type=float, default=0.0)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def press_rect(clip, scene, o):
    scene.tracksolve.click_shape = "rectangle"
    scene.tracksolve.rect_preset = o.rect
    height = clip.size[1]
    result = []
    for frame, *corners in o.rect_at:
        pixels = [tuple(float(v) for v in c.split(",")) for c in corners]
        points = [{"name": str(i), "co": (x, height - y)} for i, (x, y) in enumerate(pixels)]
        result = sorted(bpy.ops.tracksolve.click_scale(frame=int(frame), points=points))
        if result != ["FINISHED"]:
            break
    return result


def press_scale(clip, scene, found, truth_path, o):
    if o.rect:
        return press_rect(clip, scene, o)
    if o.preset:
        scene.tracksolve.scale_preset = o.preset
        scene.tracksolve.sheet_check = bool(o.corners)
        height = clip.size[1]
        clicks = [*o.points, *o.corners]
        points = [{"name": str(i), "co": (x, height - y)} for i, (x, y) in enumerate(clicks)]
        return sorted(bpy.ops.tracksolve.click_scale(frame=o.frame, points=points))
    if truth_path:
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        pair, length = marker_tracks(clip, truth), truth["marker_distance"]
    else:
        pair, length = [found[0], found[-1]], 1.0
    select(clip, pair)
    scene.tracksolve.scale_length = length
    return sorted(bpy.ops.tracksolve.set_scale())


def press_layout(clip, scene, o):
    """Set Proxies and Add Holdout as o asks; {button: result}."""
    results = {}
    if o.keep or o.wall_tracks:
        for number in o.keep:
            scene.tracksolve.layout_keep[number - 1] = True
        if o.wall_tracks:
            select(clip, o.wall_tracks.split(","))
            scene.tracksolve.layout_selected = True
        scene.tracksolve.layout_margin = o.margin
        results["set_proxies"] = sorted(bpy.ops.tracksolve.set_proxies())
        if results["set_proxies"] != ["FINISHED"]:
            return results
    height = clip.size[1]
    for kind, name, frame, top_frame, *corners in o.holdout:
        pixels = [tuple(float(v) for v in c.split(",")) for c in corners]
        top = pixels[0]
        points = [{"name": str(i), "co": (x, height - y)} for i, (x, y) in enumerate(pixels[1:])]
        scene.tracksolve.holdout_footprint = kind
        scene.tracksolve.holdout_name = name
        scene.tracksolve.holdout_height = 0.0
        result = sorted(
            bpy.ops.tracksolve.add_holdout(
                frame=int(frame),
                points=points,
                top_frame=int(top_frame),
                top=(top[0], height - top[1]),
            )
        )
        results[f"add_holdout {name}"] = result
        if result != ["FINISHED"]:
            return results
    return results


def clicks(height, corners):
    pixels = [tuple(float(v) for v in c.split(",")) for c in corners]
    return [{"name": str(i), "co": (x, height - y)} for i, (x, y) in enumerate(pixels)]


def press_light(clip, scene, o):
    """The Light section's buttons as o asks; {button: result}."""
    results = {}
    height = clip.size[1]
    s = scene.tracksolve_light
    s.light_type = o.light_type
    s.light_mode = o.light_mode or ("shadows" if o.light_pair else "soft")
    s.light_soft_key = o.soft_key
    if s.light_mode == "soft" and o.bake:
        bpy.ops.wm.save_as_mainfile(filepath=str(session.out_dir() / "panel.blend"))
        results["bake_environment"] = sorted(bpy.ops.tracksolve.bake_environment())
        if results["bake_environment"] != ["FINISHED"]:
            return results
    presses = [("click_shadow_pair", pair) for pair in o.light_pair]
    if o.light_penumbra:
        presses.append(("click_penumbra", o.light_penumbra))
    if o.light_reference:
        presses.append(("click_reference", o.light_reference))
    for i, (button, (frame, *corners)) in enumerate(presses, 1):
        scene.frame_set(int(frame))
        operator = getattr(bpy.ops.tracksolve, button)
        result = sorted(operator(frame=int(frame), points=clicks(height, corners)))
        results[f"{button} {i}"] = result
        if result != ["FINISHED"]:
            return results
    if o.bake and s.light_mode == "shadows":
        bpy.ops.wm.save_as_mainfile(filepath=str(session.out_dir() / "panel.blend"))
        results["bake_environment"] = sorted(bpy.ops.tracksolve.bake_environment())
    return results


def press_drop(scene, o, library):
    s = scene.tracksolve_drop
    s.drop_count = o.drop_count
    s.drop_size = o.cube_size
    s.drop_scale = o.drop_scale
    if o.collection:
        s.drop_source = "collection"
        s.drop_name = o.collection
        s.drop_file = str(library)
    return sorted(bpy.ops.tracksolve.drop_cubes())


def press_buttons(clip_path, truth_path, library, o):
    """Press each button in turn; returns {button: result} up to the first
    that does not finish. Track and Solve must finish."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    window, area, region = fill_window("CLIP_EDITOR")
    scene = bpy.context.scene
    results = {}
    with bpy.context.temp_override(window=window, area=area, region=region):
        open_clip(area.spaces.active, clip_path)
        bpy.ops.clip.view_all()
        results["track"] = sorted(bpy.ops.tracksolve.track())
        if results["track"] != ["FINISHED"]:
            raise RuntimeError(f"Track and Solve returned {results['track']}")
        clip = area.spaces.active.clip
        results["find_surface"] = sorted(bpy.ops.tracksolve.find_surface())
        if results["find_surface"] != ["FINISHED"]:
            return results
        found = [t.name for t in clip.tracking.tracks if t.select]
        results["set_surface"] = sorted(bpy.ops.tracksolve.set_surface())
        if results["set_surface"] != ["FINISHED"]:
            return results
        if o.densify:
            results["densify"] = sorted(bpy.ops.tracksolve.densify())
            if results["densify"] != ["FINISHED"]:
                return results
        results["scale"] = press_scale(clip, scene, found, truth_path, o)
        if results["scale"] != ["FINISHED"]:
            return results
        layout = press_layout(clip, scene, o)
        results.update(layout)
        if any(r != ["FINISHED"] for r in layout.values()):
            return results
        light = press_light(clip, scene, o)
        results.update(light)
        if any(r != ["FINISHED"] for r in light.values()):
            return results
        results["drop_cubes"] = press_drop(scene, o, library)
        select(clip, found)
    return results


def proof():
    sent = session.sent()
    out = session.out_dir()
    o = options()
    truth = next((p for p in sent[1:] if p.suffix == ".json"), None)
    library = next((p for p in sent[1:] if p.suffix == ".blend"), None)
    results = press_buttons(sent[0], truth, library, o)
    scene = bpy.context.scene
    stored = {
        key: json.loads(scene[f"tracksolve_{key}"])
        for key in ("report", "found", "surface", "scale", "proxies", "holdouts", "light", "drop")
        if scene.get(f"tracksolve_{key}")
    }
    (out / "steps.json").write_text(
        json.dumps({"results": results, "stored": stored}, indent=2) + "\n", encoding="utf-8"
    )
    _, area, _ = biggest_area("CLIP_EDITOR")
    area.tag_redraw()
    yield 2.0
    scroll_to_end(area, "TOOLS")
    yield 1.0
    screenshot(out / "panel.png")
    window, area, region = biggest_area("VIEW_3D")
    space = area.spaces.active
    space.shading.type = "SOLID"
    space.shading.color_type = "MATERIAL"
    space.overlay.show_overlays = True
    space.region_3d.view_perspective = "CAMERA"
    shots = {f: f"camera-{f}.png" for f in o.camera_frames} or {scene.frame_end: "camera.png"}
    for frame, name in shots.items():
        scene.frame_set(frame)
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.view3d.view_center_camera()
        area.tag_redraw()
        yield 2.0
        screenshot(out / name)
    render(scene, out, o.render_frames)


def render(scene, out, frames):
    """Render each frame through the camera at half size, over the footage."""
    scene.render.resolution_percentage = 50
    for frame in frames:
        scene.frame_set(frame)
        scene.render.filepath = str(out / f"render-{frame}.png")
        bpy.ops.render.render(write_still=True)


session.steps(proof())
