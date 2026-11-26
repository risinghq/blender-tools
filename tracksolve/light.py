"""The key light and the world that light CG as the room lit the footage.

The light has two modes. In shadows mode, shadow pairs, a point on a real
object and its shadow on the surface, fit a sun, a point or an area light,
and a penumbra's two edges set its size. In soft mode, for a room under
soft light with no hard shadow, the plate's environment lights the scene
alone, or with a large soft key from where the environment is brightest.
Soft mode is the default when no shadow pair is clicked.

A reference region on a white or grey surface sets the level, so a CG
card of the same albedo renders to the plate's value there: in shadows
mode the key's colour and strength and the world's colour, in soft mode
the strength of the environment's unseen part and of the soft key. The
environment is the plate projected onto the proxy set and the holdouts,
seen from above the surface, with what no frame saw filled in smoothly
from the seen directions, the nearer ones weighing more.

The step stores its clicks and what it fitted in the solve's space, so
apply_light() rebuilds the key light and the world whenever the surface
or the scale changes. Without a fitted light the scene keeps one fixed
sun and a grey world.
"""

import tempfile
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import convex_hull_2d

from blender_tools import panorama
from blender_tools.footage import SCENE_LINEAR, plate_frames, to_srgb, write_panorama
from blender_tools.lens import sample
from blender_tools.lens_maps import clip_lens, read_image
from blender_tools.sheet import changed, write_png

from . import plane, rays, shadows
from .scene import (
    DROPPED,
    HOLDOUT,
    LIGHT,
    LIGHT_KEY,
    PROXY,
    SCALE_KEY,
    SURFACE,
    SURFACE_KEY,
    camera_matrices,
    camera_refusal,
    scale_factor,
    scene_matrix,
    solved_points,
    solver_camera,
    store,
    stored,
    tag,
    tagged,
)

SUN_STRENGTH = 3.0
SUN_ANGLE = 0.02
AMBIENT = (0.55, 0.55, 0.55)
AMBIENT_STRENGTH = 0.6
SNAP_PX = 8.0
ALBEDO = 0.8
AMBIENT_SHARE = 0.3
SAMPLE_FRAMES = 12
CARD_GRID = 16
CARD_INSET = 0.15
CARD_LIFT = 1e-3
CALIBRATION_SAMPLES = 128
PANORAMA = (512, 256)
DOME = 20.0
CENTRE_HEIGHT = 0.1
MAX_SUN_DEG = 60.0
EDGE_PX = 2.0
SUN_DISTANCE = 1.0
NAME = "Key Light"
WORLD = "Room"
BLENDER_TYPES = {"sun": "SUN", "point": "POINT", "area": "AREA"}
MODES = ("soft", "shadows")
SOFT_KEY = 0.0
SOFT_KEY_DEG = 40.0
KEY_ELEVATION_DEG = 10.0
SOFT_FROM = "no shadow pair: the clip shows no hard shadow to fit"
BAKE_FIRST = "Bake the environment first: soft light comes from the plate's environment"
PREVIEW_EDGE = (1.0, 0.0, 1.0)
PREVIEW_KEY = (0.0, 1.0, 0.0)


def _bottom_up(matrix):
    return np.asarray(matrix, float)[:3, :3] / np.linalg.norm(
        np.asarray(matrix, float)[:3, :3], axis=0
    )


def _to_scene(scene, points):
    return plane.transform(scene_matrix(scene), np.asarray(points, float).reshape(-1, 3))


def _to_solve(scene, points):
    inverse = np.linalg.inv(scene_matrix(scene))
    return plane.transform(inverse, np.asarray(points, float).reshape(-1, 3))


def _turn(scene):
    """The rotation from the solve's space to the scene."""
    return _bottom_up(scene_matrix(scene))


def _cameras(scene, clip):
    return camera_matrices(solver_camera(scene, clip), clip)


def sun_rotation(camera_matrices):
    """3x3 rotation of the fixed sun a scene without a fitted light keeps:
    it shines down and away from the cameras, so the shadows fall behind
    the cubes where the camera sees them."""
    forward = np.mean([-np.asarray(m)[:3, 2] for m in camera_matrices], axis=0)
    right = np.mean([np.asarray(m)[:3, 0] for m in camera_matrices], axis=0)
    flat = np.array([forward[0], forward[1], 0.0])
    side = np.array([right[0], right[1], 0.0])
    flat /= max(np.linalg.norm(flat), 1e-9)
    side /= max(np.linalg.norm(side), 1e-9)
    shine = 0.6 * flat + 0.35 * side + np.array([0.0, 0.0, -1.0])
    return _facing(-shine / np.linalg.norm(shine))


def _facing(z):
    """A rotation whose local +Z is z, so a light's -Z shines along -z."""
    z = np.asarray(z, float) / np.linalg.norm(z)
    x = np.cross([0.0, 0.0, 1.0], z)
    if np.linalg.norm(x) < 1e-6:
        x = np.array([1.0, 0.0, 0.0])
    x /= np.linalg.norm(x)
    return np.c_[x, np.cross(z, x), z]


def _tree(objects):
    """A BVH tree of objects' faces in the world, and the object of each
    face."""
    verts, faces, owners = [], [], []
    for obj in objects:
        m = obj.matrix_world
        base = len(verts)
        verts += [tuple(m @ v.co) for v in obj.data.vertices]
        for face in obj.data.polygons:
            faces.append(tuple(base + i for i in face.vertices))
            owners.append(obj.name)
    return (BVHTree.FromPolygons(verts, faces) if faces else None), owners


def _hidden(tree, eye, points):
    """Mask of points something in tree hides from eye."""
    hidden = np.zeros(len(points), bool)
    if tree is None:
        return hidden
    origin = Vector(eye)
    for i, point in enumerate(points):
        way = Vector(point) - origin
        length = way.length
        if length <= 0:
            continue
        hit = tree.ray_cast(origin, way / length, length * (1 - 1e-4))
        hidden[i] = hit[0] is not None
    return hidden


def light_refusal(scene, clip):
    """Why the light cannot be fitted, or None."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if not stored(scene, SURFACE_KEY) or not tagged(SURFACE):
        return "Set a surface first: shadows are cast onto it"
    return None


def _check(scene, clip, frame):
    reason = light_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    if frame not in _cameras(scene, clip):
        raise ValueError(f"frame {frame} has no solved camera")


def _shown(pixel):
    return ", ".join(f"{v:.0f}" for v in pixel)


def _on_surface(scene, clip, frame, pixels):
    """The points on the surface, Z = 0 in the scene, under pixels on frame,
    origin bottom left."""
    matrix = _cameras(scene, clip)[frame]
    lens = clip_lens(clip)
    out = []
    for pixel in pixels:
        hit = rays.cast(matrix, lens, pixel, np.zeros(3), np.array([0.0, 0.0, 1.0]))
        if hit is None:
            raise ValueError(f"the point at {_shown(pixel)} on frame {frame} is not on the surface")
        out.append(hit)
    return np.array(out)


def _object_point(scene, clip, frame, pixel, holdouts):
    """The real object's point under pixel on frame: where its ray meets a
    holdout, or a solved track within SNAP_PX of it. Its source names
    which."""
    matrix = _cameras(scene, clip)[frame]
    lens = clip_lens(clip)
    tree, owners = holdouts
    if tree is not None:
        ray = rays.directions(matrix, lens, [pixel])[0]
        hit = tree.ray_cast(Vector(matrix[:3, 3]), Vector(ray))
        if hit[0] is not None:
            return np.array(hit[0]), f"holdout {owners[hit[2]]}"
    solved = solved_points(scene, clip)
    if solved:
        names = list(solved)
        points = _to_scene(scene, [solved[n] for n in names])
        seen, depth = lens.project(matrix, points)
        gap = np.where(depth > 0, np.linalg.norm(seen - pixel, axis=1), np.inf)
        gap[points[:, 2] <= shadows.MIN_HEIGHT] = np.inf
        best = int(np.argmin(gap))
        if gap[best] <= SNAP_PX:
            return points[best], f"track {names[best]}"
    raise ValueError(
        f"the object point at {_shown(pixel)} on frame {frame} is on no holdout and within "
        f"{SNAP_PX:g} px of no solved track above the surface: add a holdout on that object"
    )


def _fit(scene, clip, record):
    """The light in the scene that record's pairs and penumbra give."""
    pairs = record["pairs"]
    objects = _to_scene(scene, [p["object"] for p in pairs])
    cast = _to_scene(scene, [p["shadow"] for p in pairs])
    light = shadows.fit(objects, cast, record.get("type"))
    centre = cast.mean(axis=0)
    if light["kind"] == "area":
        light["aim"] = shadows.aim(cast)
    penumbra = record.get("penumbra")
    if penumbra:
        edges = _to_scene(scene, penumbra["points"])
        middle = edges.mean(axis=0)
        index = int(np.argmin(np.linalg.norm(cast - middle, axis=1)))
        size = shadows.penumbra_size(light, objects[index], *edges)
        if light["kind"] == "sun" and np.degrees(size) > MAX_SUN_DEG:
            raise ValueError(
                f"that penumbra gives a sun {np.degrees(size):.0f} deg across, more than "
                f"{MAX_SUN_DEG:g}: click its inner and outer edge on the shadow of pair "
                f"{index + 1}"
            )
        light["size_from"] = "penumbra"
        light["penumbra_pair"] = index
    else:
        size = shadows.soft_size(light, centre)
        light["size_from"] = "default"
    light["size"] = size
    light["centre"] = centre
    return light


def _light_record(scene, clip, record):
    """record with its fitted light in the solve's space: the light's
    direction or position, its size and, before a reference sets them, the
    default strength."""
    light = _fit(scene, clip, record)
    factor = scale_factor(scene)
    turn = _turn(scene)
    fitted = {
        "kind": light["kind"],
        "chosen": light["chosen"],
        "spread_deg": light["spread_deg"],
        "size_from": light["size_from"],
        "penumbra_pair": light.get("penumbra_pair"),
        "factor": factor,
    }
    if light["kind"] == "sun":
        fitted["direction"] = (turn.T @ light["direction"]).tolist()
        fitted["angle"] = float(light["size"])
    else:
        fitted["position"] = _to_solve(scene, [light["position"]])[0].tolist()
        fitted["diameter_solve"] = float(light["size"]) / factor
        if light["kind"] == "area":
            fitted["aim"] = _to_solve(scene, [light["aim"]])[0].tolist()
    previous = record.get("fitted") or {}
    if previous.get("kind") == light["kind"] and "strength_solve" in previous:
        fitted["colour"] = previous["colour"]
        fitted["strength_solve"] = previous["strength_solve"]
    else:
        fitted["colour"] = [1.0, 1.0, 1.0]
        fitted["strength_solve"] = _default_strength(light) / _power_scale(light["kind"], factor)
    return {**record, "fitted": fitted}


def _power_scale(kind, factor):
    """A light's power in the scene over its power in the solve's space: a
    point or area light lights a surface by power over distance squared."""
    return 1.0 if kind == "sun" else factor**2


def _default_strength(light):
    """A strength that lights the shadows' middle as brightly as the fixed
    sun lights the surface."""
    if light["kind"] == "sun":
        return SUN_STRENGTH
    distance = float(np.linalg.norm(light["position"] - light["centre"]))
    reach = 4 * np.pi if light["kind"] == "point" else np.pi
    return SUN_STRENGTH * reach * distance**2


def _scene_light(scene, record):
    """The fitted light in the scene: kind, its matrix, size, colour and
    strength, from record's fitted light."""
    fitted = record["fitted"]
    factor = scale_factor(scene)
    kind = fitted["kind"]
    m = np.eye(4)
    if kind == "sun":
        direction = _turn(scene) @ np.asarray(fitted["direction"], float)
        m[:3, :3] = _facing(direction)
        centre = _to_scene(scene, [p["shadow"] for p in record["pairs"]]).mean(axis=0)
        m[:3, 3] = centre + direction * SUN_DISTANCE * factor
        size = fitted["angle"]
    else:
        position = _to_scene(scene, [fitted["position"]])[0]
        m[:3, 3] = position
        if kind == "area":
            aim = _to_scene(scene, [fitted["aim"]])[0]
            m[:3, :3] = _facing(position - aim)
        size = fitted["diameter_solve"] * factor
    return {
        "kind": kind,
        "matrix": m,
        "size": size,
        "colour": fitted["colour"],
        "strength": fitted["strength_solve"] * _power_scale(kind, factor),
    }


def _default_light(scene, clip):
    m = np.eye(4)
    m[:3, :3] = sun_rotation(list(_cameras(scene, clip).values()))
    m[2, 3] = 10.0
    return {
        "kind": "sun",
        "matrix": m,
        "size": SUN_ANGLE,
        "colour": [1.0, 1.0, 1.0],
        "strength": SUN_STRENGTH,
    }


def _key(scene, light):
    """The key light object, made or changed to light."""
    kind = BLENDER_TYPES[light["kind"]]
    found = tagged(LIGHT)
    obj = found[0] if found else None
    if obj is None or obj.data.type != kind:
        data = tag(bpy.data.lights.new(NAME, kind), LIGHT)
        if obj is None:
            obj = tag(bpy.data.objects.new(NAME, data), LIGHT)
            scene.collection.objects.link(obj)
        else:
            old = obj.data
            obj.data = data
            if old.users == 0:
                bpy.data.lights.remove(old)
    data = obj.data
    data.color = light["colour"]
    data.energy = light["strength"]
    if kind == "SUN":
        data.angle = light["size"]
    elif kind == "POINT":
        data.shadow_soft_size = light["size"] / 2
    else:
        data.shape = "DISK"
        data.size = light["size"]
    obj.matrix_world = Matrix(light["matrix"].tolist())
    obj.hide_render = False
    return obj


def _no_key(scene):
    """Remove the key light: soft mode without a soft key has none."""
    for obj in tagged(LIGHT):
        data = obj.data
        bpy.data.objects.remove(obj)
        if data.users == 0:
            bpy.data.lights.remove(data)


def _environment_image(scene, record):
    environment = (record or {}).get("environment")
    if not environment:
        return None
    image = bpy.data.images.get(environment.get("image", ""))
    if image is not None:
        return image
    path = Path(environment["file"])
    if not path.is_file():
        return None
    image = tag(bpy.data.images.load(str(path)), LIGHT)
    image.colorspace_settings.name = SCENE_LINEAR
    image.alpha_mode = "CHANNEL_PACKED"
    environment["image"] = image.name
    return image


def _world(scene, tint, image=None, turn=None, fill=None):
    """The world: tint, or the environment image times tint, at strength 1.
    turn, a 3x3 rotation, turns the scene's directions to the image's. With
    fill, the directions the image's alpha marks unseen take fill instead
    of tint."""
    world = scene.world
    if world is None or world.get("tracksolve_role") != LIGHT:
        world = tag(bpy.data.worlds.new(WORLD), LIGHT)
        scene.world = world
    nodes, links = world.node_tree.nodes, world.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputWorld")
    background = nodes.new("ShaderNodeBackground")
    background.inputs["Strength"].default_value = 1.0
    links.new(background.outputs["Background"], out.inputs["Surface"])
    colour = (*tint, 1.0)
    if image is None:
        background.inputs["Color"].default_value = colour
        return world
    coordinates = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    mapping.vector_type = "POINT"
    if turn is not None:
        mapping.inputs["Rotation"].default_value = Matrix(np.asarray(turn).tolist()).to_euler()
    texture = nodes.new("ShaderNodeTexEnvironment")
    texture.image = image
    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY"
    mix.inputs["Factor"].default_value = 1.0
    mix.inputs["B"].default_value = colour
    links.new(coordinates.outputs["Generated"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], texture.inputs["Vector"])
    links.new(texture.outputs["Color"], mix.inputs["A"])
    links.new(mix.outputs["Result"], background.inputs["Color"])
    for i, node in enumerate((coordinates, mapping, texture, mix, background, out)):
        node.location = (220 * i, 0)
    if fill is not None:
        seen = nodes.new("ShaderNodeMix")
        seen.data_type = "RGBA"
        seen.inputs["A"].default_value = (*fill, 1.0)
        seen.inputs["B"].default_value = colour
        links.new(_seen_mask(nodes, links, mapping.outputs["Vector"], image), seen.inputs["Factor"])
        links.new(seen.outputs["Result"], mix.inputs["B"])
        seen.location = (660, -240)
    return world


def _seen_mask(nodes, links, vector, image):
    """The image's alpha in the direction vector: the Environment Texture
    has no alpha output, so an Image Texture reads it at the panorama's
    u = 0.5 - atan2(y, x) / 2 pi, v = 0.5 + asin(z) / pi."""
    unit = nodes.new("ShaderNodeVectorMath")
    unit.operation = "NORMALIZE"
    parts = nodes.new("ShaderNodeSeparateXYZ")
    azimuth = nodes.new("ShaderNodeMath")
    azimuth.operation = "ARCTAN2"
    across = nodes.new("ShaderNodeMath")
    across.operation = "MULTIPLY_ADD"
    across.inputs[1].default_value = -1 / (2 * np.pi)
    across.inputs[2].default_value = 0.5
    elevation = nodes.new("ShaderNodeMath")
    elevation.operation = "ARCSINE"
    up = nodes.new("ShaderNodeMath")
    up.operation = "MULTIPLY_ADD"
    up.inputs[1].default_value = 1 / np.pi
    up.inputs[2].default_value = 0.5
    uv = nodes.new("ShaderNodeCombineXYZ")
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.interpolation = "Linear"
    links.new(vector, unit.inputs[0])
    links.new(unit.outputs["Vector"], parts.inputs["Vector"])
    links.new(parts.outputs["Y"], azimuth.inputs[0])
    links.new(parts.outputs["X"], azimuth.inputs[1])
    links.new(azimuth.outputs["Value"], across.inputs[0])
    links.new(parts.outputs["Z"], elevation.inputs[0])
    links.new(elevation.outputs["Value"], up.inputs[0])
    links.new(across.outputs["Value"], uv.inputs["X"])
    links.new(up.outputs["Value"], uv.inputs["Y"])
    links.new(uv.outputs["Vector"], texture.inputs["Vector"])
    for i, node in enumerate((unit, parts, azimuth, across, elevation, up, uv, texture)):
        node.location = (220 * i, -480)
    return texture.outputs["Alpha"]


def _catchers_seen(world_is_image):
    """Under the environment, rays from CG pass through the surface and the
    proxies to the plate projected onto them, so CG takes the real
    surface's colour, not the catchers' grey. They still catch shadows."""
    for obj in tagged(SURFACE) + tagged(PROXY):
        for ray in ("visible_diffuse", "visible_glossy", "visible_transmission"):
            setattr(obj, ray, not world_is_image)


def _world_turn(scene, record):
    baked = np.asarray(record["environment"]["turn"], float)
    return baked @ _turn(scene).T


def light_mode(record):
    """soft or shadows: the mode chosen, else shadows when there are shadow
    pairs and soft without."""
    record = record or {}
    return record.get("mode") or ("shadows" if record.get("pairs") else "soft")


def _mode_from(record):
    if record.get("mode"):
        return "chosen"
    return "shadow pairs" if record.get("pairs") else SOFT_FROM


def _key_direction(scene, record):
    """The soft key's direction toward the light, in the scene."""
    return _turn(scene) @ np.asarray(record["environment"]["key_solve"], float)


def _soft_key(scene, record, colour=None, strength=None):
    """The soft key in the scene: a sun SOFT_KEY_DEG across from where the
    environment is brightest."""
    soft = record.get("soft") or {}
    direction = _key_direction(scene, record)
    m = np.eye(4)
    m[:3, :3] = _facing(direction)
    m[:3, 3] = _environment_centre(scene) + direction * SUN_DISTANCE * scale_factor(scene)
    return {
        "kind": "sun",
        "matrix": m,
        "size": np.radians(SOFT_KEY_DEG),
        "colour": colour if colour is not None else soft["colour"],
        "strength": strength if strength is not None else soft["strength"],
    }


def _soft_light(scene, record, image):
    soft = record["soft"]
    if soft["key"] > 0:
        _key(scene, _soft_key(scene, record))
    else:
        _no_key(scene)
    _world(scene, soft["seen"], image, _world_turn(scene, record), soft["fill"])


def apply_light(scene, clip):
    """Make the key light and the world from what the light step stored,
    or the fixed sun and the grey world without it."""
    record = stored(scene, LIGHT_KEY) or {}
    image = _environment_image(scene, record)
    _catchers_seen(image is not None)
    if light_mode(record) == "soft" and record.get("soft") and image is not None:
        _soft_light(scene, record, image)
        return
    fitted = record.get("fitted")
    light = _scene_light(scene, record) if fitted else _default_light(scene, clip)
    _key(scene, light)
    if fitted and "world" in fitted:
        tint = fitted["world"]
    elif image is not None:
        tint = (1.0, 1.0, 1.0)
    else:
        tint = tuple(v * AMBIENT_STRENGTH for v in AMBIENT)
    _world(scene, tint, image, _world_turn(scene, record) if image is not None else None)


def clear_light(scene):
    """Remove what the light step stored and made."""
    store(scene, LIGHT_KEY, None)
    for obj in tagged(LIGHT):
        bpy.data.objects.remove(obj)
    for blocks in (bpy.data.lights, bpy.data.worlds, bpy.data.images):
        for block in tagged(LIGHT, blocks):
            blocks.remove(block)


def _frame_file(clip, files, frame):
    return files[frame - clip.frame_start]


def _spread(frames, count, keep=None):
    """Up to count of frames spread evenly over them, with keep among them."""
    frames = sorted(frames)
    if len(frames) <= count:
        return frames
    picks = {frames[int(round(i))] for i in np.linspace(0, len(frames) - 1, count)}
    if keep is not None and keep in frames:
        picks.add(keep)
    return sorted(picks)


def _inside(pixels, size, margin=EDGE_PX):
    width, height = size
    return (
        (pixels[:, 0] >= margin)
        & (pixels[:, 0] <= width - margin)
        & (pixels[:, 1] >= margin)
        & (pixels[:, 1] <= height - margin)
    )


def _ring(points_xy):
    points_xy = np.asarray(points_xy, float)
    return points_xy[convex_hull_2d(points_xy.tolist())]


def _card_points(ring):
    """Points on a grid inside the convex ring, drawn CARD_INSET in toward
    its middle so none sits on its edge."""
    middle = ring.mean(axis=0)
    inner = middle + (ring - middle) * (1 - CARD_INSET)
    low, high = inner.min(axis=0), inner.max(axis=0)
    xs, ys = np.meshgrid(*(np.linspace(a, b, CARD_GRID) for a, b in zip(low, high, strict=True)))
    grid = np.c_[xs.ravel(), ys.ravel()]
    edges = np.roll(inner, -1, axis=0) - inner
    to_point = grid[:, None] - inner[None]
    cross = edges[None, :, 0] * to_point[..., 1] - edges[None, :, 1] * to_point[..., 0]
    keep = (cross >= 0).all(axis=1) | (cross <= 0).all(axis=1)
    return np.c_[grid[keep], np.zeros(keep.sum())]


def _reference_region(scene, clip, frame, pixels):
    """The reference region's outline on the surface and the points it is
    sampled at, in the scene."""
    if len(pixels) < 3:
        raise ValueError(f"a reference region takes 3 or more clicks ({len(pixels)} given)")
    hits = _on_surface(scene, clip, frame, pixels)
    ring = _ring(hits[:, :2])
    x, y = ring.T
    if len(ring) < 3 or abs(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2 <= 1e-12:
        raise ValueError("the reference clicks lie on a line: click around a region")
    points = _card_points(ring)
    if len(points) < 3:
        raise ValueError("the reference region is too small to sample")
    return ring, points


def _plate_colour(scene, clip, frame, points):
    """The plate's scene-linear colour at points, averaged over up to
    SAMPLE_FRAMES frames spread over those that show every point and no
    holdout before any, with frame among them when it is one."""
    files, reader, source = plate_frames(clip)
    lens = clip_lens(clip)
    cameras = _cameras(scene, clip)
    tree, _ = _tree(tagged(HOLDOUT))
    seen = {}
    for f, matrix in cameras.items():
        pixels, shown = lens.shown(matrix, points)
        if not (shown & _inside(pixels, clip.size)).all():
            continue
        if _hidden(tree, matrix[:3, 3], points).any():
            continue
        seen[f] = pixels
    if not seen:
        raise ValueError("no frame shows the whole reference region clear of the holdouts")
    frames = _spread(seen, SAMPLE_FRAMES, frame)
    size = np.array(clip.size, float)
    colours = []
    for f in frames:
        image = reader.read(_frame_file(clip, files, f))
        colours.append(sample(image, (seen[f] / size)[None])[0].mean(axis=0))
    colours = np.array(colours)
    return {
        "frames": frames,
        "colour_space": reader.colour_space,
        "colour_space_from": source,
        "colour": colours.mean(axis=0),
        "frame_spread": colours.std(axis=0),
        "render_frame": frame if frame in seen else frames[0],
    }


def _card(scene, ring, albedo):
    lift = CARD_LIFT * _reach(scene)
    mesh = bpy.data.meshes.new("Reference Card")
    mesh.from_pydata([(x, y, lift) for x, y in ring], [], [tuple(range(len(ring)))])
    mesh.update()
    obj = bpy.data.objects.new("Reference Card", mesh)
    scene.collection.objects.link(obj)
    mat = bpy.data.materials.new("Reference Card")
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    diffuse = nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (albedo, albedo, albedo, 1.0)
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(diffuse.outputs["BSDF"], out.inputs["Surface"])
    mesh.materials.append(mat)
    return obj


def _reach(scene):
    """The middle camera's distance from the surface's middle: the size of
    the room around the surface."""
    surface = tagged(SURFACE)[0]
    middle = np.mean([list(v.co) for v in surface.data.vertices], axis=0)
    eyes = np.array([np.asarray(m)[:3, 3] for m in _cameras(scene, scene.active_clip).values()])
    return float(np.median(np.linalg.norm(eyes - middle, axis=1)))


def _render_folder():
    if bpy.data.filepath:
        return Path(bpy.data.filepath).parent
    return Path(tempfile.gettempdir())


def _card_render(scene, points, frame, path):
    """The card's rendered scene-linear colour at points, averaged."""
    scene.frame_set(frame)
    camera = scene.camera
    seen = np.array([world_to_camera_view(scene, camera, Vector(p))[:2] for p in points])
    low = np.clip(seen.min(axis=0) - 0.01, 0, 1)
    high = np.clip(seen.max(axis=0) + 0.01, 0, 1)
    r, c = scene.render, scene.cycles
    changes = [
        (r, "engine", "CYCLES"),
        (c, "samples", CALIBRATION_SAMPLES),
        (c, "use_denoising", False),
        (c, "seed", 0),
        (c, "max_bounces", 4),
        (r, "use_compositing", False),
        (r, "film_transparent", False),
        (r, "resolution_percentage", 100),
        (r, "use_border", True),
        (r, "use_crop_to_border", False),
        (r, "border_min_x", float(low[0])),
        (r, "border_max_x", float(high[0])),
        (r, "border_min_y", float(low[1])),
        (r, "border_max_y", float(high[1])),
        (r.image_settings, "file_format", "OPEN_EXR"),
        (r.image_settings, "color_depth", "32"),
        (r, "filepath", str(path)),
    ]
    with changed(changes):
        bpy.ops.render.render(write_still=True)
    pixels, image = read_image(path)
    bpy.data.images.remove(image)
    Path(path).unlink(missing_ok=True)
    return sample(pixels[..., :3], seen[None])[0].mean(axis=0)


def _other_light(scene, points, frame, path):
    """The card's rendered colour under the light the light step does not
    make: the scene's own lamps and emitters. The step's key must be off;
    the world is made black."""
    _world(scene, (0.0, 0.0, 0.0))
    return _card_render(scene, points, frame, path)


def _left_for_the_step(target, other):
    """The part of the plate's colour target the light step makes, with
    other, what the scene's own light gives the card, taken off."""
    left = target - other
    if (left <= 0).any():
        raise ValueError(
            "the scene's own lights already make the reference region as bright as "
            "the plate: hide them from the render or turn them down"
        )
    return left


def _calibrate(scene, clip, record):
    """record with the key's colour and strength and the world's colour
    that make a card of the reference's albedo render to the plate's
    colour, and what it sampled and rendered."""
    reference = record["reference"]
    frame = reference["frame"]
    ring, points = _reference_region(scene, clip, frame, reference["pixels"])
    plate = _plate_colour(scene, clip, frame, points)
    target = plate["colour"]
    if (target <= 0).any():
        raise ValueError("the reference region is black in the plate: click a lit white or grey")
    share = reference["ambient"]
    light = _scene_light(scene, record)
    unit = {**light, "colour": [1.0, 1.0, 1.0]}
    dropped = [o for o in tagged(DROPPED) if not o.hide_render]
    card = _card(scene, ring, reference["albedo"])
    image = _environment_image(scene, record)
    turn = _world_turn(scene, record) if image is not None else None
    path = _render_folder() / f".tracksolve-card-{abs(hash(bpy.data.filepath))}.exr"
    frame_was = scene.frame_current
    try:
        for obj in dropped:
            obj.hide_render = True
        key = _key(scene, unit)
        key.hide_render = True
        other = _other_light(scene, points, plate["render_frame"], path)
        left = _left_for_the_step(target, other)
        key.hide_render = False
        lit = _card_render(scene, points, plate["render_frame"], path) - other
        if (lit <= 1e-6).any():
            raise ValueError(
                "the key light does not reach the reference region: it lies in a shadow"
            )
        ambient = np.zeros(3)
        if share > 0:
            key.hide_render = True
            _world(scene, (1.0, 1.0, 1.0), image, turn)
            ambient = _card_render(scene, points, plate["render_frame"], path) - other
            key.hide_render = False
            if (ambient <= 1e-9).any():
                raise ValueError("the world does not reach the reference region")
        scaled = (1 - share) * left / lit
        strength = float(scaled.max())
        tint = share * left / ambient if share > 0 else np.zeros(3)
        _key(
            scene,
            {
                **light,
                "colour": (scaled / strength).tolist(),
                "strength": strength * light["strength"],
            },
        )
        _world(scene, tuple(tint), image, turn)
        rendered = _card_render(scene, points, plate["render_frame"], path)
    finally:
        for obj in dropped:
            obj.hide_render = False
        mesh, mat = card.data, card.data.materials[0]
        bpy.data.objects.remove(card)
        bpy.data.meshes.remove(mesh)
        bpy.data.materials.remove(mat)
        scene.frame_set(frame_was)
    kind = record["fitted"]["kind"]
    fitted = {
        **record["fitted"],
        "colour": (scaled / strength).tolist(),
        "strength_solve": strength * light["strength"] / _power_scale(kind, scale_factor(scene)),
        "world": tint.tolist(),
    }
    result = {
        "frames": plate["frames"],
        "render_frame": plate["render_frame"],
        "colour_space": plate["colour_space"],
        "colour_space_from": plate["colour_space_from"],
        "points": len(points),
        "sampled": target.tolist(),
        "frame_spread": plate["frame_spread"].tolist(),
        "other": other.tolist(),
        "key_only": (lit * scaled).tolist(),
        "rendered": rendered.tolist(),
    }
    return {**record, "fitted": fitted, "reference": {**reference, "result": result}}


def _soft_plate(record, share):
    """The soft light without a reference: the environment as the plate
    gave it, and a soft key that adds share of the light an upward face
    takes."""
    environment = record["environment"]
    soft = {"key": share, "seen": [1.0, 1.0, 1.0], "fill": [1.0, 1.0, 1.0], "from": "plate"}
    if share > 0:
        irradiance = np.add(environment["irradiance"]["seen"], environment["irradiance"]["fill"])
        colour = np.asarray(environment["key_colour"], float)
        colour = colour / colour.max()
        lift = max(float(environment["key_solve"][2]), np.sin(np.radians(KEY_ELEVATION_DEG)))
        level = float(irradiance @ panorama.LUMINANCE) / float(colour @ panorama.LUMINANCE)
        soft["colour"] = colour.tolist()
        soft["strength"] = share / (1 - share) * level / lift
    return soft


def _calibrate_soft(scene, clip, record, soft):
    """soft with the strength of the environment's seen and unseen parts and
    of the soft key that make a card of the reference's albedo render to
    the plate's colour. The seen part keeps the plate's level and the unseen
    part, filled from the seen, makes up the rest when that takes it
    at least as bright as the fill; else both scale alike."""
    reference = record["reference"]
    frame = reference["frame"]
    ring, points = _reference_region(scene, clip, frame, reference["pixels"])
    plate = _plate_colour(scene, clip, frame, points)
    target = plate["colour"]
    if (target <= 0).any():
        raise ValueError("the reference region is black in the plate: click a lit white or grey")
    share = soft["key"]
    dropped = [o for o in tagged(DROPPED) if not o.hide_render]
    card = _card(scene, ring, reference["albedo"])
    image = _environment_image(scene, record)
    turn = _world_turn(scene, record)
    path = _render_folder() / f".tracksolve-card-{abs(hash(bpy.data.filepath))}.exr"
    frame_was = scene.frame_current
    black, white = (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
    try:
        for obj in dropped:
            obj.hide_render = True
        _no_key(scene)
        other = _other_light(scene, points, plate["render_frame"], path)
        left = _left_for_the_step(target, other)
        _world(scene, white, image, turn, black)
        seen = _card_render(scene, points, plate["render_frame"], path) - other
        _world(scene, black, image, turn, white)
        unseen = _card_render(scene, points, plate["render_frame"], path) - other
        if (seen + unseen <= 1e-9).any():
            raise ValueError("the environment does not reach the reference region")
        lit = np.zeros(3)
        if share > 0:
            _key(scene, _soft_key(scene, record, [1.0, 1.0, 1.0], 1.0))
            _world(scene, black)
            lit = _card_render(scene, points, plate["render_frame"], path) - other
            if (lit <= 1e-6).any():
                raise ValueError(
                    "the soft key does not reach the reference region: it lies in a shadow"
                )
        wanted = (1 - share) * left
        uniform = wanted / (seen + unseen)
        reached = unseen > 1e-9
        fill = np.where(reached, (wanted - seen) / np.where(reached, unseen, 1.0), 0.0)
        lifted = reached & (fill >= 1)
        level = np.where(lifted, 1.0, uniform)
        fill = np.where(lifted, fill, uniform)
        if share > 0:
            scaled = share * left / lit
            strength = float(scaled.max())
            soft.update({"colour": (scaled / strength).tolist(), "strength": strength})
        soft.update({"seen": level.tolist(), "fill": fill.tolist(), "from": "reference"})
        _soft_light(scene, {**record, "soft": soft}, image)
        rendered = _card_render(scene, points, plate["render_frame"], path)
    finally:
        for obj in dropped:
            obj.hide_render = False
        mesh, mat = card.data, card.data.materials[0]
        bpy.data.objects.remove(card)
        bpy.data.meshes.remove(mesh)
        bpy.data.materials.remove(mat)
        scene.frame_set(frame_was)
    result = {
        "frames": plate["frames"],
        "render_frame": plate["render_frame"],
        "colour_space": plate["colour_space"],
        "colour_space_from": plate["colour_space_from"],
        "points": len(points),
        "sampled": target.tolist(),
        "frame_spread": plate["frame_spread"].tolist(),
        "other": other.tolist(),
        "key_only": (share * left if share > 0 else np.zeros(3)).tolist(),
        "seen_only": (seen * level).tolist(),
        "rendered": rendered.tolist(),
    }
    return {**record, "soft": soft, "reference": {**reference, "result": result}}


def _soft_record(scene, clip, record):
    """record with its soft light: from the reference when it has one, else
    from the plate."""
    if not record.get("environment") or _environment_image(scene, record) is None:
        raise ValueError(BAKE_FIRST)
    share = record.get("soft_key", SOFT_KEY)
    if share > 0 and record["environment"].get("key_solve") is None:
        raise ValueError(
            "the environment has no bright area above the horizon that frames saw: "
            "a soft key has nowhere to come from, so set its share to 0"
        )
    soft = _soft_plate(record, share)
    if record.get("reference"):
        return _calibrate_soft(scene, clip, record, soft)
    return {**record, "soft": soft}


def _finish(scene, clip, record):
    """Fit record's light, calibrate it on its reference when it has one,
    and store and apply it. Leaves the scene as it was when a step
    refuses."""
    before = stored(scene, LIGHT_KEY)
    try:
        if light_mode(record) == "soft":
            record = _soft_record(scene, clip, record)
        else:
            record = _light_record(scene, clip, record)
            if record.get("reference"):
                record = _calibrate(scene, clip, record)
    except ValueError:
        store(scene, LIGHT_KEY, before)
        if before is not None or tagged(LIGHT):
            apply_light(scene, clip)
        raise
    store(scene, LIGHT_KEY, record)
    apply_light(scene, clip)
    return light_report(scene, clip)


def _record(scene):
    return dict(stored(scene, LIGHT_KEY) or {})


def _needs_pairs(record):
    if not record.get("pairs"):
        raise ValueError("Click a shadow pair first: the light comes from the shadows")


def set_pairs(scene, clip, pairs, kind=None):
    """Fit the light to pairs, each (frame, object pixel, shadow pixel),
    origin bottom left: a sun, or for kind None and pairs whose rays do not
    agree on a direction, a point light where they meet. kind "sun",
    "point" or "area" picks it.

    Replaces the pairs. Refuses with ValueError and changes nothing when a
    step cannot run."""
    if kind is not None and kind not in shadows.KINDS:
        raise ValueError(f"the light is sun, point or area, not {kind}")
    if not pairs:
        raise ValueError("click at least 1 shadow pair")
    holdouts = _tree(tagged(HOLDOUT))
    rows = []
    for frame, object_pixel, shadow_pixel in pairs:
        _check(scene, clip, frame)
        point, source = _object_point(scene, clip, frame, object_pixel, holdouts)
        cast = _on_surface(scene, clip, frame, [shadow_pixel])[0]
        rows.append(
            {
                "frame": int(frame),
                "object_pixel": [float(v) for v in object_pixel],
                "shadow_pixel": [float(v) for v in shadow_pixel],
                "on": source,
                "object": _to_solve(scene, [point])[0].tolist(),
                "shadow": _to_solve(scene, [cast])[0].tolist(),
            }
        )
    record = _record(scene)
    record.update({"pairs": rows, "type": kind})
    record.pop("mode", None)
    return _finish(scene, clip, record)


def _stored_pairs(scene):
    record = _record(scene)
    return [(p["frame"], p["object_pixel"], p["shadow_pixel"]) for p in record.get("pairs", [])]


def add_pair(scene, clip, frame, object_pixel, shadow_pixel, kind=None):
    """Add one shadow pair to those stored and fit the light again."""
    return set_pairs(
        scene, clip, [*_stored_pairs(scene), (frame, object_pixel, shadow_pixel)], kind
    )


def set_kind(scene, clip, kind):
    """Fit the stored pairs again as kind, or None to let them pick."""
    pairs = _stored_pairs(scene)
    if not pairs:
        raise ValueError("Click a shadow pair first: the light comes from the shadows")
    return set_pairs(scene, clip, pairs, kind)


def clear_pairs(scene, clip):
    """Forget the pairs, the penumbra, the reference and the mode, and go
    back to the fixed sun, or to soft light from the environment when one
    is baked. Keeps the environment."""
    record = _record(scene)
    for key in ("pairs", "type", "fitted", "penumbra", "reference", "mode", "soft", "soft_key"):
        record.pop(key, None)
    if _environment_image(scene, record) is not None:
        record = _soft_record(scene, clip, record)
    store(scene, LIGHT_KEY, record if record else None)
    apply_light(scene, clip)
    return light_report(scene, clip)


def set_penumbra(scene, clip, frame, inner, outer):
    """Size the light from one penumbra: inner and outer are its edges on
    frame, origin bottom left, on the shadow of the pair nearest them."""
    _check(scene, clip, frame)
    record = _record(scene)
    _needs_pairs(record)
    record.pop("mode", None)
    points = _on_surface(scene, clip, frame, [inner, outer])
    if np.linalg.norm(points[1] - points[0]) <= 1e-12:
        raise ValueError("the penumbra's inner and outer edge are the same point")
    record["penumbra"] = {
        "frame": int(frame),
        "pixels": [[float(v) for v in inner], [float(v) for v in outer]],
        "points": _to_solve(scene, points).tolist(),
    }
    return _finish(scene, clip, record)


def _choose(record, mode=None, soft_key=None):
    """record with mode and the soft key's share set, when given. A soft
    key's share alone chooses soft mode."""
    if mode is not None and mode not in MODES:
        raise ValueError(f"the light's mode is soft or shadows, not {mode}")
    if soft_key is not None:
        if mode == "shadows":
            raise ValueError("a soft key is for soft mode")
        if not 0 <= soft_key < 1:
            raise ValueError(f"the soft key's share is from 0 to below 1, not {soft_key:g}")
        record["soft_key"] = float(soft_key)
        mode = "soft"
    if mode == "shadows":
        _needs_pairs(record)
    if mode is not None:
        record["mode"] = mode
    return record


def set_mode(scene, clip, mode, soft_key=None):
    """Light the scene in mode: soft, from the environment and a soft key
    that gives soft_key of the reference's light, or shadows, from the
    stored shadow pairs."""
    reason = light_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    return _finish(scene, clip, _choose(_record(scene), mode, soft_key))


def set_reference(
    scene, clip, frame, pixels, albedo=ALBEDO, ambient=AMBIENT_SHARE, mode=None, soft_key=None
):
    """Set the light's level from a region clicked around on frame, origin
    bottom left, on a surface of albedo. In shadows mode it sets the key's
    colour and strength and the world's colour, and ambient of the card's
    light comes from the world. In soft mode it sets the strength of the
    environment and of the soft key, and ambient does not count."""
    _check(scene, clip, frame)
    if not 0 < albedo <= 1:
        raise ValueError(f"the albedo is above 0 and at most 1, not {albedo:g}")
    if not 0 <= ambient < 1:
        raise ValueError(f"the ambient share is from 0 to below 1, not {ambient:g}")
    record = _choose(_record(scene), mode, soft_key)
    if light_mode(record) == "shadows":
        _needs_pairs(record)
    _reference_region(scene, clip, frame, pixels)
    record["reference"] = {
        "frame": int(frame),
        "pixels": [[float(v) for v in p] for p in pixels],
        "albedo": float(albedo),
        "ambient": float(ambient),
    }
    return _finish(scene, clip, record)


def environment_path(blend):
    blend = Path(blend)
    return blend.with_name(f"{blend.stem}-environment.exr")


def _environment_centre(scene):
    surface = tagged(SURFACE)[0]
    middle = np.mean([list(v.co) for v in surface.data.vertices], axis=0)
    eyes = np.array([np.asarray(m)[:3, 3] for m in _cameras(scene, scene.active_clip).values()])
    return np.array([middle[0], middle[1], CENTRE_HEIGHT * float(np.median(eyes[:, 2]))])


def _bake(scene, clip):
    """The plate projected onto the proxy set and the holdouts, seen from
    above the surface's middle, as an equirectangular panorama: the
    scene-linear colours, the share of directions some frame saw, and the
    frames used."""
    width, height = PANORAMA
    centre = _environment_centre(scene)
    tree, _ = _tree(tagged(SURFACE) + tagged(PROXY) + tagged(HOLDOUT))
    directions = panorama.directions(width, height).reshape(-1, 3)
    cameras = _cameras(scene, clip)
    eyes = np.array([m[:3, 3] for m in cameras.values()])
    dome = DOME * float(np.linalg.norm(eyes - centre, axis=1).max())
    origin = Vector(centre)
    points = centre + directions * dome
    if tree is not None:
        for i, d in enumerate(directions):
            hit = tree.ray_cast(origin, Vector(d))
            if hit[0] is not None:
                points[i] = hit[0]
    files, reader, _ = plate_frames(clip)
    lens = clip_lens(clip)
    size = np.array(clip.size, float)
    total = np.zeros((len(points), 3))
    count = np.zeros(len(points))
    frames = _spread(cameras, SAMPLE_FRAMES)
    for f in frames:
        matrix = cameras[f]
        pixels, shown = lens.shown(matrix, points)
        candidates = np.flatnonzero(shown & _inside(pixels, clip.size, 0.0))
        clear = candidates[~_hidden(tree, matrix[:3, 3], points[candidates])]
        if not len(clear):
            continue
        image = reader.read(_frame_file(clip, files, f))
        total[clear] += sample(image, (pixels[clear] / size)[None])[0]
        count[clear] += 1
    seen = count > 0
    if not seen.any():
        raise ValueError("no frame sees any of the room around the surface")
    rgb = np.zeros_like(total)
    rgb[seen] = total[seen] / count[seen, None]
    seen = seen.reshape(height, width)
    rgb = panorama.fill(rgb.reshape(height, width, 3), seen)
    weights = panorama.solid_angles(width, height)
    return rgb, seen, float(weights[seen].sum() / weights.sum()), frames, centre


def bake_environment(scene, clip, path, mode=None, soft_key=None):
    """Bake the environment to path, an EXR whose alpha marks what frames
    saw, and make it the world: soft light, or the world beside the shadow
    pairs' light."""
    reason = light_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    if clip.source != "SEQUENCE":
        raise ValueError("the clip is a movie: make a plate of it with bin/ingest and track that")
    record = _choose(_record(scene), mode, soft_key)
    rgb, seen, share, frames, centre = _bake(scene, clip)
    path = Path(path)
    staged = path.with_name(f".{path.stem}-baking{path.suffix}")
    image = tag(write_panorama(staged, rgb, seen), LIGHT)
    turn = _turn(scene)
    key = panorama.brightest(rgb, seen, np.radians(SOFT_KEY_DEG), np.radians(KEY_ELEVATION_DEG))
    record["environment"] = {
        "file": str(path),
        "staged": str(staged),
        "image": image.name,
        "size": list(PANORAMA),
        "frames": frames,
        "seen": share,
        "centre_solve": _to_solve(scene, [centre])[0].tolist(),
        "turn": turn.tolist(),
        "mean": rgb.reshape(-1, 3).mean(axis=0).tolist(),
        "key_solve": None if key is None else (turn.T @ key[0]).tolist(),
        "key_colour": None if key is None else key[1].tolist(),
        "irradiance": {
            "seen": panorama.irradiance(rgb * seen[..., None], (0, 0, 1)).tolist(),
            "fill": panorama.irradiance(rgb * ~seen[..., None], (0, 0, 1)).tolist(),
        },
    }
    try:
        return _finish(scene, clip, record)
    except ValueError:
        drop_environment(scene)
        raise


def drop_environment(scene):
    """Delete an environment bake_environment wrote and keep_environment did
    not keep."""
    for image in tagged(LIGHT, bpy.data.images):
        if image.filepath_raw.endswith(f"-baking{Path(image.filepath_raw).suffix}"):
            Path(bpy.path.abspath(image.filepath_raw)).unlink(missing_ok=True)
            bpy.data.images.remove(image)


def keep_environment(scene):
    """Move the environment bake_environment wrote to its path, beside the
    .blend, and remove the one it replaces."""
    record = stored(scene, LIGHT_KEY)
    environment = (record or {}).get("environment")
    if not environment or "staged" not in environment:
        return
    path = Path(environment["file"])
    image = bpy.data.images[environment["image"]]
    Path(environment.pop("staged")).replace(path)
    for old in tagged(LIGHT, bpy.data.images):
        if old != image:
            bpy.data.images.remove(old)
    image.filepath = bpy.path.relpath(str(path)) if bpy.data.filepath else str(path)
    image.reload()
    image.name = path.name
    environment["image"] = image.name
    store(scene, LIGHT_KEY, record)


def preview_path(environment_file):
    return Path(environment_file).with_suffix(".png")


def _world_tints(record):
    """The tint of the environment's seen and of its unseen directions."""
    if light_mode(record) == "soft" and record.get("soft"):
        return np.asarray(record["soft"]["seen"]), np.asarray(record["soft"]["fill"])
    tint = np.asarray((record.get("fitted") or {}).get("world", (1.0, 1.0, 1.0)))
    return tint, tint


def write_preview(scene):
    """Write the world as it lights the scene beside the environment, as a
    PNG: the seen directions outlined and the brightest one, where a soft
    key comes from, crossed."""
    record = stored(scene, LIGHT_KEY) or {}
    environment = record.get("environment")
    if not environment or not Path(environment["file"]).is_file():
        return None
    pixels, image = read_image(environment["file"])
    bpy.data.images.remove(image)
    seen = pixels[..., 3] > 0.5
    seen_tint, fill_tint = _world_tints(record)
    shown = to_srgb(pixels[..., :3] * np.where(seen[..., None], seen_tint, fill_tint))
    edge = (seen != np.roll(seen, 1, axis=1)) | (seen != np.roll(seen, 1, axis=0))
    edge[0] = False
    shown[edge] = PREVIEW_EDGE
    if environment.get("key_solve"):
        height, width = seen.shape
        toward = np.asarray(environment["turn"]) @ np.asarray(environment["key_solve"])
        column, row = (int(v[0]) for v in panorama.pixel(toward, width, height))
        for step in range(-6, 7):
            shown[np.clip(row + step, 0, height - 1), column] = PREVIEW_KEY
            shown[row, (column + step) % width] = PREVIEW_KEY
    rgba = np.concatenate([shown, np.ones((*seen.shape, 1))], axis=-1).astype(np.float32)
    path = preview_path(environment["file"])
    write_png([[rgba]], path)
    return path


def light_step(scene, clip, step):
    """Run step, keep the environment it baked, write the environment's
    preview, and return the light's report. When step refuses, delete what
    it baked and raise."""
    try:
        step()
    except ValueError:
        drop_environment(scene)
        raise
    keep_environment(scene)
    write_preview(scene)
    return light_report(scene, clip)


def _top_left(clip, pixel):
    return [round(float(pixel[0]), 2), round(float(clip.size[1] - pixel[1]), 2)]


def _rounded(values, digits=6):
    return [round(float(v), digits) for v in values]


def _degrees(direction):
    x, y, z = direction
    return (
        round(float(np.degrees(np.arcsin(np.clip(z, -1, 1)))), 3),
        round(float(np.degrees(np.arctan2(y, x))), 3),
    )


def _pair_rows(scene, clip, record, light):
    objects = _to_scene(scene, [p["object"] for p in record["pairs"]])
    cast = _to_scene(scene, [p["shadow"] for p in record["pairs"]])
    fit = {"kind": light["kind"]}
    if light["kind"] == "sun":
        fit["direction"] = light["matrix"][:3, 2]
    else:
        fit["position"] = light["matrix"][:3, 3]
    angles = shadows.angles(fit, objects, cast)
    predicted = shadows.shadow_of(fit, objects)
    cameras = _cameras(scene, clip)
    lens = clip_lens(clip)
    rows = []
    for i, pair in enumerate(record["pairs"]):
        seen, _ = lens.project(cameras[pair["frame"]], predicted[i : i + 1])
        rows.append(
            {
                "frame": pair["frame"],
                "object_pixel": _top_left(clip, pair["object_pixel"]),
                "shadow_pixel": _top_left(clip, pair["shadow_pixel"]),
                "on": pair["on"],
                "object": _rounded(objects[i]),
                "shadow": _rounded(cast[i]),
                "residual_deg": round(float(angles[i]), 4),
                "residual": round(float(np.linalg.norm(predicted[i] - cast[i])), 6),
                "residual_px": round(float(np.linalg.norm(seen[0] - pair["shadow_pixel"])), 3),
            }
        )
    return rows


def light_report(scene, clip):
    """What the light step fitted, in the scene's units, or None before it
    ran."""
    record = stored(scene, LIGHT_KEY)
    if not record:
        return None
    units = "metres" if stored(scene, SCALE_KEY) else "solve units"
    mode = light_mode(record)
    report = {"units": units, "fitted": False, "mode": mode, "mode_from": _mode_from(record)}
    fitted = record.get("fitted") if mode == "shadows" else None
    soft = record.get("soft") if mode == "soft" else None
    if soft:
        report["soft"] = _soft_report(scene, record, soft)
    if fitted:
        light = _scene_light(scene, record)
        report.update(
            {
                "fitted": True,
                "kind": light["kind"],
                "chosen": fitted["chosen"],
                "spread_deg": round(fitted["spread_deg"], 4),
                "pairs": _pair_rows(scene, clip, record, light),
                "colour": _rounded(light["colour"]),
                "strength": round(float(light["strength"]), 6),
                "strength_unit": "W/m2" if light["kind"] == "sun" else "W",
                "world": _rounded(fitted.get("world", [v * AMBIENT_STRENGTH for v in AMBIENT])),
            }
        )
        centre = _to_scene(scene, [p["shadow"] for p in record["pairs"]]).mean(axis=0)
        if light["kind"] == "sun":
            direction = light["matrix"][:3, 2]
            elevation, azimuth = _degrees(direction)
            report.update(
                {
                    "direction": _rounded(direction),
                    "elevation_deg": elevation,
                    "azimuth_deg": azimuth,
                }
            )
            size = {"angle_deg": round(float(np.degrees(light["size"])), 4)}
        else:
            position = light["matrix"][:3, 3]
            way = position - centre
            elevation, azimuth = _degrees(way / np.linalg.norm(way))
            report.update(
                {
                    "position": _rounded(position),
                    "distance": round(float(np.linalg.norm(way)), 6),
                    "elevation_deg": elevation,
                    "azimuth_deg": azimuth,
                }
            )
            if light["kind"] == "area":
                report["aim"] = _rounded(_to_scene(scene, [fitted["aim"]])[0])
            size = {"diameter": round(float(light["size"]), 6)}
        size["from"] = fitted["size_from"]
        penumbra = record.get("penumbra")
        if penumbra and fitted["size_from"] == "penumbra":
            edges = _to_scene(scene, penumbra["points"])
            size["penumbra"] = {
                "frame": penumbra["frame"],
                "pixels": [_top_left(clip, p) for p in penumbra["pixels"]],
                "pair": fitted["penumbra_pair"] + 1,
                "width": round(float(np.linalg.norm(edges[1] - edges[0])), 6),
            }
        report["size"] = size
    reference = record.get("reference")
    if reference and "result" in reference:
        result = reference["result"]
        sampled, rendered = np.array(result["sampled"]), np.array(result["rendered"])
        report["reference"] = {
            "frame": reference["frame"],
            "pixels": [_top_left(clip, p) for p in reference["pixels"]],
            "albedo": reference["albedo"],
            "ambient": reference["ambient"],
            "colour_space": result["colour_space"],
            "colour_space_from": result["colour_space_from"],
            "frames": result["frames"],
            "render_frame": result["render_frame"],
            "points": result["points"],
            "sampled": _rounded(sampled),
            "frame_spread": _rounded(result["frame_spread"]),
            "other": _rounded(result.get("other", [0.0, 0.0, 0.0])),
            "rendered": _rounded(rendered),
            "difference": _rounded(rendered - sampled),
            "difference_pct": _rounded(100 * (rendered - sampled) / sampled, 3),
        }
    environment = record.get("environment")
    if environment:
        report["environment"] = {
            "path": environment["file"],
            "size": environment["size"],
            "frames": environment["frames"],
            "seen_pct": round(100 * environment["seen"], 2),
            "centre": _rounded(_to_scene(scene, [environment["centre_solve"]])[0]),
            "mean": _rounded(environment["mean"]),
            "preview": str(preview_path(environment["file"])),
        }
        if "irradiance" in environment:
            report["environment"]["irradiance"] = {
                part: _rounded(values) for part, values in environment["irradiance"].items()
            }
        if environment.get("key_solve"):
            elevation, azimuth = _degrees(_key_direction(scene, record))
            report["environment"]["brightest"] = {
                "elevation_deg": elevation,
                "azimuth_deg": azimuth,
                "colour": _rounded(environment["key_colour"]),
            }
    return report


def _soft_report(scene, record, soft):
    """The soft light: the strength of the environment's seen and unseen
    parts, and the soft key."""
    out = {
        "key_share": soft["key"],
        "seen": _rounded(soft["seen"]),
        "fill": _rounded(soft["fill"]),
        "from": soft["from"],
    }
    if soft["key"] > 0:
        direction = _key_direction(scene, record)
        elevation, azimuth = _degrees(direction)
        out["key"] = {
            "direction": _rounded(direction),
            "elevation_deg": elevation,
            "azimuth_deg": azimuth,
            "angle_deg": SOFT_KEY_DEG,
            "colour": _rounded(soft["colour"]),
            "strength": round(float(soft["strength"]), 6),
            "strength_unit": "W/m2",
        }
    return out
