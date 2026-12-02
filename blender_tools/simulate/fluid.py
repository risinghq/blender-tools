"""What Smoke and Liquid share: a Mantaflow domain box standing on the
surface around an emitter's path, the set as its colliders, its cache folder
and its bake.

Mantaflow simulates in the domain's size in metres, so a domain built at the
scale's units moves as fast as the real thing."""

import math
from contextlib import chdir
from pathlib import Path

import bmesh
import bpy
import numpy as np

from ..core import plane
from ..core.scene import DROPPED, HOLDOUT, PROXY, cast_on_surface, scene_matrix, tag, tagged

# One Fluid modifier fits on an object, so Smoke and Liquid share each
# collider's effector.
COLLIDER = "Fluid Collider"
MAX_RESOLUTION = 512
SIDES = ("top", "front", "back", "left", "right")


def cylinder(name, radius, height):
    """A mesh cylinder standing on its origin."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm, cap_ends=True, segments=16, radius1=radius, radius2=radius, depth=height
    )
    bmesh.ops.translate(bm, vec=(0, 0, height / 2), verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def surface_point(scene, clip, frame, pixel):
    """Where pixel on frame, origin bottom left, meets the surface, as the
    scene's x and y."""
    hit = plane.transform(scene_matrix(scene), cast_on_surface(scene, clip, frame, [pixel]))[0]
    return float(hit[0]), float(hit[1])


def mesh_source(name, kind):
    """The mesh object named name, or ValueError."""
    obj = bpy.data.objects.get(name)
    if obj is None:
        raise ValueError(f"the file has no object named {name}")
    if obj.type != "MESH":
        raise ValueError(f"{name} is not a mesh, so it cannot emit {kind}")
    return obj


def _world_corners(obj):
    m = np.array(obj.matrix_world)
    return np.array(obj.bound_box) @ m[:3, :3].T + m[:3, 3]


def sweep(scene, obj):
    """The low and high corners of obj's world bounds over the scene's
    frames, and whether it moves."""
    frame = scene.frame_current
    corners = []
    try:
        for f in range(scene.frame_start, scene.frame_end + 1):
            scene.frame_set(f)
            corners.append(_world_corners(obj))
    finally:
        scene.frame_set(frame)
    every = np.concatenate(corners)
    moves = float(np.ptp([c.mean(axis=0) for c in corners], axis=0).max()) > 0
    return every.min(axis=0), every.max(axis=0), moves


def box(low, high, around, above):
    """The domain's low and high corners: low to high grown by around at the
    sides and above over the top, its floor on the surface."""
    low = np.array([low[0] - around, low[1] - around, 0.0])
    high = np.array([high[0] + around, high[1] + around, high[2] + above])
    return low, high


def resolution(size, voxel):
    """Voxels across the domain's longest side, or ValueError past
    MAX_RESOLUTION."""
    longest = float(size.max())
    count = math.ceil(longest / voxel)
    if count > MAX_RESOLUTION:
        raise ValueError(
            f"a {voxel:g} voxel makes the domain {count} voxels across: "
            f"use a voxel of {longest / MAX_RESOLUTION:.3g} or more"
        )
    return max(count, 8)


def domain(scene, name, role, low, high, count, kind, suffix):
    """A box object from low to high with a Fluid domain modifier named name
    of kind, its cache in the folder beside the .blend named for it and
    suffix, and its open sides."""
    mesh = tag(bpy.data.meshes.new(name), role)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(mesh)
    bm.free()
    # The liquid's surface mesh takes the domain mesh's shading.
    mesh.shade_smooth()
    obj = tag(bpy.data.objects.new(name, mesh), role)
    scene.collection.objects.link(obj)
    obj.location = ((low + high) / 2).tolist()
    obj.scale = (high - low).tolist()
    obj.display_type = "WIRE"
    modifier = obj.modifiers.new(name, "FLUID")
    modifier.fluid_type = "DOMAIN"
    settings = modifier.domain_settings
    settings.domain_type = kind
    settings.resolution_max = count
    # The surface stops the fluid at the domain's floor; the other sides let
    # it leave, as open air does.
    settings.use_collision_border_bottom = True
    for side in SIDES:
        setattr(settings, f"use_collision_border_{side}", False)
    settings.cache_type = "ALL"
    settings.cache_data_format = "OPENVDB"
    stem = Path(bpy.data.filepath).stem or "clip"
    settings.cache_directory = f"//{stem}-{suffix}/"
    settings.cache_frame_start = scene.frame_start
    settings.cache_frame_end = scene.frame_end
    return obj


def colliders(emitter):
    """The proxies, holdouts and dropped bodies, but the emitter, as
    effectors the fluid flows around. A body that already emits a fluid
    stays out.

    The domain's colliding floor is the surface. The surface as a plane
    effector fills an obstacle layer over it that walls in an emitter
    standing on it, and the fluid never leaves that layer."""
    found = []
    for obj in tagged(PROXY) + tagged(HOLDOUT) + tagged(DROPPED):
        if obj == emitter or obj.type != "MESH":
            continue
        fluid = next((m for m in obj.modifiers if m.type == "FLUID"), None)
        if fluid is None:
            fluid = obj.modifiers.new(COLLIDER, "FLUID")
            fluid.fluid_type = "EFFECTOR"
            effector = fluid.effector_settings
            effector.effector_type = "COLLISION"
            # A one-sided plane encloses no volume, so Mantaflow fills a
            # layer beside it.
            effector.use_plane_init = _flat(obj)
        if fluid.name == COLLIDER:
            found.append(obj)
    return found


def _flat(obj):
    return float(np.ptp(np.array(obj.bound_box), axis=0).min()) == 0


def free_emitter(obj):
    """Take obj's collider effector off, so it can carry a flow."""
    modifier = obj.modifiers.get(COLLIDER)
    if modifier and modifier.type == "FLUID":
        obj.modifiers.remove(modifier)


def bake(obj):
    folder = Path(bpy.path.abspath(obj.modifiers[0].domain_settings.cache_directory))
    folder.mkdir(parents=True, exist_ok=True)
    # Mantaflow's noise writes waveletNoiseTile.bin, 24 MB, to the working
    # directory; baking from the cache folder keeps it there.
    with bpy.context.temp_override(object=obj, active_object=obj), chdir(folder):
        bpy.ops.fluid.bake_all()


def clear(role, emitter_role, flow):
    """Free and remove the domains tagged role, the objects and data tagged
    either role, the flow modifiers named flow, and the colliders once no
    domain is left."""
    for obj in tagged(role):
        if obj.modifiers and obj.modifiers[0].type == "FLUID":
            with bpy.context.temp_override(object=obj, active_object=obj):
                bpy.ops.fluid.free_all()
    for obj in bpy.data.objects:
        modifier = obj.modifiers.get(flow)
        if modifier and modifier.type == "FLUID":
            obj.modifiers.remove(modifier)
    blocks = (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.actions)
    found = [b for kind in blocks for r in (role, emitter_role) for b in tagged(r, kind)]
    if found:
        bpy.data.batch_remove(found)
    domains = [
        m
        for obj in bpy.data.objects
        for m in obj.modifiers
        if m.type == "FLUID" and m.fluid_type == "DOMAIN"
    ]
    if not domains:
        for obj in bpy.data.objects:
            modifier = obj.modifiers.get(COLLIDER)
            if modifier and modifier.type == "FLUID":
                obj.modifiers.remove(modifier)
