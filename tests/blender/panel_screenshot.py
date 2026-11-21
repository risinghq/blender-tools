"""Press the installed Auto Track's buttons in Blender's window and screenshot it.

bin/blender tests/blender/panel_screenshot.py --window --user [--windows]
    --send CLIP [--send TRUTH_JSON] --out DIR

CLIP is a frame, a movie or a plate folder bin/ingest wrote; a plate opens
with Open Plate. --user starts Blender with the user's extensions, so the
buttons are the ones bin/install put there. Removes the startup objects,
opens the clip in a Movie Clip Editor over the whole window and presses
Track and Solve, then Find Surface, Set Surface, Set Scale and Drop Cubes,
stopping at the first that does not finish. Set Scale uses the two tracks
nearest the markers in TRUTH_JSON, the ground clip's truth, and their true
distance; without it, the first and last found tracks at 1 m. Writes
panel.png of the editor with its panel, camera.png of the 3D view through
the camera on the last frame, and steps.json with each button's result and
what the steps stored.
"""

import json

import bpy
import numpy as np

from blender_tools import plate as plates
from blender_tools import session
from blender_tools.window import biggest_area, fill_window, screenshot, scroll_to_end

DROP_COUNT = 8
DROP_SIZE = 0.15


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


def press_buttons(clip_path, truth_path):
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
        if truth_path:
            truth = json.loads(truth_path.read_text(encoding="utf-8"))
            pair, length = marker_tracks(clip, truth), truth["marker_distance"]
        else:
            pair, length = [found[0], found[-1]], 1.0
        select(clip, pair)
        scene.tracksolve.scale_length = length
        results["set_scale"] = sorted(bpy.ops.tracksolve.set_scale())
        if results["set_scale"] != ["FINISHED"]:
            return results
        scene.tracksolve.drop_count = DROP_COUNT
        scene.tracksolve.drop_size = DROP_SIZE
        results["drop_cubes"] = sorted(bpy.ops.tracksolve.drop_cubes())
        select(clip, found)
    return results


def proof():
    sent = session.sent()
    out = session.out_dir()
    results = press_buttons(sent[0], sent[1] if len(sent) > 1 else None)
    scene = bpy.context.scene
    stored = {
        key: json.loads(scene[f"tracksolve_{key}"])
        for key in ("report", "surface", "scale", "drop")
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
    scene.frame_set(scene.frame_end)
    window, area, region = biggest_area("VIEW_3D")
    space = area.spaces.active
    space.shading.type = "SOLID"
    space.shading.color_type = "MATERIAL"
    space.overlay.show_overlays = True
    space.region_3d.view_perspective = "CAMERA"
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.view3d.view_center_camera()
    area.tag_redraw()
    yield 2.0
    screenshot(out / "camera.png")


session.steps(proof())
