"""The proxy set and the holdouts: meshes that stand in for the real room.

Each catches the shadows of what is dropped, hides what is behind it from
the camera, so the footage shows through there, and stops a dropped body.
The floor proxy is the surface plane, cut to the surface's outline. Walls
are ranked planes the user keeps, or planes through tracks the user names.
The room floor is a wide plane below the surface, so a body that falls off
the edge lands. A holdout is a box or a cylinder over a real object's footprint on the
surface. A matted holdout hides only what its matte covers, and catches no
shadows: Cycles hides everything behind a shadow catcher from the camera.

Both store what they measured in the solve's space, so orient() rebuilds
them in the scene whenever the surface or the scale changes.
"""

import bmesh
import bpy
import numpy as np
from mathutils import Matrix
from mathutils.geometry import convex_hull_2d

from ..core import contract, plane, rays
from ..core.lens_maps import clip_lens
from ..core.scene import (
    COLLISION_KEY,
    FOUND_KEY,
    HOLDOUT,
    HOLDOUT_KEY,
    HOLDOUT_MATTE,
    PROXY,
    PROXY_KEY,
    SCALE_KEY,
    SURFACE,
    SURFACE_KEY,
    camera_matrices,
    camera_refusal,
    cast_on_surface,
    reconstructed_cameras,
    scale_factor,
    scene_matrix,
    solved_points,
    solver_camera,
    store,
    stored,
    tag,
    tagged,
)
from . import footprint

MARGIN = 0.05
CLICKS = {
    "box": ((3, 4), "3 or 4 footprint corners"),
    "cylinder": ((2, 3), "its centre and a rim point, or 3 rim points"),
}
SHAPES = tuple(CLICKS)
CYLINDER_SEGMENTS = 32
SURFACE_COLOUR = (0.25, 0.65, 1.0, 0.35)
PROXY_COLOUR = (0.95, 0.55, 0.15, 0.3)
HOLDOUT_COLOUR = (0.85, 0.2, 0.55, 0.3)
LEVEL = 0.7071
FLOOR_SPAN = 5


def _ring(points_xy):
    points_xy = np.asarray(points_xy, float)
    return points_xy[convex_hull_2d(points_xy.tolist())]


def _floor_ring(scene, measured):
    """The surface plane's outline on Z = 0 in the scene: the surface's
    outline grown by the proxy set's margin, or without a proxy set the
    rectangle around it. A clicked outline is the surface's own edge, so
    it stays as clicked."""
    factor = scale_factor(scene)
    if measured.get("outlined"):
        return (np.asarray(measured["outline"], float) * factor).tolist()
    proxies = stored(scene, PROXY_KEY)
    if not proxies:
        x0, x1, y0, y1 = (v * factor for v in measured["rectangle"])
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    outline = np.asarray(measured["outline"], float) * factor
    return _ring(footprint.grown(outline, proxies["margin_solve"] * factor)).tolist()


def _surface_plane(scene, ring):
    """The one mesh plane on Z = 0 that stands in for the real surface,
    the convex polygon ring."""
    found = tagged(SURFACE)
    if found:
        obj = found[0]
        obj.data.clear_geometry()
    else:
        obj = tag(bpy.data.objects.new("Surface", bpy.data.meshes.new("Surface")), SURFACE)
        scene.collection.objects.link(obj)
        obj.data.materials.append(_material(SURFACE, "Surface", SURFACE_COLOUR))
        obj.is_shadow_catcher = True
        obj.show_wire = True
        obj.show_transparent = True
    obj.data.from_pydata([(x, y, 0) for x, y in ring], [], [tuple(range(len(ring)))])
    obj.data.update()
    obj.matrix_world.identity()
    return obj


def _material(role, name, colour):
    found = tagged(role, bpy.data.materials)
    if found:
        return found[0]
    mat = tag(bpy.data.materials.new(name), role)
    mat.diffuse_color = colour
    return mat


def _stand_in(scene, role, name, mesh, colour, collision):
    """A shadow catcher named name, of mesh, that a drop makes a passive
    collider of the shape collision."""
    obj = tag(bpy.data.objects.new(name, mesh), role)
    tag(mesh, role)
    scene.collection.objects.link(obj)
    mesh.materials.append(_material(role, f"{role.title()}", colour))
    obj.is_shadow_catcher = True
    obj.show_wire = True
    obj.show_transparent = True
    obj[COLLISION_KEY] = collision
    return obj


def _remove(role):
    for obj in tagged(role):
        bpy.data.objects.remove(obj)
    for mesh in tagged(role, bpy.data.meshes):
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def _remove_mattes():
    for mat in tagged(HOLDOUT_MATTE, bpy.data.materials):
        bpy.data.materials.remove(mat)
    for image in tagged(HOLDOUT_MATTE, bpy.data.images):
        bpy.data.images.remove(image)


def _matte_material(record, colour):
    """The holdout's own material when the matte step tracked it: a camera
    ray takes the plate where the matte is 1 and passes through where it is
    0, and every other ray sees the stand-in. The matte is a sequence of
    masks named by scene frame, read in the render's window coordinates.

    A shadow catcher hides what is behind it from the camera whatever its
    material, so a matted holdout is not one and catches no shadows."""
    matte = record["matte"]
    first, last = matte["frames"]
    image = tag(bpy.data.images.load(f"{matte['folder']}{first:04}.png"), HOLDOUT_MATTE)
    image.source = "SEQUENCE"
    image.colorspace_settings.name = "Non-Color"
    mat = tag(bpy.data.materials.new(f"{record['name']} Matte"), HOLDOUT_MATTE)
    mat.diffuse_color = colour
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    surface = nodes["Principled BSDF"]
    surface.inputs["Base Color"].default_value = (*colour[:3], 1.0)
    coords = nodes.new("ShaderNodeTexCoord")
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    user = texture.image_user
    user.frame_start = first
    user.frame_offset = first - 1
    user.frame_duration = last - first + 1
    user.use_auto_refresh = True
    path = nodes.new("ShaderNodeLightPath")
    through = nodes.new("ShaderNodeBsdfTransparent")
    plate = nodes.new("ShaderNodeHoldout")
    matted = nodes.new("ShaderNodeMixShader")
    camera = nodes.new("ShaderNodeMixShader")
    links.new(coords.outputs["Window"], texture.inputs["Vector"])
    links.new(texture.outputs["Color"], matted.inputs[0])
    links.new(through.outputs[0], matted.inputs[1])
    links.new(plate.outputs[0], matted.inputs[2])
    links.new(path.outputs["Is Camera Ray"], camera.inputs[0])
    links.new(surface.outputs[0], camera.inputs[1])
    links.new(matted.outputs[0], camera.inputs[2])
    links.new(camera.outputs[0], nodes["Material Output"].inputs["Surface"])
    return mat


def _cameras_in_scene(scene, clip):
    matrices = camera_matrices(solver_camera(scene, clip), clip)
    return np.array([m[:3, 3] for m in matrices.values()])


def _wall(scene, clip, record, matrix, margin, eyes):
    solved = solved_points(scene, clip)
    points = plane.transform(matrix, np.array([solved[n] for n in record["tracks"]]))
    centroid, axes, flat = footprint.wall_points(points, eyes, margin)
    ring = footprint.on_plane(centroid, axes, _ring(flat))
    label = f"Plane {record['plane']}" if record["plane"] else f"Tracks {record['set']}"
    mesh = bpy.data.meshes.new(f"Proxy {label}")
    mesh.from_pydata(ring.tolist(), [], [tuple(range(len(ring)))])
    mesh.update()
    obj = _stand_in(scene, PROXY, mesh.name, mesh, PROXY_COLOUR, "MESH")
    extent = np.ptp(_ring(flat), axis=0)
    return obj, ring, centroid, axes, extent


def _room_floor(scene, ring, record):
    """The room's floor: a square plane record's depth below the surface,
    under the middle of ring, the surface plane's outline, and FLOOR_SPAN
    times the larger of its width and the depth on each side of it."""
    depth = record["depth_solve"] * scale_factor(scene)
    ring = np.asarray(ring, float)
    middle = (ring.min(axis=0) + ring.max(axis=0)) / 2
    half = FLOOR_SPAN * max(float(np.ptp(ring, axis=0).max()), depth)
    corners = [(-half, -half), (half, -half), (half, half), (-half, half)]
    mesh = bpy.data.meshes.new("Proxy Room Floor")
    mesh.from_pydata(
        [(middle[0] + x, middle[1] + y, -depth) for x, y in corners], [], [(0, 1, 2, 3)]
    )
    mesh.update()
    return _stand_in(scene, PROXY, mesh.name, mesh, PROXY_COLOUR, "MESH"), depth


def _facing(normal):
    if normal[2] > LEVEL:
        return "floor"
    if normal[2] < -LEVEL:
        return "ceiling"
    return "wall"


def _holdout_object(scene, record, matrix, factor):
    """The holdout's mesh object, with its origin at the middle of its
    shape, as Bullet's primitive shapes take it."""
    height = record["height_solve"] * factor
    base = record.get("base_solve", 0.0) * factor
    if record["kind"] == "cylinder":
        centre = plane.transform(matrix, [record["centre"]])[0]
        radius = record["radius_solve"] * factor
        bm = bmesh.new()
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            segments=CYLINDER_SEGMENTS,
            radius1=radius,
            radius2=radius,
            depth=height,
        )
        middle, turn, collision = centre[:2], 0.0, "CYLINDER"
    else:
        corners = plane.transform(matrix, record["corners"])[:, :2]
        middle = corners.mean(axis=0)
        side = corners[1] - corners[0]
        turn = float(np.arctan2(side[1], side[0]))
        c, s = np.cos(turn), np.sin(turn)
        local = (corners - middle) @ np.array([[c, -s], [s, c]])
        bm = bmesh.new()
        verts = [bm.verts.new((x, y, z)) for z in (-height / 2, height / 2) for x, y in local]
        n = len(local)
        bm.faces.new(verts[:n][::-1])
        bm.faces.new(verts[n:])
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((verts[i], verts[j], verts[n + j], verts[n + i]))
        collision = "BOX" if record["kind"] == "rectangle" else "CONVEX_HULL"
    mesh = bpy.data.meshes.new(record["name"])
    bm.to_mesh(mesh)
    bm.free()
    obj = _stand_in(scene, HOLDOUT, record["name"], mesh, HOLDOUT_COLOUR, collision)
    place = Matrix.Translation((middle[0], middle[1], base + height / 2))
    place = place @ Matrix.Rotation(turn, 4, "Z")
    obj.matrix_world = place
    obj.display_type = "WIRE"
    if "matte" in record:
        mesh.materials[0] = _matte_material(record, HOLDOUT_COLOUR)
        obj.is_shadow_catcher = False
    return obj


def rebuild(scene, clip):
    """Rebuild the surface plane, the wall proxies and the holdouts from
    what their steps stored, refresh the proxy set's report, and bump the
    set's revision so the light rebuilds on them."""
    _remove(PROXY)
    _remove(HOLDOUT)
    _remove_mattes()
    surface = stored(scene, SURFACE_KEY)
    if not surface or camera_refusal(scene, clip):
        return
    ring = _floor_ring(scene, surface["measured"])
    _surface_plane(scene, ring)
    matrix = scene_matrix(scene)
    factor = scale_factor(scene)
    proxies = stored(scene, PROXY_KEY)
    if proxies and proxies.get("room_floor"):
        obj, depth = _room_floor(scene, ring, proxies["room_floor"])
        proxies["room_floor"].update({"object": obj.name, "depth": round(depth, 6)})
    if proxies:
        eyes = _cameras_in_scene(scene, clip)
        margin = proxies["margin_solve"] * factor
        rows = []
        for record in proxies["planes"]:
            obj, ring, centroid, axes, extent = _wall(scene, clip, record, matrix, margin, eyes)
            rows.append(
                {
                    **record,
                    "facing": record["facing"] if record["plane"] else _facing(axes[2]),
                    "object": obj.name,
                    "size": [round(float(v), 6) for v in extent],
                    "centre": [round(float(v), 6) for v in centroid],
                    "normal": [round(float(v), 6) for v in axes[2]],
                    "outline": [[round(float(v), 6) for v in p] for p in ring],
                }
            )
        proxies.update({"margin": round(margin, 6), "planes": rows})
        store(scene, PROXY_KEY, proxies)
    for record in stored(scene, HOLDOUT_KEY) or []:
        _holdout_object(scene, record, matrix, factor)
    contract.set_changed(scene)
    bpy.context.view_layer.update()


def layout_refusal(scene, clip):
    """Why nothing can stand in for the room yet, or None."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if not stored(scene, SURFACE_KEY) or not tagged(SURFACE):
        return "Set a surface first"
    return None


def _tracks_refusal(scene, clip, tracks):
    surface = set(stored(scene, SURFACE_KEY)["measured"]["used"])
    solved = solved_points(scene, clip)
    for names in tracks:
        missing = [n for n in names if n not in solved]
        if missing:
            return f"no solved track named {missing[0]}"
        count = len(set(names))
        if count < plane.MIN_POINTS:
            return f"a plane takes {plane.MIN_POINTS} or more solved tracks ({count} given)"
        if len(set(names) & surface) > plane.MAX_SHARED * count:
            return "those tracks are the surface, which is the floor proxy already"
        try:
            plane.plane_through([solved[n] for n in names])
        except ValueError:
            return "those tracks lie on a line, which sets no plane"
    return None


def depth_record(scene, clip, depth, clicks, what="the room floor"):
    """The record of what lies a depth below the surface, from a depth in
    the scene's units, or from clicks (frame, edge, below): a pixel on the
    surface's edge and one straight below it, origin bottom left. None for
    neither. Refuses with ValueError."""
    if depth is not None and clicks is not None:
        raise ValueError(f"give {what} a depth or clicks, not both")
    if depth is not None:
        if depth <= 0:
            raise ValueError(f"{what}'s depth must be above 0")
        return {"from": "typed", "depth_solve": depth / scale_factor(scene)}
    if clicks is None:
        return None
    frame, edge, below = clicks
    measured = stored(scene, SURFACE_KEY)["measured"]
    edge_xy = _to_surface(measured, cast_on_surface(scene, clip, frame, [edge]))[0, :2]
    origin, ray = _top_ray(clip, measured, (frame, below))
    return {
        "from": "clicks",
        "depth_solve": footprint.depth_below(edge_xy, origin, ray),
        "frame": frame,
        "pixels": [list(map(float, edge)), list(map(float, below))],
    }


def proxy_refusal(scene, clip, planes, margin, tracks=(), floor_depth=None, floor_clicks=None):
    """Why the proxy set cannot be built from the ranked planes numbered
    planes, from 1, the planes through each list of track names in tracks,
    and the room floor set_proxies takes, or None."""
    reason = layout_refusal(scene, clip)
    if reason:
        return reason
    if margin < 0:
        return "the margin cannot be below 0"
    try:
        depth_record(scene, clip, floor_depth, floor_clicks)
    except ValueError as e:
        return str(e)
    reason = _tracks_refusal(scene, clip, tracks)
    if reason or not planes:
        return reason
    found = stored(scene, FOUND_KEY)
    if not found or "planes" not in found:
        return "Find the surface first: walls come from its ranked planes"
    count = len(found["planes"])
    surface = set(stored(scene, SURFACE_KEY)["measured"]["used"])
    solved = solved_points(scene, clip)
    for number in planes:
        if not 1 <= number <= count:
            return f"pick planes from 1 to {count}, not {number}"
        tracks = found["planes"][number - 1]["tracks"]
        if len(set(tracks) & surface) > plane.MAX_SHARED * len(tracks):
            return f"plane {number} is the surface, which is the floor proxy already"
        if sum(n in solved for n in tracks) < plane.MIN_POINTS:
            return f"plane {number} has fewer than {plane.MIN_POINTS} solved tracks"
    if len(set(planes)) != len(planes):
        return "each plane can be kept once"
    return None


def set_proxies(
    scene, clip, planes=(), margin=MARGIN, tracks=(), floor_depth=None, floor_clicks=None
):
    """Make the surface the floor proxy, cut to its outline grown by margin,
    in the scene's units, and the ranked planes numbered planes, from 1,
    and the plane through each list of track names in tracks, wall
    proxies, each cut to its tracks' outline grown by margin and carried
    down to the surface. A room floor goes floor_depth below the surface,
    in the scene's units, or as deep as floor_clicks (frame, edge, below)
    show: a pixel on the surface's edge and one on the room's floor
    straight below it, origin bottom left.

    Replaces the proxy set. Refuses with ValueError and changes nothing
    when a step cannot run."""
    planes = [int(p) for p in planes]
    tracks = [list(dict.fromkeys(names)) for names in tracks]
    reason = proxy_refusal(scene, clip, planes, margin, tracks, floor_depth, floor_clicks)
    if reason:
        raise ValueError(reason)
    room = depth_record(scene, clip, floor_depth, floor_clicks)
    found = stored(scene, FOUND_KEY) or {"planes": []}
    records = []
    for number in planes:
        row = found["planes"][number - 1]
        records.append({"plane": number, "facing": row["facing"], "tracks": row["tracks"]})
    for number, names in enumerate(tracks, 1):
        records.append({"plane": None, "set": number, "facing": None, "tracks": names})
    contract.clear(scene, contract.DROP)
    store(
        scene,
        PROXY_KEY,
        {
            "margin_solve": margin / scale_factor(scene),
            "margin": margin,
            "planes": records,
            "room_floor": room,
        },
    )
    rebuild(scene, clip)
    return proxy_report(scene)


def clear_proxies(scene, clip):
    """Remove the wall proxies and give the surface plane back the
    rectangle around the surface."""
    reason = layout_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    contract.clear(scene, contract.DROP)
    store(scene, PROXY_KEY, None)
    rebuild(scene, clip)
    return proxy_report(scene)


def proxy_report(scene):
    """The proxy set in the scene's units, or None without one."""
    proxies = stored(scene, PROXY_KEY)
    surface = tagged(SURFACE)
    floor = None
    if surface:
        ring = [list(v.co)[:2] for v in surface[0].data.vertices]
        x, y = np.array(ring).T
        area = float(abs(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2)
        floor = {
            "object": surface[0].name,
            "area": round(area, 6),
            "outline": [[round(v, 6) for v in p] for p in ring],
        }
    if not proxies:
        return {"kept": False, "floor": floor, "room_floor": None, "planes": []}
    return {
        "kept": True,
        "units": _units(scene),
        "margin": proxies["margin"],
        "floor": floor,
        "room_floor": {
            k: v for k, v in (proxies.get("room_floor") or {}).items() if k != "depth_solve"
        }
        or None,
        "planes": [
            {**{k: v for k, v in p.items() if k != "tracks"}, "points": len(p["tracks"])}
            for p in proxies["planes"]
        ],
    }


def _units(scene):
    return "metres" if stored(scene, SCALE_KEY) else "solve units"


def holdout_refusal(scene, clip, frame, pixels, shape, height=None, top=None, on=None, name=None):
    """Why the holdout cannot be added, or None. pixels None checks all but
    the clicks, before they are made."""
    reason = layout_refusal(scene, clip)
    if reason:
        return reason
    if on is not None:
        if on not in holdout_names(scene):
            return f"no holdout named {on} to stand on"
        if on == name or name in _below(scene, on):
            return f"{name} cannot stand on {on}, which stands on it"
    if shape not in SHAPES:
        return f"the shape is box or cylinder, not {shape}"
    cameras = reconstructed_cameras(clip)
    if frame not in cameras:
        return f"frame {frame} has no solved camera"
    if pixels is not None and len(pixels) not in CLICKS[shape][0]:
        return f"a {shape} takes {CLICKS[shape][1]} ({len(pixels)} given)"
    if top is None and (height is None or height <= 0):
        return "Enter the object's height, above 0, or click its top edge on a second frame"
    if top is not None and top[0] not in cameras:
        return f"frame {top[0]} has no solved camera"
    return None


def _to_surface(measured, points):
    return plane.transform(np.array(measured["matrix"]), points)


def _from_surface(measured, points_xy):
    matrix = np.linalg.inv(np.array(measured["matrix"]))
    flat = np.c_[np.asarray(points_xy, float), np.zeros(len(points_xy))]
    return plane.transform(matrix, flat)


def _top_ray(clip, measured, top):
    frame, pixel = top
    matrix = reconstructed_cameras(clip)[frame]
    ray = rays.directions(matrix, clip_lens(clip), [pixel])[0]
    surface = np.array(measured["matrix"])
    return plane.transform(surface, [matrix[:3, 3]])[0], surface[:3, :3] @ ray


def _below(scene, name):
    """The names of the holdouts under the one named name, nearest first."""
    records = {r["name"]: r for r in stored(scene, HOLDOUT_KEY) or []}
    chain = []
    while records.get(name, {}).get("on") in records and name not in chain:
        name = records[name]["on"]
        chain.append(name)
    return chain


def _top_of(scene, name):
    """The height of the top of the holdout named name over the surface, in
    solve units."""
    record = next(r for r in stored(scene, HOLDOUT_KEY) if r["name"] == name)
    return record.get("base_solve", 0.0) + record["height_solve"]


def _holdout_record(scene, clip, frame, pixels, shape, height, top, name, on):
    measured = stored(scene, SURFACE_KEY)["measured"]
    base = _top_of(scene, on) if on else 0.0
    hits = cast_on_surface(scene, clip, frame, pixels, base)
    flat = _to_surface(measured, hits)[:, :2]
    factor = scale_factor(scene)
    record = {"name": name, "frame": frame, "pixels": [list(map(float, p)) for p in pixels]}
    if on:
        record.update({"on": on, "base_solve": base})
    if shape == "box":
        corners = footprint.box_footprint(flat)
        record.update(
            {
                "kind": "rectangle" if len(pixels) == 3 else "quad",
                "corners": _from_surface(measured, corners).tolist(),
            }
        )
        outline = ("box", corners)
    else:
        centre, radius = footprint.circle_footprint(flat)
        record.update(
            {
                "kind": "cylinder",
                "centre": _from_surface(measured, [centre])[0].tolist(),
                "radius_solve": radius,
            }
        )
        outline = ("cylinder", (centre, radius))
    if top is not None:
        origin, ray = _top_ray(clip, measured, top)
        record["height_solve"] = footprint.top_height(origin, ray, outline, base)
        record["top"] = {"frame": top[0], "pixel": list(map(float, top[1]))}
    else:
        record["height_solve"] = height / factor
    return record


def add_holdout(scene, clip, frame, pixels, shape="box", height=None, top=None, name=None, on=None):
    """Mark a real object as a holdout: a box over the footprint whose
    corners are pixels on frame, origin bottom left, or a cylinder over the
    round one, as tall as height in the scene's units or as the top edge
    clicked at top, (frame, pixel), says. It stands on the surface, or on
    the top of the holdout named on, where its footprint is clicked: a
    stack of real objects is a stack of holdouts.

    A holdout of the same name is replaced. Refuses with ValueError and
    changes nothing when a step cannot run."""
    records = stored(scene, HOLDOUT_KEY) or []
    name = name or _next_name(records)
    reason = holdout_refusal(scene, clip, frame, pixels, shape, height, top, on, name)
    if reason:
        raise ValueError(reason)
    record = _holdout_record(scene, clip, frame, pixels, shape, height, top, name, on)
    records = [r for r in records if r["name"] != name] + [record]
    contract.clear(scene, contract.DROP)
    store(scene, HOLDOUT_KEY, records)
    rebuild(scene, clip)
    return holdout_report(scene, name)


def _next_name(records):
    taken = {r["name"] for r in records}
    number = 1
    while f"Holdout {number}" in taken:
        number += 1
    return f"Holdout {number}"


def remove_holdout(scene, clip, name):
    """Remove the holdout named name."""
    records = stored(scene, HOLDOUT_KEY) or []
    if name not in {r["name"] for r in records}:
        raise ValueError(f"no holdout named {name}")
    contract.clear(scene, contract.DROP)
    store(scene, HOLDOUT_KEY, [r for r in records if r["name"] != name] or None)
    rebuild(scene, clip)


def holdout_report(scene, name):
    """The holdout named name in the scene's units."""
    record = next(r for r in stored(scene, HOLDOUT_KEY) if r["name"] == name)
    obj = next(o for o in tagged(HOLDOUT) if o.name == name)
    factor = scale_factor(scene)
    m = np.array(obj.matrix_world)
    report = {
        "name": name,
        "shape": "cylinder" if record["kind"] == "cylinder" else "box",
        "kind": record["kind"],
        "frame": record["frame"],
        "clicks": len(record["pixels"]),
        "units": _units(scene),
        "centre": [round(float(v), 6) for v in m[:3, 3]],
        "dimensions": [round(float(v), 6) for v in obj.dimensions],
        "height": round(record["height_solve"] * factor, 6),
        "on": record.get("on"),
        "base": round(record.get("base_solve", 0.0) * factor, 6),
        "height_from": "top click" if "top" in record else "typed",
        "top": record.get("top"),
        "collision_shape": obj[COLLISION_KEY],
        "matted": "matte" in record,
    }
    if record["kind"] == "cylinder":
        report["radius"] = round(record["radius_solve"] * factor, 6)
    else:
        corners = np.array([list(v.co) for v in obj.data.vertices])[:4] @ m[:3, :3].T + m[:3, 3]
        report["corners"] = [[round(float(v), 6) for v in c[:2]] for c in corners]
    return report


def holdout_names(scene):
    return [r["name"] for r in stored(scene, HOLDOUT_KEY) or []]
