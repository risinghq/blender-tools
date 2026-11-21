"""Rigid-body cubes dropped onto the surface plane, their bake, and the
render that lays them over the footage."""

import bmesh
import bpy
import numpy as np

from . import placement
from .render import setup_render
from .scene import (
    CUBE,
    DROP_KEY,
    SCALE_KEY,
    SURFACE,
    SURFACE_KEY,
    camera_matrices,
    camera_refusal,
    lens,
    solver_camera,
    store,
    stored,
    tag,
    tagged,
)

REST_FRACTION = 0.02
CONTACT_MARGIN = 0.01
SUBSTEPS = 20
SOLVER_ITERATIONS = 20
COLOURS = [
    (0.80, 0.22, 0.16, 1.0),
    (0.95, 0.62, 0.10, 1.0),
    (0.18, 0.55, 0.34, 1.0),
    (0.16, 0.38, 0.78, 1.0),
    (0.55, 0.27, 0.70, 1.0),
    (0.92, 0.90, 0.85, 1.0),
]
NOT_PHYSICAL = (
    "the scene has no scale, so gravity and cube sizes are in solve units and not physical"
)


def drop_refusal(scene, clip):
    """Why Drop Cubes cannot run, or None."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if not stored(scene, SURFACE_KEY) or not tagged(SURFACE):
        return "Set a surface first"
    return None


def _check(count, size, height):
    if count < 1:
        raise ValueError("drop at least 1 cube")
    if size <= 0:
        raise ValueError("the cube size must be above 0")
    if height < 0:
        raise ValueError("the drop height cannot be below the surface")


def plan_drop(scene, clip, count, size, height, seed):
    """Start position and rotation of each cube, from the stored surface and
    the solved camera. Each cube lands where the camera sees it from the
    first frame until it is down. Changes nothing."""
    reason = drop_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    _check(count, size, height)
    gravity = -scene.gravity[2] if scene.use_gravity else 0.0
    if gravity <= 0:
        raise ValueError("the scene's gravity must pull down, toward -Z")
    surface = stored(scene, SURFACE_KEY)
    matrices = camera_matrices(solver_camera(scene, clip), clip)
    view = lens(clip)
    cameras = [(matrices[f], view) for f in sorted(matrices)]
    fps = scene.render.fps / scene.render.fps_base
    points, rotations, starts = placement.plan_fall(
        surface["plane"]["outline"], cameras, count, size, height, seed, gravity, fps
    )
    return [
        {"start": [float(p[0]), float(p[1]), z], "rotation": [float(v) for v in q]}
        for p, q, z in zip(points, rotations, starts, strict=True)
    ]


def _free_bake(scene):
    world = scene.rigidbody_world
    if world is None:
        return
    with bpy.context.temp_override(scene=scene, point_cache=world.point_cache):
        bpy.ops.ptcache.free_bake()


def clear_drop(scene):
    """Remove the dropped cubes, their mesh, materials and bake, and nothing
    else."""
    cubes = tagged(CUBE)
    if not cubes and not stored(scene, DROP_KEY):
        return
    _free_bake(scene)
    for obj in cubes:
        bpy.data.objects.remove(obj)
    for mesh in tagged(CUBE, bpy.data.meshes):
        bpy.data.meshes.remove(mesh)
    for mat in tagged(CUBE, bpy.data.materials):
        bpy.data.materials.remove(mat)
    store(scene, DROP_KEY, None)
    scene.frame_set(scene.frame_start)


def _rigid_world(scene):
    if scene.rigidbody_world is None:
        with bpy.context.temp_override(scene=scene):
            bpy.ops.rigidbody.world_add()
    world = scene.rigidbody_world
    if world.collection is None:
        world.collection = bpy.data.collections.new("RigidBodyWorld")
    world.substeps_per_frame = SUBSTEPS
    world.solver_iterations = SOLVER_ITERATIONS
    world.point_cache.frame_start = scene.frame_start
    world.point_cache.frame_end = scene.frame_end
    return world


def _collider(world, obj, size):
    """Make obj a passive collider for cubes of size.

    Bullet lets a resting cube sink about 0.6% of its size past the
    collider's margin. A margin of CONTACT_MARGIN cube sizes keeps every
    cube on or above the mesh, and inside REST_FRACTION of it."""
    if obj.name not in world.collection.objects:
        world.collection.objects.link(obj)
    body = obj.rigid_body
    body.type = "PASSIVE"
    body.collision_shape = "MESH"
    body.use_margin = True
    body.collision_margin = CONTACT_MARGIN * size
    body.friction = 0.8


def _cubes_collection(scene):
    found = tagged(CUBE, bpy.data.collections)
    if found:
        return found[0]
    collection = tag(bpy.data.collections.new("Dropped Cubes"), CUBE)
    scene.collection.children.link(collection)
    return collection


def _cube_mesh(size):
    mesh = tag(bpy.data.meshes.new("Dropped Cube"), CUBE)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def _materials():
    mats = []
    for i, colour in enumerate(COLOURS):
        mat = tag(bpy.data.materials.new(f"Dropped Cube {i + 1}"), CUBE)
        mat.diffuse_color = colour
        mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = colour
        mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.45
        mats.append(mat)
    return mats


def _add_cubes(scene, world, plan, size, seed):
    collection = _cubes_collection(scene)
    mesh = _cube_mesh(size)
    mats = _materials()
    mesh.materials.append(mats[0])
    picks = np.random.default_rng([seed, 2]).integers(0, len(mats), len(plan))
    cubes = []
    for i, (cube, pick) in enumerate(zip(plan, picks, strict=True)):
        obj = tag(bpy.data.objects.new(f"Cube {i + 1:02d}", mesh), CUBE)
        collection.objects.link(obj)
        obj.material_slots[0].link = "OBJECT"
        obj.material_slots[0].material = mats[pick]
        obj.rotation_mode = "QUATERNION"
        obj.location = cube["start"]
        obj.rotation_quaternion = cube["rotation"]
        world.collection.objects.link(obj)
        body = obj.rigid_body
        body.type = "ACTIVE"
        body.collision_shape = "BOX"
        body.use_margin = True
        body.collision_margin = 0.0
        body.friction = 0.6
        body.restitution = 0.1
        body.angular_damping = 0.3
        cubes.append(obj)
    return cubes


def _bake(scene, world):
    with bpy.context.temp_override(scene=scene, point_cache=world.point_cache):
        bpy.ops.ptcache.bake(bake=True)


def _lowest(obj):
    m = np.array(obj.matrix_world)
    v = np.array([vert.co for vert in obj.data.vertices])
    return float((v @ m[:3, :3].T + m[:3, 3])[:, 2].min())


def _rests(scene, cubes, size):
    """Where each cube is on the last frame, and whether it rests there."""
    last = scene.frame_end
    scene.frame_set(last - 1)
    before = [np.array(o.matrix_world.translation) for o in cubes]
    scene.frame_set(last)
    rests = []
    for obj, was in zip(cubes, before, strict=True):
        now = np.array(obj.matrix_world.translation)
        lowest = _lowest(obj)
        moved = float(np.linalg.norm(now - was))
        rests.append(
            {
                "name": obj.name,
                "rest": [round(float(v), 6) for v in now],
                "lowest": round(lowest, 6),
                "resting": abs(lowest) <= REST_FRACTION * size and moved <= REST_FRACTION * size,
            }
        )
    scene.frame_set(scene.frame_start)
    return rests


def drop_cubes(scene, clip, count, size, height, seed):
    """Replace the dropped cubes with count new ones, bake their fall onto
    the surface and set the scene up to render them over the footage.

    Refuses with ValueError, before it changes anything, without a surface.
    """
    plan = plan_drop(scene, clip, count, size, height, seed)
    clear_drop(scene)
    world = _rigid_world(scene)
    _collider(world, tagged(SURFACE)[0], size)
    cubes = _add_cubes(scene, world, plan, size, seed)
    _bake(scene, world)
    rests = _rests(scene, cubes, size)
    setup_render(scene, clip, camera_matrices(solver_camera(scene, clip), clip))
    metric = stored(scene, SCALE_KEY) is not None
    report = {
        "units": "metres" if metric else "solve units",
        "warning": None if metric else NOT_PHYSICAL,
        "count": count,
        "size": size,
        "height": height,
        "seed": seed,
        "frames": [scene.frame_start, scene.frame_end],
        "resting": sum(r["resting"] for r in rests),
        "cubes": [{**r, **p} for r, p in zip(rests, plan, strict=True)],
    }
    store(scene, DROP_KEY, report)
    return report
