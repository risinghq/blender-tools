"""Save a .blend with a clip open in the Movie Clip Editor and the scene
matched to it, untracked. tools/demos.py runs it in Blender:

blender -b --factory-startup -P tools/open_clip.py -- CLIP BLEND
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bpy  # noqa: E402

from blender_tools.core.editor import ClipEditor, save_blend  # noqa: E402
from blender_tools.core.scene import load_clip, match_scene  # noqa: E402

clip_path, blend = sys.argv[sys.argv.index("--") + 1 :]
clip = load_clip(clip_path)
match_scene(bpy.context.scene, clip)
ClipEditor(clip)
save_blend(blend)
