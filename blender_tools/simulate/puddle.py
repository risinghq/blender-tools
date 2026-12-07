"""The puddle a liquid leaves on the set: a sheet of water DEPTH deep with a
rounded edge, pinned where it has spread and growing with the water that has
landed, over a wet stain on the set. Mantaflow's own sheet spreads until it is
thinner than a voxel and breaks up; the puddle stands in for it, and the
domain's mesh keeps only the water above it."""

import itertools
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector

from ..core.scene import HOLDOUT, LIQUID_DOMAIN, PROXY, SURFACE, tag, tagged, world_tree
from ..platecomp.plate_rays import plate_colour

# Water on paper or wood stands about 3 mm, held by surface tension.
DEPTH = 0.003
SEGMENTS = 256
RINGS = 48
# The stain reaches this share of the radius past the water's edge.
FADE = 0.15
# Water fills the set's pores, and less light comes back out of it: each
# channel of the plate under the stain falls to its WET_POWER, so the darker
# channels fall further and the stain darkens and deepens in colour, where a
# grey veil only dims it. WET is how much of that the stain at its wettest
# shows; paper white at 0.8 falls about 16%.
WET = 0.8
WET_POWER = 2.0
# Paper and wood soak unevenly: coarse noise of EDGE_SCALE cells a metre
# moves the stain's edge by up to RAGGED of its fade, and finer noise of
# SOAK_SCALE cells varies its darkness by MOTTLE.
EDGE_SCALE = 30.0
RAGGED = 0.5
SOAK_SCALE = 80.0
MOTTLE = 0.3
# A spill's contact line pins on the surface and spreads in lobes: harmonics
# HARMONICS of the outline get amplitude LOBES * k**-ROLLOFF, each scaled by a
# Rayleigh draw. A few low harmonics then dominate and the outline turns
# lobed, where equal falling waves round it into a rectangle. The draws are
# seeded so a rebake keeps the shape.
HARMONICS = range(2, 17)
LOBES = 0.35
ROLLOFF = 1.2
SHAPE_SEED = 3
# How far over the set the puddle's and stain's meshes sit: off the set's
# faces, under any visible gap.
PUDDLE_LIFT = 0.00005
WET_LIFT = 0.00002
LOOKUP = "Puddle Lookup"
GROUND = "Puddle Ground"
NODES = "Puddle"
CLIP = "Liquid Clip"


def _set():
    return tagged(SURFACE) + tagged(PROXY) + tagged(HOLDOUT)


class Heights:
    """The set's height on a grid over low..high in cells of step: the top
    the first face under each cell centre has, nan where none is."""

    def __init__(self, low, high, step):
        self.tree, _ = world_tree(_set())
        self.top = float(high[2]) + 1.0
        self.origin = np.asarray(low[:2], dtype=float)
        self.step = step
        nx, ny = (np.ceil((np.asarray(high[:2]) - self.origin) / step).astype(int)) + 1
        self.z = np.full((nx, ny), np.nan)
        if self.tree is None:
            return
        for i in range(nx):
            for j in range(ny):
                self.z[i, j] = self.exact(self.origin + np.array((i, j)) * step)

    def exact(self, xy):
        """The height of the first face under the point xy, nan where none is."""
        hit = self.tree.ray_cast(Vector((xy[0], xy[1], self.top)), Vector((0, 0, -1)))[0]
        return np.nan if hit is None else hit.z

    def at(self, xy):
        """The height under each xy, nan off the grid or the set."""
        cells = np.rint((np.atleast_2d(xy) - self.origin) / self.step).astype(int)
        inside = np.all((cells >= 0) & (cells < self.z.shape), axis=1)
        out = np.full(len(cells), np.nan)
        out[inside] = self.z[cells[inside, 0], cells[inside, 1]]
        return out


def _world(points, domain):
    m = np.array(domain.matrix_world)
    return points @ m[:3, :3].T + m[:3, 3]


def _landing(scene, domain, points_of, heights, band):
    """The frame water first lands on the set and the centre of what landed
    then, or None when it never lands."""
    for frame in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(frame)
        points = points_of(domain)
        if points is None:
            continue
        points = _world(points, domain)
        landed = np.abs(points[:, 2] - heights.at(points[:, :2])) < band
        if landed.any():
            return frame, points[landed, :2].mean(axis=0)
    return None


def _outline():
    """The outline's reach on each of SEGMENTS directions, mean 1."""
    rng = np.random.default_rng(SHAPE_SEED)
    angles = 2 * np.pi * np.arange(SEGMENTS) / SEGMENTS
    reach = np.ones(SEGMENTS)
    for k in HARMONICS:
        share = LOBES * k**-ROLLOFF * rng.rayleigh(1.0)
        reach += share * np.sin(k * angles + rng.uniform(0, 2 * np.pi))
    return angles, reach / reach.mean()


def _farthest(volume, reach):
    """The radius on reach's longest direction of volume spread DEPTH deep
    with nothing to cap it."""
    return math.sqrt(volume / DEPTH / (math.pi * np.mean(reach**2))) * float(reach.max())


def _caps(heights, centre, angles, base):
    """How far the puddle reaches on each direction before the set ends or
    steps more than DEPTH, and whether it ends at a drop there."""
    longest = heights.step * max(heights.z.shape)
    steps = np.arange(1, int(longest / heights.step) + 1) * heights.step
    caps = np.empty(len(angles))
    drops = np.zeros(len(angles), dtype=bool)
    for b, a in enumerate(angles):
        ray = centre + np.outer(steps, (math.cos(a), math.sin(a)))
        rise = heights.at(ray) - base
        stop = np.flatnonzero(~(np.abs(rise) <= DEPTH))
        first = stop[0] if len(stop) else len(steps)
        caps[b] = steps[first - 1] if first else 0.0
        drops[b] = len(stop) > 0 and not rise[first] > DEPTH
        if 0 < first < len(steps):
            caps[b] = _edge(heights, centre, a, base, steps[first - 1], steps[first])
    return caps, drops


def _edge(heights, centre, angle, base, inside, outside):
    """Where the set ends or steps between inside and outside along angle,
    to a sixty-fourth of the grid's step, so a straight edge caps the puddle
    straight and not in the grid's stairs."""
    direction = np.array((math.cos(angle), math.sin(angle)))
    for _ in range(6):
        mid = (inside + outside) / 2
        if abs(heights.exact(centre + mid * direction) - base) <= DEPTH:
            inside = mid
        else:
            outside = mid
    return inside


def _radii(area, reach, caps):
    """Each direction's radius for a puddle of area with the outline reach,
    held inside caps."""
    if area <= 0:
        return np.zeros_like(reach)
    wedge = np.pi / len(reach)

    def covered(scale):
        return float(np.sum(np.minimum(caps, scale * reach) ** 2) * wedge)

    low, high = 0.0, float(np.max(caps / reach))
    if covered(high) <= area:
        return np.minimum(caps, high * reach)
    for _ in range(40):
        mid = (low + high) / 2
        low, high = (mid, high) if covered(mid) < area else (low, mid)
    return np.minimum(caps, high * reach)


def _plane(heights, centre, angles, radii, base):
    """The gradient of the plane through base at centre that fits the set
    under the puddle."""
    xy = centre + np.column_stack([np.cos(angles), np.sin(angles)]) * radii[:, None] * 0.9
    z = heights.at(xy)
    ok = ~np.isnan(z)
    if ok.sum() < 3:
        return np.zeros(2)
    gradient, *_ = np.linalg.lstsq(xy[ok] - centre, z[ok] - base, rcond=None)
    return gradient


def _lookup(radii):
    """A hidden point cloud of each frame's radii, frame-major, which the
    puddle's nodes sample."""
    mesh = tag(bpy.data.meshes.new(LOOKUP), LIQUID_DOMAIN)
    mesh.vertices.add(radii.size)
    attribute = mesh.attributes.new("radius", "FLOAT", "POINT")
    attribute.data.foreach_set("value", radii.ravel().astype(np.float32))
    obj = tag(bpy.data.objects.new(LOOKUP, mesh), LIQUID_DOMAIN)
    return obj


def _ground(heights):
    """A mesh of the height grid, in the world, that the domain's clip casts
    on."""
    nx, ny = heights.z.shape
    verts, faces = [], []
    index = -np.ones((nx, ny), dtype=int)
    for i in range(nx):
        for j in range(ny):
            if not np.isnan(heights.z[i, j]):
                x, y = heights.origin + np.array((i, j)) * heights.step
                index[i, j] = len(verts)
                verts.append((x, y, heights.z[i, j]))
    for i in range(nx - 1):
        for j in range(ny - 1):
            quad = (index[i, j], index[i + 1, j], index[i + 1, j + 1], index[i, j + 1])
            if min(quad) >= 0:
                faces.append(quad)
    mesh = tag(bpy.data.meshes.new(GROUND), LIQUID_DOMAIN)
    mesh.from_pydata(verts, [], faces)
    return tag(bpy.data.objects.new(GROUND, mesh), LIQUID_DOMAIN)


def _disc(name, rows, wet=None):
    """A disc of SEGMENTS spokes: a centre and a ring at each reach in rows,
    with each vertex's direction scaled by its reach, its spoke in "bin", its
    reach in "reach", and, given wet, its stain in "wet"."""
    bm = bmesh.new()
    spoke = bm.verts.layers.int.new("bin")
    reach = bm.verts.layers.float.new("reach")
    stain = bm.verts.layers.float.new("wet") if wet else None
    centre = bm.verts.new((0, 0, 0))
    if stain:
        centre[stain] = wet[0]
    ring = []
    for r, row in enumerate(rows):
        ring.append([])
        for b in range(SEGMENTS):
            a = 2 * math.pi * b / SEGMENTS
            v = bm.verts.new((row * math.cos(a), row * math.sin(a), 0))
            v[spoke], v[reach] = b, row
            if stain:
                v[stain] = wet[r + 1]
            ring[-1].append(v)
    for b in range(SEGMENTS):
        bm.faces.new((centre, ring[0][b], ring[0][(b + 1) % SEGMENTS]))
    for inner, outer in itertools.pairwise(ring):
        for b in range(SEGMENTS):
            n = (b + 1) % SEGMENTS
            bm.faces.new((inner[b], outer[b], outer[n], inner[n]))
    mesh = tag(bpy.data.meshes.new(name), LIQUID_DOMAIN)
    bm.to_mesh(mesh)
    bm.free()
    mesh.shade_smooth()
    return mesh


def _wet_material(clip):
    """The plate darkened as wet, shown over it as much as the stain is wet."""
    mat = tag(bpy.data.materials.new("Wet Set"), LIQUID_DOMAIN)
    tree = mat.node_tree
    nodes, links = tree.nodes, tree.links
    nodes.remove(nodes["Principled BSDF"])
    wet = nodes.new("ShaderNodeVectorMath")
    wet.operation = "POWER"
    links.new(plate_colour(tree, clip), wet.inputs[0])
    wet.inputs[1].default_value = (WET_POWER,) * 3
    # The plate is the colour the camera recorded, so it is emitted as is.
    emission = nodes.new("ShaderNodeEmission")
    links.new(wet.outputs[0], emission.inputs["Color"])
    shown = nodes.new("ShaderNodeMixShader")
    links.new(nodes.new("ShaderNodeBsdfTransparent").outputs[0], shown.inputs[1])
    links.new(emission.outputs[0], shown.inputs[2])
    links.new(shown.outputs[0], nodes["Material Output"].inputs["Surface"])
    stain = nodes.new("ShaderNodeAttribute")
    stain.attribute_name = "wet"
    # The puddle's nodes place the stain in world space, so its object
    # coordinates are the set's and the noise stays put as it grows.
    coords = nodes.new("ShaderNodeTexCoord").outputs["Object"]
    rag, soak = _noise(tree, coords, EDGE_SCALE), _noise(tree, coords, SOAK_SCALE)
    shifted = _math(tree, "MULTIPLY_ADD", rag, 2 * RAGGED, -RAGGED)
    edge = _math(tree, "ADD", stain.outputs["Fac"], shifted)
    reach = nodes.new("ShaderNodeMapRange")
    reach.interpolation_type = "SMOOTHSTEP"
    reach.inputs["From Min"].default_value = 0.35
    reach.inputs["From Max"].default_value = 0.75
    links.new(edge, reach.inputs["Value"])
    depth = _math(tree, "MULTIPLY_ADD", soak, 2 * MOTTLE * WET, (1 - MOTTLE) * WET)
    links.new(_math(tree, "MULTIPLY", reach.outputs["Result"], depth), shown.inputs[0])
    return mat


def _noise(tree, coords, scale):
    noise = tree.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = scale
    noise.inputs["Detail"].default_value = 2.0
    tree.links.new(coords, noise.inputs["Vector"])
    return noise.outputs["Fac"]


def _socket(tree, name, kind, out=False):
    return tree.interface.new_socket(
        name, in_out="OUTPUT" if out else "INPUT", socket_type=f"NodeSocket{kind}"
    )


def _math(tree, operation, *values, vector=False):
    node = tree.nodes.new("ShaderNodeVectorMath" if vector else "ShaderNodeMath")
    node.operation = operation
    for socket, value in zip(node.inputs, values, strict=False):
        if isinstance(value, bpy.types.NodeSocket):
            tree.links.new(value, socket)
        else:
            socket.default_value = value
    return node.outputs[0]


def _puddle_nodes():
    """Nodes that place a disc made by _disc: each spoke reaches the radius
    the lookup holds for it on the current frame, from the centre, over a
    plane of the gradient, raised to a rounded edge by the meniscus."""
    tree = tag(bpy.data.node_groups.new(NODES, "GeometryNodeTree"), LIQUID_DOMAIN)
    _socket(tree, "Geometry", "Geometry")
    for name, kind in (
        ("Lookup", "Object"),
        ("Centre", "Vector"),
        ("Gradient", "Vector"),
        ("Start", "Int"),
        ("Frames", "Int"),
        ("Meniscus", "Float"),
    ):
        _socket(tree, name, kind)
    _socket(tree, "Geometry", "Geometry", out=True)
    n, link = tree.nodes, tree.links.new
    given, out = n.new("NodeGroupInput"), n.new("NodeGroupOutput")
    time = n.new("GeometryNodeInputSceneTime")
    lookup = n.new("GeometryNodeObjectInfo")
    link(given.outputs["Lookup"], lookup.inputs["Object"])
    spoke = n.new("GeometryNodeInputNamedAttribute")
    spoke.data_type = "INT"
    spoke.inputs["Name"].default_value = "bin"
    reach = n.new("GeometryNodeInputNamedAttribute")
    reach.data_type = "FLOAT"
    reach.inputs["Name"].default_value = "reach"
    radius = n.new("GeometryNodeInputNamedAttribute")
    radius.data_type = "FLOAT"
    radius.inputs["Name"].default_value = "radius"

    frame = _math(tree, "SUBTRACT", time.outputs["Frame"], given.outputs["Start"])
    last = _math(tree, "SUBTRACT", given.outputs["Frames"], 1.0)
    frame = _math(tree, "MINIMUM", _math(tree, "MAXIMUM", frame, 0.0), last)
    row = _math(tree, "MULTIPLY", _math(tree, "FLOOR", frame), float(SEGMENTS))
    index = _math(tree, "ADD", row, spoke.outputs["Attribute"])
    sample = n.new("GeometryNodeSampleIndex")
    sample.data_type = "FLOAT"
    sample.domain = "POINT"
    link(lookup.outputs["Geometry"], sample.inputs["Geometry"])
    link(radius.outputs["Attribute"], sample.inputs["Value"])
    link(index, sample.inputs["Index"])
    r = sample.outputs["Value"]

    position = n.new("GeometryNodeInputPosition").outputs[0]
    # Position holds the spoke's direction times its reach.
    flat = _math(tree, "SCALE", position, vector=True)
    link(r, flat.node.inputs["Scale"])
    inside = _math(tree, "SUBTRACT", 1.0, reach.outputs["Attribute"])
    edge = _math(tree, "DIVIDE", _math(tree, "MULTIPLY", inside, r), DEPTH)
    edge = _math(tree, "MINIMUM", _math(tree, "MAXIMUM", edge, 0.0), 1.0)
    # A circular edge profile, DEPTH high, as surface tension holds it.
    height = _math(tree, "SQRT", _math(tree, "MULTIPLY", edge, _math(tree, "SUBTRACT", 2.0, edge)))
    height = _math(
        tree, "MULTIPLY", _math(tree, "MULTIPLY", height, DEPTH), given.outputs["Meniscus"]
    )
    tilt = _math(tree, "DOT_PRODUCT", flat, given.outputs["Gradient"], vector=True)
    tilt = tilt.node.outputs["Value"]
    rise = n.new("ShaderNodeCombineXYZ")
    link(_math(tree, "ADD", tilt, height), rise.inputs["Z"])
    placed = _math(
        tree,
        "ADD",
        _math(tree, "ADD", flat, given.outputs["Centre"], vector=True),
        rise.outputs[0],
        vector=True,
    )
    move = n.new("GeometryNodeSetPosition")
    link(given.outputs["Geometry"], move.inputs["Geometry"])
    link(placed, move.inputs["Position"])
    link(move.outputs[0], out.inputs[0])
    return tree


def _clip_nodes(band, keep_off_set):
    """Nodes that drop the domain's mesh within band of the set's ground,
    where the puddle stands in for it, and, unless keep_off_set, the water
    off the set or under it too."""
    tree = tag(bpy.data.node_groups.new(CLIP, "GeometryNodeTree"), LIQUID_DOMAIN)
    _socket(tree, "Geometry", "Geometry")
    _socket(tree, "Ground", "Object")
    _socket(tree, "Location", "Vector")
    _socket(tree, "Scale", "Vector")
    _socket(tree, "Geometry", "Geometry", out=True)
    n, link = tree.nodes, tree.links.new
    given, out = n.new("NodeGroupInput"), n.new("NodeGroupOutput")
    ground = n.new("GeometryNodeObjectInfo")
    link(given.outputs["Ground"], ground.inputs["Object"])
    position = n.new("GeometryNodeInputPosition").outputs[0]
    # The domain has no rotation, so its matrix is a scale and a move.
    world = _math(tree, "MULTIPLY", position, given.outputs["Scale"], vector=True)
    world = _math(tree, "ADD", world, given.outputs["Location"], vector=True)
    start = _math(tree, "ADD", world, (0.0, 0.0, band), vector=True)
    cast = n.new("GeometryNodeRaycast")
    link(ground.outputs["Geometry"], cast.inputs["Target Geometry"])
    link(start, cast.inputs["Source Position"])
    cast.inputs["Ray Direction"].default_value = (0, 0, -1)
    cast.inputs["Ray Length"].default_value = 2 * band
    drop = cast.outputs["Is Hit"]
    if not keep_off_set:
        over = _above(tree, ground.outputs["Geometry"], world)
        drop = _math(tree, "MAXIMUM", drop, _math(tree, "SUBTRACT", 1.0, over))
    delete = n.new("GeometryNodeDeleteGeometry")
    delete.domain = "POINT"
    link(given.outputs["Geometry"], delete.inputs["Geometry"])
    link(drop, delete.inputs["Selection"])
    link(delete.outputs[0], out.inputs[0])
    return tree, ground


def _above(tree, ground, world):
    """1 where the point is over the ground, 0 where it is off or under it."""
    n, link = tree.nodes, tree.links.new
    cast = n.new("GeometryNodeRaycast")
    link(ground, cast.inputs["Target Geometry"])
    link(world, cast.inputs["Source Position"])
    cast.inputs["Ray Direction"].default_value = (0, 0, -1)
    cast.inputs["Ray Length"].default_value = 100.0
    return cast.outputs["Is Hit"]


def _modifier(obj, tree, **inputs):
    mod = obj.modifiers.new(tree.name, "NODES")
    mod.node_group = tree
    for item in tree.interface.items_tree:
        if item.in_out == "INPUT" and item.name in inputs:
            getattr(mod.properties.inputs, item.identifier).value = inputs[item.name]
    return mod


def add_puddle(scene, clip, domain, points_of, water, volume, seconds, low, high, voxel):
    """Lay the puddle that volume of water from the liquid in domain makes
    as it lands over seconds on clip's set, low..high the domain's corners,
    and clip the
    domain's mesh to the water above it. points_of(domain) gives its mesh's
    points on the current frame. The puddle and stain go under the domain's
    tag. Returns its report, or None when no water lands on the set."""
    band = DEPTH + 2 * voxel
    angles, reach = _outline()
    # The puddle is a mesh of its own, so it spreads past the domain's walls,
    # as far as its water reaches with no cap.
    pad = np.array((1, 1, 0)) * _farthest(volume, reach)
    heights = Heights(low - pad, high + pad, voxel / 2)
    current = scene.frame_current
    try:
        landing = _landing(scene, domain, points_of, heights, band)
    finally:
        scene.frame_set(current)
    if landing is None:
        return None
    landed, centre = landing
    base = float(heights.at(centre)[0])
    if np.isnan(base):
        return None
    caps, drops = _caps(heights, centre, angles, base)
    frames = np.arange(scene.frame_start, scene.frame_end + 1)
    landing_frames = max(1.0, seconds * scene.render.fps / scene.render.fps_base)
    share = np.clip((frames - landed + 1) / landing_frames, 0.0, 1.0)
    radii = np.stack([_radii(volume * s / DEPTH, reach, caps) for s in share])
    final = radii[-1]
    gradient = _plane(heights, centre, angles, final, base)
    # A contact line pins at a sharp edge: water there bulges past its contact
    # angle before it runs over (Gibbs's criterion). So the puddle spills only
    # when the set inside its caps cannot hold the water; the sheet Mantaflow
    # runs over an edge without surface tension is dropped.
    capacity = float(np.sum(caps**2) * np.pi / SEGMENTS) * DEPTH
    spills = bool(np.any(drops) and volume > capacity)

    lookup = _lookup(radii)
    ground = _ground(heights)
    for obj in (lookup, ground):
        scene.collection.objects.link(obj)
        obj.hide_render = True
        obj.hide_viewport = True
    nodes = _puddle_nodes()
    shared = {
        "Lookup": lookup,
        "Centre": (*centre, base),
        "Gradient": (*gradient, 0.0),
        "Start": scene.frame_start,
        "Frames": len(frames),
    }
    rings = [1 - (1 - i / RINGS) ** 3 for i in range(1, RINGS + 1)]
    stain_rows = (0.5, 0.97, 1 + FADE / 3, 1 + 2 * FADE / 3, 1 + FADE)
    for name, mesh, material, meniscus, lift in (
        ("Puddle", _disc("Puddle", rings), water, 1.0, PUDDLE_LIFT),
        (
            "Wet",
            _disc("Wet", stain_rows, wet=(1, 1, 1, 0.5, 0.15, 0)),
            _wet_material(clip),
            0.0,
            WET_LIFT,
        ),
    ):
        obj = tag(bpy.data.objects.new(name, mesh), LIQUID_DOMAIN)
        scene.collection.objects.link(obj)
        mesh.materials.append(material)
        obj.visible_shadow = False
        obj.location.z = lift
        _modifier(obj, nodes, Meniscus=meniscus, **shared)

    clip, _ = _clip_nodes(band, spills)
    _modifier(
        domain,
        clip,
        Ground=ground,
        Location=tuple(domain.matrix_world.translation),
        Scale=tuple(domain.matrix_world.to_scale()),
    )
    area = float(np.sum(final**2) * np.pi / SEGMENTS)
    return {
        "frame": landed,
        "radius": round(math.sqrt(area / np.pi), 4),
        "area": round(area, 5),
        "spills": spills,
    }
