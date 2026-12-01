"""Smoke over the footage: an emitter on the surface or an object of the
scene, a Mantaflow gas domain at the scene's metric scale around it, the
proxies, holdouts and dropped bodies as colliders, its bake, and the render
that lays it over the plate.

Mantaflow simulates in the domain's size in metres, so a plume in a domain
built at the scale's units rises as fast as a real one.
"""

import math
import time
from contextlib import chdir
from pathlib import Path

import bmesh
import bpy
import numpy as np

from ..core import plane
from ..core.lens_maps import clip_lens
from ..core.scene import (
    DROPPED,
    HOLDOUT,
    PROXY,
    SCALE_KEY,
    SMOKE_DOMAIN,
    SMOKE_EMITTER,
    SMOKE_KEY,
    camera_matrices,
    cast_on_surface,
    scene_matrix,
    solver_camera,
    store,
    stored,
    tag,
    tagged,
)
from ..platecomp.render import setup_render
from . import placement
from .drop import NOT_PHYSICAL, drop_refusal

KINDS = {"smoke": "SMOKE", "fire": "FIRE", "both": "BOTH"}
DEFAULTS = {
    "kind": "smoke",
    "radius": 0.05,
    "voxel": 0.01,
    "around": 0.2,
    "above": 0.6,
    "density": 20.0,
    "noise": True,
}
FLOW = "Smoke Flow"
FLUID = "Smoke Domain"
COLLIDER = "Smoke Collider"
EMITTER_HEIGHT = 0.5
# Quick Smoke's settings: its CFL number, as Blender's default of 2 lets a
# fast plume tear, and emission from the mesh's surface out to one voxel.
CFL = 4.0
SURFACE_DISTANCE = 1.0
NOISE_SCALE = 2
MAX_RESOLUTION = 512
# A voxel whose density stays under this reads as clear air.
CLEAR = 0.01
SMOKE_COLOUR = (0.8, 0.8, 0.8, 1.0)


def smoke_refusal(scene, clip):
    """Why Smoke cannot run, or None."""
    return drop_refusal(scene, clip)


def _check(kind, radius, voxel, around, above, density):
    if kind not in KINDS:
        raise ValueError(f"the kind is one of {', '.join(KINDS)}")
    for name, value in (("radius", radius), ("voxel", voxel), ("density", density)):
        if value <= 0:
            raise ValueError(f"the {name} must be above 0")
    if around < 0 or above <= 0:
        raise ValueError("the domain reaches 0 or more around the emitter and above 0 over it")


def _free(domain):
    with bpy.context.temp_override(object=domain, active_object=domain):
        bpy.ops.fluid.free_all()


def clear_smoke(scene):
    """Remove the smoke's emitter, domain, cache and the modifiers it added,
    and nothing else."""
    for domain in tagged(SMOKE_DOMAIN):
        if domain.modifiers.get(FLUID):
            _free(domain)
    for obj in bpy.data.objects:
        for name in (FLOW, COLLIDER):
            modifier = obj.modifiers.get(name)
            if modifier and modifier.type == "FLUID":
                obj.modifiers.remove(modifier)
    blocks = (bpy.data.objects, bpy.data.meshes, bpy.data.materials)
    roles = (SMOKE_DOMAIN, SMOKE_EMITTER)
    found = [b for kind in blocks for role in roles for b in tagged(role, kind)]
    if found:
        bpy.data.batch_remove(found)
    store(scene, SMOKE_KEY, None)


def _cylinder(name, radius, height):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm, cap_ends=True, segments=16, radius1=radius, radius2=radius, depth=height
    )
    bmesh.ops.translate(bm, vec=(0, 0, height / 2), verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def _clicked_emitter(scene, clip, frame, pixel, radius):
    """A disc of radius on the surface where pixel on frame, origin bottom
    left, meets it. Hidden from the render: it only marks where smoke
    comes from."""
    hit = plane.transform(scene_matrix(scene), cast_on_surface(scene, clip, frame, [pixel]))[0]
    mesh = tag(_cylinder("Smoke Emitter", radius, radius * EMITTER_HEIGHT), SMOKE_EMITTER)
    obj = tag(bpy.data.objects.new("Smoke Emitter", mesh), SMOKE_EMITTER)
    scene.collection.objects.link(obj)
    obj.location = (float(hit[0]), float(hit[1]), 0.0)
    obj.display_type = "WIRE"
    obj.hide_render = True
    return obj


def _flow(obj, kind, moving):
    modifier = obj.modifiers.new(FLOW, "FLUID")
    modifier.fluid_type = "FLOW"
    flow = modifier.flow_settings
    flow.flow_type = KINDS[kind]
    flow.flow_behavior = "INFLOW"
    flow.flow_source = "MESH"
    flow.surface_distance = SURFACE_DISTANCE
    # A falling body leaves its smoke moving with it, as a real one does.
    flow.use_initial_velocity = moving
    return modifier


def _world_corners(obj):
    m = np.array(obj.matrix_world)
    return np.array(obj.bound_box) @ m[:3, :3].T + m[:3, 3]


def _sweep(scene, obj):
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


def _box(low, high, around, above):
    """The domain's low and high corners: low to high grown by around at the
    sides and above over the top, its floor on the surface."""
    low = np.array([low[0] - around, low[1] - around, 0.0])
    high = np.array([high[0] + around, high[1] + around, high[2] + above])
    return low, high


def _resolution(size, voxel):
    longest = float(size.max())
    resolution = math.ceil(longest / voxel)
    if resolution > MAX_RESOLUTION:
        raise ValueError(
            f"a {voxel:g} voxel makes the domain {resolution} voxels across: "
            f"use a voxel of {longest / MAX_RESOLUTION:.3g} or more"
        )
    return max(resolution, 8)


def _cache(scene):
    stem = Path(bpy.data.filepath).stem or "clip"
    return f"//{stem}-smoke/"


def _material(kind, density):
    mat = tag(bpy.data.materials.new("Smoke"), SMOKE_DOMAIN)
    tree = mat.node_tree
    tree.nodes.clear()
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    volume = tree.nodes.new("ShaderNodeVolumePrincipled")
    volume.location = (-300, 0)
    tree.links.new(volume.outputs["Volume"], out.inputs["Volume"])
    volume.inputs["Color"].default_value = SMOKE_COLOUR
    volume.inputs["Density"].default_value = density
    if kind != "smoke":
        volume.inputs["Blackbody Intensity"].default_value = 1.0
    return mat


def _domain(scene, low, high, resolution, kind, density, noise):
    size = high - low
    mesh = tag(bpy.data.meshes.new("Smoke Domain"), SMOKE_DOMAIN)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(mesh)
    bm.free()
    obj = tag(bpy.data.objects.new("Smoke Domain", mesh), SMOKE_DOMAIN)
    scene.collection.objects.link(obj)
    obj.location = ((low + high) / 2).tolist()
    obj.scale = size.tolist()
    obj.display_type = "WIRE"
    mesh.materials.append(_material(kind, density))
    modifier = obj.modifiers.new(FLUID, "FLUID")
    modifier.fluid_type = "DOMAIN"
    domain = modifier.domain_settings
    domain.domain_type = "GAS"
    domain.resolution_max = resolution
    domain.cfl_condition = CFL
    # The surface stops smoke at the domain's floor; the other sides let it
    # leave, as open air does.
    domain.use_collision_border_bottom = True
    for side in ("top", "front", "back", "left", "right"):
        setattr(domain, f"use_collision_border_{side}", False)
    domain.use_noise = noise
    domain.noise_scale = NOISE_SCALE
    domain.use_speed_vectors = True
    domain.cache_type = "ALL"
    domain.cache_data_format = "OPENVDB"
    domain.cache_directory = _cache(scene)
    domain.cache_frame_start = scene.frame_start
    domain.cache_frame_end = scene.frame_end
    return obj


def _colliders(emitter):
    """The proxies, holdouts and dropped bodies, but the emitter, as
    effectors the smoke flows around.

    The domain's colliding floor is the surface. The surface as a plane
    effector fills an obstacle layer over it that walls in a disc emitter
    standing on it, and the smoke never leaves that layer."""
    found = []
    for obj in tagged(PROXY) + tagged(HOLDOUT) + tagged(DROPPED):
        if obj == emitter or obj.type != "MESH":
            continue
        modifier = obj.modifiers.new(COLLIDER, "FLUID")
        modifier.fluid_type = "EFFECTOR"
        effector = modifier.effector_settings
        effector.effector_type = "COLLISION"
        # A one-sided plane encloses no volume, so Mantaflow fills a layer
        # beside it.
        effector.use_plane_init = _flat(obj)
        found.append(obj)
    return found


def _flat(obj):
    return float(np.ptp(np.array(obj.bound_box), axis=0).min()) == 0


def _bake(domain):
    # Mantaflow's noise writes waveletNoiseTile.bin, 24 MB, to the working
    # directory; baking from the cache folder keeps it there.
    folder = Path(bpy.path.abspath(domain.modifiers[FLUID].domain_settings.cache_directory))
    folder.mkdir(parents=True, exist_ok=True)
    with bpy.context.temp_override(object=domain, active_object=domain), chdir(folder):
        bpy.ops.fluid.bake_all()


def _density(scene, domain):
    """The domain's density on the current frame as a (z, y, x) array, at the
    noise's resolution when noise is on."""
    graph = bpy.context.evaluated_depsgraph_get()
    settings = domain.evaluated_get(graph).modifiers[FLUID].domain_settings
    grid = np.array(settings.density_grid, float)
    rx, ry, rz = settings.domain_resolution
    if not grid.size:
        return np.zeros((rz, ry, rx))
    upres = round((grid.size / (rx * ry * rz)) ** (1 / 3))
    return grid.reshape(rz * upres, ry * upres, rx * upres)


def _plume(scene, domain, low, high):
    """Where the smoke is on the last frame: its top and the domain sides
    it reaches, or None when the domain holds no smoke."""
    frame = scene.frame_current
    scene.frame_set(scene.frame_end)
    try:
        density = _density(scene, domain)
    finally:
        scene.frame_set(frame)
    filled = density > CLEAR
    if not filled.any():
        return None
    layers = np.flatnonzero(filled.any(axis=(1, 2)))
    top = low[2] + (layers.max() + 1) / density.shape[0] * (high[2] - low[2])
    # Mantaflow empties an open side's outermost cell, so smoke leaving
    # through it fills the layer within.
    edges = {
        "top": filled[-2:].any(),
        "left": filled[:, :, :2].any(),
        "right": filled[:, :, -2:].any(),
        "front": filled[:, :2].any(),
        "back": filled[:, -2:].any(),
    }
    return {"top": round(float(top), 4), "reaches": [k for k, v in edges.items() if v]}


def _top_in_view(scene, clip, emitter_low, emitter_high, high):
    """The frames whose camera sees the domain's top over the emitter, where
    smoke leaving the domain would show a flat cut."""
    centre = (emitter_low + emitter_high) / 2
    point = np.array([[centre[0], centre[1], high[2]]])
    matrices = camera_matrices(solver_camera(scene, clip), clip)
    lens = clip_lens(clip)
    return [f for f in sorted(matrices) if placement.in_view((matrices[f], lens), point)[0]]


def _emitter(scene, clip, at, source, radius):
    if source:
        obj = bpy.data.objects.get(source)
        if obj is None:
            raise ValueError(f"the file has no object named {source}")
        if obj.type != "MESH":
            raise ValueError(f"{source} is not a mesh, so it cannot emit smoke")
        return obj
    frame, pixel = at
    return _clicked_emitter(scene, clip, frame, pixel, radius)


def add_smoke(
    scene,
    clip,
    at=None,
    source=None,
    kind=DEFAULTS["kind"],
    radius=DEFAULTS["radius"],
    voxel=DEFAULTS["voxel"],
    around=DEFAULTS["around"],
    above=DEFAULTS["above"],
    density=DEFAULTS["density"],
    noise=DEFAULTS["noise"],
):
    """Replace the smoke with a new plume, bake it and set the scene up to
    render it over the footage.

    The plume comes from a disc of radius on the surface where at, (frame,
    pixel from the bottom left), meets it, or from the object named source.
    The domain is a box from the surface up, around the emitter's path by
    around at the sides and above over its top, in voxels of voxel.

    Refuses with ValueError, before it changes anything, without a surface,
    with both or neither of at and source, or with settings out of range.
    """
    reason = smoke_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    if (at is None) == (source is None):
        raise ValueError("give a point on the surface or an object to emit the smoke")
    _check(kind, radius, voxel, around, above, density)
    if source and bpy.data.objects.get(source) is None:
        raise ValueError(f"the file has no object named {source}")
    if at:
        cast_on_surface(scene, clip, at[0], [at[1]])
    clear_smoke(scene)
    emitter = _emitter(scene, clip, at, source, radius)
    emitter_low, emitter_high, moves = _sweep(scene, emitter)
    low, high = _box(emitter_low, emitter_high, around, above)
    resolution = _resolution(high - low, voxel)
    _flow(emitter, kind, moves)
    domain = _domain(scene, low, high, resolution, kind, density, noise)
    colliders = _colliders(emitter)
    started = time.monotonic()
    _bake(domain)
    seconds = time.monotonic() - started
    setup_render(scene, clip)
    # Without volume bounces Cycles scatters light once, and thick grey
    # smoke renders sooty over a lit room.
    scene.cycles.volume_bounces = scene.cycles.max_bounces
    plume = _plume(scene, domain, low, high)
    shown = _top_in_view(scene, clip, emitter_low, emitter_high, high)
    metric = stored(scene, SCALE_KEY) is not None
    warnings = [] if metric else [NOT_PHYSICAL]
    if plume is None:
        warnings.append("the domain holds no smoke on the last frame")
    elif "top" in plume["reaches"] and shown:
        warnings.append(
            f"the smoke leaves the domain's top in view on {len(shown)} frames: raise the "
            "domain's height above the emitter"
        )
    report = {
        "units": "metres" if metric else "solve units",
        "warning": "; ".join(warnings) or None,
        "kind": kind,
        "emitter": {
            "name": emitter.name,
            "clicked": at is not None,
            "moves": moves,
            "low": [round(float(v), 4) for v in emitter_low],
            "high": [round(float(v), 4) for v in emitter_high],
        },
        "domain": {
            "centre": [round(float(v), 4) for v in (low + high) / 2],
            "size": [round(float(v), 4) for v in high - low],
            "resolution": resolution,
            "voxel": voxel,
            "noise": noise,
            "cache": domain.modifiers[FLUID].domain_settings.cache_directory,
        },
        "density": density,
        "colliders": [o.name for o in colliders],
        "frames": [scene.frame_start, scene.frame_end],
        "bake_seconds": round(seconds, 1),
        "plume": plume,
        "top_in_view": len(shown),
    }
    store(scene, SMOKE_KEY, report)
    return report
