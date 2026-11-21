"""track_clip: the one entry point the command line and the extension call."""

import json
import time

import bpy

from .editor import ClipEditor, save_blend
from .options import resolve
from .scene import configure_tracking, load_clip, match_scene, solved_camera
from .solving import keyframe_candidates, parallax_survey, solve_rounds
from .surface import clear_setup
from .tracks import detect_and_track, drop_short, live_counts
from .verdict import assess, little_parallax

REPORT_KEY = "tracksolve_report"


def _quiet(_message):
    pass


def track_clip(path, options=None, save=None, log=None):
    """Track the clip at path, solve its camera and return the report.

    Sets the current scene up from the clip, leaves the best solve on the
    clip and a scene camera that follows it, stores the report as JSON in
    the scene's "tracksolve_report" property, and saves the .blend to save
    when it is given.
    """
    log = log or _quiet
    started = time.monotonic()
    clip = load_clip(bpy.path.abspath(str(path)))
    width, height = clip.size
    o = resolve(options, height)
    scene = bpy.context.scene
    first, last = match_scene(scene, clip)
    clear_setup(scene)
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
    history, final = solve_rounds(editor, o, total, candidates, tripod, log)
    obj = clip.tracking.objects.active

    solved = {c.frame for c in obj.reconstruction.cameras}
    unsolved = [f for f in range(first, last + 1) if f not in solved]
    per_frame = live_counts([t for t in tracks if t.has_bundle], first, last)
    min_live = min(per_frame)
    min_frame = first + per_frame.index(min_live)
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
        },
        "k1": final["k1"],
        "keyframes": final["keyframes"],
        "solver": "tripod" if tripod else "free",
        "parallax_px": round(parallax_px, 3),
        "implausible_depth": final["implausible_depth"],
        "tracks": {"detected": detected, "short": short, "used": len(tracks)},
        "detection": batches,
        "rounds": history,
        "best_round": final["round"],
        "options": o,
        "seconds": round(time.monotonic() - started, 1),
    }
    scene[REPORT_KEY] = json.dumps(report)
    log(f"{report['verdict']}: {len(solved)}/{total} frames, {final['error']} px")
    if save:
        save_blend(save)
    return report
