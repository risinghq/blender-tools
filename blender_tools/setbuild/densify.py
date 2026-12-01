"""More points on a set surface, or on a wall the user outlines: features
detected inside the outline, tracked, and placed against the fixed solved
cameras."""

import numpy as np

from ..core import plane, rays
from ..core.editor import ClipEditor
from ..core.lens_maps import clip_lens
from ..core.options import resolve
from ..core.scene import (
    POINTS_KEY,
    SURFACE_KEY,
    camera_refusal,
    marker_pixels,
    reconstructed_cameras,
    solved_points,
    store,
    stored,
    surface_axes,
)
from ..core.tracks import clear_of, live_at, live_frames
from .surface import set_surface

OPTIONS = {"detect_every": 4, "detect_threshold": 0.01, "min_distance": 12, "margin": 16}
REPROJECTION_PX = 1.0
SOLVE_ERRORS = 3.0


def densify_refusal(scene, clip):
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if not stored(scene, SURFACE_KEY):
        return "Set the surface first: Densify adds points inside its outline"
    return None


def _outline(measured):
    centroid, axes = surface_axes(measured)
    return centroid + np.array(measured["outline"]) @ axes[:2]


def _detect_in(editor, frame, polygon, o):
    """Names of the features detected on frame inside polygon, pixels from
    the bottom left, away from the tracks live there, tracked over the clip."""
    clip = editor.clip
    alive = [t for t in clip.tracking.tracks if live_at(t, frame)]
    new = editor.detect(
        frame,
        o["detect_threshold"],
        o["min_distance"],
        o["margin"],
        inside=polygon,
        keep=lambda at: (
            plane.within(at, polygon) & clear_of(at, alive, frame, clip.size, o["min_distance"])
        ),
    )
    editor.track(new, frame)
    return sorted(t.name for t in new)


def _detect(editor, cameras, lens, outline, o, log):
    """Track features detected inside the outline seen on every
    detect_every-th solved frame."""
    added = []
    for frame in sorted(cameras)[:: o["detect_every"]]:
        polygon, depth = lens.project(cameras[frame], outline)
        if (depth <= 0).any():
            continue
        names = _detect_in(editor, frame, polygon, o)
        added += names
        log(f"frame {frame}: {len(names)} features inside the surface")
    return added


def _placed(clip, names, cameras, lens, limit_px, min_frames):
    """{name: (point, reprojection RMS)} of the tracks named that the
    fixed cameras triangulate within limit_px."""
    placed = {}
    for name in names:
        seen = {f: p for f, p in marker_pixels(clip, name).items() if f in cameras}
        if len(seen) < min_frames:
            continue
        frames = sorted(seen)
        found = rays.triangulate([cameras[f] for f in frames], lens, [seen[f] for f in frames])
        if found is not None and found[1] <= limit_px:
            placed[name] = found
    return placed


def _place_detected(clip, detected, cameras, lens, o):
    """The detected tracks too short to place, {name: (point, RMS)} of
    those the fixed cameras place, and the reprojection limit they met."""
    tracks = clip.tracking.tracks
    short = [n for n in detected if len(live_frames(tracks[n])) < o["min_track_length"]]
    error = clip.tracking.objects.active.reconstruction.average_error
    limit_px = max(REPROJECTION_PX, SOLVE_ERRORS * error)
    tracked = [n for n in detected if n not in short]
    placed = _placed(clip, tracked, cameras, lens, limit_px, o["min_track_length"])
    return short, placed, limit_px


def densify(scene, clip, options=None, log=print):
    """Add the tracked features inside the surface's outline that lie on
    its plane within the fit's RMS, and fit the surface again with them.

    Refuses with ValueError and changes nothing when no surface is set, or
    when the refit refuses: the tracks it added, the points, the surface,
    the selection and the frame go back to what they were.
    """
    reason = densify_refusal(scene, clip)
    if reason:
        raise ValueError(reason)
    return _undone_on_error(scene, clip, lambda editor: _densify(scene, clip, editor, options, log))


def wall_refusal(scene, clip, frame, corners):
    reason = camera_refusal(scene, clip)
    if reason:
        return reason
    if len(corners) < 3:
        return f"outline the wall with 3 or more corners ({len(corners)} given)"
    if frame not in reconstructed_cameras(clip):
        return f"frame {frame} has no solved camera"
    return None


def densify_wall(scene, clip, frame, corners, options=None):
    """Find a wall's points inside corners, pixels from the bottom left on
    frame: the solved points seen there and the features detected there,
    tracked and placed against the fixed solved cameras, fitted as one
    plane. Keeps the placed features that fit it as Densify points and
    returns a report whose "tracks" are the points on the wall.

    Refuses with ValueError, and changes nothing, when the outline holds
    fewer than plane.MIN_PLANE_POINTS points placed in 3D.
    """
    reason = wall_refusal(scene, clip, frame, corners)
    if reason:
        raise ValueError(reason)
    return _undone_on_error(
        scene, clip, lambda editor: _densify_wall(scene, clip, editor, frame, corners, options)
    )


def _undone_on_error(scene, clip, work):
    """work(editor)'s result. When it raises, the tracks it added, the
    points, the surface, the selection and the frame go back to what they
    were."""
    editor = ClipEditor(clip)
    tracks = clip.tracking.tracks
    names = {t.name for t in tracks}
    selected = {t.name for t in tracks if t.select}
    frame = scene.frame_current
    saved = {key: scene.get(key) for key in (POINTS_KEY, SURFACE_KEY)}
    try:
        return work(editor)
    except Exception:
        editor.delete([t for t in tracks if t.name not in names])
        for track in tracks:
            track.select = track.name in selected
        for key, value in saved.items():
            if value is None:
                scene.pop(key, None)
            else:
                scene[key] = value
        raise
    finally:
        editor.goto(frame)


def _densify(scene, clip, editor, options, log):
    o = resolve({**OPTIONS, **(options or {})}, clip.size[1])
    measured = stored(scene, SURFACE_KEY)["measured"]
    centroid, axes = surface_axes(measured)
    cameras = reconstructed_cameras(clip)
    lens = clip_lens(clip)
    detected = _detect(editor, cameras, lens, _outline(measured), o, log)
    tracks = clip.tracking.tracks
    short, placed, limit_px = _place_detected(clip, detected, cameras, lens, o)
    kept = {
        n: p for n, (p, _) in placed.items() if abs((p - centroid) @ axes[2]) <= measured["rms"]
    }
    editor.delete([tracks[n] for n in detected if n not in kept])
    points = {**(stored(scene, POINTS_KEY) or {}), **{n: p.tolist() for n, p in kept.items()}}
    store(scene, POINTS_KEY, points)
    used = measured["used"]
    report = set_surface(scene, clip, used + sorted(kept))
    refit = stored(scene, SURFACE_KEY)["measured"]
    result = {
        "detected": len(detected),
        "short": len(short),
        "unplaced": len(detected) - len(short) - len(placed),
        "off_plane": len(placed) - len(kept),
        "added": len(kept),
        "tracks": sorted(kept),
        "reprojection_limit_px": round(limit_px, 4),
        "rms_before": measured["rms"],
        "rms_after": refit["rms"],
        "points_before": len(used),
        "points_after": len(refit["used"]),
    }
    store(scene, SURFACE_KEY, {**stored(scene, SURFACE_KEY), "densify": result})
    return result, report


def _seen_inside(scene, clip, camera, lens, corners):
    """{name: point} of the solved points in front of camera that it sees
    inside corners."""
    solved = solved_points(scene, clip)
    if not solved:
        return {}
    names = sorted(solved)
    seen, depth = lens.project(camera, np.array([solved[n] for n in names]))
    inside = plane.within(seen, corners) & (depth > 0)
    return {n: solved[n] for n, keep in zip(names, inside, strict=True) if keep}


def _densify_wall(scene, clip, editor, frame, corners, options):
    o = resolve({**OPTIONS, **(options or {})}, clip.size[1])
    cameras = reconstructed_cameras(clip)
    lens = clip_lens(clip)
    corners = np.asarray(corners, float)
    existing = _seen_inside(scene, clip, cameras[frame], lens, corners)
    detected = _detect_in(editor, frame, corners, o)
    short, placed, limit_px = _place_detected(clip, detected, cameras, lens, o)
    found = {**existing, **{n: p for n, (p, _) in placed.items()}}
    if len(found) < plane.MIN_PLANE_POINTS:
        raise ValueError(
            f"the outline holds {len(found)} points placed in 3D; "
            f"a wall needs {plane.MIN_PLANE_POINTS}"
        )
    order = sorted(found)
    fit = plane.fit_surface([found[n] for n in order])
    on_wall = [n for n, used in zip(order, fit["used"], strict=True) if used]
    kept = {n: placed[n][0] for n in on_wall if n in placed}
    tracks = clip.tracking.tracks
    editor.delete([tracks[n] for n in detected if n not in kept])
    points = {**(stored(scene, POINTS_KEY) or {}), **{n: p.tolist() for n, p in kept.items()}}
    store(scene, POINTS_KEY, points)
    residual = fit["residuals"][fit["used"]]
    return {
        "frame": frame,
        "existing": len(existing),
        "detected": len(detected),
        "short": len(short),
        "unplaced": len(detected) - len(short) - len(placed),
        "off_plane": len(found) - len(on_wall),
        "added": len(kept),
        "tracks": on_wall,
        "reprojection_limit_px": round(limit_px, 4),
        "rms": float(np.sqrt(np.mean(residual**2))),
    }
