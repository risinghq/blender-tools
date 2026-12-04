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

from ..core import contract, plane
from ..core.lens_maps import clip_lens
from ..core.scene import (
    FOUND_KEY,
    HOLDOUT_KEY,
    METRES,
    ORIGIN,
    PROXY_KEY,
    SCALE_KEY,
    SURFACE_KEY,
    camera_matrices,
    camera_refusal,
    cast_on_surface,
    reconstructed_cameras,
    scene_matrix,
    sightings,
    solved_points,
    solver_camera,
    store,
    stored,
    surface_axes,
    tag,
    tagged,
    units,
)
from . import layout, lengths, rectangle

BAND = 0.3
CUT_POINTS = 3
CUT_SHARE = 0.05


def select_tracks(clip, names):
    names = set(names)
    for track in clip.tracking.tracks:
        track.select = track.name in names


def selected_tracks(clip):
    return [t.name for t in clip.tracking.tracks if t.select]


def _unusable(scene, clip, names):
    """Why the tracks named cannot be measured, or None."""
    tracks = clip.tracking.tracks
    unknown = [n for n in names if n not in tracks]
    if unknown:
        return f"no track named {', '.join(unknown)}"
    solved = solved_points(scene, clip)
    unsolved = [n for n in names if n not in solved]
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
    return _unusable(scene, clip, names)


def scale_refusal(scene, clip, names, length):
    """Why Set Scale cannot run on the tracks named and length, or None."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if len(names) != 2:
        return f"Select exactly 2 tracks ({len(names)} selected)"
    if length <= 0:
        return "Enter the real length between the 2 tracks, above 0"
    return _unusable(scene, clip, names)


def find_refusal(clip):
    solved = sum(t.has_bundle for t in clip.tracking.tracks)
    if solved < plane.MIN_POINTS:
        return "Track and solve the clip first"
    return None


def _points(scene, clip, names):
    solved = solved_points(scene, clip)
    return np.array([solved[n] for n in names])


def _area(flat):
    ring = flat[convex_hull_2d(flat.tolist())]
    x, y = ring[:, 0], ring[:, 1]
    return float(abs(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2)


def _ranked(names, points, planes):
    rows = []
    for p in planes:
        inliers = p["inliers"]
        flat = (points[inliers] - p["centroid"]) @ p["axes"][:2].T
        rows.append(
            {
                "tracks": [n for n, i in zip(names, inliers, strict=True) if i],
                "points": int(inliers.sum()),
                "rms": round(p["rms"], 6),
                "area": round(_area(flat), 6),
                "facing": p["facing"],
                "tilt_deg": round(p["tilt_deg"], 1),
                "roll_deg": round(p["roll_deg"], 1),
            }
        )
    return rows


def find_surface(scene, clip, pick=None):
    """Rank the planes among the solved points and select the tracks of the
    plane at index pick, from 0, or by default of the floor-like plane with
    the most points.

    Returns the names and stores the ranked planes for the panel. Their RMS
    and area are in solve units.
    """
    reason = find_refusal(clip)
    if reason:
        raise ValueError(reason)
    solved = solved_points(scene, clip)
    names = list(solved)
    points = np.array([solved[n] for n in names])
    cameras = list(reconstructed_cameras(clip).values())
    threshold = plane.find_threshold(points, [m[:3, 3] for m in cameras])
    planes = plane.ranked_planes(points, threshold, sightings(clip, names), cameras)
    if not planes:
        raise ValueError(
            f"no plane holds {plane.MIN_PLANE_POINTS} or more solved tracks: "
            "select the tracks on the surface by hand"
        )
    found = {
        "solved": len(names),
        "threshold": threshold,
        "planes": _ranked(names, points, planes),
        "default": plane.default_pick(planes),
    }
    index = found["default"] if pick is None else pick
    reason = _pick_refusal(found, index)
    if reason:
        raise ValueError(reason)
    return _pick(scene, clip, found, index)


def _pick(scene, clip, found, index):
    chosen = found["planes"][index]["tracks"]
    found.update({"pick": index, "tracks": chosen, "found": len(chosen)})
    select_tracks(clip, chosen)
    store(scene, FOUND_KEY, found)
    return chosen


def _pick_refusal(found, index):
    if not found or "planes" not in found:
        return "Find the surface first"
    count = len(found["planes"])
    if not 0 <= index < count:
        return f"pick a plane from 1 to {count}, not {index + 1}"
    return None


def pick_surface(scene, clip, index):
    """Select the tracks of the ranked plane at index, from 0, of the last
    Find Surface."""
    found = stored(scene, FOUND_KEY)
    reason = _pick_refusal(found, index)
    if reason:
        raise ValueError(reason)
    return _pick(scene, clip, found, index)


def set_surface(scene, clip, names):
    """Fit the surface to the tracks named and orient the scene on it.

    Refuses with ValueError, before it changes anything, when the tracks
    cannot define a plane.
    """
    reason = surface_refusal(scene, clip, names)
    if reason:
        raise ValueError(reason)
    points = _points(scene, clip, names)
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
    before = stored(scene, SURFACE_KEY)
    store(scene, SURFACE_KEY, {"measured": measured})
    scale = stored(scene, SCALE_KEY)
    known = (scale or {}).get("known_rectangle")
    if known:
        try:
            done = rectangle_surface(scene, clip, known["clicks"], known["size_m"], known["preset"])
        except ValueError as e:
            store(scene, SURFACE_KEY, before)
            raise ValueError(f"{e}: the rectangle's scale needs a surface it fits on") from e
        return done["surface"]
    if scale and "pixels" in scale:
        try:
            scale = _clicked(
                scene,
                clip,
                scale["frame"],
                scale["pixels"],
                scale["length_m"],
                scale["preset"],
                scale.get("corners", ()),
            )
        except ValueError as e:
            store(scene, SURFACE_KEY, before)
            raise ValueError(f"{e}: the clicked scale needs the surface it was measured on") from e
        store(scene, SCALE_KEY, scale)
    contract.clear(scene, contract.DROP)
    return orient(scene, clip)["surface"]


def rectangle_refusal(scene, clip, clicks, size):
    """Why the rectangle fit cannot run, or None. clicks None checks all
    but the clicks, before they are made."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if not stored(scene, SURFACE_KEY):
        return "Set the surface first: the rectangle's fit starts from its plane"
    if clicks is not None and not clicks:
        return "Click the rectangle's 4 corners on 1 frame or more"
    if len(size) != 2 or min(size) <= 0:
        return "Enter the rectangle's 2 sides in metres, above 0"
    cameras = reconstructed_cameras(clip)
    for frame, pixels in (clicks or {}).items():
        if frame not in cameras:
            return f"frame {frame} has no solved camera"
        if len(pixels) != 4:
            return f"Click the rectangle's 4 corners on frame {frame} ({len(pixels)} given)"
    return None


def rectangle_clicks(scene, frame, pixels, size):
    """The corners a rectangle fit takes when pixels are clicked on frame:
    those, and the stored rectangle's on its other frames when it has the
    same sides, so clicking one frame after another adds views."""
    known = (stored(scene, SCALE_KEY) or {}).get("known_rectangle")
    clicks = {}
    if known and sorted(known["size_m"]) == sorted(float(v) for v in size):
        clicks = {int(f): c for f, c in known["clicks"].items()}
    clicks[int(frame)] = [list(p) for p in pixels]
    return dict(sorted(clicks.items()))


def rectangle_surface(scene, clip, clicks, size, preset=None):
    """Fit the surface's plane and the scale together to a rectangle of
    size (width, height) metres lying on it, and orient the scene on them.

    clicks maps a frame to the rectangle's 4 corners on it in pixels, origin
    bottom left, in order around it. The fit starts from the set surface;
    its points stay the surface's points and are measured against the new
    plane. Refuses with ValueError and changes nothing when a step cannot
    run.
    """
    clicks = {int(f): [tuple(map(float, p)) for p in c] for f, c in clicks.items()}
    size = tuple(float(v) for v in size)
    reason = rectangle_refusal(scene, clip, clicks, size)
    if reason:
        raise ValueError(reason)
    before = stored(scene, SURFACE_KEY)["measured"]
    centroid, axes = surface_axes(before)
    cameras = reconstructed_cameras(clip)
    used = _points(scene, clip, before["used"]) if before["used"] else np.zeros((0, 3))
    fit = rectangle.fit_rectangle(cameras, clip_lens(clip), clicks, size, (centroid, axes[2]), used)
    long = 0 if fit["size_m"][0] >= fit["size_m"][1] else 1
    first = cameras[min(cameras)]
    matrix = plane.surface_matrix(
        fit["centre"],
        [fit["axes"][long], fit["axes"][1 - long], fit["axes"][2]],
        [m[:3, 3] for m in cameras.values()],
        first[:3, 0],
    )
    names = before["used"] + before["rejected"]
    points = _points(scene, clip, names) if names else np.zeros((0, 3))
    distance = plane.residuals(used, fit["centre"], fit["axes"][2]) if len(used) else np.zeros(1)
    flat = plane.transform(matrix, np.r_[points, fit["corners"]])[:, :2]
    tilt = np.degrees(np.arccos(np.clip(abs(axes[2] @ fit["axes"][2]), -1, 1)))
    known = {
        "preset": preset,
        "size_m": list(size),
        "clicks": {str(f): [list(p) for p in c] for f, c in clicks.items()},
        "reprojection_px": round(fit["reprojection_px"], 3),
        "tilt_change_deg": round(float(tilt), 3),
        "frames": {str(f): check for f, check in fit["frames"].items()},
    }
    measured = {
        "used": list(before["used"]),
        "rejected": list(before["rejected"]),
        "matrix": matrix.tolist(),
        "rectangle": list(plane.plane_rectangle(flat)),
        "outline": flat[convex_hull_2d(flat.tolist())].tolist(),
        "rms": float(np.sqrt(np.mean(distance**2))),
        "worst": float(np.abs(distance).max()),
        "known_rectangle": known,
    }
    metres = fit["metres_per_unit"]
    contract.clear(scene, contract.DROP)
    store(scene, SURFACE_KEY, {"measured": measured})
    store(
        scene,
        SCALE_KEY,
        {
            "tracks": [],
            "frame": min(clicks),
            "preset": preset,
            "length_m": size[0],
            "solve_distance": size[0] / metres,
            "factor": metres,
            "units": METRES,
            "known_rectangle": known,
        },
    )
    return orient(scene, clip)


def set_scale(scene, clip, names, length):
    """Scale the scene so the tracks named are length metres apart."""
    reason = scale_refusal(scene, clip, names, length)
    if reason:
        raise ValueError(reason)
    a, b = _points(scene, clip, names)
    factor, distance = plane.scale_factor(a, b, length)
    contract.clear(scene, contract.DROP)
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


def clicked_refusal(scene, clip, length):
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if not stored(scene, SURFACE_KEY):
        return "Set the surface first: a clicked point is cast onto it"
    if length is None or length <= 0:
        return "Enter the real length between the 2 points, above 0"
    return None


def clicked_scale(scene, clip, frame, pixels, length, preset=None, corners=()):
    """The scale that makes the two clicked points length metres apart.

    pixels and corners are (x, y) with the origin at the bottom left of
    the frame. corners, the sheet's other two corners when the preset is a
    sheet's diagonal or side, adds the sheet's measured sides to the report.
    Refuses with ValueError and changes nothing when a step cannot run.
    """
    if preset:
        length = lengths.preset_length(preset)
    reason = clicked_refusal(scene, clip, length)
    if reason:
        raise ValueError(reason)
    if len(pixels) != 2:
        raise ValueError(f"Click exactly 2 points ({len(pixels)} given)")
    sheet = lengths.PRESETS[preset][2] if preset else None
    if corners and (len(corners) != 2 or sheet is None):
        raise ValueError("the sheet check takes its 2 other corners and an A4 or letter preset")
    record = _clicked(scene, clip, frame, pixels, length, preset, corners)
    contract.clear(scene, contract.DROP)
    store(scene, SCALE_KEY, record)
    return orient(scene, clip)["scale"]


def _clicked(scene, clip, frame, pixels, length, preset, corners):
    sheet = lengths.PRESETS[preset][2] if preset else None
    hits = cast_on_surface(scene, clip, frame, list(pixels) + list(corners))
    factor, distance = plane.scale_factor(hits[0], hits[1], length)
    record = {
        "tracks": [],
        "frame": frame,
        "pixels": [list(map(float, p)) for p in pixels],
        "preset": preset,
        "length_m": length,
        "solve_distance": distance,
        "factor": factor,
        "units": METRES,
    }
    if corners:
        record["corners"] = [list(map(float, p)) for p in corners]
        check = plane.sheet_check(hits * factor, lengths.SHEETS[sheet])
        record["sheet_check"] = {"sheet": sheet, **check}
    return record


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


def floor_check(scene, clip, measured, heights):
    """Whether the surface is a plausible floor under a handheld camera:
    every camera above it, held near level against it, and no band of the
    solved points over its outline split by it, well above and well below.

    A point is well off the plane BAND times the median camera height from
    it. The plane cuts a band when at least CUT_POINTS of the points over
    its outline, and CUT_SHARE of them, sit well below it, where a floor
    has nothing. Returns the numbers measured, the names of the checks
    that failed and a sentence for each.
    """
    matrix = np.array(measured["matrix"])
    solved = solved_points(scene, clip)
    points = plane.transform(matrix, np.array(list(solved.values())).reshape(-1, 3))
    outline = np.array(measured["outline"])
    over = plane.within(points[:, :2], outline) if len(points) and len(outline) >= 3 else []
    over = np.asarray(over, bool)
    cameras = np.array(list(reconstructed_cameras(clip).values()))
    rights = cameras[:, :3, 0] / np.linalg.norm(cameras[:, :3, 0], axis=1)[:, None]
    ups = cameras[:, :3, 1] / np.linalg.norm(cameras[:, :3, 1], axis=1)[:, None]
    _, tilt, roll = plane.facing(matrix[2, :3], rights, ups)
    factor = (stored(scene, SCALE_KEY) or {}).get("factor", 1.0)
    band = BAND * float(np.median(heights)) / factor
    z = points[over, 2] if len(over) else np.zeros(0)
    below, above = int((z < -band).sum()), int((z > band).sum())
    check = {
        "band": round(band * factor, 6),
        "points_over": int(len(z)),
        "points_below": below,
        "points_above": above,
        "tilt_deg": round(tilt, 2),
        "roll_deg": round(roll, 2),
        "flags": [],
        "warnings": [],
    }
    if min(heights) <= 0:
        check["flags"].append("camera_below")
        check["warnings"].append(
            f"the camera is at or below the surface on {sum(h <= 0 for h in heights)} frames"
        )
    if roll > plane.LEVEL_DEG:
        check["flags"].append("rolled")
        check["warnings"].append(
            f"the camera's horizontal axis leans {roll:.0f} deg against the surface on average, "
            "where a handheld camera stays near level: the plane may be tilted"
        )
    if below >= CUT_POINTS and below >= CUT_SHARE * len(z):
        check["flags"].append("cuts_through")
        check["warnings"].append(
            f"{below} of the {len(z)} solved points over the surface sit more than "
            f"{_unit_text(scene, band * factor)} below it and {above} above it: the plane "
            "cuts through the scene instead of lying on its floor"
        )
    return check


def _unit_text(scene, value):
    return f"{value:.3g} m" if units(scene) == METRES else f"{value:.3g} solve units"


def _surface_report(scene, cam, clip, measured):
    scale = stored(scene, SCALE_KEY)
    factor = scale["factor"] if scale else 1.0
    matrices = camera_matrices(cam, clip)
    frames = sorted(matrices)
    heights = [round(float(matrices[f][2, 3]), 6) for f in frames]
    rectangle = [round(v * factor, 6) for v in measured["rectangle"]]
    return {
        "floor_check": floor_check(scene, clip, measured, heights),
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
        "known_rectangle": measured.get("known_rectangle"),
        "lowered": round(measured["lowered"]["depth_solve"] * factor, 6)
        if "lowered" in measured
        else None,
        "outlined": measured.get("outlined"),
    }


def lower_refusal(scene, clip, depth=None, clicks=None):
    """Why the surface cannot be lowered, or None."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if not stored(scene, SURFACE_KEY):
        return "Set the surface first"
    if stored(scene, PROXY_KEY) or stored(scene, HOLDOUT_KEY):
        return "Lower the surface before the proxies and holdouts: they stand on it"
    if depth is None and clicks is None:
        return "give the depth to lower the surface by, or clicks that measure it"
    try:
        layout.depth_record(scene, clip, depth, clicks, "the lowered surface")
    except ValueError as e:
        return str(e)
    return None


def lower_surface(scene, clip, depth=None, clicks=None):
    """Move the surface depth down, in the scene's units, or as far down as
    clicks (frame, edge, below) show: a pixel on the surface's edge and one
    on what it rests on straight below, origin bottom left.

    Tracks often sit on the top of a stack, a sheet on a folder on a
    table; lowered onto the table, each object stands on it as its own
    holdout. A clicked outline is cast again onto the lowered plane.
    Refuses with ValueError and changes nothing when it cannot run."""
    reason = lower_refusal(scene, clip, depth, clicks)
    if reason:
        raise ValueError(reason)
    record = layout.depth_record(scene, clip, depth, clicks, "the lowered surface")
    surface = stored(scene, SURFACE_KEY)
    measured = surface["measured"]
    matrix = np.array(measured["matrix"])
    matrix[2, 3] += record["depth_solve"]
    measured["matrix"] = matrix.tolist()
    before = measured.get("lowered", {}).get("depth_solve", 0.0)
    measured["lowered"] = {**record, "depth_solve": before + record["depth_solve"]}
    store(scene, SURFACE_KEY, surface)
    outlined = measured.get("outlined")
    if outlined:
        _outline(scene, clip, outlined["frame"], outlined["pixels"])
    contract.clear(scene, contract.DROP)
    return orient(scene, clip)["surface"]


def outline_refusal(scene, clip, frame, pixels):
    """Why the surface cannot take the outline clicked, or None."""
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if not stored(scene, SURFACE_KEY):
        return "Set the surface first"
    if len(pixels) < 3:
        return f"Click 3 or more corners of the surface ({len(pixels)} given)"
    try:
        cast_on_surface(scene, clip, frame, pixels)
    except ValueError as e:
        return str(e)
    return None


def outline_surface(scene, clip, frame, pixels):
    """Bound the surface by the corners clicked on frame, origin bottom
    left: a table's edges, where what rolls or flows off falls. A corner
    off the frame is clicked past its border.

    Refuses with ValueError and changes nothing when it cannot run."""
    reason = outline_refusal(scene, clip, frame, pixels)
    if reason:
        raise ValueError(reason)
    _outline(scene, clip, frame, pixels)
    contract.clear(scene, contract.DROP)
    return orient(scene, clip)["surface"]


def _outline(scene, clip, frame, pixels):
    surface = stored(scene, SURFACE_KEY)
    measured = surface["measured"]
    hits = cast_on_surface(scene, clip, frame, pixels)
    flat = plane.transform(np.array(measured["matrix"]), hits)[:, :2]
    measured["outline"] = flat[convex_hull_2d(flat.tolist())].tolist()
    measured["rectangle"] = list(plane.plane_rectangle(flat, 0.0))
    measured["outlined"] = {"frame": frame, "pixels": [list(map(float, p)) for p in pixels]}
    store(scene, SURFACE_KEY, surface)


def orient(scene, clip):
    """Build the parent, the surface plane, the proxies and the holdouts
    from what the steps stored, and refresh the surface's report in the scene's units.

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
        surface.update(_surface_report(scene, cam, clip, surface["measured"]))
        store(scene, SURFACE_KEY, surface)
    layout.rebuild(scene, clip)
    return {"surface": surface, "scale": scale}
