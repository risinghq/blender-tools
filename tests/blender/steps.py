"""Run the surface steps on a solved .blend and print what each did.

blender -b SOLVED.blend -P steps.py -- STEPS_JSON

STEPS_JSON is a list of [name, *arguments]. Prints "STEPS " and a list
with, for each step, its result or the message it refused with. The
"state" step records everything the steps may change, "cameras" the
scene camera's world matrix on every frame, and "detach" stops the scene
camera following the solve, "unsolved_click" moves the stored clicked
scale to a frame the solve has no camera for, "tilt" turns the stored
surface about its X axis, "footage" points the clip at other images of
the same shot, and "save" writes a copy beside the file.
"gravity" sets the scene's gravity, "place" takes a dropped body out of
the simulation and stands it on the surface at a point, "fall" moves one
past the surface's edge and bakes the drop again, "matte" stands a
grey diffuse cube on the surface, "grainless" sets the render up with
no grain, "lamp" adds a sun of the scene's own,
not the light step's, "pixels" projects points through the
scene camera, "render" writes
frames of the composite, with objects hidden from it, and "lowest" gives
each dropped body's points nearest a plane, "volume" sums the dropped
meshes' volumes. "legacy" drops a body the
way bin/drop did when its role was "cube", and "roles" counts the
objects, meshes, materials and collections of each role. "own_cube" adds
an object of the user's and saves in place, and "leftovers" lists what
Smoke, Sand, Liquid and Drape left behind.
"""

import json
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender_tools.core import contract  # noqa: E402
from blender_tools.core.footage import SRGB, Frames  # noqa: E402
from blender_tools.core.lens_maps import clip_lens  # noqa: E402
from blender_tools.core.scene import (  # noqa: E402
    DRAPE_COLLIDER,
    DROP_KEY,
    DROPPED,
    DROPPED_BEFORE,
    GRAIN_KEY,
    ROLE_KEY,
    SCALE_KEY,
    SURFACE,
    SURFACE_KEY,
    store,
    stored,
    tag,
    tagged,
)
from blender_tools.platecomp.grain_nodes import plate_grain  # noqa: E402
from blender_tools.platecomp.render import setup_render  # noqa: E402
from blender_tools.setbuild.densify import densify  # noqa: E402
from blender_tools.setbuild.layout import add_holdout, remove_holdout, set_proxies  # noqa: E402
from blender_tools.setbuild.surface import (  # noqa: E402
    clicked_scale,
    find_surface,
    orient,
    pick_surface,
    rectangle_surface,
    set_scale,
    set_surface,
)
from blender_tools.simulate.drop import (  # noqa: E402
    _bake,
    _rigid_world,
    drop_cubes,
    drop_objects,
)


def state(scene, clip):
    return {
        "objects": {
            o.name: {
                "parent": o.parent.name if o.parent else None,
                "matrix": np.round(np.array(o.matrix_world), 6).tolist(),
            }
            for o in bpy.data.objects
        },
        "counts": {
            kind: len(getattr(bpy.data, kind))
            for kind in ("meshes", "materials", "collections", "lights", "node_groups")
        },
        "properties": {
            k: str(scene[k]) for k in sorted(scene.keys()) if k.startswith("tracksolve_")
        },
        "units": scene.unit_settings.system,
        "rigid_body": scene.rigidbody_world is not None,
        "engine": scene.render.engine,
        "selected": sorted(t.name for t in clip.tracking.tracks if t.select),
        "tracks": sorted(t.name for t in clip.tracking.tracks),
        "frame": scene.frame_current,
    }


def cameras(scene, clip):
    rows = []
    for frame in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(frame)
        rows.append(np.array(scene.camera.matrix_world).tolist())
    return rows


def detach(scene, clip):
    for con in list(scene.camera.constraints):
        if con.type == "CAMERA_SOLVER":
            scene.camera.constraints.remove(con)


def unsolved_click(scene, clip):
    """Move the stored clicked scale to a frame with no solved camera, so
    the next refit cannot cast its points again."""
    store(scene, SCALE_KEY, {**stored(scene, SCALE_KEY), "frame": scene.frame_end + 100})


def tilt(scene, clip, degrees):
    """Turn the stored surface degrees about its X axis and orient the scene
    on it, as a plane fitted that far off would."""
    surface = stored(scene, SURFACE_KEY)
    a = np.radians(degrees)
    turn = np.eye(4)
    turn[1:3, 1:3] = [[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]
    matrix = turn @ np.array(surface["measured"]["matrix"])
    measured = {**surface["measured"], "matrix": matrix.tolist()}
    store(scene, SURFACE_KEY, {**surface, "measured": measured})
    return orient(scene, clip)["surface"]


def rect(scene, clip, clicks, size):
    """rectangle_surface on corners given in pixels from the top left."""
    height = clip.size[1]
    clicks = {int(f): [(x, height - y) for x, y in c] for f, c in clicks.items()}
    return rectangle_surface(scene, clip, clicks, size)


def footage(scene, clip, path):
    """Point the clip at the image sequence whose first image is path: the
    same camera path rendered another way."""
    clip.filepath = str(path)
    return clip.filepath


def lamp(scene, clip, strength):
    """Add an untagged sun shining straight down at strength, as a lamp
    left in a user's scene is."""
    data = bpy.data.lights.new("Lamp", "SUN")
    data.energy = strength
    obj = bpy.data.objects.new("Lamp", data)
    scene.collection.objects.link(obj)
    return obj.name


def save(scene, clip, name):
    path = str(Path(bpy.data.filepath).with_name(name))
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    return path


def own_cube(scene, clip, name, point, size):
    """Stand an untagged cube of size, an object of the user's, on the
    surface at point, and save the file in place."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = (point[0], point[1], size / 2)
    bpy.ops.wm.save_mainfile()
    return name


def leftovers(scene, clip):
    """What Smoke, Sand, Liquid and Drape left in the file: blocks with
    their roles, their keys, Fluid and Drape Collider modifiers, and objects
    hidden from the render."""
    made = (contract.SMOKE, contract.SAND_STEP, contract.LIQUID, contract.DRAPE_STEP)
    roles = {r for s in made for r in s.roles}
    keys = [k for s in made for k in s.keys]
    kinds = ("objects", "meshes", "materials", "node_groups", "actions", "collections")
    return {
        "blocks": [
            b.name for kind in kinds for b in getattr(bpy.data, kind) if b.get(ROLE_KEY) in roles
        ],
        "keys": [k for k in keys if k in scene],
        "fluid": [o.name for o in bpy.data.objects for m in o.modifiers if m.type == "FLUID"],
        "drape": [o.name for o in bpy.data.objects if DRAPE_COLLIDER in o.modifiers],
        # Blender's cloth assets nest groups that a clear must not strand.
        "untagged": sorted(g.name for g in bpy.data.node_groups if ROLE_KEY not in g),
        "hidden": [o.name for o in bpy.data.objects if o.hide_render],
    }


def holdout(scene, clip, frame, pixels, shape, height=None, top=None, name=None, on=None):
    """add_holdout on clicks given in pixels from the top left."""
    flip = clip.size[1]
    pixels = [(x, flip - y) for x, y in pixels]
    if top is not None:
        top = (top[0], (top[1][0], flip - top[1][1]))
    return add_holdout(scene, clip, frame, pixels, shape, height, top, name, on)


def gravity(scene, clip, vector):
    scene.gravity = vector
    return list(scene.gravity)


def place(scene, clip, name, point):
    """Take the dropped body name out of the simulation, upright, its
    lowest point on the surface at point."""
    contract._free_bake(scene)
    obj = bpy.data.objects[name]
    scene.rigidbody_world.collection.objects.unlink(obj)
    obj.rotation_quaternion = (1, 0, 0, 0)
    obj.location = (point[0], point[1], obj.dimensions[2] / 2)
    scene.frame_set(scene.frame_start)
    return [round(v, 6) for v in obj.location]


def fall(scene, clip, name, height):
    """Move the dropped body name, upright, past the surface plane's +X
    edge by its own size, height above the surface, and bake the drop
    again with it still in the simulation."""
    contract._free_bake(scene)
    surface = tagged(SURFACE)[0]
    edge = max((surface.matrix_world @ Vector(c)).x for c in surface.bound_box)
    obj = bpy.data.objects[name]
    obj.rotation_quaternion = (1, 0, 0, 0)
    obj.location = (edge + obj.dimensions[0], surface.matrix_world.translation.y, height)
    _bake(scene, _rigid_world(scene))
    return [round(v, 6) for v in obj.location]


def matte(scene, clip, name, point, size, turn, albedo):
    """Stand a dropped cube of size and a diffuse grey albedo on the
    surface at point, turned turn radians about Z, and set the render up."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    mesh = tag(bpy.data.meshes.new(name), DROPPED)
    bm.to_mesh(mesh)
    bm.free()
    mat = tag(bpy.data.materials.new(name), DROPPED)
    nodes = mat.node_tree.nodes
    nodes.clear()
    diffuse = nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (albedo, albedo, albedo, 1.0)
    output = nodes.new("ShaderNodeOutputMaterial")
    mat.node_tree.links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])
    mesh.materials.append(mat)
    obj = tag(bpy.data.objects.new(name, mesh), DROPPED)
    scene.collection.objects.link(obj)
    obj.location = (point[0], point[1], size / 2)
    obj.rotation_euler = (0.0, 0.0, turn)
    setup_render(scene, clip)
    return obj.name


def glass(scene, clip, name):
    """Turn the object name into clear glass that bends no ray: IOR 1,
    roughness 0. Through it a ray goes on to what lies behind unchanged."""
    mat = bpy.data.objects[name].active_material
    nodes = mat.node_tree.nodes
    nodes.clear()
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    bsdf.inputs["Transmission Weight"].default_value = 1.0
    bsdf.inputs["Roughness"].default_value = 0.0
    bsdf.inputs["IOR"].default_value = 1.0
    output = nodes.new("ShaderNodeOutputMaterial")
    mat.node_tree.links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])


def grainless(scene, clip):
    """Store a grain of no amplitude for the clip's footage and set the
    render up again, so the comp adds no grain to the CG."""
    store(scene, GRAIN_KEY, {**plate_grain(scene, clip), "amplitude": 0.0})
    setup_render(scene, clip)


def masks(scene, clip, paths):
    """Each grey PNG's first channel, bottom row first, saved beside it as
    .npy."""
    saved = []
    for path in map(Path, paths):
        image = bpy.data.images.load(str(path))
        image.colorspace_settings.name = "Non-Color"
        values = np.empty(len(image.pixels), np.float32)
        image.pixels.foreach_get(values)
        np.save(path.with_suffix(".npy"), values.reshape(image.size[1], image.size[0], 4)[..., 0])
        bpy.data.images.remove(image)
        saved.append(str(path.with_suffix(".npy")))
    return saved


def holdout_matte(scene, clip, name):
    """What the holdout named name shows the camera: whether it catches
    shadows, and the mask file its material reads on each frame."""
    obj = bpy.data.objects[name]
    material = obj.active_material
    tex = next(n for n in material.node_tree.nodes if n.bl_idname == "ShaderNodeTexImage")
    files = {}
    for frame in (scene.frame_start, (scene.frame_start + scene.frame_end) // 2, scene.frame_end):
        scene.frame_set(frame)
        # Under -b only the depsgraph's copy of the image user follows the
        # frame; the original's frame_current stays 0.
        depsgraph = bpy.context.evaluated_depsgraph_get()
        user = material.evaluated_get(depsgraph).node_tree.nodes[tex.name].image_user
        files[frame] = tex.image.filepath_from_user(image_user=user)
    return {"catcher": obj.is_shadow_catcher, "source": tex.image.source, "files": files}


def pixels(scene, clip, frame, points):
    """Where the scene camera on frame shows points, in the clip's pixels
    from the top left."""
    scene.frame_set(frame)
    shown, _ = clip_lens(clip).project(np.array(scene.camera.matrix_world), np.asarray(points))
    return [[float(x), clip.size[1] - float(y)] for x, y in shown]


def render(scene, clip, frames, name, hidden=(), percentage=50, samples=8, linear=False):
    """Render frames of the composite to NAME_FRAME.png beside the file,
    and its RGBA pixels, bottom row first, to NAME_FRAME.npy, with the
    objects hidden not rendered. With linear, the .npy holds the
    scene-linear RGB instead."""
    folder = Path(bpy.data.filepath).parent
    for obj in hidden:
        bpy.data.objects[obj].hide_render = True
    scene.render.resolution_percentage = percentage
    scene.cycles.samples = samples
    scene.cycles.seed = 0
    paths = []
    for frame in frames:
        scene.frame_set(frame)
        path = folder / f"{name}_{frame}.png"
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        if linear:
            np.save(path.with_suffix(".npy"), Frames(SRGB).read(path))
            paths.append(str(path.with_suffix(".npy")))
            continue
        image = bpy.data.images.load(str(path))
        pixels = np.empty(len(image.pixels), np.float32)
        image.pixels.foreach_get(pixels)
        np.save(path.with_suffix(".npy"), pixels.reshape(image.size[1], image.size[0], 4))
        bpy.data.images.remove(image)
        paths.append(str(path.with_suffix(".npy")))
    for obj in hidden:
        bpy.data.objects[obj].hide_render = False
    return paths


def lowest(scene, clip, point, normal):
    """Each dropped body's signed distance, at its deepest vertex on the
    last frame, from the plane through point with normal."""
    scene.frame_set(scene.frame_end)
    out = {}
    for obj in tagged(DROPPED):
        m = np.array(obj.matrix_world)
        v = np.array([list(p.co) for p in obj.data.vertices]) @ m[:3, :3].T + m[:3, 3]
        out[obj.name] = float(((v - point) @ np.asarray(normal)).min())
    scene.frame_set(scene.frame_start)
    return out


def volume(scene, clip):
    """The summed volume of the dropped bodies' meshes, in the world."""
    total = 0.0
    for obj in tagged(DROPPED):
        if obj.type == "MESH":
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            bm.transform(obj.matrix_world)
            total += bm.calc_volume(signed=True)
            bm.free()
    return total


def legacy(scene, clip, name):
    """Save a copy NAME.blend with one rigid-body cube in a collection,
    with its mesh and material, all of the role DROPPED_BEFORE, and the
    drop stored."""
    collection = tag(bpy.data.collections.new("Dropped Cubes"), DROPPED_BEFORE)
    scene.collection.children.link(collection)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=0.1)
    mesh = tag(bpy.data.meshes.new("Dropped Cube"), DROPPED_BEFORE)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(tag(bpy.data.materials.new("Dropped Cube 1"), DROPPED_BEFORE))
    obj = tag(bpy.data.objects.new("Cube 01", mesh), DROPPED_BEFORE)
    collection.objects.link(obj)
    _rigid_world(scene).collection.objects.link(obj)
    obj.location = (0.0, 0.0, 0.05)
    store(scene, DROP_KEY, {"count": 1})
    return save(scene, clip, f"{name}.blend")


def roles(scene, clip):
    kinds = ("objects", "meshes", "materials", "collections")
    out = {}
    for kind in kinds:
        for block in getattr(bpy.data, kind):
            role = block.get(ROLE_KEY)
            if role in (DROPPED, DROPPED_BEFORE):
                out.setdefault(role, {}).setdefault(kind, 0)
                out[role][kind] += 1
    return out


def library(scene, clip, name):
    """Write NAME.blend beside the file with a collection Mix of a cube, a
    ball, a cone and a ring, and nothing of them in this file."""
    collection = bpy.data.collections.new("Mix")
    shapes = {
        "Cube": lambda bm: bmesh.ops.create_cube(bm, size=0.2),
        "Ball": lambda bm: bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.1),
        "Cone": lambda bm: bmesh.ops.create_cone(
            bm, cap_ends=True, segments=16, radius1=0.1, radius2=0.0, depth=0.2
        ),
    }
    for shape, build in shapes.items():
        bm = bmesh.new()
        build(bm)
        mesh = bpy.data.meshes.new(shape)
        bm.to_mesh(mesh)
        bm.free()
        collection.objects.link(bpy.data.objects.new(shape, mesh))
    curve = bpy.data.curves.new("Ring", "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = 0.03
    spline = curve.splines.new("NURBS")
    spline.points.add(7)
    for i, point in enumerate(spline.points):
        a = i * np.pi / 4
        point.co = (0.1 * np.cos(a), 0.1 * np.sin(a), 0.0, 1.0)
    spline.use_cyclic_u = True
    collection.objects.link(bpy.data.objects.new("Ring", curve))
    path = Path(bpy.data.filepath).with_name(f"{name}.blend")
    bpy.data.libraries.write(str(path), {collection}, fake_user=True)
    objects = list(collection.objects)
    bpy.data.batch_remove([*objects, *(o.data for o in objects), collection])
    return str(path)


STEPS = {
    "surface": lambda s, c, names: set_surface(s, c, names),
    "scale": lambda s, c, a, b, length: set_scale(s, c, [a, b], length),
    "drop": lambda s, c, count, size, height, seed: drop_cubes(s, c, count, size, height, seed),
    "objects": lambda s, c, count, size, height, seed, **kw: drop_objects(
        s, c, count, size, height, seed, **kw
    ),
    "proxy": lambda s, c, planes, margin, tracks=(), depth=None: set_proxies(
        s, c, planes, margin, tracks, depth
    ),
    "holdout": holdout,
    "unhold": lambda s, c, name: remove_holdout(s, c, name),
    "gravity": gravity,
    "place": place,
    "fall": fall,
    "matte": matte,
    "glass": glass,
    "grainless": grainless,
    "pixels": pixels,
    "masks": masks,
    "holdout_matte": holdout_matte,
    "render": render,
    "lowest": lowest,
    "volume": volume,
    "library": library,
    "legacy": legacy,
    "roles": roles,
    "own_cube": own_cube,
    "leftovers": leftovers,
    "find": lambda s, c, pick=None: find_surface(s, c, pick),
    "pick": lambda s, c, index: pick_surface(s, c, index),
    "densify": lambda s, c: densify(s, c, log=lambda line: None)[0],
    "clicked": lambda s, c, frame, pixels, length, preset=None: clicked_scale(
        s, c, frame, pixels, length, preset
    ),
    "clear": lambda s, c: contract.clear(s, *contract.AFTER_SOLVE),
    "detach": detach,
    "unsolved_click": unsolved_click,
    "tilt": tilt,
    "rect": rect,
    "footage": footage,
    "save": save,
    "lamp": lamp,
    "state": state,
    "cameras": cameras,
}


def main():
    steps = json.loads(sys.argv[sys.argv.index("--") + 1])
    scene = bpy.context.scene
    clip = scene.active_clip
    out = []
    for name, *args in steps:
        kwargs = args.pop() if args and isinstance(args[-1], dict) and name == "objects" else {}
        try:
            out.append({"step": name, "result": STEPS[name](scene, clip, *args, **kwargs)})
        except ValueError as e:
            out.append({"step": name, "refused": str(e)})
    print("STEPS " + json.dumps(out))


main()
