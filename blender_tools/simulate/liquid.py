"""Liquid over the footage: a pour from above a point on the surface or an
object of the scene filled with water, a Mantaflow liquid domain around it,
the proxies, holdouts and dropped bodies as colliders, its bake, and the
render that lays it over the plate."""

import time

import bpy
import numpy as np

from ..core.scene import (
    LIQUID_DOMAIN,
    LIQUID_EMITTER,
    LIQUID_KEY,
    LIQUID_SOURCE,
    METRES,
    cast_on_surface,
    store,
    tag,
    units,
)
from ..platecomp.render import setup_render
from . import fluid
from .drop import NOT_PHYSICAL, drop_refusal

DEFAULTS = {
    "radius": 0.03,
    "above": 0.3,
    "speed": 1.0,
    "seconds": 1.0,
    "voxel": 0.01,
    "around": 0.4,
}
FLOW = "Liquid Flow"
FLUID = "Liquid Domain"
NOZZLE_HEIGHT = 0.5
# The domain's reach over the source: room for the splash.
SPLASH = 0.1
WATER_IOR = 1.333
WATER_ROUGHNESS = 0.02


def liquid_refusal(scene, clip):
    """Why Liquid cannot run, or None."""
    return drop_refusal(scene, clip)


def _check(radius, above, speed, seconds, voxel, around):
    for name, value in (("radius", radius), ("above", above), ("voxel", voxel)):
        if value <= 0:
            raise ValueError(f"the {name} must be above 0")
    if speed < 0 or seconds <= 0:
        raise ValueError("the pour's speed is 0 or more and it lasts above 0 seconds")
    if around < 0:
        raise ValueError("the domain reaches 0 or more around the source")


def _show_source():
    for obj in bpy.data.objects:
        if obj.get(LIQUID_SOURCE):
            obj.hide_render = False
            del obj[LIQUID_SOURCE]


def clear_liquid(scene):
    """Remove the liquid's pour, domain, cache and the modifiers it added,
    show the object it filled again, and touch nothing else."""
    fluid.clear(LIQUID_DOMAIN, LIQUID_EMITTER, FLOW)
    _show_source()
    store(scene, LIQUID_KEY, None)


def _nozzle(scene, clip, frame, pixel, radius, above):
    """A short cylinder of radius above over the surface where pixel on
    frame, origin bottom left, meets it. Hidden from the render: it only
    marks where the liquid comes from."""
    x, y = fluid.surface_point(scene, clip, frame, pixel)
    mesh = tag(fluid.cylinder("Liquid Pour", radius, radius * NOZZLE_HEIGHT), LIQUID_EMITTER)
    obj = tag(bpy.data.objects.new("Liquid Pour", mesh), LIQUID_EMITTER)
    scene.collection.objects.link(obj)
    obj.location = (x, y, above)
    obj.display_type = "WIRE"
    obj.hide_render = True
    return obj


def _pour(scene, obj, speed, seconds):
    """Make obj an inflow that pours down at speed for seconds from the
    scene's first frame."""
    modifier = obj.modifiers.new(FLOW, "FLUID")
    modifier.fluid_type = "FLOW"
    flow = modifier.flow_settings
    flow.flow_type = "LIQUID"
    flow.flow_behavior = "INFLOW"
    flow.flow_source = "MESH"
    flow.use_initial_velocity = True
    flow.velocity_coord = (0.0, 0.0, -speed)
    stop = scene.frame_start + round(seconds * scene.render.fps / scene.render.fps_base)
    path = f'modifiers["{FLOW}"].flow_settings.use_inflow'
    for frame, on in ((stop - 1, True), (stop, False)):
        flow.use_inflow = on
        obj.keyframe_insert(path, frame=frame)
    tag(obj.animation_data.action, LIQUID_EMITTER)


def _fill(obj, moving):
    """Make obj a body of liquid on the first frame, and hide it from the
    render: the liquid takes its place."""
    fluid.free_emitter(obj)
    modifier = obj.modifiers.new(FLOW, "FLUID")
    modifier.fluid_type = "FLOW"
    flow = modifier.flow_settings
    flow.flow_type = "LIQUID"
    flow.flow_behavior = "GEOMETRY"
    flow.flow_source = "MESH"
    # A falling body's water keeps falling with it.
    flow.use_initial_velocity = moving
    obj.hide_render = True
    obj[LIQUID_SOURCE] = True


def _material():
    mat = tag(bpy.data.materials.new("Water"), LIQUID_DOMAIN)
    shader = mat.node_tree.nodes["Principled BSDF"]
    shader.inputs["Transmission Weight"].default_value = 1.0
    shader.inputs["IOR"].default_value = WATER_IOR
    shader.inputs["Roughness"].default_value = WATER_ROUGHNESS
    return mat


def _domain(scene, low, high, count):
    obj = fluid.domain(scene, FLUID, LIQUID_DOMAIN, low, high, count, "LIQUID", "liquid")
    obj.data.materials.append(_material())
    obj.modifiers[FLUID].domain_settings.use_mesh = True
    return obj


def _points(domain):
    """The liquid surface's vertices on the current frame in the domain's
    space, or None when the domain holds no liquid."""
    evaluated = domain.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    points = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", points)
    evaluated.to_mesh_clear()
    points = points.reshape(-1, 3)
    box = np.empty(len(domain.data.vertices) * 3)
    domain.data.vertices.foreach_get("co", box)
    # An empty domain evaluates to its own box.
    if len(points) == 0 or (points.size == box.size and np.allclose(points.ravel(), box)):
        return None
    return points


def _surface(scene, domain, low, high, voxel):
    """Where the liquid is on the last frame that holds any: that frame, its
    top, its low, its spread over the surface and the domain sides it
    reaches, or None when no frame holds liquid."""
    frame = scene.frame_current
    points = None
    try:
        for last in range(scene.frame_end, scene.frame_start - 1, -1):
            scene.frame_set(last)
            points = _points(domain)
            if points is not None:
                break
    finally:
        scene.frame_set(frame)
    if points is None:
        return None
    m = np.array(domain.matrix_world)
    points = points @ m[:3, :3].T + m[:3, 3]
    least, most = points.min(axis=0), points.max(axis=0)
    # Liquid leaving an open side fills the cells along it.
    edge = 2 * voxel
    edges = {
        "top": most[2] > high[2] - edge,
        "left": least[0] < low[0] + edge,
        "right": most[0] > high[0] - edge,
        "front": least[1] < low[1] + edge,
        "back": most[1] > high[1] - edge,
    }
    return {
        "frame": last,
        "top": round(float(most[2]), 4),
        "low": round(float(least[2]), 4),
        "spread": [round(float(v), 4) for v in (most - least)[:2]],
        "reaches": [k for k, v in edges.items() if v],
    }


def _source(scene, clip, at, source, radius, above):
    if source:
        return fluid.mesh_source(source, "liquid")
    frame, pixel = at
    return _nozzle(scene, clip, frame, pixel, radius, above)


def _warnings(scene, liquid, voxel):
    found = [] if units(scene) == METRES else [NOT_PHYSICAL]
    if liquid is None:
        found.append("the domain holds no liquid on any frame")
        return found
    sides = [s for s in liquid["reaches"] if s != "top"]
    if liquid["frame"] < scene.frame_end:
        # A sheet thinner than a voxel leaves the grid, so a puddle thins
        # out as it spreads.
        found.append(
            f"the liquid is gone after frame {liquid['frame']}: it spread thinner than a "
            "voxel or drained out of the open sides; pour for longer, lower the voxel or "
            "raise --around"
        )
    elif sides:
        found.append(
            f"the liquid reaches the domain's {', '.join(sides)} side: raise --around to "
            "keep it from draining there"
        )
    if liquid["low"] < -voxel:
        found.append("the liquid sank under the surface: lower the voxel")
    return found


def add_liquid(
    scene,
    clip,
    at=None,
    source=None,
    radius=DEFAULTS["radius"],
    above=DEFAULTS["above"],
    speed=DEFAULTS["speed"],
    seconds=DEFAULTS["seconds"],
    voxel=DEFAULTS["voxel"],
    around=DEFAULTS["around"],
):
    """Replace the liquid with a new one, bake it and set the scene up to
    render it over the footage.

    The liquid pours down at speed for seconds from a disc of radius above
    over the surface where at, (frame, pixel from the bottom left), meets
    it, or fills the object named source on the first frame. The domain is
    a box from the surface up, around the source's path by around at the
    sides, in voxels of voxel.

    Refuses with ValueError, before it changes anything, without a surface,
    with both or neither of at and source, or with settings out of range.
    """
    reason = liquid_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    if (at is None) == (source is None):
        raise ValueError("give a point on the surface or an object to fill with liquid")
    _check(radius, above, speed, seconds, voxel, around)
    if source:
        fluid.mesh_source(source, "liquid")
    if at:
        cast_on_surface(scene, clip, at[0], [at[1]])
    clear_liquid(scene)
    emitter = _source(scene, clip, at, source, radius, above)
    emitter_low, emitter_high, moves = fluid.sweep(scene, emitter)
    low, high = fluid.box(emitter_low, emitter_high, around, SPLASH)
    count = fluid.resolution(high - low, voxel)
    if source:
        _fill(emitter, moves)
    else:
        _pour(scene, emitter, speed, seconds)
    domain = _domain(scene, low, high, count)
    colliders = fluid.colliders(emitter)
    started = time.monotonic()
    fluid.bake(domain)
    seconds_baked = time.monotonic() - started
    setup_render(scene, clip)
    # The plate shows through the water instead of the empty world.
    scene.cycles.film_transparent_glass = True
    liquid = _surface(scene, domain, low, high, voxel)
    warnings = _warnings(scene, liquid, voxel)
    report = {
        "units": units(scene),
        "warning": "; ".join(warnings) or None,
        "source": {"name": emitter.name, "clicked": at is not None, "moves": moves},
        "domain": {
            "centre": [round(float(v), 4) for v in (low + high) / 2],
            "size": [round(float(v), 4) for v in high - low],
            "resolution": count,
            "voxel": round(voxel, 6),
            "cache": domain.modifiers[FLUID].domain_settings.cache_directory,
        },
        "colliders": [o.name for o in colliders],
        "frames": [scene.frame_start, scene.frame_end],
        "bake_seconds": round(seconds_baked, 1),
        "liquid": liquid,
    }
    store(scene, LIQUID_KEY, report)
    return report
