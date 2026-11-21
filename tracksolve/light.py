"""The key light and the world that light CG as the room lit the footage.

Shadow pairs, a point on a real object and its shadow on the surface, fit
a sun, a point or an area light. A penumbra's two edges set its size. A
reference region on a white or grey surface sets the key's colour and
strength and the world's colour, so a CG card of the same albedo renders
to the plate's value there. The environment is the plate projected onto
the proxy set and the holdouts, seen from above the surface.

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
from blender_tools import plate as plates
from blender_tools.footage import SCENE_LINEAR, Frames, write_panorama
from blender_tools.lens import sample
from blender_tools.lens_maps import clip_lens, read_image, sequence_files
from blender_tools.sheet import changed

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
    environment["image"] = image.name
    return image


def _world(scene, tint, image=None, turn=None):
    """The world: tint, or the environment image times tint, at strength 1.
    turn, a 3x3 rotation, turns the scene's directions to the image's."""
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
    return world


def _world_turn(scene, record):
    baked = np.asarray(record["environment"]["turn"], float)
    return baked @ _turn(scene).T


def apply_light(scene, clip):
    """Make the key light and the world from what the light step stored,
    or the fixed sun and the grey world without it."""
    record = stored(scene, LIGHT_KEY)
    fitted = (record or {}).get("fitted")
    light = _scene_light(scene, record) if fitted else _default_light(scene, clip)
    _key(scene, light)
    image = _environment_image(scene, record)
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


def _plate_frames(clip):
    """The clip's frame files and the reader of their colour space, which
    plate.json names, or the clip's own setting for a clip that is not a
    plate."""
    files = sequence_files(clip)
    plate = plates.read(files[0])
    if plate:
        return files, Frames(plate["plate"]["colour_space"]), "plate.json"
    return files, Frames(clip.colorspace_settings.name), "clip"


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
    files, reader, source = _plate_frames(clip)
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
        _world(scene, (0.0, 0.0, 0.0))
        lit = _card_render(scene, points, plate["render_frame"], path)
        if (lit <= 1e-6).any():
            raise ValueError(
                "the key light does not reach the reference region: it lies in a shadow"
            )
        ambient = np.zeros(3)
        if share > 0:
            key.hide_render = True
            _world(scene, (1.0, 1.0, 1.0), image, turn)
            ambient = _card_render(scene, points, plate["render_frame"], path)
            key.hide_render = False
            if (ambient <= 1e-9).any():
                raise ValueError("the world does not reach the reference region")
        scaled = (1 - share) * target / lit
        strength = float(scaled.max())
        tint = share * target / ambient if share > 0 else np.zeros(3)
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
        "key_only": (lit * scaled).tolist(),
        "rendered": rendered.tolist(),
    }
    return {**record, "fitted": fitted, "reference": {**reference, "result": result}}


def _finish(scene, clip, record):
    """Fit record's light, calibrate it on its reference when it has one,
    and store and apply it. Leaves the scene as it was when a step
    refuses."""
    before = stored(scene, LIGHT_KEY)
    try:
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
    """Forget the pairs, the penumbra and the reference, and go back to the
    fixed sun. Keeps the environment."""
    record = _record(scene)
    for key in ("pairs", "type", "fitted", "penumbra", "reference"):
        record.pop(key, None)
    store(scene, LIGHT_KEY, record if record else None)
    apply_light(scene, clip)
    return light_report(scene, clip)


def set_penumbra(scene, clip, frame, inner, outer):
    """Size the light from one penumbra: inner and outer are its edges on
    frame, origin bottom left, on the shadow of the pair nearest them."""
    _check(scene, clip, frame)
    record = _record(scene)
    _needs_pairs(record)
    points = _on_surface(scene, clip, frame, [inner, outer])
    if np.linalg.norm(points[1] - points[0]) <= 1e-12:
        raise ValueError("the penumbra's inner and outer edge are the same point")
    record["penumbra"] = {
        "frame": int(frame),
        "pixels": [[float(v) for v in inner], [float(v) for v in outer]],
        "points": _to_solve(scene, points).tolist(),
    }
    return _finish(scene, clip, record)


def set_reference(scene, clip, frame, pixels, albedo=ALBEDO, ambient=AMBIENT_SHARE):
    """Set the key's colour and strength and the world's colour from a
    region clicked around on frame, origin bottom left, on a surface of
    albedo: ambient of the card's light comes from the world."""
    _check(scene, clip, frame)
    if not 0 < albedo <= 1:
        raise ValueError(f"the albedo is above 0 and at most 1, not {albedo:g}")
    if not 0 <= ambient < 1:
        raise ValueError(f"the ambient share is from 0 to below 1, not {ambient:g}")
    record = _record(scene)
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
    files, reader, _ = _plate_frames(clip)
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
    weights = panorama.solid_angles(width, height).ravel()
    mean = (rgb[seen] * weights[seen, None]).sum(axis=0) / weights[seen].sum()
    rgb[~seen] = mean
    return rgb.reshape(height, width, 3), float(weights[seen].sum() / weights.sum()), frames, centre


def bake_environment(scene, clip, path):
    """Bake the environment to path, an EXR, and make it the world, tinted
    by the reference when there is one."""
    reason = light_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    if clip.source != "SEQUENCE":
        raise ValueError("the clip is a movie: make a plate of it with bin/ingest and track that")
    record = _record(scene)
    rgb, seen, frames, centre = _bake(scene, clip)
    path = Path(path)
    staged = path.with_name(f".{path.stem}-baking{path.suffix}")
    image = tag(write_panorama(staged, rgb), LIGHT)
    record["environment"] = {
        "file": str(path),
        "staged": str(staged),
        "image": image.name,
        "size": list(PANORAMA),
        "frames": frames,
        "seen": seen,
        "centre_solve": _to_solve(scene, [centre])[0].tolist(),
        "turn": _turn(scene).tolist(),
        "mean": rgb.reshape(-1, 3).mean(axis=0).tolist(),
    }
    try:
        if record.get("pairs"):
            return _finish(scene, clip, record)
        store(scene, LIGHT_KEY, record)
        apply_light(scene, clip)
        return light_report(scene, clip)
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


def light_step(scene, clip, step):
    """Run step, keep the environment it baked, and return the light's
    report. When step refuses, delete what it baked and raise."""
    try:
        step()
    except ValueError:
        drop_environment(scene)
        raise
    keep_environment(scene)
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
    report = {"units": units, "fitted": False}
    fitted = record.get("fitted")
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
        }
    return report
