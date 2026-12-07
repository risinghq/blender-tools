"""Liquid over the footage: a pour from above a point on the surface or an
object of the scene filled with water, a Mantaflow liquid domain around it,
the proxies, holdouts and dropped bodies as colliders, its bake, and the
render that lays it over the plate."""

import math
import time

import bmesh
import bpy
import numpy as np

from ..core import contract
from ..core.scene import (
    LIQUID_DOMAIN,
    LIQUID_EMITTER,
    LIQUID_FLOW,
    LIQUID_KEY,
    LIQUID_SOURCE,
    METRES,
    PROXY_KEY,
    SURFACE,
    set_point,
    store,
    stored,
    tag,
    tagged,
    units,
)
from ..platecomp.render import setup_render
from . import fluid
from .drop import NOT_PHYSICAL, drop_refusal
from .presets import LIQUID_DEFAULTS as DEFAULTS
from .puddle import add_puddle

FLOW = LIQUID_FLOW
FLUID = "Liquid Domain"
# An inflow thinner than a voxel or two emits nothing.
NOZZLE_VOXELS = 3
# The domain's reach over the source: room for the splash.
SPLASH = 0.1
FALL = 0.2
# Voxels deep the surface's collider slab is: a thinner obstacle leaks.
SLAB_VOXELS = 3
WATER_IOR = 1.333
# Still water is a mirror, and plate_rays shows the room over the table only
# to a mirror-smooth ray.
WATER_ROUGHNESS = 0.0
# A puddle is a sheet a voxel or two thick. Mantaflow's defaults (2 particles
# a cell, each reaching 1 cell) leave it too sparse to mesh, and it renders as
# a lace of holes. More particles reaching further, and a smoothed surface,
# keep it whole.
PARTICLES_PER_CELL = 4
PARTICLE_REACH = 2.0
MESH_SMOOTHING = 3
# How far past the surface's edge the domain reaches: room for water to
# fall off the table's edge.
EDGE = 0.05
EMPTY = "Liquid Empty"
VELOCITY = "Liquid Velocity"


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


def clear_liquid(scene):
    """Remove the liquid's pour, domain, cache and the modifiers it added,
    show the object it filled again, and touch nothing else."""
    contract.clear(scene, contract.LIQUID)


def _nozzle(scene, clip, frame, pixel, radius, above, voxel):
    """A cylinder of radius, NOZZLE_VOXELS of voxel tall, above over the
    point where pixel on frame, origin bottom left, meets the set. Hidden
    from the render: it only marks where the liquid comes from."""
    x, y, z = set_point(scene, clip, frame, pixel)
    mesh = tag(fluid.cylinder("Liquid Pour", radius, NOZZLE_VOXELS * voxel), LIQUID_EMITTER)
    obj = tag(bpy.data.objects.new("Liquid Pour", mesh), LIQUID_EMITTER)
    scene.collection.objects.link(obj)
    obj.location = (x, y, z + above)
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
    # Cycles tints transmitted light by the base colour at every surface the
    # ray crosses; the default 0.8 turns clear water grey.
    shader.inputs["Base Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    shader.inputs["Transmission Weight"].default_value = 1.0
    shader.inputs["IOR"].default_value = WATER_IOR
    shader.inputs["Roughness"].default_value = WATER_ROUGHNESS
    return mat


def _domain(scene, low, high, count):
    obj = fluid.domain(
        scene, FLUID, LIQUID_DOMAIN, low, high, count, "LIQUID", "liquid", floor=False
    )
    obj.data.materials.append(_material())
    # Water passes the light; a shadow under it reads as a dark film.
    obj.visible_shadow = False
    settings = obj.modifiers[FLUID].domain_settings
    settings.use_mesh = True
    settings.particle_number = PARTICLES_PER_CELL
    settings.particle_radius = PARTICLE_REACH
    settings.mesh_smoothen_pos = MESH_SMOOTHING
    settings.mesh_smoothen_neg = MESH_SMOOTHING
    # The mesh changes topology each frame, so Cycles blurs it only by the
    # velocity the bake stores on it. Mantaflow writes that velocity only
    # with a .uni data cache; with OpenVDB it writes none, and Cycles reads 0.
    settings.use_speed_vectors = True
    settings.cache_data_format = "UNI"
    _hide_empty(obj)
    _true_velocity(obj, scene)
    return obj


def _hide_empty(domain):
    """Drop the domain's mesh on a frame that holds no liquid: Mantaflow
    then hands back the domain's own box, which would render as a glass
    cube."""
    tree = tag(bpy.data.node_groups.new(EMPTY, "GeometryNodeTree"), LIQUID_DOMAIN)
    tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    nodes, links = tree.nodes, tree.links
    given = nodes.new("NodeGroupInput")
    out = nodes.new("NodeGroupOutput")
    size = nodes.new("GeometryNodeAttributeDomainSize")
    box = nodes.new("FunctionNodeCompare")
    box.data_type = "INT"
    box.operation = "EQUAL"
    box.inputs["B"].default_value = len(domain.data.vertices)
    switch = nodes.new("GeometryNodeSwitch")
    switch.input_type = "GEOMETRY"
    links.new(given.outputs[0], size.inputs[0])
    links.new(size.outputs["Point Count"], box.inputs["A"])
    links.new(box.outputs[0], switch.inputs["Switch"])
    links.new(given.outputs[0], switch.inputs["False"])
    links.new(switch.outputs[0], out.inputs[0])
    domain.modifiers.new(EMPTY, "NODES").node_group = tree


def velocity_scale(dimensions, fps, time_scale):
    """Per axis, what Blender's liquid mesh velocity is short of metres a
    second in the domain's space.

    Mantaflow's velocity is in cells per unit of its time, and a frame lasts
    frame_length = 0.1 * 25 / fps * time_scale of it. Blender's fluid.cc
    divides by 0.1 * 25 / fps where it should multiply by frame_length * fps,
    and skips the stretch it gives the vertices of a domain that is not a
    cube: the largest side over the axis's side."""
    base = 0.1 * 25 / fps
    return [max(dimensions) / side * base * base * time_scale * fps for side in dimensions]


def _true_velocity(domain, scene):
    """Scale the liquid mesh's velocity to metres a second, which Cycles reads
    to blur the mesh, as its topology changes each frame."""
    settings = domain.modifiers[FLUID].domain_settings
    scale = velocity_scale(
        domain.scale, scene.render.fps / scene.render.fps_base, settings.time_scale
    )
    tree = tag(bpy.data.node_groups.new(VELOCITY, "GeometryNodeTree"), LIQUID_DOMAIN)
    tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    nodes, links = tree.nodes, tree.links
    given = nodes.new("NodeGroupInput")
    out = nodes.new("NodeGroupOutput")
    read = nodes.new("GeometryNodeInputNamedAttribute")
    read.data_type = "FLOAT_VECTOR"
    read.inputs["Name"].default_value = "velocity"
    times = nodes.new("ShaderNodeVectorMath")
    times.operation = "MULTIPLY"
    times.inputs[1].default_value = scale
    write = nodes.new("GeometryNodeStoreNamedAttribute")
    write.data_type = "FLOAT_VECTOR"
    write.domain = "POINT"
    write.inputs["Name"].default_value = "velocity"
    links.new(read.outputs["Attribute"], times.inputs[0])
    links.new(given.outputs[0], write.inputs["Geometry"])
    links.new(times.outputs[0], write.inputs["Value"])
    links.new(write.outputs[0], out.inputs[0])
    domain.modifiers.new(VELOCITY, "NODES").node_group = tree


def _points(domain):
    """The liquid surface's vertices on the current frame in the domain's
    space, or None when the domain holds no liquid."""
    evaluated = domain.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    points = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", points)
    evaluated.to_mesh_clear()
    return points.reshape(-1, 3) if len(points) else None


def _within_set(low, high):
    """low and high cut at the sides to EDGE past the surface planes, and
    the sides cut there: water that runs off the set falls past its edge,
    and the domain spends no voxels where it never goes."""
    corners = np.concatenate([fluid.world_corners(s) for s in tagged(SURFACE)])
    least, most = corners.min(axis=0) - EDGE, corners.max(axis=0) + EDGE
    cut = [
        side
        for side, beyond in (
            ("left", low[0] < least[0]),
            ("front", low[1] < least[1]),
            ("right", high[0] > most[0]),
            ("back", high[1] > most[1]),
        )
        if beyond
    ]
    low, high = low.copy(), high.copy()
    low[:2] = np.maximum(low[:2], least[:2])
    high[:2] = np.minimum(high[:2], most[:2])
    return low, high, cut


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


def _fall(scene, voxel):
    """How far the domain reaches under the surface: to just past the room
    floor, or FALL. Liquid runs off the surface's edges and leaves through
    the open bottom."""
    room = (stored(scene, PROXY_KEY) or {}).get("room_floor")
    return room["depth"] + 2 * voxel if room else FALL


def _source(scene, clip, at, source, radius, above, voxel):
    if source:
        return fluid.mesh_source(source, "liquid")
    frame, pixel = at
    return _nozzle(scene, clip, frame, pixel, radius, above, voxel)


def _volume(obj):
    """The volume obj's mesh holds in the world."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.transform(obj.matrix_world)
    volume = abs(bm.calc_volume())
    bm.free()
    return volume


def _warnings(scene, liquid, cut, puddle):
    found = [] if units(scene) == METRES else [NOT_PHYSICAL]
    if liquid is None:
        found.append("the domain holds no liquid on any frame")
        return found
    # Water at a side cut past the set's edge has fallen off the set.
    sides = [s for s in liquid["reaches"] if s not in ("top", *cut)]
    held = puddle is not None and not puddle["spills"]
    if liquid["frame"] < scene.frame_end and not held:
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
    over the set where at, (frame, pixel from the bottom left), meets
    it, or fills the object named source on the first frame. The domain is
    a box from under the surface up, around the source's path by around at
    the sides, in voxels of voxel.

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
        if radius < voxel:
            raise ValueError(
                f"a pour of radius {radius:g} is under a voxel of {voxel:g}, so it emits "
                "nothing: widen the pour or lower the voxel"
            )
        set_point(scene, clip, at[0], at[1])
    clear_liquid(scene)
    emitter = _source(scene, clip, at, source, radius, above, voxel)
    emitter_low, emitter_high, moves = fluid.sweep(scene, emitter)
    low, high = fluid.box(emitter_low, emitter_high, around, SPLASH, -_fall(scene, voxel))
    low, high, cut = _within_set(low, high)
    count = fluid.resolution(high - low, voxel)
    if source:
        _fill(emitter, moves)
    else:
        _pour(scene, emitter, speed, seconds)
    domain = _domain(scene, low, high, count)
    slabs = fluid.slabs(scene, LIQUID_DOMAIN, SLAB_VOXELS * voxel)
    colliders = fluid.colliders(emitter, slabs)
    started = time.monotonic()
    fluid.bake(domain)
    seconds_baked = time.monotonic() - started
    setup_render(scene, clip)
    # The puddle clips the domain's mesh, so the liquid is read before it.
    liquid = _surface(scene, domain, low, high, voxel)
    volume = _volume(emitter) if source else math.pi * radius**2 * speed * seconds
    water = domain.data.materials[0]
    puddle = add_puddle(scene, clip, domain, _points, water, volume, seconds, low, high, voxel)
    warnings = _warnings(scene, liquid, cut, puddle)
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
        "puddle": puddle,
    }
    store(scene, LIQUID_KEY, report)
    return report
