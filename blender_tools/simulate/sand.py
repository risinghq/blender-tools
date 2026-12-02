"""Sand over the footage: grains poured from a point on the surface or
filling an object, simulated with Newton's implicit MPM solver on the surface
and around the proxies, holdouts and dropped bodies, cached as one PLY per
frame, and drawn as points that render over the plate.

Newton simulates in the scene's units with gravity at 9.81, so grains fall
as real ones do once the scale is set.
"""

import math
import sys
import time
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

from ..core import plane
from ..core.scene import (
    DROPPED,
    HOLDOUT,
    METRES,
    PROXY,
    SAND,
    SAND_KEY,
    SAND_SOURCE,
    cast_on_surface,
    scene_matrix,
    store,
    stored,
    tag,
    tagged,
    units,
)
from ..platecomp.render import setup_render
from .drop import NOT_PHYSICAL, drop_refusal

DEFAULTS = {
    "radius": 0.08,
    "height": 0.15,
    "above": 0.3,
    "voxel": 0.02,
    "friction": 0.68,
}
GRAVITY = 9.81
# Grains per voxel along each axis. Three held on the surface and on a mesh
# in the tests that chose the substep rule below.
PER_AXIS = 3
DENSITY = 1600.0
# The solver's stiffness: high enough that the sand does not compress.
YOUNG_MODULUS = 1.0e15
COLLIDER_FRICTION = 0.5
MAX_GRAINS = 400_000
# A grain slower than this, in units per second, is at rest.
AT_REST = 0.05
SAND_COLOUR = (0.76, 0.62, 0.42, 1.0)
FRAME_FILE = "grains_{frame:04}.ply"
MISSING = (
    "Sand needs the warp-lang and newton wheels: install the Sand over Footage "
    "extension, or run uv sync in the checkout"
)


def sand_refusal(scene, clip):
    """Why Sand cannot run, or None."""
    return drop_refusal(scene, clip)


def _newton():
    """The warp and newton modules. A run from the checkout finds them in its
    .venv, after Blender's own packages so Blender's numpy stays."""
    try:
        import newton
        import warp
    except ImportError:
        root = Path(__file__).resolve().parents[2]
        found = sorted(root.glob(".venv/lib/python3*/site-packages"))
        if not found:
            raise ValueError(MISSING) from None
        sys.path.append(str(found[-1]))
        try:
            import newton
            import warp
        except ImportError:
            raise ValueError(MISSING) from None
    warp.config.quiet = True
    return warp, newton


def _check(radius, height, above, voxel, friction):
    for name, value in (("radius", radius), ("height", height), ("voxel", voxel)):
        if value <= 0:
            raise ValueError(f"the {name} must be above 0")
    if above < 0:
        raise ValueError("the grains start 0 or more above the surface")
    if friction < 0:
        raise ValueError("the friction must be 0 or more")


def clear_sand(scene):
    """Remove the sand's object, mesh, material and node group, show the
    object it filled in the render again, and leave the cache on disk."""
    report = stored(scene, SAND_KEY)
    source = report and report["source"]
    if source and not source["clicked"]:
        obj = bpy.data.objects.get(source["name"])
        if obj is not None and obj.get(SAND_SOURCE):
            obj.hide_render = False
            del obj[SAND_SOURCE]
    blocks = (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.node_groups)
    found = [b for kind in blocks for b in tagged(SAND, kind)]
    if found:
        bpy.data.batch_remove(found)
    store(scene, SAND_KEY, None)


def _lattice(low, high, spacing, seed=0):
    """Points spacing apart filling the box low to high, each moved by up to
    a quarter of spacing so the grains do not stack in columns."""
    counts = np.maximum(np.ceil((high - low) / spacing).astype(int), 1)
    axes = [low[i] + (np.arange(counts[i]) + 0.5) * spacing for i in range(3)]
    points = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    jitter = np.random.default_rng(seed).uniform(-0.25, 0.25, points.shape) * spacing
    return points + jitter


def _clicked_grains(scene, clip, frame, pixel, radius, height, above, spacing):
    """A column of grains radius across and height tall whose foot is above
    over the point where pixel on frame, origin bottom left, meets the
    surface."""
    hit = plane.transform(scene_matrix(scene), cast_on_surface(scene, clip, frame, [pixel]))[0]
    centre = np.array([hit[0], hit[1], above])
    low = centre - [radius, radius, 0.0]
    high = centre + [radius, radius, height]
    points = _lattice(low, high, spacing)
    return points[np.hypot(*(points[:, :2] - centre[:2]).T) <= radius]


def _filled_grains(scene, obj, spacing):
    """Grains filling obj's mesh where it is on the scene's first frame. The
    mesh must be closed: a point is inside when the nearest face faces away
    from it."""
    scene.frame_set(scene.frame_start)
    graph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.to_mesh()
    try:
        matrix = np.array(obj.matrix_world)
        local = np.array([v.co for v in mesh.vertices]).reshape(-1, 3)
        world = local @ matrix[:3, :3].T + matrix[:3, 3]
        faces = [tuple(p.vertices) for p in mesh.polygons]
    finally:
        evaluated.to_mesh_clear()
    if not faces:
        raise ValueError(f"{obj.name} has no faces to fill with sand")
    tree = BVHTree.FromPolygons(world.tolist(), faces)
    points = _lattice(world.min(axis=0), world.max(axis=0), spacing)
    inside = []
    for p in points:
        at, normal, _, _ = tree.find_nearest(p)
        inside.append(at is not None and (np.array(at) - p) @ np.array(normal) > 0)
    return points[np.array(inside, bool)]


def _source(scene, clip, at, source, radius, height, above, spacing):
    """(grains, the object filled or None)."""
    if source is None:
        frame, pixel = at
        return _clicked_grains(scene, clip, frame, pixel, radius, height, above, spacing), None
    obj = bpy.data.objects[source]
    return _filled_grains(scene, obj, spacing), obj


def _pose(obj):
    """obj's world position, rotation as (x, y, z, w) and scale."""
    location, rotation, scale = obj.matrix_world.decompose()
    w, x, y, z = rotation
    return np.array(location), np.array([x, y, z, w]), np.array(scale)


def _poses(scene, objs):
    """{name: [(position, rotation), ...]} of objs on every frame of the
    scene, and the scale of each on the first."""
    frame = scene.frame_current
    poses = {o.name: [] for o in objs}
    scales = {}
    try:
        for f in range(scene.frame_start, scene.frame_end + 1):
            scene.frame_set(f)
            for o in objs:
                location, rotation, scale = _pose(o)
                poses[o.name].append(np.concatenate([location, rotation]))
                scales.setdefault(o.name, scale)
    finally:
        scene.frame_set(frame)
    return {k: np.array(v) for k, v in poses.items()}, scales


def _triangles(obj, scale):
    """obj's evaluated mesh as (vertices scaled but not moved, triangles)."""
    graph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        verts = np.array([v.co for v in mesh.vertices], np.float32).reshape(-1, 3) * scale
        tris = np.array([t.vertices[:] for t in mesh.loop_triangles], np.int32).ravel()
    finally:
        evaluated.to_mesh_clear()
    return verts.astype(np.float32), tris


def _colliders(filled):
    return [
        o
        for o in tagged(PROXY) + tagged(HOLDOUT) + tagged(DROPPED)
        if o.type == "MESH" and o != filled
    ]


def _speed(poses, frame_dt):
    """The fastest a collider moves, in units per second."""
    fastest = 0.0
    for track in poses.values():
        if len(track) > 1:
            steps = np.linalg.norm(np.diff(track[:, :3], axis=0), axis=1)
            fastest = max(fastest, float(steps.max()) / frame_dt)
    return fastest


def _substeps(grains, poses, frame_dt, voxel):
    """Substeps per frame so that no grain and no collider moves a voxel in
    one: at 2 per 1/24 s frame grains crossed 3 voxels a step and fell
    through the floor."""
    fall = math.sqrt(2 * GRAVITY * max(float(grains[:, 2].max()), voxel))
    speed = max(fall, _speed(poses, frame_dt))
    return max(1, math.ceil(speed * frame_dt / voxel))


def _blend(a, b, t):
    """The pose t of the way from a to b, rotations normalised after the
    blend."""
    pose = a + (b - a) * t
    if np.dot(a[3:], b[3:]) < 0:
        pose[3:] = a[3:] + (-b[3:] - a[3:]) * t
    pose[3:] /= np.linalg.norm(pose[3:])
    return pose


def _sunk(points, voxel):
    """points with the mesh's bottom moved two voxels under the surface when
    it rests within a voxel of it. A grain pushed into a collider leaves by
    the nearest face; when that is a bottom face on the surface, it leaves
    under the floor and stays there. Under the surface is solid ground, so
    the deeper bottom changes no contact."""
    bottom = float(points[:, 2].min())
    if bottom >= voxel:
        return points
    out = points.copy()
    low = out[:, 2] < bottom + voxel / 4
    out[low, 2] = np.minimum(out[low, 2], -2 * voxel)
    return out


class _Simulation:
    def __init__(self, warp, newton, grains, spacing, voxel, friction, colliders, poses, scales):
        from newton.solvers import SolverImplicitMPM

        builder = newton.ModelBuilder(up_axis=newton.Axis.Z, gravity=(0.0, 0.0, -GRAVITY))
        SolverImplicitMPM.register_custom_attributes(builder)
        builder.add_ground_plane(cfg=newton.ModelBuilder.ShapeConfig(mu=COLLIDER_FRICTION))
        mass = spacing**3 * DENSITY
        builder.add_particles(
            pos=[tuple(map(float, p)) for p in grains],
            vel=[(0.0, 0.0, 0.0)] * len(grains),
            mass=[mass] * len(grains),
            radius=[spacing / 2] * len(grains),
        )
        shape = newton.ModelBuilder.ShapeConfig(density=0.0, mu=COLLIDER_FRICTION)
        self.moving = []
        for obj in colliders:
            track = poses[obj.name]
            verts, tris = _triangles(obj, scales[obj.name])
            if np.ptp(track, axis=0).max() == 0:
                p, q = track[0][:3], track[0][3:]
                world = _sunk(_rotate(verts, q) + p, voxel)
                builder.add_shape_mesh(
                    body=-1, mesh=newton.Mesh(world.astype(np.float32), tris), cfg=shape
                )
                continue
            body = builder.add_body(is_kinematic=True, label=obj.name)
            builder.add_shape_mesh(body=body, mesh=newton.Mesh(verts, tris), cfg=shape)
            self.moving.append((body, track))
        self.model = builder.finalize(device="cpu")
        mpm = self.model.mpm
        mpm.friction.fill_(friction)
        mpm.young_modulus.fill_(YOUNG_MODULUS)
        config = SolverImplicitMPM.Config()
        config.voxel_size = voxel
        # Moving colliders take their velocity from the last pose, as
        # Blender gives poses, not velocities.
        config.collider_velocity_mode = "backward"
        self.state = self.model.state()
        self._place(0, 0.0)
        self.solver = SolverImplicitMPM(self.model, config)
        self.solver.reset(self.state)

    def _place(self, frame, t):
        if not self.moving:
            return
        body_q = self.state.body_q.numpy()
        for body, track in self.moving:
            last = len(track) - 1
            a, b = track[min(frame, last)], track[min(frame + 1, last)]
            body_q[body] = _blend(a, b, t)
        self.state.body_q.assign(body_q)

    def frame(self, index, substeps, dt):
        """Advance from frame index to the next."""
        for k in range(substeps):
            self._place(index, (k + 1) / substeps)
            self.solver.step(self.state, self.state, None, None, dt)
            self.solver.project_outside(self.state, self.state, dt)

    def grains(self):
        return self.state.particle_q.numpy()

    def speeds(self):
        return np.linalg.norm(self.state.particle_qd.numpy(), axis=1)


def _rotate(points, q):
    """points turned by the quaternion q, (x, y, z, w)."""
    x, y, z, w = q
    r = np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )
    return points @ r.T


def _cache(scene):
    stem = Path(bpy.data.filepath).stem or "clip"
    return f"//{stem}-sand/"


def write_ply(path, points):
    """points as a binary PLY of vertices with float x, y and z."""
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(points)}\n"
        "property float x\nproperty float y\nproperty float z\nend_header\n"
    )
    with open(path, "wb") as f:
        f.write(header.encode("ascii"))
        f.write(np.asarray(points, "<f4").tobytes())


def _material():
    mat = tag(bpy.data.materials.new("Sand"), SAND)
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = SAND_COLOUR
    bsdf.inputs["Roughness"].default_value = 1.0
    return mat


def _points_tree(cache, radius, material):
    """Geometry nodes that read the frame's PLY from cache and make each
    vertex a point of radius in material."""
    tree = tag(bpy.data.node_groups.new("Sand", "GeometryNodeTree"), SAND)
    tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    n, link = tree.nodes, tree.links.new
    n.new("NodeGroupInput")
    out = n.new("NodeGroupOutput")
    clock = n.new("GeometryNodeInputSceneTime")
    path = n.new("FunctionNodeFormatString")
    path.format_items.new("INT", "frame")
    path.inputs["Format"].default_value = cache + FRAME_FILE
    read = n.new("GeometryNodeImportPLY")
    points = n.new("GeometryNodeMeshToPoints")
    points.inputs["Radius"].default_value = radius
    shade = n.new("GeometryNodeSetMaterial")
    shade.inputs["Material"].default_value = material
    link(clock.outputs["Frame"], path.inputs["frame"])
    link(path.outputs[0], read.inputs["Path"])
    link(read.outputs[0], points.inputs["Mesh"])
    link(points.outputs["Points"], shade.inputs["Geometry"])
    link(shade.outputs["Geometry"], out.inputs[0])
    return tree


def _sand_object(scene, cache, radius):
    mesh = tag(bpy.data.meshes.new("Sand"), SAND)
    obj = tag(bpy.data.objects.new("Sand", mesh), SAND)
    scene.collection.objects.link(obj)
    modifier = obj.modifiers.new("Sand", "NODES")
    modifier.node_group = _points_tree(cache, radius, _material())
    return obj


def _bake(scene, sim, substeps, frame_dt, folder):
    """Write the grains of every frame of the scene to folder."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("grains_*.ply"):
        old.unlink()
    dt = frame_dt / substeps
    first, last = scene.frame_start, scene.frame_end
    for index, frame in enumerate(range(first, last + 1)):
        write_ply(folder / FRAME_FILE.format(frame=frame), sim.grains())
        if frame < last:
            sim.frame(index, substeps, dt)


def add_sand(
    scene,
    clip,
    at=None,
    source=None,
    radius=DEFAULTS["radius"],
    height=DEFAULTS["height"],
    above=DEFAULTS["above"],
    voxel=DEFAULTS["voxel"],
    friction=DEFAULTS["friction"],
):
    """Replace the sand with a new pour, bake it and set the scene up to
    render it over the footage.

    The grains fill a column radius across and height tall, above over the
    point where at, (frame, pixel from the bottom left), meets the surface,
    or the closed mesh named source, which then hides from the render. The
    solver's cells are voxel across, with PER_AXIS grains along each.

    Refuses with ValueError, before it changes anything, without a surface,
    with both or neither of at and source, with settings out of range, or
    without warp and newton.
    """
    reason = sand_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    if (at is None) == (source is None):
        raise ValueError("give a point on the surface or an object to fill with sand")
    _check(radius, height, above, voxel, friction)
    if source:
        obj = bpy.data.objects.get(source)
        if obj is None:
            raise ValueError(f"the file has no object named {source}")
        if obj.type != "MESH":
            raise ValueError(f"{source} is not a mesh, so it cannot hold sand")
    if at:
        cast_on_surface(scene, clip, at[0], [at[1]])
    warp, newton = _newton()
    spacing = voxel / PER_AXIS
    grains, filled = _source(scene, clip, at, source, radius, height, above, spacing)
    if not len(grains):
        raise ValueError("no grain fits: make the source larger or the voxel smaller")
    if len(grains) > MAX_GRAINS:
        raise ValueError(
            f"{len(grains)} grains is more than {MAX_GRAINS}: make the source smaller "
            "or the voxel larger"
        )
    clear_sand(scene)
    colliders = _colliders(filled)
    poses, scales = _poses(scene, colliders)
    frame_dt = scene.render.fps_base / scene.render.fps
    substeps = _substeps(grains, poses, frame_dt, voxel)
    started = time.monotonic()
    sim = _Simulation(warp, newton, grains, spacing, voxel, friction, colliders, poses, scales)
    cache = _cache(scene)
    _bake(scene, sim, substeps, frame_dt, Path(bpy.path.abspath(cache)))
    seconds = time.monotonic() - started
    if filled is not None:
        filled.hide_render = True
        filled[SAND_SOURCE] = True
    _sand_object(scene, cache, spacing / 2)
    setup_render(scene, clip)
    final = sim.grains()
    resting = int((sim.speeds() < AT_REST).sum())
    under = int((final[:, 2] < -voxel).sum())
    warnings = [] if units(scene) == METRES else [NOT_PHYSICAL]
    if under:
        warnings.append(f"{under} grains fell through the surface: make the voxel smaller")
    report = {
        "units": units(scene),
        "warning": "; ".join(warnings) or None,
        "source": {"name": filled.name if filled else "clicked", "clicked": filled is None},
        "grains": len(grains),
        # Blender's float properties are single precision: 0.04 reads as
        # 0.03999999910593033.
        "voxel": round(voxel, 6),
        "friction": round(friction, 6),
        "substeps": substeps,
        "colliders": [o.name for o in colliders],
        "frames": [scene.frame_start, scene.frame_end],
        "bake_seconds": round(seconds, 1),
        "cache": cache,
        "low": round(float(final[:, 2].min()), 4),
        "top": round(float(final[:, 2].max()), 4),
        "resting": resting,
        "below_surface": under,
    }
    store(scene, SAND_KEY, report)
    return report
