"""Print what a demo .blend that tools/demos.py built holds.

blender -b DEMO.blend -P demo_check.py

Prints "DEMO " and the clip a Movie Clip Editor shows, as stored and whether
it loads, its tracks, whether its camera is solved, the scene's units, and
why Drop would refuse.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import bpy  # noqa: E402

from blender_tools.core.scene import units  # noqa: E402
from blender_tools.simulate.drop import drop_refusal  # noqa: E402

scene = bpy.context.scene
shown = [
    area.spaces.active.clip
    for screen in bpy.data.screens
    for area in screen.areas
    if area.type == "CLIP_EDITOR" and area.spaces.active.clip
]
clip = shown[0] if shown else None
print(
    "DEMO "
    + json.dumps(
        {
            "clip": clip and clip.filepath,
            "loads": bool(clip and clip.size[0]),
            "tracks": clip and len(clip.tracking.tracks),
            "solved": bool(clip and clip.tracking.reconstruction.is_valid),
            "units": units(scene),
            "drop_refusal": drop_refusal(scene, clip),
        }
    )
)
