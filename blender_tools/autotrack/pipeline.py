"""track_clip: the one entry point the command line and the extension call."""

import json
import time
from pathlib import Path

import bpy

from ..core import contract
from ..core import plate as plates
from ..core.editor import ClipEditor, save_blend
from ..core.lens_maps import clip_lens
from ..core.options import resolve
from ..core.scene import (
    configure_tracking,
    load_clip,
    match_scene,
    reconstructed_cameras,
    solved_camera,
)
from ..core.tracks import detect_and_track, drop_short, live_counts
from .shutter import rolling_shutter
from .solving import focal_curve, keyframe_candidates, parallax_survey, solve_rounds
from .verdict import assess, focal_check, focal_range, little_parallax

REPORT_KEY = "tracksolve_report"
START_SPREAD = (1.0, 2 / 3, 3 / 2)


def _quiet(_message):
    pass


def _plate_summary(plate, clip_path):
    """What the report keeps of the plate the clip is, or None."""
    if plate is None:
        return None
    return {
        "report": str(Path(clip_path).with_name(plates.REPORT)),
        "source": plate["source"]["path"],
        "rate": plate["plate"]["rate"],
        "variable_source_rate": plate["source"]["frame_rate"]["variable"],
        "device": plate["device"],
        "lens": {k: v for k, v in plate["lens"].items() if k != "tags"},
        "warnings": plate["warnings"],
    }


def _rolling_shutter(clip, fps):
    """What shutter.rolling_shutter finds in the clip's solve, or None for
    pixels that are not square."""
    try:
        lens = clip_lens(clip)
    except ValueError:
        return None
    width, height = clip.size
    tracks = [
        (
            tuple(t.bundle),
            {m.frame: (m.co[0] * width, m.co[1] * height) for m in t.markers if not m.mute},
        )
        for t in clip.tracking.tracks
        if t.has_bundle
    ]
    return rolling_shutter(lens, reconstructed_cameras(clip), tracks, fps)


def track_clip(path, options=None, save=None, log=None):
    """Track the clip at path, solve its camera and return the report.

    Sets the current scene up from the clip, leaves the best solve on the
    clip and a scene camera that follows it, stores the report as JSON in
    the scene's "tracksolve_report" property, and saves the .blend to save
    when it is given.

    The best solve is kept as a copy of the clip made when it was reached,
    which then takes the clip's place and name everywhere Blender uses it.
    A Python reference to the clip from before the call is then stale: read
    the clip again from the editor or bpy.data.movieclips.

    When the clip is a plate bin/ingest wrote, the scene takes the plate's
    frame rate and the clip its colour space, the solve starts from the
    focal its metadata gives unless options set focal_length, and the
    verdict says whether the solved focal agrees with it.
    """
    log = log or _quiet
    started = time.monotonic()
    clip_path = bpy.path.abspath(str(path))
    plate = plates.read(clip_path)
    clip = load_clip(clip_path)
    width, height = clip.size
    o = resolve(options, height)
    metadata_focal = plates.start_focal(plate, o["sensor_width"]) if plate else None
    focal_source = "option" if "focal_length" in (options or {}) else "default"
    if metadata_focal is not None and focal_source == "default":
        o["focal_length"] = metadata_focal
        focal_source = "plate"
    scene = bpy.context.scene
    if plate:
        clip.colorspace_settings.name = plate["plate"]["colour_space"]
    first, last = match_scene(scene, clip, plates.rate(plate) if plate else None)
    if contract.clear(scene, *contract.AFTER_SOLVE):
        scene.unit_settings.system = "METRIC"
    total = last - first + 1
    editor = ClipEditor(clip)
    configure_tracking(clip, o)
    tracks = clip.tracking.tracks

    log(f"tracking {total} frames at {width}x{height}")
    batches = detect_and_track(editor, first, last, o, log)
    detected = len(tracks)
    short = drop_short(editor, o["min_track_length"])

    survey = parallax_survey(tracks, first, last, clip.size)
    parallax_px = max((s[3] for s in survey), default=0.0)
    if o["solver"] == "auto":
        tripod = little_parallax(parallax_px, height)
    else:
        tripod = o["solver"] == "tripod"
    log(f"parallax {parallax_px:.2f} px, {'tripod' if tripod else 'free'} solve")
    candidates = [] if tripod else keyframe_candidates(survey)
    start = o["focal_length"]
    focals = [start] if focal_source != "default" else [round(start * k, 2) for k in START_SPREAD]
    history, final, seeds, agreeing = solve_rounds(
        editor, o, total, candidates, tripod, focals, log
    )
    fps = scene.render.fps / scene.render.fps_base
    rolling = _rolling_shutter(editor.clip, fps) if final["valid"] else None
    curve = []
    if final["valid"]:
        curve = focal_curve(editor, o, tripod, final["focal"], o["focal_samples"], log)
    found = focal_range(curve, total)
    clip = editor.clip
    tracks = clip.tracking.tracks
    obj = clip.tracking.objects.active

    solved = {c.frame for c in obj.reconstruction.cameras}
    unsolved = [f for f in range(first, last + 1) if f not in solved]
    per_frame = live_counts([t for t in tracks if t.has_bundle], first, last)
    min_live = min(per_frame)
    min_frame = first + per_frame.index(min_live)
    check = focal_check(metadata_focal, final["focal"]) if final["valid"] else None
    judged = assess(
        {
            "valid": final["valid"],
            "unsolved_frames": unsolved,
            "total_frames": total,
            "average_error": final["error"],
            "min_live_tracks": min_live,
            "min_live_frame": min_frame,
            "parallax_px": parallax_px,
            "height": height,
            "tripod": tripod,
            "implausible_depth": final["implausible_depth"],
            "focal_check": check,
            "rolling_shutter": rolling,
            "focal_range": found,
            "agreeing_starts": agreeing,
        }
    )
    solved_camera(scene, clip)
    editor.goto(first)

    report = {
        "clip": {
            "path": str(path),
            "width": width,
            "height": height,
            "fps": round(scene.render.fps / scene.render.fps_base, 3),
            "frames": [first, last],
        },
        **judged,
        "frames": {"solved": len(solved), "total": total, "unsolved": unsolved},
        "error_px": {
            "average": final["error"],
            "median": final["median"],
            "worst": final["worst"],
        },
        "live_tracks": {
            "min": min_live,
            "min_frame": min_frame,
            "per_frame": per_frame,
        },
        "focal_length_mm": {
            "start": o["focal_length"],
            "solved": final["focal"],
            "refined": final["refined"] and o["refine_focal"],
            "source": focal_source,
        },
        "focal_check": check,
        "plate": _plate_summary(plate, clip_path),
        "k1": final["k1"],
        "distortion": final["distortion"],
        "rolling_shutter": rolling,
        "focal_curve": found,
        "keyframes": final["keyframes"],
        "solver": "tripod" if tripod else "free",
        "parallax_px": round(parallax_px, 3),
        "implausible_depth": final["implausible_depth"],
        "tracks": {"detected": detected, "short": short, "used": len(tracks)},
        "detection": batches,
        "rounds": history,
        "best_round": final["round"],
        "seeds": seeds,
        "agreeing_starts": agreeing,
        "options": o,
        "seconds": round(time.monotonic() - started, 1),
    }
    scene[REPORT_KEY] = json.dumps(report)
    log(f"{report['verdict']}: {len(solved)}/{total} frames, {final['error']} px")
    if save:
        save_blend(save)
    return report
