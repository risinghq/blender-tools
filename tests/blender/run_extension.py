"""Install the extension zip, open a clip in the clip editor, press its button.

blender -b --factory-startup -P run_extension.py -- ZIP CLIP

Run it with BLENDER_USER_RESOURCES set to an empty folder so the install
does not touch the user's own Blender. Prints "EXTRESULT " and the
operator's result, then "EXTREPORT " and the report it stored on the scene.
"""

import sys

import bpy

zip_path, clip_path = sys.argv[sys.argv.index("--") + 1 :][:2]
bpy.ops.extensions.package_install_files(
    filepath=zip_path, repo="user_default", enable_on_install=True
)
addon = "bl_ext.user_default.track_solve"
assert addon in bpy.context.preferences.addons, "the extension is not enabled"

clip = bpy.data.movieclips.load(clip_path)
window = bpy.context.window_manager.windows[0]
area = window.screen.areas[0]
area.type = "CLIP_EDITOR"
area.spaces.active.clip = clip
region = next(r for r in area.regions if r.type == "WINDOW")
with bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region):
    result = bpy.ops.tracksolve.track()
print("EXTRESULT", sorted(result))
print("EXTREPORT " + bpy.context.scene["tracksolve_report"])
