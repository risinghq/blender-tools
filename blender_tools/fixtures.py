"""Render the synthetic clips the tests of every addon use.

Run as a module: runner.run_local(blender, module="blender_tools.fixtures",
args=[OUT_DIR]), or bin/blender on this file with -- OUT_DIR.

Writes OUT_DIR/motion/, OUT_DIR/rotate/ and OUT_DIR/ground/, each holding
f_0001.png onward and truth.json with the camera's world matrix on every
frame. The motion camera travels sideways past boxes at several depths; the
rotate camera stays in place and only turns. The ground camera looks down
at a ground plane at Z = 0 with boxes on it and rises as it moves; its
truth.json also holds the two markers on the ground and their distance.
The markers stay well inside the frame on every frame of the ground clip: a
track that reaches the frame's edge drifts there and the solve drops it.
"""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Euler, Vector

FRAMES = 60
FPS = 24
SIZE = (640, 360)
LENS = 32.0
SENSOR = 36.0
GROUND_BOXES = [
    (-0.9, 2.8, 0.35),
    (0.9, 2.4, 0.3),
    (0.1, 3.9, 0.5),
    (1.4, 4.7, 0.6),
    (-1.5, 5.3, 0.7),
]
MARKERS = [(-0.1, 2.0), (0.2, 3.2)]
MARKER_PAD = 0.6
CHECKER_PART = 0.4


def texture():
    """Mid grey with scattered black and white squares: sharp corners."""
    rng = np.random.default_rng(7)
    n = 1024
    arr = np.full((n, n, 4), 0.5, dtype=np.float32)
    for _ in range(1200):
        x, y = rng.integers(0, n - 40, 2)
        w, h = rng.integers(8, 40, 2)
        arr[y : y + h, x : x + w, :3] = rng.choice((0.04, 0.96))
    arr[..., 3] = 1.0
    img = bpy.data.images.new("speckle", n, n, alpha=False)
    img.pixels = arr.ravel()
    img.pack()
    return img


def material(img):
    mat = bpy.data.materials.new("speckle")
    nodes = mat.node_tree.nodes
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = img
    mat.node_tree.links.new(tex.outputs["Color"], nodes["Principled BSDF"].inputs["Base Color"])
    return mat


def add(obj_op, mat, uv_scale=1.0, **kwargs):
    obj_op(**kwargs)
    obj = bpy.context.object
    obj.data.materials.append(mat)
    if uv_scale != 1.0:
        for loop in obj.data.uv_layers.active.data:
            loop.uv *= uv_scale
    return obj


def build_scene():
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "FLAT"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x, scene.render.resolution_y = SIZE
    scene.render.resolution_percentage = 100
    scene.render.fps = FPS
    scene.render.image_settings.file_format = "PNG"
    scene.frame_start, scene.frame_end = 1, FRAMES
    for obj in list(scene.objects):
        bpy.data.objects.remove(obj)
    mat = material(texture())

    add(bpy.ops.mesh.primitive_plane_add, mat, 16.0, size=80, location=(0, 20, 0))
    add(
        bpy.ops.mesh.primitive_plane_add,
        mat,
        6.0,
        size=40,
        location=(0, 34, 8),
        rotation=(math.radians(90), 0, 0),
    )
    for x, y, size in [
        (-2.6, 5, 1.2),
        (1.8, 7, 1.6),
        (-4.5, 10, 2.2),
        (3.8, 12, 2.4),
        (-0.8, 15, 2.6),
        (6.5, 19, 3.2),
        (-7.0, 22, 3.6),
        (2.0, 26, 4.0),
    ]:
        add(
            bpy.ops.mesh.primitive_cube_add,
            mat,
            size=size,
            location=(x, y, size / 2),
            rotation=(0, 0, math.radians(20 * x)),
        )

    data = bpy.data.cameras.new("truth")
    data.lens = LENS
    data.sensor_width = SENSOR
    cam = bpy.data.objects.new("truth", data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam


def render(out, name, pose, **facts):
    scene = bpy.context.scene
    cam = scene.camera
    folder = Path(out) / name
    folder.mkdir(parents=True, exist_ok=True)
    truth = {"lens": LENS, "sensor": SENSOR, "frames": {}, **facts}
    for frame in range(1, FRAMES + 1):
        t = (frame - 1) / (FRAMES - 1)
        cam.location, rotation = pose(t)
        cam.rotation_euler = Euler([math.radians(a) for a in rotation])
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        truth["frames"][str(frame)] = [list(row) for row in cam.matrix_world]
        scene.render.filepath = str(folder / f"f_{frame:04d}.png")
        bpy.ops.render.render(write_still=True)
    (folder / "truth.json").write_text(json.dumps(truth))


def marker():
    """A plain grey pad with a 2 x 2 black and white checker in its middle
    CHECKER_PART of its width: the checker's centre is the one strong corner
    near it, so detection puts a track there."""
    n = 100
    arr = np.full((n, n, 4), 0.5, dtype=np.float32)
    lo, mid, hi = (round(n * (1 + k * CHECKER_PART) / 2) for k in (-1, 0, 1))
    arr[lo:hi, lo:hi, :3] = 0.04
    arr[lo:mid, lo:mid, :3] = 0.96
    arr[mid:hi, mid:hi, :3] = 0.96
    arr[..., 3] = 1.0
    img = bpy.data.images.new("marker", n, n, alpha=False)
    img.pixels = arr.ravel()
    img.pack()
    return img


def build_ground():
    """A textured ground at Z = 0, boxes on it at several depths, and two
    markers on it whose centres are marker_distance apart."""
    scene = bpy.context.scene
    for obj in list(scene.objects):
        if obj is not scene.camera:
            bpy.data.objects.remove(obj)
    mat = bpy.data.materials["speckle"]
    add(bpy.ops.mesh.primitive_plane_add, mat, 5.0, size=20, location=(0, 5, 0))
    for x, y, size in GROUND_BOXES:
        add(
            bpy.ops.mesh.primitive_cube_add,
            mat,
            size=size,
            location=(x, y, size / 2),
            rotation=(0, 0, math.radians(25 * x)),
        )
    mark = material(marker())
    for x, y in MARKERS:
        add(bpy.ops.mesh.primitive_plane_add, mark, size=MARKER_PAD, location=(x, y, 0.002))


def survey(t):
    position = Vector((-0.8 + 1.6 * t, -0.2 * math.sin(math.pi * t), 1.4 + 0.5 * t))
    rotation = (55 + 3 * math.sin(math.pi * t), 0, 8 - 16 * t)
    return position, rotation


def travel(t):
    position = Vector((-3.0 + 6.0 * t, -1.0 + 1.2 * math.sin(math.pi * t), 1.6))
    rotation = (84 + 2 * math.sin(2 * math.pi * t), 1.5 * t, 6 - 12 * t)
    return position, rotation


def turn(t):
    rotation = (84 + 3 * math.sin(math.pi * t), 0, 16 - 32 * t)
    return Vector((0.0, -1.0, 1.6)), rotation


def main():
    out = sys.argv[sys.argv.index("--") + 1]
    build_scene()
    render(out, "motion", travel)
    render(out, "rotate", turn)
    build_ground()
    render(
        out,
        "ground",
        survey,
        markers=[list(m) for m in MARKERS],
        marker_distance=math.dist(*MARKERS),
    )


if __name__ == "__main__":
    main()
