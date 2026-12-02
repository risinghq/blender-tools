"""Rigid bodies dropped onto the surface: cubes, or copies of an object or
of a collection's objects from this file or another, whole or broken into
glued pieces, their bake, and the render that lays them over the
footage."""

from dataclasses import dataclass
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

from ..core import contract
from ..core.lens_maps import clip_lens
from ..core.scene import (
    COLLISION_KEY,
    DROP_KEY,
    DROPPED,
    HOLDOUT,
    METRES,
    PROXY,
    SURFACE,
    SURFACE_KEY,
    camera_matrices,
    camera_refusal,
    solver_camera,
    store,
    stored,
    tag,
    tagged,
    units,
)
from ..platecomp.render import setup_render
from . import placement
from .fracture import closed, fracture

REST_FRACTION = 0.02
CONTACT_MARGIN = 0.01
SUBSTEPS = 20
SOLVER_ITERATIONS = 20
CONVEX_SHARE = 0.9
MESHABLE = {"MESH", "CURVE", "SURFACE", "META", "FONT"}
MAX_PIECES = 200
# Pieces weigh as stone or glass do, in kg per cubic metre.
DENSITY = 2400.0
# Two glued pieces count as broken apart when their distance changed by
# this share of the smaller piece's size.
BROKEN_FRACTION = 0.05
INSIDE_COLOUR = (0.85, 0.83, 0.80, 1.0)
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


def _check(count, size, height, tilt, spin, scale, pieces=1, strength=0.0):
    if not 1 <= pieces <= MAX_PIECES:
        raise ValueError(f"break each body into 1 to {MAX_PIECES} pieces")
    if strength < 0:
        raise ValueError("the glue's strength cannot be below 0")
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
    glue = scene.rigidbody_world.constraints
    found = [c for c in tagged(DROPPED, bpy.data.collections) if c != glue]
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


def _inside_material():
    mat = tag(bpy.data.materials.new("Dropped Inside"), DROPPED)
    mat.diffuse_color = INSIDE_COLOUR
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = INSIDE_COLOUR
    bsdf.inputs["Roughness"].default_value = 0.9
    return mat


def _glue_collection(scene, world):
    """The rigid world's constraints collection, made and tagged when the
    world has none."""
    if world.constraints is None:
        glue = tag(bpy.data.collections.new("Dropped Glue"), DROPPED)
        scene.collection.children.link(glue)
        world.constraints = glue
    return world.constraints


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


def _active(world, collection, name, mesh, colour, shape, margin):
    """A new active rigid body of mesh in collection. colour, when given,
    replaces the first material for this object only."""
    obj = tag(bpy.data.objects.new(name, mesh), DROPPED)
    collection.objects.link(obj)
    if colour is not None:
        obj.material_slots[0].link = "OBJECT"
        obj.material_slots[0].material = colour
    obj.rotation_mode = "QUATERNION"
    world.collection.objects.link(obj)
    body = obj.rigid_body
    body.type = "ACTIVE"
    body.collision_shape = shape
    body.use_margin = True
    body.collision_margin = margin
    body.friction = 0.6
    body.restitution = 0.1
    body.angular_damping = 0.3
    return obj


def _glue(scene, world, name, pieces, shared, strength, mass):
    """A breaking fixed constraint between each pair of pieces that share
    a face. A joint breaks under an impulse of strength times the body's
    weight over one substep, shared out by contact area, so strength 1
    breaks under the body's own weight and a joint with more contact holds
    more. Returns each joint as (i, j)."""
    glue = _glue_collection(scene, world)
    gravity = float(np.linalg.norm(scene.gravity)) if scene.use_gravity else 0.0
    fps = scene.render.fps / scene.render.fps_base
    impulse = strength * mass * gravity / (fps * SUBSTEPS)
    total = sum(shared.values())
    for (i, j), area in shared.items():
        a, b = pieces[i], pieces[j]
        empty = tag(bpy.data.objects.new(f"{name} Glue {i + 1}-{j + 1}", None), DROPPED)
        empty.location = (a.location + b.location) / 2
        glue.objects.link(empty)
        joint = empty.rigid_body_constraint
        joint.type = "FIXED"
        joint.object1, joint.object2 = a, b
        joint.use_breaking = True
        joint.breaking_threshold = impulse * area / total
    return list(shared)


def _pieces(scene, world, collection, name, prototype, row, colour, inside, seed, pieces, strength):
    """Break prototype, scaled as row says, into pieces glued together and
    placed where row starts the body. The cut faces take material inside.
    Returns the pieces with their sizes, and the joints as (i, j)."""
    rng = np.random.default_rng(seed)
    cut = len(prototype.mesh.materials)
    shards, shared = fracture(prototype.mesh, row["scale"], pieces, rng, cut)
    turn = Quaternion(row["rotation"])
    start = Vector(row["start"])
    made = []
    for k, shard in enumerate(shards):
        mesh = tag(bpy.data.meshes.new(f"{name} Piece {k + 1:02d}"), DROPPED)
        shard.bm.to_mesh(mesh)
        shard.bm.free()
        for mat in prototype.mesh.materials:
            mesh.materials.append(mat)
        mesh.materials.append(inside)
        obj = _active(world, collection, mesh.name, mesh, colour, "CONVEX_HULL", 0.0)
        obj.location = start + turn @ Vector(shard.centre)
        obj.rotation_quaternion = turn
        obj.rigid_body.mass = DENSITY * shard.volume
        co = np.array([v.co for v in mesh.vertices])
        made.append((obj, float(np.ptp(co, axis=0).max())))
    mass = DENSITY * sum(s.volume for s in shards)
    joints = _glue(scene, world, name, [o for o, _ in made], shared, strength, mass)
    return made, joints


def _add_bodies(scene, world, prototypes, plan, seed, pieces=1, strength=0.0):
    """Add a rigid body for each row of plan, or, with pieces above 1, that
    many glued pieces of it. Returns each body as (object, size, plan
    index) and each joint as two indices into the bodies."""
    collection = _dropped_collection(scene)
    mats = _materials()
    for prototype in prototypes:
        tag(prototype.mesh, DROPPED)
        if not prototype.mesh.materials:
            prototype.mesh.materials.append(mats[0])
    picks = np.random.default_rng([seed, 2]).integers(0, len(mats), len(plan))
    inside = _inside_material() if pieces > 1 else None
    bodies, joints = [], []
    for i, (row, pick) in enumerate(zip(plan, picks, strict=True)):
        prototype = prototypes[row["prototype"]]
        name = f"{prototype.name} {i + 1:02d}"
        colour = mats[pick] if prototype.mesh.materials[0] in mats else None
        if pieces > 1:
            made, glued = _pieces(
                scene,
                world,
                collection,
                name,
                prototype,
                row,
                colour,
                inside,
                [seed, 5, i],
                pieces,
                strength,
            )
            first = len(bodies)
            bodies += [(obj, size, i) for obj, size in made]
            joints += [(first + a, first + b) for a, b in glued]
            continue
        size = float(np.ptp(prototype.corners, axis=0).max()) * row["scale"]
        margin = CONTACT_MARGIN * size if prototype.collision == "MESH" else 0.0
        obj = _active(world, collection, name, prototype.mesh, colour, prototype.collision, margin)
        obj.location = row["start"]
        obj.rotation_quaternion = row["rotation"]
        obj.scale = (row["scale"],) * 3
        bodies.append((obj, size, i))
    for prototype in prototypes:
        if prototype.mesh.users == 0:
            bpy.data.meshes.remove(prototype.mesh)
    for mat in mats:
        if mat.users == 0:
            bpy.data.materials.remove(mat)
    return bodies, joints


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
    before = [np.array(o.matrix_world.translation) for o, _, _ in bodies]
    scene.frame_set(last)
    rests = []
    for (obj, size, _), was in zip(bodies, before, strict=True):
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


def _check_closed(prototypes):
    for prototype in prototypes:
        bm = bmesh.new()
        bm.from_mesh(prototype.mesh)
        whole = closed(bm)
        bm.free()
        if not whole:
            raise ValueError(
                f"{prototype.name} is not a closed mesh, so it cannot break into pieces"
            )


def _glue_report(joints, bodies, starts, rests):
    """How many joints there were and how many broke: their two pieces
    moved apart or together by BROKEN_FRACTION of the smaller piece."""
    broken = 0
    for a, b in joints:
        before = np.linalg.norm(starts[a] - starts[b])
        after = np.linalg.norm(np.subtract(rests[a]["rest"], rests[b]["rest"]))
        broken += abs(after - before) > BROKEN_FRACTION * min(bodies[a][1], bodies[b][1])
    return {"joints": len(joints), "broken": int(broken)}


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
    pieces=1,
    strength=300.0,
):
    """Replace the dropped objects with count new ones, bake their fall
    onto the surface, the proxies and the holdouts, and set the scene up to
    render them over the footage.

    Without source the bodies are cubes of size. source is {"object": name}
    or {"collection": name}, with "from": the path of another .blend. Each
    body takes a random one of the source's objects, a rotation tilted up
    to tilt degrees and turned up to spin degrees, and a scale from the
    scale range. With pieces above 1, each body is that many pieces glued
    with joints of strength (see _glue), which break on impact.

    Refuses with ValueError, before it changes anything, without a surface
    or a source to drop, or with pieces of a mesh that is not closed.
    """
    reason = drop_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    scale = tuple(float(v) for v in scale)
    _check(count, size, height, tilt, spin, scale, pieces, strength)
    prototypes = _prototypes(scene, source, size)
    try:
        if pieces > 1:
            _check_closed(prototypes)
        plan = _plan(scene, clip, prototypes, count, height, seed, tilt, spin, scale)
    except ValueError:
        for prototype in prototypes:
            bpy.data.meshes.remove(prototype.mesh)
        raise
    contract.clear(scene, contract.DROP)
    world = _rigid_world(scene)
    sizes = [float(np.ptp(p.corners, axis=0).max()) * scale[0] for p in prototypes]
    for obj, shape in colliders():
        _collider(world, obj, shape, min(sizes) / pieces ** (1 / 3))
    bodies, joints = _add_bodies(scene, world, prototypes, plan, seed, pieces, strength)
    starts = [np.array(obj.location) for obj, _, _ in bodies]
    _bake(scene, world)
    rests = _rests(scene, bodies)
    setup_render(scene, clip)
    metric = units(scene) == METRES
    cubes = []
    for r, (obj, _, i), start in zip(rests, bodies, starts, strict=True):
        p = plan[i]
        cubes.append(
            {
                **r,
                "start": p["start"] if pieces == 1 else [round(float(v), 6) for v in start],
                "rotation": p["rotation"],
                "prototype": prototypes[p["prototype"]].name,
                "body": i + 1,
                "scale": p["scale"],
                "collision_shape": obj.rigid_body.collision_shape,
            }
        )
    report = {
        "units": units(scene),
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
        "pieces": pieces,
        "strength": strength,
        "glue": _glue_report(joints, bodies, starts, rests) if pieces > 1 else None,
        "colliders": [{"name": o.name, "collision_shape": s} for o, s in colliders()],
    }
    store(scene, DROP_KEY, report)
    return report


def drop_cubes(scene, clip, count, size, height, seed):
    """drop_objects with cubes of size."""
    return drop_objects(scene, clip, count, size, height, seed)
