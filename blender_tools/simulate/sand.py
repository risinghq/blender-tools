"""Sand over the footage: grains poured from a point on the set or
filling an object, simulated with Newton's implicit MPM solver on the surface
and around the proxies, holdouts and dropped bodies, cached as one PLY per
frame, and drawn as points that render over the plate.

Newton simulates in the scene's units with gravity at 9.81, so grains fall
as real ones do once the scale is set.
"""

import math
import time
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

from ..core import contract, wheels
from ..core.scene import (
    DROPPED,
    HOLDOUT,
    METRES,
    PROXY,
    SAND,
    SAND_KEY,
    SAND_SOURCE,
    set_point,
    store,
    tag,
    tagged,
    units,
)
from ..platecomp.render import setup_render
from .drop import NOT_PHYSICAL, drop_refusal
from .presets import SAND_DEFAULTS as DEFAULTS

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
# The solver's grains render as one surface: a sphere of SURFACE_RADIUS
# spacings around each, joined on a grid of SURFACE_VOXEL spacings and
# smoothed by a mean SMOOTH_WIDTH voxels wide SMOOTH_PASSES times. Two
# passes keep the slump ridges, ragged toe and peak a poured pile shows; ten
# blurred it about 5 mm and it read as paste.
SURFACE_RADIUS = 1.5
SURFACE_VOXEL = 0.5
SMOOTH_WIDTH = 3
SMOOTH_PASSES = 2
# The surface also wraps a copy of the grains this many spacings lower. A
# surface around the grains alone curls under its bottom edge, and the pile
# sits on a rounded lip; the copy carries its flanks into the set.
SUNK = 2
# A grain falling faster than this, in units per second, and more than
# FALLING_GAP spacings from any slower grain, is in the stream. The stream
# draws as loose grains: wrapped in the surface it is a smooth rope.
FALLING = 0.6
FALLING_GAP = 3
# Each stream grain draws as STREAM_GRAINS points of radius GRAIN / 2
# scattered up to STREAM_SPREAD spacings from it, so the nozzle's layers do
# not show as rings.
STREAM_GRAINS = 30
STREAM_SPREAD = 2.5
# A fine sand grain is about this across, in metres. The material draws
# grains of this size on the surface with a colour and a bump each.
GRAIN = 0.0004
GRAIN_BUMP = 1.0
# Quartz and feldspar tans, with a few pale and a few dark grains. A grain
# whose random value is at or past a position, and before the next, takes its
# colour. Darker or paler outliers read as cork, not sand.
TINTS = (
    (0.0, (0.62, 0.45, 0.25, 1.0)),
    (0.35, (0.72, 0.54, 0.31, 1.0)),
    (0.7, (0.55, 0.37, 0.20, 1.0)),
    (0.9, (0.80, 0.66, 0.45, 1.0)),
    (0.97, (0.36, 0.26, 0.16, 1.0)),
)
# Sand's tint drifts by up to MOTTLE either way over patches about
# 1 / MOTTLE_SCALE across: a surface of one even tint reads as a print.
MOTTLE = 0.12
MOTTLE_SCALE = 25.0
FRAME_FILE = "grains_{frame:04}.ply"
MISSING = (
    "Sand needs the warp-lang and newton wheels: install the Sand over Footage "
    "extension, or run uv sync in the checkout"
)


def sand_refusal(scene, clip):
    """Why Sand cannot run, or None."""
    return drop_refusal(scene, clip)


def _newton():
    """The warp and newton modules."""
    warp, newton = wheels.load(("warp", "newton"), MISSING)
    warp.config.quiet = True
    return warp, newton


def _check(radius, above, speed, seconds, voxel, friction):
    for name, value in (
        ("radius", radius),
        ("speed", speed),
        ("seconds", seconds),
        ("voxel", voxel),
    ):
        if value <= 0:
            raise ValueError(f"the {name} must be above 0")
    if above < 0:
        raise ValueError("the grains start 0 or more above the surface")
    if friction < 0:
        raise ValueError("the friction must be 0 or more")


def clear_sand(scene):
    """Remove the sand's object, mesh, material and node group, show the
    object it filled in the render again, and leave the cache on disk."""
    contract.clear(scene, contract.SAND_STEP)


def _lattice(low, high, spacing, seed=0):
    """Points spacing apart filling the box low to high, each moved by up to
    a quarter of spacing so the grains do not stack in columns."""
    counts = np.maximum(np.ceil((high - low) / spacing).astype(int), 1)
    axes = [low[i] + (np.arange(counts[i]) + 0.5) * spacing for i in range(3)]
    points = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    jitter = np.random.default_rng(seed).uniform(-0.25, 0.25, points.shape) * spacing
    return points + jitter


def _twist(points, centre, spacing, seed=1):
    """points with each layer spacing deep turned about centre's vertical by
    its own random angle. A lattice's columns land on the same spots layer
    after layer and carve the pile into radial ridges."""
    layer = np.floor((points[:, 2] - points[:, 2].min()) / spacing).astype(int)
    angle = np.random.default_rng(seed).uniform(0, 2 * np.pi, layer.max() + 1)[layer]
    cos, sin = np.cos(angle), np.sin(angle)
    x, y = (points[:, :2] - centre[:2]).T
    turned = points.copy()
    turned[:, 0] = centre[0] + cos * x - sin * y
    turned[:, 1] = centre[1] + sin * x + cos * y
    return turned


def _stream(scene, clip, frame, pixel, radius, above, speed, seconds, spacing):
    """(grains, the second each leaves the nozzle) of a pour radius across
    that leaves a nozzle above the point where pixel on frame, origin bottom
    left, meets the set, at speed for seconds. The grains wait in a column
    over the nozzle that sinks at speed, and each leaves when it reaches
    it."""
    centre = set_point(scene, clip, frame, pixel) + [0.0, 0.0, above]
    low = centre - [radius, radius, 0.0]
    high = centre + [radius, radius, speed * seconds]
    points = _twist(_lattice(low, high, spacing), centre, spacing)
    points = points[np.hypot(*(points[:, :2] - centre[:2]).T) <= radius]
    # In release order, so a grain keeps its index in every frame's cache.
    points = points[np.argsort(points[:, 2], kind="stable")]
    return points, np.maximum(points[:, 2] - above, 0.0) / speed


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


def _source(scene, clip, at, source, pour, spacing):
    """(grains, the second each starts to move, the object filled or None).
    pour is (radius, above, speed, seconds)."""
    if source is None:
        frame, pixel = at
        grains, release = _stream(scene, clip, frame, pixel, *pour, spacing)
        return grains, release, None
    obj = bpy.data.objects[source]
    grains = _filled_grains(scene, obj, spacing)
    return grains, np.zeros(len(grains)), obj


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


def _substeps(height, start, poses, frame_dt, voxel):
    """Substeps per frame so that no grain and no collider moves a voxel in
    one: at 2 per 1/24 s frame grains crossed 3 voxels a step and fell
    through the floor. The grains start at most height up, moving down at
    start."""
    fall = math.sqrt(start**2 + 2 * GRAVITY * max(height, voxel))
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
    """The grains and colliders in Newton's implicit MPM. A grain whose
    release is above 0 stays out of the solver until that second, then
    starts where a column sinking at fall since the start has carried it,
    moving down at fall."""

    def __init__(
        self, newton, grains, release, fall, spacing, voxel, friction, colliders, poses, scales
    ):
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
        self.newton, self.column, self.release, self.fall = newton, grains, release, fall
        self.waiting = release > 0
        self._set_active()
        mpm = self.model.mpm
        mpm.friction.fill_(friction)
        mpm.young_modulus.fill_(YOUNG_MODULUS)
        config = SolverImplicitMPM.Config()
        config.voxel_size = voxel
        # Under APIC a pour with friction 0.68 spread flat, at 8 degrees;
        # PIC damps the grains' velocity noise, and it piles at 31.
        config.transfer_scheme = "pic"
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

    def _set_active(self):
        flags = self.model.particle_flags.numpy()
        active = int(self.newton.ParticleFlags.ACTIVE)
        flags[:] = np.where(self.waiting, flags & ~active, flags | active)
        self.model.particle_flags.assign(flags)

    def _release(self, now):
        """Start the waiting grains whose second has come by now."""
        due = self.waiting & (self.release <= now)
        if not due.any():
            return
        q, qd = self.state.particle_q.numpy(), self.state.particle_qd.numpy()
        q[due] = self.column[due] - [0.0, 0.0, self.fall * now]
        qd[due] = [0.0, 0.0, -self.fall]
        self.state.particle_q.assign(q)
        self.state.particle_qd.assign(qd)
        self.waiting &= ~due
        self._set_active()
        # Newton reads the active flags into its own masks here.
        self.solver.notify_model_changed(self.newton.ModelFlags.MODEL_PROPERTIES)

    def frame(self, index, substeps, dt):
        """Advance from frame index to the next."""
        for k in range(substeps):
            self._release((index * substeps + k) * dt)
            self._place(index, (k + 1) / substeps)
            self.solver.step(self.state, self.state, None, None, dt)
            self.solver.project_outside(self.state, self.state, dt)

    def settled(self):
        """Whether no step can move a grain again: all have left the nozzle,
        no collider moves and every grain is at rest."""
        return not (self.waiting.any() or self.moving) and bool((self.speeds() < AT_REST).all())

    def grains(self):
        """The grains that have left the nozzle."""
        return self.state.particle_q.numpy()[~self.waiting]

    def speeds(self):
        return np.linalg.norm(self.state.particle_qd.numpy()[~self.waiting], axis=1)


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
    """A matte surface of GRAIN-sized Voronoi cells, each a colour from
    TINTS and a bump of its own. The cells hold to the object, so the
    grains do not swim as the pile grows."""
    mat = tag(bpy.data.materials.new("Sand"), SAND)
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.9
    coord = nodes.new("ShaderNodeTexCoord")
    cells = nodes.new("ShaderNodeTexVoronoi")
    cells.inputs["Scale"].default_value = 1.0 / GRAIN
    pick = nodes.new("ShaderNodeSeparateColor")
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = GRAIN_BUMP
    bump.inputs["Distance"].default_value = GRAIN / 2
    links.new(coord.outputs["Object"], cells.inputs["Vector"])
    links.new(cells.outputs["Color"], pick.inputs["Color"])
    links.new(cells.outputs["Distance"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    elements = ramp.color_ramp.elements
    for _ in TINTS[2:]:
        elements.new(0.5)
    # Blender keeps the elements sorted by position, so they are set from
    # the last, each below the one set before it.
    for element, (at, colour) in reversed(list(zip(elements, TINTS, strict=True))):
        element.position, element.color = at, colour
    links.new(pick.outputs["Red"], ramp.inputs["Fac"])
    patches = nodes.new("ShaderNodeTexNoise")
    patches.inputs["Scale"].default_value = MOTTLE_SCALE
    patches.inputs["Detail"].default_value = 4.0
    links.new(coord.outputs["Object"], patches.inputs["Vector"])
    # Noise's Fac spends most of its range between 0.3 and 0.7.
    drift = nodes.new("ShaderNodeMapRange")
    for name, value in (
        ("From Min", 0.3),
        ("From Max", 0.7),
        ("To Min", 1.0 - MOTTLE),
        ("To Max", 1.0 + MOTTLE),
    ):
        drift.inputs[name].default_value = value
    links.new(patches.outputs["Fac"], drift.inputs["Value"])
    tint = nodes.new("ShaderNodeMix")
    tint.data_type = "RGBA"
    tint.blend_type = "MULTIPLY"
    tint.inputs["Factor"].default_value = 1.0
    links.new(ramp.outputs["Color"], tint.inputs["A"])
    links.new(drift.outputs["Result"], tint.inputs["B"])
    links.new(tint.outputs["Result"], bsdf.inputs["Base Color"])
    return mat


def _node(n, link, kind, inputs=(), **props):
    """A new node of kind with props set and its inputs, by index or name, fed
    from sockets or set to values."""
    node = n.new(kind)
    for name, value in props.items():
        setattr(node, name, value)
    for key, value in dict(inputs).items():
        socket = node.inputs[key]
        if isinstance(value, bpy.types.NodeSocket):
            link(value, socket)
        else:
            socket.default_value = value
    return node


def _math(n, link, operation, a, b=None):
    inputs = {0: a} if b is None else {0: a, 1: b}
    return _node(n, link, "ShaderNodeMath", inputs, operation=operation).outputs[0]


def _read(n, link, cache, frame):
    """The vertices of cache's PLY for frame, a socket."""
    path = _node(n, link, "FunctionNodeFormatString")
    path.format_items.new("INT", "frame")
    path.inputs["Format"].default_value = cache + FRAME_FILE
    link(frame, path.inputs["frame"])
    return _node(n, link, "GeometryNodeImportPLY", {"Path": path.outputs[0]}).outputs[0]


def _falling(n, link, now, before, fps):
    """A field over the grains of now: whether each falls faster than
    FALLING since before, the frame earlier. A grain new in now has just left
    the nozzle and falls."""
    index = n.new("GeometryNodeInputIndex").outputs[0]
    position = n.new("GeometryNodeInputPosition").outputs[0]
    sample = _node(
        n,
        link,
        "GeometryNodeSampleIndex",
        {"Geometry": before, "Value": position, "Index": index},
        data_type="FLOAT_VECTOR",
        domain="POINT",
    )
    rise = _node(n, link, "ShaderNodeSeparateXYZ", {0: position}).outputs["Z"]
    was = _node(n, link, "ShaderNodeSeparateXYZ", {0: sample.outputs[0]}).outputs["Z"]
    fall = _math(n, link, "MULTIPLY", _math(n, link, "SUBTRACT", was, rise), fps)
    count = _node(n, link, "GeometryNodeAttributeDomainSize", {0: before})
    new = _math(n, link, "GREATER_THAN", index, _math(n, link, "SUBTRACT", count.outputs[0], 0.5))
    return _math(n, link, "MAXIMUM", _math(n, link, "GREATER_THAN", fall, FALLING), new)


def _split(n, link, points, selection):
    node = _node(
        n, link, "GeometryNodeSeparateGeometry", {"Geometry": points, "Selection": selection}
    )
    node.domain = "POINT"
    return node.outputs["Selection"], node.outputs["Inverted"]


def _join(n, link, *geometries):
    join = n.new("GeometryNodeJoinGeometry")
    # The join's one input takes many links, and lists the last linked first.
    for geometry in reversed(geometries):
        link(geometry, join.inputs[0])
    return join.outputs[0]


def _loose(n, link, points, spacing):
    """points, the falling grains, each drawn as STREAM_GRAINS loose grains."""
    copies = _node(
        n, link, "GeometryNodeDuplicateElements", {"Amount": STREAM_GRAINS}, domain="POINT"
    )
    link(points, copies.inputs["Geometry"])
    spread = STREAM_SPREAD * spacing
    scatter = _node(n, link, "FunctionNodeRandomValue", data_type="FLOAT_VECTOR")
    scatter.inputs["Min"].default_value = (-spread,) * 3
    scatter.inputs["Max"].default_value = (spread,) * 3
    moved = _node(
        n,
        link,
        "GeometryNodeSetPosition",
        {"Geometry": copies.outputs[0], "Offset": scatter.outputs["Value"]},
    )
    sized = _node(
        n, link, "GeometryNodeSetPointRadius", {"Points": moved.outputs[0], "Radius": GRAIN / 2}
    )
    return sized.outputs[0]


def _surface(n, link, points, spacing):
    """One smooth mesh around points, solver grains spacing apart, and a
    copy of them SUNK spacings lower: the pile's surface."""
    lower = _node(
        n,
        link,
        "GeometryNodeTransform",
        {"Geometry": points, "Translation": (0.0, 0.0, -SUNK * spacing)},
    )
    points = _join(n, link, points, lower.outputs[0])
    field = n.new("GeometryNodePointsToSDFGrid")
    field.inputs["Radius"].default_value = SURFACE_RADIUS * spacing
    field.inputs["Voxel Size"].default_value = SURFACE_VOXEL * spacing
    mean = n.new("GeometryNodeSDFGridMean")
    mean.inputs["Width"].default_value = SMOOTH_WIDTH
    mean.inputs["Iterations"].default_value = SMOOTH_PASSES
    mesh = n.new("GeometryNodeGridToMesh")
    smooth = n.new("GeometryNodeSetShadeSmooth")
    link(points, field.inputs["Points"])
    link(field.outputs[0], mean.inputs["Grid"])
    link(mean.outputs[0], mesh.inputs["Grid"])
    link(mesh.outputs[0], smooth.inputs["Geometry"])
    return smooth.outputs["Geometry"]


def _points_tree(scene, cache, spacing, material):
    """Geometry nodes that read the frame's PLY from cache, grains of the
    solver spacing apart, and draw them in material: the stream as loose
    grains, the rest wrapped in one surface."""
    tree = tag(bpy.data.node_groups.new("Sand", "GeometryNodeTree"), SAND)
    tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    n, link = tree.nodes, tree.links.new
    n.new("NodeGroupInput")
    out = n.new("NodeGroupOutput")
    frame = n.new("GeometryNodeInputSceneTime").outputs["Frame"]
    earlier = _math(n, link, "MAXIMUM", _math(n, link, "SUBTRACT", frame, 1.0), scene.frame_start)
    now = _read(n, link, cache, frame)
    points = _node(n, link, "GeometryNodeMeshToPoints", {"Mesh": now}).outputs["Points"]
    fps = scene.render.fps / scene.render.fps_base
    falling = _falling(n, link, now, _read(n, link, cache, earlier), fps)
    fast, slow = _split(n, link, points, falling)
    # A falling grain beside a slower one has landed on the pile: the
    # surface wraps it, or the stream digs a pit where it lands.
    near = _node(n, link, "GeometryNodeProximity", {0: slow}, target_element="POINTS")
    landed = _math(n, link, "LESS_THAN", near.outputs["Distance"], FALLING_GAP * spacing)
    landing, stream = _split(n, link, fast, landed)
    pile = _surface(n, link, _join(n, link, slow, landing), spacing)
    geometry = _join(n, link, pile, _loose(n, link, stream, spacing))
    shade = _node(n, link, "GeometryNodeSetMaterial", {"Geometry": geometry, "Material": material})
    link(shade.outputs["Geometry"], out.inputs[0])
    return tree


def _sand_object(scene, cache, spacing):
    mesh = tag(bpy.data.meshes.new("Sand"), SAND)
    obj = tag(bpy.data.objects.new("Sand", mesh), SAND)
    scene.collection.objects.link(obj)
    modifier = obj.modifiers.new("Sand", "NODES")
    modifier.node_group = _points_tree(scene, cache, spacing, _material())
    return obj


def _bake(scene, sim, substeps, frame_dt, folder):
    """Write the grains of every frame of the scene to folder. Once the sand
    has settled, the frames left repeat its pose without stepping."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("grains_*.ply"):
        old.unlink()
    dt = frame_dt / substeps
    first, last = scene.frame_start, scene.frame_end
    settled = False
    for index, frame in enumerate(range(first, last + 1)):
        write_ply(folder / FRAME_FILE.format(frame=frame), sim.grains())
        if frame < last and not settled:
            sim.frame(index, substeps, dt)
            settled = sim.settled()


def add_sand(
    scene,
    clip,
    at=None,
    source=None,
    radius=DEFAULTS["radius"],
    above=DEFAULTS["above"],
    speed=DEFAULTS["speed"],
    seconds=DEFAULTS["seconds"],
    voxel=DEFAULTS["voxel"],
    friction=DEFAULTS["friction"],
):
    """Replace the sand with a new pour, bake it and set the scene up to
    render it over the footage.

    The grains pour from a nozzle radius across, above over the point where
    at, (frame, pixel from the bottom left), meets the surface, leaving it
    downwards at speed for seconds; or they fill the closed mesh named
    source, which then hides from the render. The solver's cells are voxel
    across, with PER_AXIS grains along each.

    Refuses with ValueError, before it changes anything, without a surface,
    with both or neither of at and source, with settings out of range, or
    without warp and newton.
    """
    reason = sand_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    if (at is None) == (source is None):
        raise ValueError("give a point on the surface or an object to fill with sand")
    _check(radius, above, speed, seconds, voxel, friction)
    if source:
        obj = bpy.data.objects.get(source)
        if obj is None:
            raise ValueError(f"the file has no object named {source}")
        if obj.type != "MESH":
            raise ValueError(f"{source} is not a mesh, so it cannot hold sand")
    if at:
        set_point(scene, clip, at[0], at[1])
    _, newton = _newton()
    spacing = voxel / PER_AXIS
    pour = (radius, above, speed, seconds)
    grains, release, filled = _source(scene, clip, at, source, pour, spacing)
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
    fall = 0.0 if filled else speed
    height = float(grains[:, 2].max()) if filled else above
    substeps = _substeps(height, fall, poses, frame_dt, voxel)
    started = time.monotonic()
    sim = _Simulation(
        newton, grains, release, fall, spacing, voxel, friction, colliders, poses, scales
    )
    cache = _cache(scene)
    _bake(scene, sim, substeps, frame_dt, Path(bpy.path.abspath(cache)))
    baked = time.monotonic() - started
    if filled is not None:
        filled.hide_render = True
        filled[SAND_SOURCE] = True
    _sand_object(scene, cache, spacing)
    setup_render(scene, clip)
    final = sim.grains()
    resting = int((sim.speeds() < AT_REST).sum())
    under = int((final[:, 2] < -voxel).sum())
    warnings = [] if units(scene) == METRES else [NOT_PHYSICAL]
    if under:
        warnings.append(f"{under} grains fell through the surface: make the voxel smaller")
    if len(final) < len(grains):
        warnings.append(
            f"{len(grains) - len(final)} grains had not left the nozzle by the last frame: "
            "pour for fewer seconds"
        )
    report = {
        "units": units(scene),
        "warning": "; ".join(warnings) or None,
        "source": {"name": filled.name if filled else "clicked", "clicked": filled is None},
        "grains": len(grains),
        "poured": len(final),
        # Blender's float properties are single precision: 0.04 reads as
        # 0.03999999910593033.
        "voxel": round(voxel, 6),
        "friction": round(friction, 6),
        "substeps": substeps,
        "colliders": [o.name for o in colliders],
        "frames": [scene.frame_start, scene.frame_end],
        "bake_seconds": round(baked, 1),
        "cache": cache,
        "low": round(float(final[:, 2].min()), 4),
        "top": round(float(final[:, 2].max()), 4),
        "resting": resting,
        "below_surface": under,
    }
    store(scene, SAND_KEY, report)
    return report
