"""Open Blender with its window, run the extension on a clip, screenshot it.

blender --factory-startup -P panel_screenshot.py -- ZIP CLIP PNG

Installs ZIP, opens CLIP in a full-window Movie Clip Editor, presses Track
and Solve, saves a screenshot of
the window to PNG and quits. Run it with BLENDER_USER_RESOURCES set to an
empty folder so the install does not touch the user's own Blender. Blender
quits after QUIT_AFTER seconds whatever happens.
"""

import sys
import traceback

import bpy

QUIT_AFTER = 300.0
zip_path, clip_path, png_path = sys.argv[sys.argv.index("--") + 1 :][:3]


def log(text):
    # A Windows build started from another program may drop its console
    # output, so errors also go to a file beside the screenshot.
    sys.stderr.write(text)
    with open(png_path + ".log", "a", encoding="utf-8") as f:
        f.write(text)


def quit_blender():
    window = bpy.context.window_manager.windows[0]
    with bpy.context.temp_override(window=window):
        bpy.ops.wm.quit_blender()


def clip_editor():
    window = bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    area.type = "CLIP_EDITOR"
    return window, area


def track():
    bpy.ops.extensions.package_install_files(
        filepath=zip_path, repo="user_default", enable_on_install=True
    )
    window, area = clip_editor()
    space = area.spaces.active
    space.clip = bpy.data.movieclips.load(clip_path)
    with bpy.context.temp_override(window=window, area=area):
        bpy.ops.screen.screen_full_area()
    window, area = clip_editor()
    region = next(r for r in area.regions if r.type == "WINDOW")
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.clip.view_all()
        bpy.ops.tracksolve.track()
    area.tag_redraw()
    bpy.app.timers.register(screenshot, first_interval=2.0)


def screenshot():
    try:
        window = bpy.context.window_manager.windows[0]
        with bpy.context.temp_override(window=window):
            bpy.ops.screen.screenshot(filepath=png_path)
    except Exception:
        log(traceback.format_exc())
    finally:
        quit_blender()


def start():
    try:
        track()
    except Exception:
        log(traceback.format_exc())
        quit_blender()


bpy.app.timers.register(quit_blender, first_interval=QUIT_AFTER)
bpy.app.timers.register(start, first_interval=1.0)
