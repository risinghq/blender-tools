"""The surface and the scale, and the one parent that orients the scene.

The solve stays as it is. Its camera gets a parent whose matrix maps the
solve's space onto the scene: the surface's frame, then the scale. Either
step can come first, since each stores what it measured in the solve's
space and the parent is built from both.
"""

import bpy
import numpy as np
from mathutils import Matrix
from mathutils.geometry import convex_hull_2d

from . import plane
from .drop import clear_drop
from .scene import (
    FOUND_KEY,
    ORIGIN,
    SCALE_KEY,
    SURFACE,
    SURFACE_KEY,
    camera_matrices,
    camera_refusal,
    reconstructed_cameras,
    solver_camera,
    store,
    stored,
    tag,
    tagged,
)

METRES = "metres"
SOLVE_UNITS = "solve units"
PLANE_COLOUR = (0.25, 0.65, 1.0, 0.35)


def units(scene):
    return METRES if stored(scene, SCALE_KEY) else SOLVE_UNITS


def select_tracks(clip, names):
    names = set(names)
    for track in clip.tracking.tracks:
        track.select = track.name in names


def selected_tracks(clip):
    return [t.name for t in clip.tracking.tracks if t.select]


def _unusable(clip, names):
    """Why the tracks named cannot be measured, or None."""
    tracks = clip.tracking.tracks
    unknown = [n for n in names if n not in tracks]
    if unknown:
        return f"no track named {', '.join(unknown)}"
    unsolved = [n for n in names if not tracks[n].has_bundle]
    if unsolved:
        shown = ", ".join(unsolved[:3]) + (" and more" if len(unsolved) > 3 else "")
        return f"{len(unsolved)} of the tracks have no solved point: {shown}"
    return None


def surface_refusal(scene, clip, names):
    """Why Set Surface cannot run on the tracks named, or None."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if len(names) < plane.MIN_POINTS:
        return f"Select {plane.MIN_POINTS} or more tracks on the surface ({len(names)} selected)"
    return _unusable(clip, names)


def scale_refusal(scene, clip, names, length):
    """Why Set Scale cannot run on the tracks named and length, or None."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if len(names) != 2:
        return f"Select exactly 2 tracks ({len(names)} selected)"
    if length <= 0:
        return "Enter the real length between the 2 tracks, above 0"
    return _unusable(clip, names)


def find_refusal(clip):
    solved = sum(t.has_bundle for t in clip.tracking.tracks)
    if solved < plane.MIN_POINTS:
        return "Track and solve the clip first"
    return None


def _bundles(clip, names):
    return np.array([tuple(clip.tracking.tracks[n].bundle) for n in names])


def find_surface(scene, clip):
    """Select the tracks on the plane that holds the most solved points.

    Returns the names and stores a short result for the panel.
    """
    reason = find_refusal(clip)
    if reason:
        raise ValueError(reason)
    names = [t.name for t in clip.tracking.tracks if t.has_bundle]
    points = _bundles(clip, names)
    eyes = [m[:3, 3] for m in reconstructed_cameras(clip).values()]
    found = plane.ransac_plane(points, plane.find_threshold(points, eyes))
    chosen = [n for n, f in zip(names, found, strict=True) if f]
    select_tracks(clip, chosen)
    store(scene, FOUND_KEY, {"tracks": chosen, "found": len(chosen), "solved": len(names)})
    return chosen


def set_surface(scene, clip, names):
    """Fit the surface to the tracks named and orient the scene on it.

    Refuses with ValueError, before it changes anything, when the tracks
    cannot define a plane.
    """
    reason = surface_refusal(scene, clip, names)
    if reason:
        raise ValueError(reason)
    points = _bundles(clip, names)
    fit = plane.fit_surface(points)
    cameras = reconstructed_cameras(clip)
    first = cameras[min(cameras)]
    matrix = plane.surface_matrix(
        fit["centroid"],
        fit["axes"],
        [m[:3, 3] for m in cameras.values()],
        first[:3, 0],
    )
    used = fit["used"]
    flat = plane.transform(matrix, points[used])[:, :2]
    measured = {
        "used": [n for n, u in zip(names, used, strict=True) if u],
        "rejected": [n for n, u in zip(names, used, strict=True) if not u],
        "matrix": matrix.tolist(),
        "rectangle": list(plane.plane_rectangle(flat)),
        "outline": flat[convex_hull_2d(flat.tolist())].tolist(),
        "rms": float(np.sqrt(np.mean(fit["residuals"][used] ** 2))),
        "worst": float(fit["residuals"][used].max()),
    }
    clear_drop(scene)
    store(scene, SURFACE_KEY, {"measured": measured})
    return orient(scene, clip)["surface"]


def set_scale(scene, clip, names, length):
    """Scale the scene so the tracks named are length metres apart."""
    reason = scale_refusal(scene, clip, names, length)
    if reason:
        raise ValueError(reason)
    a, b = _bundles(clip, names)
    factor, distance = plane.scale_factor(a, b, length)
    clear_drop(scene)
    store(
        scene,
        SCALE_KEY,
        {
            "tracks": list(names),
            "length_m": length,
            "solve_distance": distance,
            "factor": factor,
            "units": METRES,
        },
    )
    return orient(scene, clip)["scale"]


def scene_matrix(scene):
    """The 4x4 matrix from the solve's space to the scene."""
    surface = stored(scene, SURFACE_KEY)
    scale = stored(scene, SCALE_KEY)
    matrix = np.array(surface["measured"]["matrix"]) if surface else np.eye(4)
    return plane.scaled(matrix, scale["factor"] if scale else 1.0)


def _origin(scene, cam):
    found = tagged(ORIGIN)
    if found:
        origin = found[0]
    else:
        origin = tag(bpy.data.objects.new("Scene Origin", None), ORIGIN)
        origin.empty_display_type = "ARROWS"
        scene.collection.objects.link(origin)
    if cam.parent != origin:
        cam.parent = origin
        cam.matrix_parent_inverse.identity()
    return origin


def _plane_material():
    found = tagged(SURFACE, bpy.data.materials)
    if found:
        return found[0]
    mat = tag(bpy.data.materials.new("Surface"), SURFACE)
    mat.diffuse_color = PLANE_COLOUR
    return mat


def _surface_plane(scene, rectangle):
    """The one mesh plane on Z = 0 that stands in for the real surface."""
    x0, x1, y0, y1 = rectangle
    found = tagged(SURFACE)
    if found:
        obj = found[0]
        obj.data.clear_geometry()
    else:
        obj = tag(bpy.data.objects.new("Surface", bpy.data.meshes.new("Surface")), SURFACE)
        scene.collection.objects.link(obj)
        obj.data.materials.append(_plane_material())
        obj.is_shadow_catcher = True
        obj.show_wire = True
        obj.show_transparent = True
    obj.data.from_pydata([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)], [], [(0, 1, 2, 3)])
    obj.data.update()
    obj.matrix_world.identity()
    return obj


def _height_summary(frames, values):
    lo, hi = int(np.argmin(values)), int(np.argmax(values))
    return {
        "first": values[0],
        "first_frame": frames[0],
        "last": values[-1],
        "last_frame": frames[-1],
        "min": values[lo],
        "min_frame": frames[lo],
        "max": values[hi],
        "max_frame": frames[hi],
        "per_frame": dict(zip(map(str, frames), values, strict=True)),
    }


def _surface_report(scene, cam, clip, measured):
    scale = stored(scene, SCALE_KEY)
    factor = scale["factor"] if scale else 1.0
    matrices = camera_matrices(cam, clip)
    frames = sorted(matrices)
    heights = [round(float(matrices[f][2, 3]), 6) for f in frames]
    rectangle = [round(v * factor, 6) for v in measured["rectangle"]]
    return {
        "units": units(scene),
        "points": {"used": len(measured["used"]), "rejected": len(measured["rejected"])},
        "tracks": {"used": measured["used"], "rejected": measured["rejected"]},
        "residual": {
            "rms": round(measured["rms"] * factor, 6),
            "worst": round(measured["worst"] * factor, 6),
        },
        "camera_height": _height_summary(frames, heights),
        "plane": {
            "rectangle": rectangle,
            "size": [
                round(rectangle[1] - rectangle[0], 6),
                round(rectangle[3] - rectangle[2], 6),
            ],
            "outline": [[round(v * factor, 6) for v in p] for p in measured["outline"]],
        },
    }


def orient(scene, clip):
    """Build the parent and the surface plane from what the steps stored,
    and refresh the surface's report in the scene's units.

    Returns {"surface": report or None, "scale": report or None}.
    """
    reason = camera_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    cam = solver_camera(scene, clip)
    origin = _origin(scene, cam)
    origin.matrix_world = Matrix(scene_matrix(scene).tolist())
    scale = stored(scene, SCALE_KEY)
    scene.unit_settings.system = "METRIC" if scale else "NONE"
    scene.unit_settings.scale_length = 1.0
    bpy.context.view_layer.update()
    surface = stored(scene, SURFACE_KEY)
    if surface:
        factor = scale["factor"] if scale else 1.0
        rectangle = [v * factor for v in surface["measured"]["rectangle"]]
        _surface_plane(scene, rectangle)
        surface.update(_surface_report(scene, cam, clip, surface["measured"]))
        store(scene, SURFACE_KEY, surface)
    return {"surface": surface, "scale": scale}


def clear_setup(scene):
    """Remove the surface, the scale, the parent and the drop, as a new
    solve makes them wrong."""
    if not any(stored(scene, k) for k in (SURFACE_KEY, SCALE_KEY, FOUND_KEY)) and not tagged(
        ORIGIN
    ):
        return
    clear_drop(scene)
    for obj in tagged(ORIGIN) + tagged(SURFACE):
        data = obj.data
        bpy.data.objects.remove(obj)
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)
    for key in (SURFACE_KEY, SCALE_KEY, FOUND_KEY):
        store(scene, key, None)
    scene.unit_settings.system = "METRIC"
