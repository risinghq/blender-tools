"""Render what two mirrors show of a dark plate through plate_rays.

blender -b -P plate_ceiling.py -- OUT_DIR

The camera looks along +y at two mirrors. The left one bounces its rays
past the frame's side, the right one above the frame's top. Prints
"MIRRORS ", the median linear red each mirror shows and the ceiling's.
"""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender_tools.platecomp.plate_rays import CEILING, plate_rays  # noqa: E402

PLATE = 0.1
out = Path(sys.argv[sys.argv.index("--") + 1 :][0])
out.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.save_as_mainfile(filepath=str(out / "mirrors.blend"))
scene = bpy.context.scene

plate = bpy.data.images.new("plate", 32, 18, float_buffer=True)
plate.pixels.foreach_set(np.tile((PLATE, PLATE, PLATE, 1.0), 32 * 18).astype(np.float32))
plate.filepath_raw = str(out / "plate.0001.exr")
plate.file_format = "OPEN_EXR"
plate.save()
bpy.data.images.remove(plate)
clip = bpy.data.movieclips.load(str(out / "plate.0001.exr"))
clip.colorspace_settings.name = "Linear Rec.709"

camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
camera.rotation_euler = (math.pi / 2, 0, 0)
scene.collection.objects.link(camera)
scene.camera = camera

mirror = bpy.data.materials.new("Mirror")
shader = mirror.node_tree.nodes["Principled BSDF"]
shader.inputs["Base Color"].default_value = (1, 1, 1, 1)
shader.inputs["Metallic"].default_value = 1.0
shader.inputs["Roughness"].default_value = 0.0


def add_mirror(x, bounce):
    """A mirror at (x, 4, 0) facing so a ray along +y leaves along bounce."""
    bpy.ops.mesh.primitive_plane_add(size=1.4, location=(x, 4, 0))
    obj = bpy.context.object
    normal = (Vector((0, 1, 0)) - Vector(bounce).normalized()).normalized()
    obj.rotation_euler = Vector((0, 0, 1)).rotation_difference(-normal).to_euler()
    obj.data.materials.append(mirror)


add_mirror(-0.8, (-1.5, 1, 0))
add_mirror(0.8, (0, 1, 1.5))

world = bpy.data.worlds.new("World")
scene.world = world
plate_rays(scene, clip)

scene.render.engine = "CYCLES"
scene.cycles.samples = 4
scene.cycles.use_denoising = False
scene.render.resolution_x, scene.render.resolution_y = 64, 36
scene.render.image_settings.file_format = "OPEN_EXR"
scene.render.filepath = str(out / "render.exr")
bpy.ops.render.render(write_still=True)

image = bpy.data.images.load(scene.render.filepath)
red = np.array(image.pixels[:]).reshape(36, 64, 4)[:, :, 0]
# The camera sees the world's own grey around the mirrors; a mirror is
# whatever is brighter than the corner.
mirrors = red > red[0, 0] + 0.1


def seen(half):
    return float(np.median(red[:, half][mirrors[:, half]]))


shown = {"side": seen(slice(0, 32)), "top": seen(slice(32, 64)), "ceiling": CEILING[0]}
print("MIRRORS " + json.dumps(shown))
