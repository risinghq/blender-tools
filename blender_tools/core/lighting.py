"""The key light object and the room world, and the fixed sun and grey
world a scene keeps until the light step fits its own."""

import bpy
import numpy as np
from mathutils import Matrix

from .scene import LIGHT, PROXY, ROLE_KEY, SURFACE, camera_matrices, solver_camera, tag, tagged

SUN_STRENGTH = 3.0
SUN_ANGLE = 0.02
# The grey world's colour: a mid grey at the ambient strength.
GREY = (0.55 * 0.6,) * 3
NAME = "Key Light"
WORLD = "Room"
BLENDER_TYPES = {"sun": "SUN", "point": "POINT", "area": "AREA"}


def facing(z):
    """A rotation whose local +Z is z, so a light's -Z shines along -z."""
    z = np.asarray(z, float) / np.linalg.norm(z)
    x = np.cross([0.0, 0.0, 1.0], z)
    if np.linalg.norm(x) < 1e-6:
        x = np.array([1.0, 0.0, 0.0])
    x /= np.linalg.norm(x)
    return np.c_[x, np.cross(z, x), z]


def sun_rotation(camera_matrices):
    """3x3 rotation of the fixed sun a scene without a fitted light keeps:
    it shines down and away from the cameras, so the shadows fall behind
    the cubes where the camera sees them."""
    forward = np.mean([-np.asarray(m)[:3, 2] for m in camera_matrices], axis=0)
    right = np.mean([np.asarray(m)[:3, 0] for m in camera_matrices], axis=0)
    flat = np.array([forward[0], forward[1], 0.0])
    side = np.array([right[0], right[1], 0.0])
    flat /= max(np.linalg.norm(flat), 1e-9)
    side /= max(np.linalg.norm(side), 1e-9)
    shine = 0.6 * flat + 0.35 * side + np.array([0.0, 0.0, -1.0])
    return facing(-shine / np.linalg.norm(shine))


def fixed_sun(scene, clip):
    m = np.eye(4)
    cameras = camera_matrices(solver_camera(scene, clip), clip)
    m[:3, :3] = sun_rotation(list(cameras.values()))
    m[2, 3] = 10.0
    return {
        "kind": "sun",
        "matrix": m,
        "size": SUN_ANGLE,
        "colour": [1.0, 1.0, 1.0],
        "strength": SUN_STRENGTH,
    }


def key(scene, light):
    """The key light object, made or changed to light."""
    kind = BLENDER_TYPES[light["kind"]]
    found = tagged(LIGHT)
    obj = found[0] if found else None
    if obj is None or obj.data.type != kind:
        data = tag(bpy.data.lights.new(NAME, kind), LIGHT)
        if obj is None:
            obj = tag(bpy.data.objects.new(NAME, data), LIGHT)
            scene.collection.objects.link(obj)
        else:
            old = obj.data
            obj.data = data
            if old.users == 0:
                bpy.data.lights.remove(old)
    data = obj.data
    data.color = light["colour"]
    data.energy = light["strength"]
    if kind == "SUN":
        data.angle = light["size"]
    elif kind == "POINT":
        data.shadow_soft_size = light["size"] / 2
    else:
        data.shape = "DISK"
        data.size = light["size"]
    obj.matrix_world = Matrix(light["matrix"].tolist())
    obj.hide_render = False
    return obj


def room(scene, colour):
    """The scene's world, the one made for the light or a new one, with
    its nodes cleared to a background of colour at strength 1 into the
    output. Returns (world, background node, output node)."""
    world = scene.world
    if world is None or world.get(ROLE_KEY) != LIGHT:
        world = tag(bpy.data.worlds.new(WORLD), LIGHT)
        scene.world = world
    nodes, links = world.node_tree.nodes, world.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputWorld")
    background = nodes.new("ShaderNodeBackground")
    background.inputs["Strength"].default_value = 1.0
    background.inputs["Color"].default_value = colour
    links.new(background.outputs["Background"], out.inputs["Surface"])
    return world, background, out


def catchers_seen(world_is_image):
    """Under the environment, rays from CG pass through the surface and the
    proxies to the plate projected onto them, so CG takes the real
    surface's colour, not the catchers' grey. They still catch shadows."""
    for obj in tagged(SURFACE) + tagged(PROXY):
        for ray in ("visible_diffuse", "visible_glossy", "visible_transmission"):
            setattr(obj, ray, not world_is_image)


def fixed_light(scene, clip):
    """The fixed sun and the grey world."""
    catchers_seen(False)
    key(scene, fixed_sun(scene, clip))
    room(scene, (*GREY, 1.0))
