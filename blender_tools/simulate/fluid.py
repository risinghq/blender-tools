"""What Smoke and Liquid share: a Mantaflow domain box around an emitter's
path, the set as its colliders, its cache folder and its bake.

Mantaflow simulates in the domain's size in metres, so a domain built at the
scale's units moves as fast as the real thing."""

import math
from contextlib import chdir
from pathlib import Path

import bmesh
import bpy
import numpy as np

from ..core.scene import (
    DROPPED,
    FLUID_COLLIDER,
    HOLDOUT,
    PROXY,
    SURFACE,
    tag,
    tagged,
)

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


def mesh_source(name, kind):
    """The mesh object named name, or ValueError."""
    obj = bpy.data.objects.get(name)
    if obj is None:
        raise ValueError(f"the file has no object named {name}")
    if obj.type != "MESH":
        raise ValueError(f"{name} is not a mesh, so it cannot emit {kind}")
    return obj


def world_corners(obj):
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
            corners.append(world_corners(obj))
    finally:
        scene.frame_set(frame)
    every = np.concatenate(corners)
    moves = float(np.ptp([c.mean(axis=0) for c in corners], axis=0).max()) > 0
    return every.min(axis=0), every.max(axis=0), moves


def box(low, high, around, above, floor=0.0):
    """The domain's low and high corners: low to high grown by around at the
    sides and above over the top, its floor at floor."""
    low = np.array([low[0] - around, low[1] - around, floor])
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


def domain(scene, name, role, low, high, count, kind, suffix, floor=True):
    """A box object from low to high with a Fluid domain modifier named name
    of kind, its cache in the folder beside the .blend named for it and
    suffix, and its open sides. The bottom stops the fluid when floor is
    True, and lets it fall out otherwise."""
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
    # The other sides let the fluid leave, as open air does.
    settings.use_collision_border_bottom = floor
    for side in SIDES:
        setattr(settings, f"use_collision_border_{side}", False)
    settings.cache_type = "ALL"
    settings.cache_data_format = "OPENVDB"
    stem = Path(bpy.data.filepath).stem or "clip"
    settings.cache_directory = f"//{stem}-{suffix}/"
    settings.cache_frame_start = scene.frame_start
    settings.cache_frame_end = scene.frame_end
    return obj


def colliders(emitter, extra=()):
    """The proxies, holdouts, dropped bodies and extra, but the emitter, as
    effectors the fluid flows around. A body that already emits a fluid
    stays out."""
    found = []
    for obj in tagged(PROXY) + tagged(HOLDOUT) + tagged(DROPPED) + list(extra):
        if obj == emitter or obj.type != "MESH":
            continue
        fluid = next((m for m in obj.modifiers if m.type == "FLUID"), None)
        if fluid is None:
            fluid = obj.modifiers.new(FLUID_COLLIDER, "FLUID")
            fluid.fluid_type = "EFFECTOR"
            effector = fluid.effector_settings
            effector.effector_type = "COLLISION"
            # A one-sided plane encloses no volume, so Mantaflow fills a
            # layer beside it.
            effector.use_plane_init = _flat(obj)
        if fluid.name == FLUID_COLLIDER:
            found.append(obj)
    return found


def slabs(scene, role, thickness):
    """A closed slab under each surface plane, thickness deep, hidden from
    the render and tagged role. A plane collider fills an obstacle layer on
    both sides that traps fluid landing on it; a slab is solid only below
    the surface, so fluid runs over it and off its edges."""
    made = []
    for surface in tagged(SURFACE):
        mesh = tag(bpy.data.meshes.new(f"{surface.name} Slab"), role)
        bm = bmesh.new()
        bm.from_mesh(surface.data)
        bm.transform(surface.matrix_world)
        bottom = bmesh.ops.extrude_face_region(bm, geom=bm.faces[:])["geom"]
        bmesh.ops.translate(
            bm,
            vec=(0, 0, -thickness),
            verts=[v for v in bottom if isinstance(v, bmesh.types.BMVert)],
        )
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        bm.to_mesh(mesh)
        bm.free()
        obj = tag(bpy.data.objects.new(mesh.name, mesh), role)
        scene.collection.objects.link(obj)
        obj.display_type = "WIRE"
        obj.hide_render = True
        made.append(obj)
    return made


def _flat(obj):
    return float(np.ptp(np.array(obj.bound_box), axis=0).min()) == 0


def free_emitter(obj):
    """Take obj's collider effector off, so it can carry a flow."""
    modifier = obj.modifiers.get(FLUID_COLLIDER)
    if modifier and modifier.type == "FLUID":
        obj.modifiers.remove(modifier)


def bake(obj):
    folder = Path(bpy.path.abspath(obj.modifiers[0].domain_settings.cache_directory))
    folder.mkdir(parents=True, exist_ok=True)
    # Mantaflow's noise writes waveletNoiseTile.bin, 24 MB, to the working
    # directory; baking from the cache folder keeps it there.
    with bpy.context.temp_override(object=obj, active_object=obj), chdir(folder):
        bpy.ops.fluid.bake_all()
