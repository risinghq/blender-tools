"""Smoke over the footage: an emitter on the set or an object of the
scene, a Mantaflow gas domain around it, the proxies, holdouts and dropped
bodies as colliders, its bake, and the render that lays it over the plate."""

import time

import bmesh
import bpy
import numpy as np
from bpy_extras.anim_utils import action_get_channelbag_for_slot
from mathutils import Vector

from ..core import contract
from ..core.lens_maps import clip_lens
from ..core.scene import (
    METRES,
    SMOKE_DOMAIN,
    SMOKE_EMITTER,
    SMOKE_FLOW,
    SMOKE_KEY,
    camera_matrices,
    set_point,
    solver_camera,
    store,
    tag,
    units,
)
from ..platecomp.render import setup_render
from . import fluid, placement
from .drop import NOT_PHYSICAL, drop_refusal
from .presets import SMOKE_DEFAULTS as DEFAULTS

KINDS = {"smoke": "SMOKE", "fire": "FIRE", "both": "BOTH"}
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
SOOT_COLOUR = (0.03, 0.03, 0.03, 1.0)
# The flame glows from the domain's flame grid through this ramp. Blackbody
# reads the temperature grid, which at a tabletop domain's scale lights only a
# few pixels. A flame under the first stop is spent and stays dark, so the
# tongues end in a sharp edge rather than a glowing haze.
FLAME_RAMP = (
    (0.45, (0.0, 0.0, 0.0, 1.0)),
    (0.52, (0.6, 0.08, 0.0, 1.0)),
    (0.65, (1.0, 0.3, 0.02, 1.0)),
    (0.85, (1.0, 0.7, 0.2, 1.0)),
    (0.97, (1.0, 0.92, 0.6, 1.0)),
)
# Bright enough that the flame's core clips to a yellow white, as a real
# flame's does on camera, and its tips stay orange.
FLAME_STRENGTH = 400.0
# Emission only adds light, and orange added to white paper clips to white.
# The flame also absorbs what lies behind it from the camera, up to
# FLAME_OPACITY per unit of length where the flame grid reaches FLAME_OPAQUE,
# so its own colour shows over pale footage.
FLAME_OPACITY = 120.0
FLAME_OPAQUE = 0.7
# How hot a flame burns in the flame grid depends on the fuel, the voxel and
# the burning rate, and a small fire peaks under the ramp's first stop. The
# ramp reads the grid scaled by this node to the peak of FLAME_SAMPLES frames
# across the bake.
FLAME_GAIN = "Flame Gain"
FLAME_SAMPLES = 12
# A flame's volume lights the set only through rays that happen to hit it.
# A glowing ball in its lower third, unseen by the camera, lights the
# surface around it at FLAME_GLOW in a flame's colour and flickers by
# FLAME_FLICKER of that over a few frames. A lamp would not do: the shadow
# catcher counts lamps as the plate's own light, so a lamp's light never
# reaches the comp. A small flame barely lights a daylit set, and a
# brighter glow turns white paper flat white.
FLAME_GLOW = 8.0
FLAME_COLOUR = (1.0, 0.42, 0.1, 1.0)
FLAME_LIGHT_HEIGHT = 0.03
FLAME_FLICKER = 0.4
FLICKER_FRAMES = 2.0
# A fire's domain: fuel that burns slowly enough to reach a hand's height,
# with mild curl in the flame, so it rises as one body whose tip breaks into
# tongues, and little soot.
FIRE_DOMAIN = {
    "vorticity": 0.1,
    "flame_vorticity": 0.6,
    "burning_rate": 1.2,
    "flame_smoke": 0.4,
    "use_dissolve_smoke": True,
    "dissolve_speed": 30,
}
# A fire's flow: warm fuel over the whole emitter, sampled twice a frame so a
# flame does not pulse with the frame rate.
FIRE_FLOW = {"temperature": 1.0, "subframes": 2, "fuel_amount": 1.0}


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
    """A disc of radius where pixel on frame, origin bottom left, meets the
    set. Hidden from the render: it only marks where smoke comes from."""
    point = set_point(scene, clip, frame, pixel)
    mesh = tag(fluid.cylinder("Smoke Emitter", radius, radius * EMITTER_HEIGHT), SMOKE_EMITTER)
    obj = tag(bpy.data.objects.new("Smoke Emitter", mesh), SMOKE_EMITTER)
    scene.collection.objects.link(obj)
    obj.location = point.tolist()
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
    if kind != "smoke":
        _fuel(flow)
    return modifier


def _fuel(flow):
    """Set the flow's fuel."""
    for name, value in FIRE_FLOW.items():
        setattr(flow, name, value)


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
        _flame(tree, volume, out)
        # Linear reads the grid's voxels as grain at a flame's edge, and
        # cubic gives it a real flame's smooth tongues.
        mat.cycles.volume_interpolation = "CUBIC"
    return mat


def _flame(tree, volume, out):
    flame = tree.nodes.new("ShaderNodeAttribute")
    flame.attribute_name = "flame"
    flame.location = (-1000, -200)
    gain = tree.nodes.new("ShaderNodeMath")
    gain.name = FLAME_GAIN
    gain.operation = "MULTIPLY"
    gain.inputs[1].default_value = 1.0
    gain.location = (-800, -200)
    tree.links.new(flame.outputs["Fac"], gain.inputs[0])
    ramp = tree.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-600, -200)
    stops = ramp.color_ramp.elements
    for _ in FLAME_RAMP[2:]:
        stops.new(0.0)
    # Blender re-sorts the stops when one moves; filling them from the last
    # keeps each one in place.
    for stop, (position, colour) in reversed(list(zip(stops, FLAME_RAMP, strict=True))):
        stop.position = position
        stop.color = colour
    tree.links.new(gain.outputs["Value"], ramp.inputs["Fac"])
    tree.links.new(ramp.outputs["Color"], volume.inputs["Emission Color"])
    volume.inputs["Emission Strength"].default_value = FLAME_STRENGTH
    opacity = tree.nodes.new("ShaderNodeMapRange")
    opacity.location = (-600, -500)
    opacity.inputs["From Min"].default_value = FLAME_RAMP[0][0]
    opacity.inputs["From Max"].default_value = FLAME_OPAQUE
    opacity.inputs["To Max"].default_value = FLAME_OPACITY
    tree.links.new(gain.outputs["Value"], opacity.inputs["Value"])
    absorb = tree.nodes.new("ShaderNodeVolumeAbsorption")
    absorb.location = (-300, -400)
    absorb.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
    tree.links.new(opacity.outputs["Result"], absorb.inputs["Density"])
    both = tree.nodes.new("ShaderNodeAddShader")
    tree.links.new(volume.outputs["Volume"], both.inputs[0])
    tree.links.new(absorb.outputs["Volume"], both.inputs[1])
    tree.links.new(both.outputs[0], out.inputs["Volume"])


def _flame_light(scene, emitter, radius):
    """A flickering glowing ball of half radius in the flame's lower third,
    unseen by the camera and carried with the emitter."""
    mesh = tag(bpy.data.meshes.new("Flame Light"), SMOKE_EMITTER)
    shape = bmesh.new()
    bmesh.ops.create_icosphere(shape, subdivisions=2, radius=radius / 2)
    shape.to_mesh(mesh)
    shape.free()
    mat = tag(bpy.data.materials.new("Flame Light"), SMOKE_EMITTER)
    tree = mat.node_tree
    tree.nodes.clear()
    glow = tree.nodes.new("ShaderNodeEmission")
    glow.inputs["Color"].default_value = FLAME_COLOUR
    strength = glow.inputs["Strength"]
    strength.default_value = FLAME_GLOW
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    out.location = (300, 0)
    tree.links.new(glow.outputs["Emission"], out.inputs["Surface"])
    mesh.materials.append(mat)
    obj = tag(bpy.data.objects.new("Flame Light", mesh), SMOKE_EMITTER)
    scene.collection.objects.link(obj)
    obj.visible_camera = False
    obj.visible_shadow = False
    corners = np.array([emitter.matrix_world @ Vector(c) for c in emitter.bound_box])
    centre = corners.mean(axis=0)
    centre[2] = corners[:, 2].max() + FLAME_LIGHT_HEIGHT
    obj.parent = emitter
    obj.matrix_parent_inverse = emitter.matrix_world.inverted()
    obj.location = centre.tolist()
    strength.keyframe_insert("default_value", frame=scene.frame_start)
    animation = tree.animation_data
    tag(animation.action, SMOKE_EMITTER)
    curve = action_get_channelbag_for_slot(animation.action, animation.action_slot).fcurves[0]
    flicker = curve.modifiers.new("NOISE")
    flicker.scale = FLICKER_FRAMES
    flicker.strength = 2 * FLAME_FLICKER * FLAME_GLOW
    return obj


def _domain(scene, low, high, count, kind, density, noise):
    obj = fluid.domain(scene, FLUID, SMOKE_DOMAIN, low, high, count, "GAS", "smoke")
    obj.data.materials.append(_material(kind, density))
    domain = obj.modifiers[FLUID].domain_settings
    domain.cfl_condition = CFL
    domain.use_noise = noise
    domain.noise_scale = NOISE_SCALE
    domain.use_speed_vectors = True
    if kind != "smoke":
        for name, value in FIRE_DOMAIN.items():
            setattr(domain, name, value)
        # The Flame Light lights the set. A flame volume that other rays saw
        # would light it a second time, as noise at these sample counts.
        for ray in ("diffuse", "glossy", "transmission", "volume_scatter", "shadow"):
            setattr(obj, f"visible_{ray}", False)
    return obj


def _grid(domain, name="density_grid"):
    """The domain's grid name on the current frame as a (z, y, x) array, at
    the noise's resolution when noise is on."""
    graph = bpy.context.evaluated_depsgraph_get()
    settings = domain.evaluated_get(graph).modifiers[FLUID].domain_settings
    grid = np.array(getattr(settings, name), float)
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
        density = _grid(domain)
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


def _flame_peak(scene, domain):
    """The flame grid's highest value over FLAME_SAMPLES frames across the
    bake."""
    frame = scene.frame_current
    frames = np.linspace(scene.frame_start, scene.frame_end, FLAME_SAMPLES).round()
    try:
        peaks = []
        for f in frames:
            scene.frame_set(int(f))
            peaks.append(_grid(domain, "flame_grid").max(initial=0.0))
    finally:
        scene.frame_set(frame)
    return float(max(peaks))


def _scale_flame(domain, peak):
    """Scale the flame grid the material reads so peak meets the ramp's top."""
    tree = domain.data.materials[0].node_tree
    tree.nodes[FLAME_GAIN].inputs[1].default_value = 1.0 / peak if peak > CLEAR else 1.0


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

    The plume comes from a disc of radius on the set where at, (frame,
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
        set_point(scene, clip, at[0], at[1])
    clear_smoke(scene)
    emitter = _emitter(scene, clip, at, source, radius)
    emitter_low, emitter_high, moves = fluid.sweep(scene, emitter)
    low, high = fluid.box(emitter_low, emitter_high, around, above)
    count = fluid.resolution(high - low, voxel)
    _flow(emitter, kind, moves)
    if kind != "smoke":
        _flame_light(scene, emitter, radius)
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
    flame_peak = None
    if kind != "smoke":
        flame_peak = round(_flame_peak(scene, domain), 4)
        _scale_flame(domain, flame_peak)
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
        "flame_peak": flame_peak,
        "top_in_view": len(shown),
    }
    store(scene, SMOKE_KEY, report)
    return report
