"""Camera solves, keyframe choice and the outlier cleaning rounds."""

from .geometry import homography_residual, implausible_points
from .tracks import Exclusions, live_at, live_frames, pixel

MIN_COMMON_TRACKS = 12
KEYFRAME_SAMPLES = 9


def _common(tracks, fa, fb):
    return [t for t in tracks if live_at(t, fa) and live_at(t, fb)]


def parallax_survey(tracks, first, last, size):
    """Homography residual in pixels for pairs of frames spread over the clip.

    Returns (frame_a, frame_b, shared tracks, residual) for each pair that
    shares at least MIN_COMMON_TRACKS tracks.
    """
    n = KEYFRAME_SAMPLES
    frames = sorted({first + round((last - first) * i / (n - 1)) for i in range(n)})
    survey = []
    for i, fa in enumerate(frames):
        for fb in frames[i + 1 :]:
            common = _common(tracks, fa, fb)
            if len(common) < MIN_COMMON_TRACKS:
                continue
            a = [pixel(t, fa, size) for t in common]
            b = [pixel(t, fb, size) for t in common]
            survey.append((fa, fb, len(common), homography_residual(a, b)))
    return survey


def keyframe_candidates(survey, count=3):
    """Pairs to seed the solve from, best first.

    A pair scores its parallax times the tracks it shares: the widest pair
    alone often shares too few tracks and seeds a far worse solve.
    """
    ranked = sorted(survey, key=lambda s: s[2] * s[3], reverse=True)
    return [(fa, fb) for fa, fb, _, _ in ranked[:count]]


def _configure(settings, o, refine, tripod, auto_keyframes):
    settings.use_tripod_solver = tripod
    settings.use_keyframe_selection = auto_keyframes
    settings.refine_intrinsics_focal_length = refine and o["refine_focal"]
    settings.refine_intrinsics_radial_distortion = refine and o["refine_k1"]
    settings.refine_intrinsics_principal_point = False
    settings.refine_intrinsics_tangential_distortion = False


def measure(clip, used):
    """Numbers of the current reconstruction over the tracks in use."""
    obj = clip.tracking.objects.active
    rec = obj.reconstruction
    cam = clip.tracking.camera
    bundled = [t for t in used if t.has_bundle]
    errors = sorted(t.average_error for t in bundled)
    cameras = {c.frame: [list(r) for r in c.matrix] for c in rec.cameras}
    points = [(tuple(t.bundle), live_frames(t)) for t in bundled]
    return {
        "valid": bool(rec.is_valid),
        "solved_frames": len(rec.cameras),
        "error": round(rec.average_error, 4),
        "median": round(errors[len(errors) // 2], 4) if errors else None,
        "worst": round(errors[-1], 4) if errors else None,
        "focal": round(cam.focal_length, 4),
        "k1": round(cam.k1, 6),
        "tracks": len(used),
        "bundles": len(bundled),
        "implausible_depth": len(implausible_points(cameras, points)),
        "keyframes": [obj.keyframe_a, obj.keyframe_b],
    }


def solve(editor, used, o, refine, tripod, auto_keyframes=False):
    _configure(editor.clip.tracking.settings, o, refine, tripod, auto_keyframes)
    editor.solve()
    return measure(editor.clip, used)


def _rank(result):
    return (result["valid"], result["solved_frames"], -result["error"])


def seed(editor, used, o, candidates, tripod, log):
    """Solve from each candidate keyframe pair and from Blender's own
    choice, without refining the intrinsics, and keep the best solve."""
    obj = editor.clip.tracking.objects.active
    tries = []
    for pair in [*candidates, None]:
        if pair:
            obj.keyframe_a, obj.keyframe_b = pair
        result = solve(editor, used, o, False, tripod, pair is None)
        log(f"keyframes {result['keyframes']}: {result['error']} px")
        tries.append(result)
    best = max(tries, key=_rank)
    if best is not tries[-1]:
        obj.keyframe_a, obj.keyframe_b = best["keyframes"]
        best = solve(editor, used, o, False, tripod)
    return best


def _intrinsics(cam):
    return cam.focal_length, cam.k1


def _set_intrinsics(cam, values):
    cam.focal_length, cam.k1 = values


def solve_rounds(editor, o, total, candidates, tripod, log):
    """Solve, mute the outliers of the solve, and solve again.

    A round mutes the tracks whose error is above twice the round's average,
    never below clean_floor pixels. The rounds stop when a solve misses a
    frame, nothing is left to mute, or solve_rounds is reached. The best
    round is then restored and solved again, so the clip ends in that state.
    Returns (history, final result).
    """
    clip = editor.clip
    cam = clip.tracking.camera
    exclusions = Exclusions(clip.tracking.tracks)
    history = []
    best = None
    for index in range(o["solve_rounds"]):
        start = _intrinsics(cam)
        refine = index > 0
        if index == 0:
            result = seed(editor, exclusions.used(), o, candidates, tripod, log)
        else:
            result = solve(editor, exclusions.used(), o, refine, tripod)
        result.update(round=index, refined=refine)
        history.append(result)
        log(
            f"round {index}: {result['solved_frames']}/{total} frames, "
            f"{result['error']} px, focal {result['focal']} mm"
        )
        if best is None or _rank(result) > _rank(best["result"]):
            best = {"result": result, "excluded": exclusions.names, "start": start}
        if not result["valid"] or result["solved_frames"] < total:
            break
        limit = max(o["clean_floor"], 2 * result["error"])
        bad = [t for t in exclusions.used() if t.has_bundle and t.average_error > limit]
        result["muted"] = len(bad)
        if not bad:
            break
        exclusions.exclude(bad)

    final = history[-1]
    if best["result"] is not final:
        exclusions.restore(best["excluded"])
        _set_intrinsics(cam, best["start"])
        final = solve(editor, exclusions.used(), o, best["result"]["refined"], tripod)
        final.update(round=best["result"]["round"], refined=best["result"]["refined"])
        log(f"restored round {final['round']}: {final['error']} px")
    editor.delete([clip.tracking.tracks[n] for n in exclusions.names])
    return history, final
