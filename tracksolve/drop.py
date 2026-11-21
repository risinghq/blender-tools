"""Rigid bodies dropped onto the surface: cubes, or copies of an object or
of a collection's objects from this file or another, their bake, and the
render that lays them over the footage."""

from dataclasses import dataclass
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix

from blender_tools.lens_maps import clip_lens

from . import placement
from .render import setup_render
from .scene import (
    COLLISION_KEY,
    DROP_KEY,
    DROPPED,
    DROPPED_BEFORE,
    HOLDOUT,
    PROXY,
    SCALE_KEY,
    SURFACE,
    SURFACE_KEY,
    camera_matrices,
    camera_refusal,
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
CONVEX_SHARE = 0.9
MESHABLE = {"MESH", "CURVE", "SURFACE", "META", "FONT"}
COLOURS = [
    (0.80, 0.22, 0.16, 1.0),
    (0.95, 0.62, 0.10, 1.0),
    (0.18, 0.55, 0.34, 1.0),
    (0.16, 0.38, 0.78, 1.0),
    (0.55, 0.27, 0.70, 1.0),
    (0.92, 0.90, 0.85, 1.0),
]
NOT_PHYSICAL = (
    "the scene has no scale, so gravity and object sizes are in solve units and not physical"
)


@dataclass
class Prototype:
    """A mesh every copy of one source shares, centred on its bounding box,
    with the source's rotation and scale applied."""

    name: str
    mesh: object
    corners: np.ndarray
    collision: str


def drop_refusal(scene, clip):
    """Why Drop cannot run, or None."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if not stored(scene, SURFACE_KEY) or not tagged(SURFACE):
        return "Set a surface first"
    return None


def _check(count, size, height, tilt, spin, scale):
    if count < 1:
        raise ValueError("drop at least 1 object")
    if size <= 0:
        raise ValueError("the cube size must be above 0")
    if height < 0:
        raise ValueError("the drop height cannot be below the surface")
    if not 0 <= tilt <= 180:
        raise ValueError("the tilt range is from 0 to 180 degrees")
    if not 0 <= spin <= 360:
        raise ValueError("the spin range is from 0 to 360 degrees")
    if len(scale) != 2 or not 0 < scale[0] <= scale[1]:
        raise ValueError("the scale range is a low and a high factor, above 0, low first")


def _free_bake(scene):
    world = scene.rigidbody_world
    if world is None:
        return
    with bpy.context.temp_override(scene=scene, point_cache=world.point_cache):
        bpy.ops.ptcache.free_bake()


def clear_drop(scene):
    """Remove the dropped objects, their meshes, materials and bake, and
    nothing else. Bodies a file got when the role was DROPPED_BEFORE go too,
    with the collection they were dropped into."""
    blocks = (bpy.data.objects, bpy.data.meshes, bpy.data.materials)
    found = [b for kind in blocks for role in (DROPPED, DROPPED_BEFORE) for b in tagged(role, kind)]
    found += tagged(DROPPED_BEFORE, bpy.data.collections)
    if not found and not stored(scene, DROP_KEY):
        return
    _free_bake(scene)
    bpy.data.batch_remove(found)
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


def colliders():
    """The surface plane, the wall proxies and the holdouts, each with the
    collision shape its step chose."""
    found = tagged(SURFACE) + tagged(PROXY) + tagged(HOLDOUT)
    return [(obj, obj.get(COLLISION_KEY, "MESH")) for obj in found]


def _collider(world, obj, shape, size):
    """Make obj a passive collider of shape for bodies of size.

    Bullet lets a resting body sink about 0.6% of its size past the
    collider's margin. A margin of CONTACT_MARGIN body sizes keeps every
    body on or above the mesh, and inside REST_FRACTION of it."""
    if obj.name not in world.collection.objects:
        world.collection.objects.link(obj)
    body = obj.rigid_body
    body.type = "PASSIVE"
    body.collision_shape = shape
    body.use_margin = True
    body.collision_margin = CONTACT_MARGIN * size
    body.friction = 0.8


def _dropped_collection(scene):
    found = tagged(DROPPED, bpy.data.collections)
    if found:
        return found[0]
    collection = tag(bpy.data.collections.new("Dropped"), DROPPED)
    scene.collection.children.link(collection)
    return collection


def _cube_mesh(size):
    mesh = bpy.data.meshes.new("Dropped Cube")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def _materials():
    mats = []
    for i, colour in enumerate(COLOURS):
        mat = tag(bpy.data.materials.new(f"Dropped {i + 1}"), DROPPED)
        mat.diffuse_color = colour
        mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = colour
        mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.45
        mats.append(mat)
    return mats


def collision_shape(mesh):
    """CONVEX_HULL when the mesh fills CONVEX_SHARE of its convex hull, as a
    ball or a cone does, else MESH, which Bullet simulates slower but
    keeps the hollows of a cup or a ring."""
    whole = bmesh.new()
    whole.from_mesh(mesh)
    volume = abs(whole.calc_volume())
    hull = bmesh.new()
    for v in whole.verts:
        hull.verts.new(v.co)
    whole.free()
    if len(hull.verts) < 4:
        hull.free()
        return "MESH"
    bmesh.ops.convex_hull(hull, input=hull.verts)
    enclosed = abs(hull.calc_volume())
    hull.free()
    if enclosed > 0 and volume >= CONVEX_SHARE * enclosed:
        return "CONVEX_HULL"
    return "MESH"


def _centred(mesh, matrix):
    """Apply the 3x3 part of matrix to mesh and move its bounding box's
    centre to the origin. Returns the box's 8 corners."""
    turn = Matrix(np.asarray(matrix)[:3, :3].tolist()).to_4x4()
    mesh.transform(turn)
    co = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    low, high = co.min(axis=0), co.max(axis=0)
    middle = (low + high) / 2
    mesh.transform(Matrix.Translation((-middle).tolist()))
    mesh.update()
    return placement.UNIT_CUBE * (high - low)


def _sources(source):
    """The objects named by source, from this file or the one it names, and
    the data blocks appended to reach them."""
    path = source.get("from")
    kind = "collection" if source.get("collection") else "object"
    name = source[kind]
    if not path:
        blocks = bpy.data.collections if kind == "collection" else bpy.data.objects
        found = blocks.get(name)
        if found is None:
            raise ValueError(f"the file has no {kind} named {name}")
        objects = list(found.all_objects) if kind == "collection" else [found]
        return objects, []
    if not Path(path).is_file():
        raise ValueError(f"no file at {path}")
    with bpy.data.libraries.load(str(path), link=False) as (src, dst):
        names = src.collections if kind == "collection" else src.objects
        if name not in names:
            raise ValueError(f"{Path(path).name} has no {kind} named {name}")
        if kind == "collection":
            dst.collections = [name]
        else:
            dst.objects = [name]
    if kind == "collection":
        collection = dst.collections[0]
        objects = list(collection.all_objects)
        return objects, [collection, *objects]
    return list(dst.objects), list(dst.objects)


def _forget(blocks):
    if blocks:
        bpy.data.batch_remove(blocks)


def _prototypes(scene, source, size):
    """The meshes to drop: a cube of size without source, else one per
    object source names. Leaves nothing behind when it refuses."""
    if not source:
        mesh = _cube_mesh(size)
        return [Prototype("Cube", mesh, size * placement.UNIT_CUBE, "BOX")]
    objects, appended = _sources(source)
    try:
        objects = [o for o in objects if o.type in MESHABLE]
        if not objects:
            raise ValueError("the source has no mesh, curve or text object to drop")
        holder = None
        if appended:
            holder = bpy.data.collections.new("Drop Sources")
            scene.collection.children.link(holder)
            for obj in objects:
                holder.objects.link(obj)
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        made = []
        for obj in objects:
            mesh = bpy.data.meshes.new_from_object(
                obj.evaluated_get(graph), preserve_all_data_layers=True, depsgraph=graph
            )
            if not len(mesh.vertices):
                bpy.data.meshes.remove(mesh)
                continue
            mesh.name = f"Dropped {obj.name}"
            corners = _centred(mesh, obj.matrix_world)
            made.append(Prototype(obj.name, mesh, corners, collision_shape(mesh)))
        if holder is not None:
            bpy.data.collections.remove(holder)
        if not made:
            raise ValueError("the source's objects have no geometry")
        return made
    finally:
        _forget([b for b in appended if b.users == 0 or isinstance(b, bpy.types.Collection)])


def _plan(scene, clip, prototypes, count, height, seed, tilt, spin, scale):
    """Which prototype, scale, rotation and start each body gets."""
    gravity = -scene.gravity[2] if scene.use_gravity else 0.0
    if gravity <= 0:
        raise ValueError("the scene's gravity must pull down, toward -Z")
    rng = np.random.default_rng([seed, 4])
    picks = rng.integers(0, len(prototypes), count) if len(prototypes) > 1 else np.zeros(count, int)
    scales = placement.random_scales(count, seed, *scale)
    rotations = placement.random_rotations(count, seed, tilt, spin)
    bodies = [prototypes[p].corners * s for p, s in zip(picks, scales, strict=True)]
    surface = stored(scene, SURFACE_KEY)
    matrices = camera_matrices(solver_camera(scene, clip), clip)
    view = clip_lens(clip)
    cameras = [(matrices[f], view) for f in sorted(matrices)]
    fps = scene.render.fps / scene.render.fps_base
    points, starts = placement.plan_fall(
        surface["plane"]["outline"], cameras, bodies, rotations, height, seed, gravity, fps
    )
    return [
        {
            "start": [float(p[0]), float(p[1]), z],
            "rotation": [float(v) for v in q],
            "prototype": int(pick),
            "scale": round(float(s), 6),
        }
        for p, q, z, pick, s in zip(points, rotations, starts, picks, scales, strict=True)
    ]


def plan_drop(scene, clip, count, size, height, seed):
    """Start position and rotation of each of count cubes of size, from the
    stored surface and the solved camera. Each cube lands where the camera
    sees it from the first frame until it is down. Changes nothing."""
    reason = drop_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    _check(count, size, height, 180.0, 360.0, (1.0, 1.0))
    prototype = Prototype("Cube", None, size * placement.UNIT_CUBE, "BOX")
    plan = _plan(scene, clip, [prototype], count, height, seed, 180.0, 360.0, (1.0, 1.0))
    return [{"start": p["start"], "rotation": p["rotation"]} for p in plan]


def _add_bodies(scene, world, prototypes, plan, seed):
    collection = _dropped_collection(scene)
    mats = _materials()
    for prototype in prototypes:
        tag(prototype.mesh, DROPPED)
        if not prototype.mesh.materials:
            prototype.mesh.materials.append(mats[0])
    picks = np.random.default_rng([seed, 2]).integers(0, len(mats), len(plan))
    bodies = []
    for i, (row, pick) in enumerate(zip(plan, picks, strict=True)):
        prototype = prototypes[row["prototype"]]
        obj = tag(bpy.data.objects.new(f"{prototype.name} {i + 1:02d}", prototype.mesh), DROPPED)
        collection.objects.link(obj)
        if prototype.mesh.materials[0] in mats:
            obj.material_slots[0].link = "OBJECT"
            obj.material_slots[0].material = mats[pick]
        obj.rotation_mode = "QUATERNION"
        obj.location = row["start"]
        obj.rotation_quaternion = row["rotation"]
        obj.scale = (row["scale"],) * 3
        world.collection.objects.link(obj)
        body = obj.rigid_body
        body.type = "ACTIVE"
        body.collision_shape = prototype.collision
        body.use_margin = True
        size = float(np.ptp(prototype.corners, axis=0).max()) * row["scale"]
        body.collision_margin = CONTACT_MARGIN * size if prototype.collision == "MESH" else 0.0
        body.friction = 0.6
        body.restitution = 0.1
        body.angular_damping = 0.3
        bodies.append((obj, size))
    for mat in mats:
        if mat.users == 0:
            bpy.data.materials.remove(mat)
    return bodies


def _bake(scene, world):
    with bpy.context.temp_override(scene=scene, point_cache=world.point_cache):
        bpy.ops.ptcache.bake(bake=True)


def _lowest(obj):
    m = np.array(obj.matrix_world)
    v = np.array([vert.co for vert in obj.data.vertices])
    return float((v @ m[:3, :3].T + m[:3, 3])[:, 2].min())


def _rests(scene, bodies):
    """Where each body is on the last frame, and whether it rests there:
    still, and not sunk through the surface. A body on a holdout rests
    above the surface."""
    last = scene.frame_end
    scene.frame_set(last - 1)
    before = [np.array(o.matrix_world.translation) for o, _ in bodies]
    scene.frame_set(last)
    rests = []
    for (obj, size), was in zip(bodies, before, strict=True):
        now = np.array(obj.matrix_world.translation)
        lowest = _lowest(obj)
        moved = float(np.linalg.norm(now - was))
        rests.append(
            {
                "name": obj.name,
                "rest": [round(float(v), 6) for v in now],
                "lowest": round(lowest, 6),
                "resting": lowest >= -REST_FRACTION * size and moved <= REST_FRACTION * size,
            }
        )
    scene.frame_set(scene.frame_start)
    return rests


def _source_report(source, prototypes):
    if not source:
        kind, name = "cubes", None
    else:
        kind = "collection" if source.get("collection") else "object"
        name = source[kind]
    return {
        "kind": kind,
        "name": name,
        "from": (source or {}).get("from"),
        "prototypes": [
            {
                "name": p.name,
                "collision_shape": p.collision,
                "size": [round(float(v), 6) for v in np.ptp(p.corners, axis=0)],
            }
            for p in prototypes
        ],
    }


def drop_objects(
    scene,
    clip,
    count,
    size,
    height,
    seed,
    source=None,
    tilt=180.0,
    spin=360.0,
    scale=(1.0, 1.0),
):
    """Replace the dropped objects with count new ones, bake their fall
    onto the surface, the proxies and the holdouts, and set the scene up to
    render them over the footage.

    Without source the bodies are cubes of size. source is {"object": name}
    or {"collection": name}, with "from": the path of another .blend. Each
    body takes a random one of the source's objects, a rotation tilted up
    to tilt degrees and turned up to spin degrees, and a scale from the
    scale range.

    Refuses with ValueError, before it changes anything, without a surface
    or a source to drop.
    """
    reason = drop_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    scale = tuple(float(v) for v in scale)
    _check(count, size, height, tilt, spin, scale)
    prototypes = _prototypes(scene, source, size)
    try:
        plan = _plan(scene, clip, prototypes, count, height, seed, tilt, spin, scale)
    except ValueError:
        for prototype in prototypes:
            bpy.data.meshes.remove(prototype.mesh)
        raise
    clear_drop(scene)
    world = _rigid_world(scene)
    sizes = [float(np.ptp(p.corners, axis=0).max()) * scale[0] for p in prototypes]
    for obj, shape in colliders():
        _collider(world, obj, shape, min(sizes))
    bodies = _add_bodies(scene, world, prototypes, plan, seed)
    _bake(scene, world)
    rests = _rests(scene, bodies)
    setup_render(scene, clip, camera_matrices(solver_camera(scene, clip), clip))
    metric = stored(scene, SCALE_KEY) is not None
    cubes = []
    for r, p, (obj, _) in zip(rests, plan, bodies, strict=True):
        prototype = prototypes[p["prototype"]]
        cubes.append(
            {
                **r,
                "start": p["start"],
                "rotation": p["rotation"],
                "prototype": prototype.name,
                "scale": p["scale"],
                "collision_shape": obj.rigid_body.collision_shape,
            }
        )
    report = {
        "units": "metres" if metric else "solve units",
        "warning": None if metric else NOT_PHYSICAL,
        "count": count,
        "size": size,
        "height": height,
        "seed": seed,
        "frames": [scene.frame_start, scene.frame_end],
        "resting": sum(r["resting"] for r in rests),
        "cubes": cubes,
        "source": _source_report(source, prototypes),
        "tilt": tilt,
        "spin": spin,
        "scale": list(scale),
        "colliders": [{"name": o.name, "collision_shape": s} for o, s in colliders()],
    }
    store(scene, DROP_KEY, report)
    return report


def drop_cubes(scene, clip, count, size, height, seed):
    """drop_objects with cubes of size."""
    return drop_objects(scene, clip, count, size, height, seed)
