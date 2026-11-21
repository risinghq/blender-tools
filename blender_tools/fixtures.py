"""Render the synthetic clips the tests of every addon use.

Run as a module: runner.run_local(blender, module="blender_tools.fixtures",
args=[OUT_DIR, SET]), or bin/blender on this file with -- OUT_DIR SET. SET
is "solve", the default, "shutter", "planar", "lit" or "room".

The solve set writes OUT_DIR/motion/, OUT_DIR/rotate/ and OUT_DIR/ground/,
each holding
f_0001.png onward and truth.json with the camera's world matrix on every
frame. The motion camera travels sideways past boxes at several depths; the
rotate camera stays in place and only turns. The ground camera looks down
at a ground plane at Z = 0 with boxes on it and rises as it moves; its
truth.json also holds the two markers on the ground and their distance, and
each box's centre on the ground, side and turn about Z.
The markers stay well inside the frame on every frame of the ground clip: a
track that reaches the frame's edge drifts there and the solve drops it.

The shutter set renders the motion scene with Cycles along a shaking path,
twice: OUT_DIR/shake/ with a global shutter, and OUT_DIR/shake_rs/ with a
rolling shutter that reads the rows from top to bottom over READOUT frames.
Its truth.json holds the camera on each frame, which is where the middle
row sees it from, and the readout. The shake changes the camera's speed
from frame to frame: under a steady motion a rolling shutter only bends
the scene, which a solve takes for its shape.

The planar set renders OUT_DIR/planar/: the motion scene with a textured
screen standing among the boxes and a thin pole in front of it, which
crosses part of the screen as the camera moves past and turns to keep the
screen in view. OUT_DIR/planar_pan/ is the same move with the camera turned
away from the screen and back in the middle of the clip, so the screen
leaves the frame for a while. Each truth.json holds the camera on each
frame, the screen's size and its corners in the world, and its corners on
each frame in image pixels from the top left corner: top left, top right,
bottom right, bottom left.

The lit set renders the ground scene with Cycles along the ground
camera's path, with a grey card on the ground, under a known light and a
black world: OUT_DIR/lit_sun/ under a sun and OUT_DIR/lit_point/ under a
point light. Each truth.json holds the camera on each frame, the boxes,
the light (its kind, its direction toward the light or its position, its
size, colour and strength) and the card's centre, side and albedo.

The room set renders the same along the ground camera's path to
OUT_DIR/room/, lit only by a world of a room under soft light: dim walls,
a brighter ceiling and a soft-edged bright window, none of which the
camera sees. The ground is a plain matte grey and one box is a matte box
of the card's albedo. Its truth.json holds the camera on each frame, the
boxes, the card and the room: which box is matte, the albedos, and the
world's walls, ceiling and window.
"""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Euler, Matrix, Vector

from blender_tools import panorama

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
READOUT = 0.8
SHUTTER_SAMPLES = 16
SHUTTER_KEYS = 4
SCREEN_SIZE = (2.4, 1.5)
SCREEN_CENTRE = (0.4, 5.0, 1.7)
SCREEN_TURN = 25.0
POLE = (0.1, 3.3, 1.5)
POLE_SIZE = (0.08, 0.08, 3.0)
CARD = {"centre": [0.0, 2.6], "side": 0.4, "albedo": 0.5}
LIGHTS = {
    "sun": {
        "kind": "sun",
        "direction": [-0.55, -0.25, 0.8],
        "angle_deg": 2.0,
        "colour": [1.0, 0.85, 0.7],
        "strength": 3.0,
    },
    "point": {
        "kind": "point",
        "position": [-1.6, 1.2, 2.6],
        "radius": 0.05,
        "colour": [0.75, 0.85, 1.0],
        "strength": 400.0,
    },
}
LIT_SAMPLES = 32
PAN_DEG = 50.0
PAN_FROM = 0.3
PAN_TO = 0.8
ROOM = {
    "box": 1,
    "albedo": 0.5,
    "ground_albedo": 0.35,
    "walls": [0.25, 0.24, 0.22],
    "ceiling": [0.6, 0.6, 0.58],
    "ceiling_from_deg": 30.0,
    "ceiling_full_deg": 65.0,
    "window": {
        "azimuth_deg": 0.0,
        "elevation_deg": 20.0,
        "width_deg": 40.0,
        "height_deg": 30.0,
        "edge_deg": 5.0,
        "radiance": [3.8, 4.0, 4.2],
    },
}
ROOM_PANORAMA = (512, 256)
ROOM_SAMPLES = 64


def texture(name="speckle", seed=7, squares=1200):
    """Mid grey with scattered black and white squares: sharp corners."""
    rng = np.random.default_rng(seed)
    n = 1024
    arr = np.full((n, n, 4), 0.5, dtype=np.float32)
    for _ in range(squares):
        x, y = rng.integers(0, n - 40, 2)
        w, h = rng.integers(8, 40, 2)
        arr[y : y + h, x : x + w, :3] = rng.choice((0.04, 0.96))
    arr[..., 3] = 1.0
    img = bpy.data.images.new(name, n, n, alpha=False)
    img.pixels = arr.ravel()
    img.pack()
    return img


def material(img):
    mat = bpy.data.materials.new(img.name)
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
    ground = add(bpy.ops.mesh.primitive_plane_add, mat, 5.0, size=20, location=(0, 5, 0))
    boxes = [
        add(
            bpy.ops.mesh.primitive_cube_add,
            mat,
            size=size,
            location=(x, y, size / 2),
            rotation=(0, 0, math.radians(25 * x)),
        )
        for x, y, size in GROUND_BOXES
    ]
    mark = material(marker())
    for x, y in MARKERS:
        add(bpy.ops.mesh.primitive_plane_add, mark, size=MARKER_PAD, location=(x, y, 0.002))
    return ground, boxes


def build_screen():
    """The screen, a textured quad standing among the boxes and turned
    toward the camera, and the thin pole in front of it. Returns the
    screen's corners in the world: top left, top right, bottom right,
    bottom left as the camera sees it."""
    width, height = SCREEN_SIZE
    screen = add(
        bpy.ops.mesh.primitive_plane_add,
        material(texture("screen", seed=11, squares=2400)),
        2.0,
        size=1,
        location=SCREEN_CENTRE,
        rotation=(math.radians(90), 0, math.radians(SCREEN_TURN)),
    )
    screen.scale = (width, height, 1)
    speckle = bpy.data.materials["speckle"]
    pole = add(bpy.ops.mesh.primitive_cube_add, speckle, size=1, location=POLE)
    pole.scale = POLE_SIZE
    bpy.context.view_layer.update()
    local = [(-0.5, 0.5, 0), (0.5, 0.5, 0), (0.5, -0.5, 0), (-0.5, -0.5, 0)]
    return [screen.matrix_world @ Vector(c) for c in local]


def image_corners(corners):
    """Where the scene camera sees corners, in image pixels from the top
    left corner of the frame."""
    scene = bpy.context.scene
    width, height = SIZE
    seen = [world_to_camera_view(scene, scene.camera, c) for c in corners]
    return [[u * width, (1 - v) * height] for u, v, _ in seen]


def orbit(t):
    """A camera that moves sideways, forward and up past the screen, and
    turns to keep it near the middle of the frame."""
    position = Vector((-2.2 + 4.4 * t, -1.2 + 0.8 * t, 1.5 + 0.4 * math.sin(math.pi * t)))
    x, y, z = SCREEN_CENTRE
    yaw = -math.degrees(math.atan2(x - position.x, y - position.y))
    pitch = 90 + math.degrees(math.atan2(z - position.z, y - position.y))
    return position, (pitch + 1.5 * math.sin(2 * math.pi * t), 2 * math.sin(math.pi * t), yaw)


def pan(t):
    """orbit, with the camera turned away from the screen and back over
    the middle of the clip, so the screen leaves the frame for a while."""
    position, (pitch, roll, yaw) = orbit(t)
    away = (t - PAN_FROM) / (PAN_TO - PAN_FROM)
    if 0 < away < 1:
        yaw += PAN_DEG * math.sin(math.pi * away) ** 2
    return position, (pitch, roll, yaw)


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


def shake(t):
    position = Vector((-2.0 + 4.0 * t, -1.0 + 0.6 * math.sin(math.pi * t), 1.6))
    rotation = (
        84 + 2.5 * math.sin(5 * math.pi * t) + 0.6 * math.sin(12 * math.pi * t),
        0.8 * math.sin(3.4 * math.pi * t),
        6 - 12 * t + 4 * math.sin(4 * math.pi * t + 0.5) + 0.8 * math.sin(14 * math.pi * t + 1),
    )
    return position, rotation


def emissive():
    """Light each textured material by its own texture alone, the flat look
    Workbench gives, so Cycles needs no lights."""
    for mat in bpy.data.materials:
        nodes = mat.node_tree.nodes
        tex = next((n for n in nodes if n.type == "TEX_IMAGE"), None)
        if tex is None:
            continue
        emission = nodes.new("ShaderNodeEmission")
        mat.node_tree.links.new(tex.outputs["Color"], emission.inputs["Color"])
        mat.node_tree.links.new(emission.outputs[0], nodes["Material Output"].inputs["Surface"])


def render_shutter(out, name, pose, readout):
    """Render with Cycles, the camera keyed every quarter frame along pose,
    and a rolling shutter of readout frames from the top row down, or a
    global shutter when readout is 0."""
    scene = bpy.context.scene
    cam = scene.camera
    cam.animation_data_clear()
    for step in range(SHUTTER_KEYS * (FRAMES - 1) + 1):
        frame = 1 + step / SHUTTER_KEYS
        cam.location, rotation = pose((frame - 1) / (FRAMES - 1))
        cam.rotation_euler = Euler([math.radians(a) for a in rotation])
        cam.keyframe_insert("location", frame=frame)
        cam.keyframe_insert("rotation_euler", frame=frame)
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = SHUTTER_SAMPLES
    scene.cycles.use_denoising = False
    scene.render.use_motion_blur = readout > 0
    if readout > 0:
        scene.render.motion_blur_shutter = readout
    scene.render.motion_blur_position = "CENTER"
    scene.cycles.rolling_shutter_type = "TOP" if readout > 0 else "NONE"
    scene.cycles.rolling_shutter_duration = 0.0
    cam.cycles.motion_steps = 3
    folder = Path(out) / name
    folder.mkdir(parents=True, exist_ok=True)
    truth = {"lens": LENS, "sensor": SENSOR, "readout_frames": readout, "frames": {}}
    for frame in range(1, FRAMES + 1):
        scene.frame_set(frame)
        truth["frames"][str(frame)] = [list(row) for row in cam.matrix_world]
        scene.render.filepath = str(folder / f"f_{frame:04d}.png")
        bpy.ops.render.render(write_still=True)
    (folder / "truth.json").write_text(json.dumps(truth))


def solve_set(out):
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
        boxes=[{"centre": [x, y], "size": size, "turn_deg": 25 * x} for x, y, size in GROUND_BOXES],
    )


def shutter_set(out):
    build_scene()
    scene = bpy.context.scene
    scene.world = bpy.data.worlds.new("black")
    emissive()
    render_shutter(out, "shake", shake, 0.0)
    render_shutter(out, "shake_rs", shake, READOUT)


def planar_set(out):
    build_scene()
    corners = build_screen()
    cam = bpy.context.scene.camera
    for name, pose in (("planar", orbit), ("planar_pan", pan)):
        render(
            out,
            name,
            pose,
            screen={"size": list(SCREEN_SIZE), "corners": [list(c) for c in corners]},
        )
        path = Path(out) / name / "truth.json"
        truth = json.loads(path.read_text())
        pixels = {}
        for frame, matrix in truth["frames"].items():
            cam.matrix_world = Matrix(matrix)
            bpy.context.view_layer.update()
            pixels[frame] = image_corners(corners)
        truth["screen"]["pixels"] = pixels
        path.write_text(json.dumps(truth))


def matte(name, albedo):
    """A diffuse material of a grey albedo."""
    mat = bpy.data.materials.new(name)
    nodes = mat.node_tree.nodes
    nodes.clear()
    diffuse = nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (albedo, albedo, albedo, 1.0)
    out = nodes.new("ShaderNodeOutputMaterial")
    mat.node_tree.links.new(diffuse.outputs["BSDF"], out.inputs["Surface"])
    return mat


def grey_card():
    """A diffuse square of CARD's albedo lying on the ground."""
    x, y = CARD["centre"]
    add(
        bpy.ops.mesh.primitive_plane_add,
        matte("card", CARD["albedo"]),
        size=CARD["side"],
        location=(x, y, 0.001),
    )


def key_light(light):
    """The light the lit set renders under, made from its truth."""
    colour = light["colour"]
    if light["kind"] == "sun":
        data = bpy.data.lights.new("key", "SUN")
        data.angle = math.radians(light["angle_deg"])
    else:
        data = bpy.data.lights.new("key", "POINT")
        data.shadow_soft_size = light["radius"]
    data.color = colour
    data.energy = light["strength"]
    obj = bpy.data.objects.new("key", data)
    bpy.context.scene.collection.objects.link(obj)
    if light["kind"] == "sun":
        toward = Vector(light["direction"]).normalized()
        obj.rotation_euler = (-toward).to_track_quat("-Z", "Y").to_euler()
    else:
        obj.location = light["position"]
    return obj


def lit_set(out):
    build_scene()
    build_ground()
    grey_card()
    scene = bpy.context.scene
    scene.world = bpy.data.worlds.new("black")
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0, 0, 0, 1)
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = LIT_SAMPLES
    scene.cycles.seed = 0
    scene.cycles.use_denoising = False
    scene.view_settings.view_transform = "Standard"
    boxes = [{"centre": [x, y], "size": size, "turn_deg": 25 * x} for x, y, size in GROUND_BOXES]
    for name, light in LIGHTS.items():
        obj = key_light(light)
        direction = light.get("direction")
        if direction:
            norm = math.hypot(*direction)
            light = {**light, "direction": [v / norm for v in direction]}
        render(out, f"lit_{name}", survey, boxes=boxes, light=light, card=CARD)
        bpy.data.objects.remove(obj)


def _ramp(inside, edge):
    """1 well inside a soft edge, 0 well outside, linear across edge."""
    return np.clip(inside / edge + 0.5, 0.0, 1.0)


def room_radiance(width, height):
    """ROOM's radiance as an equirectangular panorama, rows from the bottom:
    the walls, a ceiling that brightens toward the top, and a soft-edged
    window."""
    d = panorama.directions(width, height)
    azimuth = np.degrees(np.arctan2(d[..., 1], d[..., 0]))
    elevation = np.degrees(np.arcsin(np.clip(d[..., 2], -1, 1)))
    walls, ceiling = np.asarray(ROOM["walls"]), np.asarray(ROOM["ceiling"])
    start, full = ROOM["ceiling_from_deg"], ROOM["ceiling_full_deg"]
    up = np.clip((elevation - start) / (full - start), 0, 1)[..., None]
    rgb = walls + (ceiling - walls) * up
    window = ROOM["window"]
    across = (azimuth - window["azimuth_deg"] + 180) % 360 - 180
    edge = window["edge_deg"]
    shape = _ramp(window["width_deg"] / 2 - np.abs(across), edge) * _ramp(
        window["height_deg"] / 2 - np.abs(elevation - window["elevation_deg"]), edge
    )
    return rgb + shape[..., None] * np.asarray(window["radiance"])


def room_world():
    """A world lit by room_radiance alone."""
    width, height = ROOM_PANORAMA
    rgba = np.ones((height, width, 4), np.float32)
    rgba[..., :3] = room_radiance(width, height)
    image = bpy.data.images.new("room", width, height, float_buffer=True)
    image.pixels.foreach_set(rgba.ravel())
    world = bpy.data.worlds.new("room")
    nodes, links = world.node_tree.nodes, world.node_tree.links
    texture = nodes.new("ShaderNodeTexEnvironment")
    texture.image = image
    links.new(texture.outputs["Color"], nodes["Background"].inputs["Color"])
    nodes["Background"].inputs["Strength"].default_value = 1.0
    return world


def room_set(out):
    build_scene()
    ground, boxes = build_ground()
    grey_card()
    ground.data.materials[0] = matte("ground", ROOM["ground_albedo"])
    boxes[ROOM["box"]].data.materials[0] = matte("box", ROOM["albedo"])
    scene = bpy.context.scene
    scene.world = room_world()
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = ROOM_SAMPLES
    scene.cycles.seed = 0
    scene.cycles.use_denoising = False
    scene.view_settings.view_transform = "Standard"
    boxes = [{"centre": [x, y], "size": size, "turn_deg": 25 * x} for x, y, size in GROUND_BOXES]
    render(out, "room", survey, boxes=boxes, card=CARD, room=ROOM)


SETS = {
    "solve": solve_set,
    "shutter": shutter_set,
    "planar": planar_set,
    "lit": lit_set,
    "room": room_set,
}


def main():
    args = sys.argv[sys.argv.index("--") + 1 :]
    SETS[args[1] if len(args) > 1 else "solve"](args[0])


if __name__ == "__main__":
    main()
