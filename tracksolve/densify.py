"""More points on a set surface: features detected inside its outline,
tracked, and placed against the fixed solved cameras."""

from functools import partial

import numpy as np

from blender_tools.lens_maps import clip_lens

from . import plane, rays
from .editor import ClipEditor
from .options import resolve
from .scene import (
    POINTS_KEY,
    SURFACE_KEY,
    camera_refusal,
    marker_pixels,
    reconstructed_cameras,
    store,
    stored,
    surface_axes,
)
from .surface import set_surface
from .tracks import clear_of, live_at, live_frames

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


def _kept(at, polygon, alive, frame, clip, o):
    return plane.within(at, polygon) & clear_of(at, alive, frame, clip.size, o["min_distance"])


def _detect(editor, cameras, lens, outline, o, log):
    """Track features detected inside the outline seen on every
    detect_every-th solved frame, away from the tracks live there."""
    clip = editor.clip
    added = []
    for frame in sorted(cameras)[:: o["detect_every"]]:
        polygon, depth = lens.project(cameras[frame], outline)
        if (depth <= 0).any():
            continue
        alive = [t for t in clip.tracking.tracks if live_at(t, frame)]
        new = editor.detect(
            frame,
            o["detect_threshold"],
            o["min_distance"],
            o["margin"],
            inside=polygon,
            keep=partial(_kept, polygon=polygon, alive=alive, frame=frame, clip=clip, o=o),
        )
        editor.track(new, frame)
        names = sorted(t.name for t in new)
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
    editor = ClipEditor(clip)
    tracks = clip.tracking.tracks
    names = {t.name for t in tracks}
    selected = {t.name for t in tracks if t.select}
    frame = scene.frame_current
    saved = {key: scene.get(key) for key in (POINTS_KEY, SURFACE_KEY)}
    try:
        return _densify(scene, clip, editor, options, log)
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
    short = [n for n in detected if len(live_frames(tracks[n])) < o["min_track_length"]]
    error = clip.tracking.objects.active.reconstruction.average_error
    limit_px = max(REPROJECTION_PX, SOLVE_ERRORS * error)
    tracked = [n for n in detected if n not in short]
    placed = _placed(clip, tracked, cameras, lens, limit_px, o["min_track_length"])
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
