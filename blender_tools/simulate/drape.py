"""Cloth over the footage: a square sheet dropped from above a point on the
surface or over an object of the scene, Blender's Geometry Nodes cloth
with the surface, proxies, holdouts and dropped bodies as colliders, its
bake packed into the .blend, and the render that lays it over the plate."""

import math
import os
import time

import bmesh
import bpy
import numpy as np

from ..core import contract
from ..core.scene import (
    DRAPE,
    DRAPE_COLLIDER,
    DRAPE_KEY,
    DROPPED,
    HOLDOUT,
    METRES,
    PROXY,
    cast_on_surface,
    store,
    tag,
    tagged,
    units,
)
from ..platecomp.render import setup_render
from . import fluid
from .drop import NOT_PHYSICAL, drop_refusal

DEFAULTS = {
    "size": 0.6,
    "above": 0.3,
    "cell": 0.01,
    "bend": 0.0,
    "friction": 0.5,
}
ASSETS = "datafiles/assets/nodes/geometry_nodes_dynamics_assets.blend"
CLOTH_GROUP = "Cloth Dynamics (Experimental)"
COLLIDER_GROUP = "Collider"
CLOTH = "Drape"
MAX_SIDE = 300
# The floor reaches this many sheet sizes from the sheet's centre.
FLOOR_REACH = 2.0
# A vertex slower than this, in units a second, is at rest.
RESTING = 0.05
CLOTH_COLOUR = (0.45, 0.08, 0.07, 1.0)


def drape_refusal(scene, clip):
    """Why Drape cannot run, or None."""
    return drop_refusal(scene, clip)


def _check(size, above, cell, bend, friction):
    for name, value in (("size", size), ("height above", above), ("cell", cell)):
        if value <= 0:
            raise ValueError(f"the {name} must be above 0")
    side = math.ceil(size / cell)
    if side < 2:
        raise ValueError("the cell must be at most half the sheet's size")
    if side > MAX_SIDE:
        raise ValueError(
            f"a {cell:g} cell makes the sheet {side} cells across: "
            f"use a cell of {size / MAX_SIDE:.3g} or more"
        )
    if not 0 <= bend <= 1:
        raise ValueError("the bend is from 0 to 1")
    if friction < 0:
        raise ValueError("the friction cannot be below 0")


def clear_drape(scene):
    """Remove the sheet, its floor, its node groups and its bake, take the
    collider modifiers off the set, and touch nothing else."""
    contract.clear(scene, contract.DRAPE_STEP)


def _over(obj):
    """obj's mesh object, or ValueError."""
    found = bpy.data.objects.get(obj)
    if found is None:
        raise ValueError(f"the file has no object named {obj}")
    if found.type != "MESH":
        raise ValueError(f"{obj} is not a mesh, so the cloth cannot rest on it")
    return found


def _centre(scene, clip, at, over, above):
    """Where the sheet's centre starts: above over the clicked point, or
    above over the top of the object over on the first frame."""
    if over is None:
        x, y = fluid.surface_point(scene, clip, at[0], at[1])
        return np.array([x, y, above])
    frame = scene.frame_current
    try:
        scene.frame_set(scene.frame_start)
        m = np.array(over.matrix_world)
        corners = np.array(over.bound_box) @ m[:3, :3].T + m[:3, 3]
    finally:
        scene.frame_set(frame)
    low, high = corners.min(axis=0), corners.max(axis=0)
    return np.array([(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, high[2] + above])


def _groups():
    """The cloth and collider node groups from Blender's own assets, with
    every group they nest tagged so the clearing removes them."""
    before = {tree.as_pointer() for tree in bpy.data.node_groups}
    path = os.path.realpath(f"{bpy.utils.resource_path('LOCAL')}/{ASSETS}")
    with bpy.data.libraries.load(path, assets_only=True, link=False) as (_, into):
        into.node_groups = [CLOTH_GROUP, COLLIDER_GROUP]
    cloth, collider = into.node_groups
    # The asset file links a few groups from Blender's other asset files. A
    # linked group cannot carry the role tag, so the clearing would miss it.
    bundled = os.path.dirname(path)
    linked = [
        lib
        for lib in bpy.data.libraries
        if os.path.dirname(os.path.realpath(bpy.path.abspath(lib.filepath))) == bundled
    ]
    for tree in [t for t in bpy.data.node_groups if t.library in linked]:
        tree.make_local()
    for library in linked:
        bpy.data.libraries.remove(library)
    for tree in bpy.data.node_groups:
        if tree.as_pointer() not in before:
            tag(tree, DRAPE)
    return cloth, collider


def _wrapper(name, group, **inputs):
    """A modifier's node tree that runs group on its geometry with inputs."""
    tree = tag(bpy.data.node_groups.new(name, "GeometryNodeTree"), DRAPE)
    tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    start, end = tree.nodes.new("NodeGroupInput"), tree.nodes.new("NodeGroupOutput")
    node = tree.nodes.new("GeometryNodeGroup")
    node.node_tree = group
    for key, value in inputs.items():
        node.inputs[key].default_value = value
    tree.links.new(start.outputs[0], node.inputs["Geometry"])
    tree.links.new(node.outputs[0], end.inputs[0])
    return tree


def _floor(scene, centre, size):
    """A plane on the surface under the sheet, hidden from the render: the
    surface reaches past the found surface's outline, as the table does."""
    reach = size * FLOOR_REACH
    mesh = tag(bpy.data.meshes.new("Drape Floor"), DRAPE)
    x, y = centre[:2]
    corners = [(x - reach, y - reach), (x + reach, y - reach), (x + reach, y + reach)]
    corners.append((x - reach, y + reach))
    mesh.from_pydata([(a, b, 0.0) for a, b in corners], [], [(0, 1, 2, 3)])
    obj = tag(bpy.data.objects.new("Drape Floor", mesh), DRAPE)
    scene.collection.objects.link(obj)
    obj.display_type = "WIRE"
    obj.hide_render = True
    return obj


def _colliders(scene, floor, over, group):
    """Put the collider modifier on the floor, the proxies, holdouts and
    dropped bodies and the object the sheet falls over, and gather them in
    the collection the cloth reads its effectors from."""
    found = [floor, *tagged(PROXY), *tagged(HOLDOUT), *tagged(DROPPED)]
    if over is not None and over not in found:
        found.append(over)
    collection = tag(bpy.data.collections.new("Drape Colliders"), DRAPE)
    tree = _wrapper(DRAPE_COLLIDER, group)
    meshes = [o for o in found if o.type == "MESH"]
    for obj in meshes:
        collection.objects.link(obj)
        modifier = obj.modifiers.new(DRAPE_COLLIDER, "NODES")
        modifier.node_group = tree
    return collection, meshes[1:]


def _material():
    mat = tag(bpy.data.materials.new("Cloth"), DRAPE)
    shader = mat.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = CLOTH_COLOUR
    shader.inputs["Roughness"].default_value = 0.8
    shader.inputs["Sheen Weight"].default_value = 1.0
    return mat


def _sheet(scene, centre, size, cell):
    side = math.ceil(size / cell)
    mesh = tag(bpy.data.meshes.new(CLOTH), DRAPE)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=side, y_segments=side, size=size / 2)
    bm.to_mesh(mesh)
    bm.free()
    mesh.shade_smooth()
    mesh.materials.append(_material())
    obj = tag(bpy.data.objects.new(CLOTH, mesh), DRAPE)
    scene.collection.objects.link(obj)
    obj.location = centre.tolist()
    return obj


def _bake(cloth, group, colliders, bend, friction):
    tree = _wrapper(
        CLOTH,
        group,
        **{"Effectors Collection": colliders, "Bendiness": bend, "Friction": friction},
    )
    modifier = cloth.modifiers.new(CLOTH, "NODES")
    modifier.node_group = tree
    # The bake travels inside the .blend, so a fleet host needs no cache.
    modifier.bake_target = "PACKED"
    with bpy.context.temp_override(object=cloth, active_object=cloth, selected_objects=[cloth]):
        bpy.ops.object.simulation_nodes_cache_bake(selected=True)


def _points(obj):
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    points = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", points)
    evaluated.to_mesh_clear()
    m = np.array(obj.matrix_world)
    return points.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def _rest(scene, cloth):
    """The sheet on the last frame: its top, its low, its spread over the
    surface, and its fastest vertex's speed into that frame."""
    frame = scene.frame_current
    try:
        scene.frame_set(scene.frame_end - 1)
        before = _points(cloth)
        scene.frame_set(scene.frame_end)
        last = _points(cloth)
    finally:
        scene.frame_set(frame)
    fps = scene.render.fps / scene.render.fps_base
    least, most = last.min(axis=0), last.max(axis=0)
    return {
        "frame": scene.frame_end,
        "top": round(float(most[2]), 4),
        "low": round(float(least[2]), 4),
        "spread": [round(float(v), 4) for v in (most - least)[:2]],
        "speed": round(float(np.linalg.norm(last - before, axis=1).max() * fps), 4),
    }


def _warnings(scene, rest, cell):
    found = [] if units(scene) == METRES else [NOT_PHYSICAL]
    if rest["low"] < -cell:
        found.append("the cloth fell through the surface: lower the cell")
    if rest["speed"] > RESTING:
        found.append(
            f"the cloth still moves at {rest['speed']:g} units a second on the last "
            "frame: drop it from lower"
        )
    return found


def add_drape(
    scene,
    clip,
    at=None,
    over=None,
    size=DEFAULTS["size"],
    above=DEFAULTS["above"],
    cell=DEFAULTS["cell"],
    bend=DEFAULTS["bend"],
    friction=DEFAULTS["friction"],
):
    """Replace the cloth with a new one, bake it and set the scene up to
    render it over the footage.

    A square sheet of size, in cells of cell, falls from above over the
    surface where at, (frame, pixel from the bottom left), meets it, or
    above over the top of the object named over. bend from 0 to 1 lets it
    fold more, and friction holds it on what it lands on.

    Refuses with ValueError, before it changes anything, without a surface,
    with both or neither of at and over, or with settings out of range.
    """
    reason = drape_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    if (at is None) == (over is None):
        raise ValueError("give a point on the surface or an object to drape the cloth over")
    _check(size, above, cell, bend, friction)
    target = _over(over) if over else None
    if at:
        cast_on_surface(scene, clip, at[0], [at[1]])
    clear_drape(scene)
    centre = _centre(scene, clip, at, target, above)
    cloth_group, collider_group = _groups()
    floor = _floor(scene, centre, size)
    collection, colliders = _colliders(scene, floor, target, collider_group)
    cloth = _sheet(scene, centre, size, cell)
    started = time.monotonic()
    _bake(cloth, cloth_group, collection, bend, friction)
    seconds = time.monotonic() - started
    setup_render(scene, clip)
    rest = _rest(scene, cloth)
    warnings = _warnings(scene, rest, cell)
    report = {
        "units": units(scene),
        "warning": "; ".join(warnings) or None,
        "source": {"name": over or "a clicked point", "clicked": at is not None},
        "cloth": {
            "size": round(size, 6),
            "cell": round(cell, 6),
            "vertices": len(cloth.data.vertices),
            "centre": [round(float(v), 4) for v in centre],
        },
        "colliders": [o.name for o in colliders],
        "frames": [scene.frame_start, scene.frame_end],
        "bake_seconds": round(seconds, 1),
        "rest": rest,
    }
    store(scene, DRAPE_KEY, report)
    return report
