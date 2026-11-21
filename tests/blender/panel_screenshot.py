"""Open Blender with its window, run the extension on a clip, screenshot it.

blender --factory-startup -P panel_screenshot.py -- ZIP CLIP PREFIX [TRUTH_JSON]

Installs ZIP, removes the startup objects, opens CLIP in a full-window
Movie Clip Editor and presses
Track and Solve, Find Surface, Set Surface, Set Scale and Drop Cubes.
Set Scale uses the two tracks nearest the markers in TRUTH_JSON, the
ground clip's truth, and their true distance; without it, the first and
last found tracks at 1 m. Saves PREFIX-panel.png of the editor with its
panel and PREFIX-camera.png of the 3D view through the camera on the last
frame, then quits. Run it with BLENDER_USER_RESOURCES set to an empty
folder so the install does not touch the user's own Blender. Blender quits
after QUIT_AFTER seconds whatever happens.
"""

import json
import sys
import traceback

import bpy
import numpy as np

QUIT_AFTER = 600.0
DROP_COUNT = 8
args = sys.argv[sys.argv.index("--") + 1 :]
zip_path, clip_path, prefix = args[:3]
truth_path = args[3] if len(args) > 3 else None


def log(text):
    # A Windows build started from another program may drop its console
    # output, so messages also go to a file beside the screenshots.
    sys.stderr.write(text)
    with open(prefix + ".log", "a", encoding="utf-8") as f:
        f.write(text)


def quit_blender():
    window = bpy.context.window_manager.windows[0]
    with bpy.context.temp_override(window=window):
        bpy.ops.wm.quit_blender()


def biggest_area(kind):
    window = bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    area.type = kind
    return window, area, next(r for r in area.regions if r.type == "WINDOW")


def screenshot(name):
    window = bpy.context.window_manager.windows[0]
    with bpy.context.temp_override(window=window):
        bpy.ops.screen.screenshot(filepath=f"{prefix}-{name}.png")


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


def run(name, op):
    result = sorted(op())
    log(f"{name}: {result}\n")
    if result != ["FINISHED"]:
        raise RuntimeError(f"{name} returned {result}")


def press_buttons():
    bpy.ops.extensions.package_install_files(
        filepath=zip_path, repo="user_default", enable_on_install=True
    )
    # The startup cube sits at the origin, where the surface goes, and the
    # buttons leave the user's own objects alone.
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    window, area, _ = biggest_area("CLIP_EDITOR")
    clip = bpy.data.movieclips.load(clip_path)
    area.spaces.active.clip = clip
    with bpy.context.temp_override(window=window, area=area):
        bpy.ops.screen.screen_full_area()
    window, area, region = biggest_area("CLIP_EDITOR")
    scene = bpy.context.scene
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.clip.view_all()
        run("track", bpy.ops.tracksolve.track)
        run("find_surface", bpy.ops.tracksolve.find_surface)
        found = [t.name for t in clip.tracking.tracks if t.select]
        run("set_surface", bpy.ops.tracksolve.set_surface)
        if truth_path:
            with open(truth_path, encoding="utf-8") as f:
                truth = json.load(f)
            pair, length = marker_tracks(clip, truth), truth["marker_distance"]
        else:
            pair, length = [found[0], found[-1]], 1.0
        select(clip, pair)
        scene.tracksolve.scale_length = length
        run("set_scale", bpy.ops.tracksolve.set_scale)
        scene.tracksolve.drop_count = DROP_COUNT
        scene.tracksolve.drop_size = 0.15
        run("drop_cubes", bpy.ops.tracksolve.drop_cubes)
        select(clip, found)
    for key in ("surface", "scale", "drop"):
        log(f"{key}: {scene.get(f'tracksolve_{key}', '')[:2000]}\n")
    area.tag_redraw()
    bpy.app.timers.register(scroll_to_panel, first_interval=2.0)


def scroll_to_panel():
    # The sidebar only knows its height after a redraw has laid out the
    # panels, so it scrolls from a timer rather than after the operators.
    try:
        window, area, _ = biggest_area("CLIP_EDITOR")
        tools = next(r for r in area.regions if r.type == "TOOLS")
        with bpy.context.temp_override(window=window, area=area, region=tools):
            for _ in range(40):
                bpy.ops.view2d.scroll_down(page=True)
        area.tag_redraw()
        bpy.app.timers.register(panel_then_camera, first_interval=1.0)
    except Exception:
        log(traceback.format_exc())
        quit_blender()


def panel_then_camera():
    try:
        screenshot("panel")
        scene = bpy.context.scene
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
        bpy.app.timers.register(camera, first_interval=2.0)
    except Exception:
        log(traceback.format_exc())
        quit_blender()


def camera():
    try:
        screenshot("camera")
    except Exception:
        log(traceback.format_exc())
    finally:
        quit_blender()


def start():
    try:
        press_buttons()
    except Exception:
        log(traceback.format_exc())
        quit_blender()


bpy.app.timers.register(quit_blender, first_interval=QUIT_AFTER)
bpy.app.timers.register(start, first_interval=1.0)
