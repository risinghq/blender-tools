"""Smoke over the footage: an emitter on the surface or an object of the
scene, a Mantaflow gas domain around it, the proxies, holdouts and dropped
bodies as colliders, its bake, and the render that lays it over the plate."""

import time

import bpy
import numpy as np

from ..core import contract
from ..core.lens_maps import clip_lens
from ..core.scene import (
    METRES,
    SMOKE_DOMAIN,
    SMOKE_EMITTER,
    SMOKE_FLOW,
    SMOKE_KEY,
    camera_matrices,
    cast_on_surface,
    solver_camera,
    store,
    tag,
    units,
)
from ..platecomp.render import setup_render
from . import fluid, placement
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
FLOW = SMOKE_FLOW
FLUID = "Smoke Domain"
EMITTER_HEIGHT = 0.5
# Quick Smoke's settings: its CFL number, as Blender's default of 2 lets a
# fast plume tear, and emission from the mesh's surface out to one voxel.
CFL = 4.0
SURFACE_DISTANCE = 1.0
NOISE_SCALE = 2
# A voxel whose density stays under this reads as clear air.
CLEAR = 0.01
SMOKE_COLOUR = (0.8, 0.8, 0.8, 1.0)
# Smoke from a fire is soot, dark enough to read over pale footage.
SOOT_COLOUR = (0.12, 0.12, 0.12, 1.0)
# The flame glows from the domain's flame grid through this ramp. Blackbody
# reads the temperature grid, which at a tabletop domain's scale lights only a
# few pixels. A flame under the first stop is spent and stays dark.
FLAME_RAMP = (
    (0.3, (0.0, 0.0, 0.0, 1.0)),
    (0.5, (1.0, 0.25, 0.02, 1.0)),
    (0.9, (1.0, 0.75, 0.3, 1.0)),
)
FLAME_STRENGTH = 30.0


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


def clear_smoke(scene):
    """Remove the smoke's emitter, domain, cache and the modifiers it added,
    and nothing else."""
    contract.clear(scene, contract.SMOKE)


def _clicked_emitter(scene, clip, frame, pixel, radius):
    """A disc of radius on the surface where pixel on frame, origin bottom
    left, meets it. Hidden from the render: it only marks where smoke
    comes from."""
    x, y = fluid.surface_point(scene, clip, frame, pixel)
    mesh = tag(fluid.cylinder("Smoke Emitter", radius, radius * EMITTER_HEIGHT), SMOKE_EMITTER)
    obj = tag(bpy.data.objects.new("Smoke Emitter", mesh), SMOKE_EMITTER)
    scene.collection.objects.link(obj)
    obj.location = (x, y, 0.0)
    obj.display_type = "WIRE"
    obj.hide_render = True
    return obj


def _flow(obj, kind, moving):
    fluid.free_emitter(obj)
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


def _material(kind, density):
    mat = tag(bpy.data.materials.new("Smoke"), SMOKE_DOMAIN)
    tree = mat.node_tree
    tree.nodes.clear()
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    volume = tree.nodes.new("ShaderNodeVolumePrincipled")
    volume.location = (-300, 0)
    tree.links.new(volume.outputs["Volume"], out.inputs["Volume"])
    volume.inputs["Color"].default_value = SMOKE_COLOUR if kind == "smoke" else SOOT_COLOUR
    volume.inputs["Density"].default_value = density
    if kind != "smoke":
        _flame(tree, volume)
    return mat


def _flame(tree, volume):
    flame = tree.nodes.new("ShaderNodeAttribute")
    flame.attribute_name = "flame"
    flame.location = (-800, -200)
    ramp = tree.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-600, -200)
    stops = ramp.color_ramp.elements
    stops.new(0.0)
    # Blender re-sorts the stops when one moves; filling them from the last
    # keeps each one in place.
    for stop, (position, colour) in reversed(list(zip(stops, FLAME_RAMP, strict=True))):
        stop.position = position
        stop.color = colour
    tree.links.new(flame.outputs["Fac"], ramp.inputs["Fac"])
    tree.links.new(ramp.outputs["Color"], volume.inputs["Emission Color"])
    volume.inputs["Emission Strength"].default_value = FLAME_STRENGTH


def _domain(scene, low, high, count, kind, density, noise):
    obj = fluid.domain(scene, FLUID, SMOKE_DOMAIN, low, high, count, "GAS", "smoke")
    obj.data.materials.append(_material(kind, density))
    domain = obj.modifiers[FLUID].domain_settings
    domain.cfl_condition = CFL
    domain.use_noise = noise
    domain.noise_scale = NOISE_SCALE
    domain.use_speed_vectors = True
    return obj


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
        return fluid.mesh_source(source, "smoke")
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
    if source:
        fluid.mesh_source(source, "smoke")
    if at:
        cast_on_surface(scene, clip, at[0], [at[1]])
    clear_smoke(scene)
    emitter = _emitter(scene, clip, at, source, radius)
    emitter_low, emitter_high, moves = fluid.sweep(scene, emitter)
    low, high = fluid.box(emitter_low, emitter_high, around, above)
    count = fluid.resolution(high - low, voxel)
    _flow(emitter, kind, moves)
    domain = _domain(scene, low, high, count, kind, density, noise)
    colliders = fluid.colliders(emitter)
    started = time.monotonic()
    fluid.bake(domain)
    seconds = time.monotonic() - started
    setup_render(scene, clip)
    # Without volume bounces Cycles scatters light once, and thick grey
    # smoke renders sooty over a lit room.
    scene.cycles.volume_bounces = scene.cycles.max_bounces
    plume = _plume(scene, domain, low, high)
    shown = _top_in_view(scene, clip, emitter_low, emitter_high, high)
    metric = units(scene) == METRES
    warnings = [] if metric else [NOT_PHYSICAL]
    if plume is None:
        warnings.append("the domain holds no smoke on the last frame")
    elif "top" in plume["reaches"] and shown:
        warnings.append(
            f"the smoke leaves the domain's top in view on {len(shown)} frames: raise the "
            "domain's height above the emitter"
        )
    report = {
        "units": units(scene),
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
            "resolution": count,
            "voxel": round(voxel, 6),
            "noise": noise,
            "cache": domain.modifiers[FLUID].domain_settings.cache_directory,
        },
        "density": round(density, 6),
        "colliders": [o.name for o in colliders],
        "frames": [scene.frame_start, scene.frame_end],
        "bake_seconds": round(seconds, 1),
        "plume": plume,
        "top_in_view": len(shown),
    }
    store(scene, SMOKE_KEY, report)
    return report
