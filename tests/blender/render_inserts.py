"""Render a .blend's planar inserts over its clip on some frames.

blender -b PLANAR.blend -P render_inserts.py -- OUT_DIR FRAME...

Renders the frames through the "Planar inserts" compositor group at the
clip's size and writes OUT_DIR/FRAME.npy for each: its RGB pixels, rows
from the top. Prints "INSERTS " and the list of files written.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender_tools.core.sheet import clip_render, render_tile  # noqa: E402
from blender_tools.tracksolve.insert import INSERTS  # noqa: E402
from blender_tools.tracksolve.scene import tagged  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1 :]
out = Path(args[0])
out.mkdir(parents=True, exist_ok=True)
scene = bpy.context.scene
clip = scene.active_clip
tree = next(iter(tagged(INSERTS, bpy.data.node_groups)))
written = []
with clip_render(scene, clip, tree):
    scene.render.resolution_percentage = 100
    for frame in map(int, args[1:]):
        tile = render_tile(scene, frame, out, clip.size[0])
        path = out / f"{frame}.npy"
        np.save(path, tile[::-1, :, :3])
        written.append(str(path))
print("INSERTS " + json.dumps(written))
