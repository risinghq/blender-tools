"""Render what three mirrors show of a dark plate through plate_rays.

blender -b -P plate_room.py -- OUT_DIR

The camera looks along +y, DOWN degrees below the horizon, at three mirrors
over a black world. The left one bounces its rays past the frame's side, low
enough to miss the room, the middle one up into a pane of the
room's window bank, the right one up over the bank onto the wall. Prints
"MIRRORS ", the median linear red each mirror shows, and the room's WALL and
WINDOW.
"""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender_tools.platecomp.plate_rays import WALL, WINDOW, plate_rays  # noqa: E402

PLATE = 0.02
WIDTH, HEIGHT = 256, 144
# The room fades in over half a frame above its top, so a camera looking
# down lets a mirror reach the window bank without bouncing steeply.
DOWN = 15.0
DEPTH = 4.0
LOW = -DEPTH * math.tan(math.radians(DOWN))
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
# The EXR names its colour space, and the clip keeps it, so the clip reads
# back PLATE.
clip = bpy.data.movieclips.load(str(out / "plate.0001.exr"))

camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
camera.rotation_euler = (math.radians(90 - DOWN), 0, 0)
scene.collection.objects.link(camera)
scene.camera = camera

mirror = bpy.data.materials.new("Mirror")
shader = mirror.node_tree.nodes["Principled BSDF"]
shader.inputs["Base Color"].default_value = (1, 1, 1, 1)
shader.inputs["Metallic"].default_value = 1.0
shader.inputs["Roughness"].default_value = 0.0


def add_mirror(x, bounce):
    """A mirror at (x, DEPTH, LOW) facing so the camera's ray to it leaves
    along bounce."""
    bpy.ops.mesh.primitive_plane_add(size=0.2, location=(x, DEPTH, LOW))
    obj = bpy.context.object
    incoming = Vector((x, DEPTH, LOW)).normalized()
    normal = (Vector(bounce).normalized() - incoming).normalized()
    obj.rotation_euler = Vector((0, 0, 1)).rotation_difference(normal).to_euler()
    obj.data.materials.append(mirror)


def toward(azimuth, elevation):
    """The direction azimuth degrees left of the camera's heading, +y, and
    elevation degrees up."""
    az, el = math.radians(90 + azimuth), math.radians(elevation)
    return (math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el))


add_mirror(-0.9, toward(56, -10))
# The middle of a pane, between two mullions and between the transom and
# the lintel.
add_mirror(0.3, toward(-23.5, 17))
add_mirror(1.0, toward(0, 56))

world = bpy.data.worlds.new("World")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0, 0, 0, 1)
scene.world = world
plate_rays(scene, clip)

scene.render.engine = "CYCLES"
scene.cycles.samples = 4
scene.cycles.use_denoising = False
scene.render.resolution_x, scene.render.resolution_y = WIDTH, HEIGHT
scene.render.image_settings.file_format = "OPEN_EXR"
scene.render.filepath = str(out / "render.exr")
bpy.ops.render.render(write_still=True)

image = bpy.data.images.load(scene.render.filepath)
red = np.array(image.pixels[:]).reshape(HEIGHT, WIDTH, 4)[:, :, 0]
# The camera sees the black world around the mirrors.
mirrors = red > 0.005
# A pixel on a mirror's edge mixes the mirror with the world.
inside = mirrors.copy()
for axis in (0, 1):
    for step in (1, -1):
        inside &= np.roll(mirrors, step, axis)


def seen(columns):
    return float(np.median(red[:, columns][inside[:, columns]]))


shown = {
    "side": seen(slice(0, 100)),
    "window": seen(slice(100, 186)),
    "wall": seen(slice(186, WIDTH)),
    "WALL": WALL,
    "WINDOW": WINDOW,
    "PLATE": PLATE,
}
print("MIRRORS " + json.dumps(shown))
