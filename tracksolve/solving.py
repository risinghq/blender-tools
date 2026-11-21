"""Camera solves, keyframe choice and the outlier cleaning rounds."""

from .geometry import homography_residual, implausible_points
from .tracks import Exclusions, live_at, live_frames, pixel

MIN_COMMON_TRACKS = 12
KEYFRAME_SAMPLES = 9
CLEAN_ERROR = 0.3
FOCAL_SPREAD = 1.6
RADIAL = ("k1", "k2", "k3")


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
        "distortion": {
            "model": cam.distortion_model,
            **{name: round(getattr(cam, name), 6) for name in RADIAL},
        },
        "tracks": len(used),
        "bundles": len(bundled),
        "implausible_depth": len(implausible_points(cameras, points)),
        "keyframes": [obj.keyframe_a, obj.keyframe_b],
    }


def solve(editor, used, o, refine, tripod, auto_keyframes=False):
    """Solve the clip and measure it. A solve Blender refuses leaves the
    reconstruction of an earlier solve on the clip, so it is marked invalid
    with no frames solved and Blender's message under "failed"."""
    _configure(editor.clip.tracking.settings, o, refine, tripod, auto_keyframes)
    failed = editor.solve()
    result = measure(editor.clip, used)
    if failed:
        result.update(valid=False, solved_frames=0, failed=failed)
    return result


def _rank(result):
    return (
        result["valid"],
        result["solved_frames"],
        -result["implausible_depth"],
        -result["error"],
    )


def _seed(editor, used, o, pair, tripod, log):
    """Solve from the keyframe pair, or from Blender's own choice when pair
    is None, without refining the intrinsics."""
    obj = editor.clip.tracking.objects.active
    if pair:
        obj.keyframe_a, obj.keyframe_b = pair
    result = solve(editor, used, o, False, tripod, pair is None)
    log(f"keyframes {result['keyframes']}: {result['error']} px")
    return result


class _Best:
    """The best solve so far, kept as a copy of the clip in that state.

    Blender's solve of a real clip is not repeatable: the same tracks and
    keyframes solved again can land in another minimum, pixels worse. So
    the best state is copied when it is reached, never solved again.
    """

    def __init__(self, editor):
        self.editor = editor
        self.result = None
        self.excluded = set()
        self.history = None
        self.copy = None

    def offer(self, result, excluded, history):
        if self.result is not None and _rank(result) <= _rank(self.result):
            return
        self.editor.discard(self.copy)
        self.copy = self.editor.snapshot()
        self.result, self.excluded, self.history = result, set(excluded), history


def clean(result, total):
    """True for a solve no other start focal needs to beat: every frame
    solved, no point at or behind the camera, under CLEAN_ERROR pixels."""
    return (
        result is not None
        and result["valid"]
        and result["solved_frames"] == total
        and result["implausible_depth"] == 0
        and result["error"] < CLEAN_ERROR
    )


def solve_rounds(editor, o, total, candidates, tripod, focals, log):
    """Run the rounds from each seed in turn, a start focal of focals with
    Blender's own keyframe choice or a candidate pair, until the best round
    is clean, and end with the clip in the best round.

    A seed's error before the intrinsics are refined does not tell which
    seed refines to the best solve: from a poor seed or start focal the
    refined focal can drift far from the lens, or settle in another minimum.
    So each seed runs its rounds with every track in use, and costs about
    as much as the first. The clip is then replaced by the copy of the best
    round, and the tracks that round excluded are deleted.
    Returns (history of the winning seed, its best round, one summary per seed).
    """
    cam = editor.clip.tracking.camera
    exclusions = Exclusions(editor.clip.tracking.tracks)
    best = _Best(editor)
    seeds = []
    for focal, pair in [(f, p) for f in focals for p in [None, *candidates]]:
        exclusions.restore(())
        cam.focal_length = focal
        _no_distortion(cam)
        history = _rounds(editor, o, total, pair, tripod, exclusions, best, log)
        kept = max(history, key=_rank)
        seeds.append(
            {
                "start_focal": focal,
                "keyframes": history[0]["keyframes"],
                "seed_error": history[0]["error"],
                "error": kept["error"],
                "focal": kept["focal"],
                "rounds": len(history),
            }
        )
        log(
            f"seed {focal} mm {history[0]['keyframes']}: "
            f"{kept['error']} px, focal {kept['focal']} mm"
        )
        if clean(best.result, total):
            break
    editor.replace_clip(best.copy)
    tracks = editor.clip.tracking.tracks
    editor.delete([tracks[n] for n in best.excluded])
    return best.history, best.result, seeds


def _no_distortion(cam):
    for name in RADIAL:
        setattr(cam, name, 0.0)


def focal_factors(samples):
    """samples factors spread evenly in log from 1 / FOCAL_SPREAD to
    FOCAL_SPREAD, 1 among them when samples is odd."""
    if samples < 2:
        return []
    return [FOCAL_SPREAD ** (2 * i / (samples - 1) - 1) for i in range(samples)]


def focal_curve(editor, o, tripod, focal, samples, log):
    """Solve the clip again with the focal fixed at focal times each of
    focal_factors(samples), with the tracks and keyframes of the solve on
    it, and the distortion refined from none as the solve refines it.
    Returns [focal mm, error px, solved frames] for each, and leaves the
    clip as it was: the clip is a copy of it made before the first solve.
    """
    factors = focal_factors(samples)
    if not factors:
        return []
    kept = editor.snapshot()
    cam = editor.clip.tracking.camera
    used = list(editor.clip.tracking.tracks)
    fixed = {**o, "refine_focal": False}
    curve = []
    for factor in factors:
        cam.focal_length = focal * factor
        _no_distortion(cam)
        result = solve(editor, used, fixed, True, tripod)
        error = result["error"] if result["valid"] else None
        curve.append([round(focal * factor, 3), error, result["solved_frames"]])
        log(f"focal fixed at {focal * factor:.2f} mm: {error} px")
    editor.replace_clip(kept)
    return curve


def _rounds(editor, o, total, pair, tripod, exclusions, best, log):
    """Solve from pair, mute the outliers of the solve, and solve again,
    offering each round to best.

    A round mutes the tracks whose error is above twice the round's average,
    never below clean_floor pixels. The rounds stop when a solve misses a
    frame, nothing is left to mute, or solve_rounds is reached.
    Returns the history of the rounds.
    """
    history = []
    for index in range(o["solve_rounds"]):
        refine = index > 0
        if index == 0:
            result = _seed(editor, exclusions.used(), o, pair, tripod, log)
        else:
            result = solve(editor, exclusions.used(), o, refine, tripod)
        result.update(round=index, refined=refine)
        history.append(result)
        log(
            f"round {index}: {result['solved_frames']}/{total} frames, "
            f"{result['error']} px, focal {result['focal']} mm"
        )
        best.offer(result, exclusions.names, history)
        if not result["valid"] or result["solved_frames"] < total:
            break
        limit = max(o["clean_floor"], 2 * result["error"])
        bad = [t for t in exclusions.used() if t.has_bundle and t.average_error > limit]
        result["muted"] = len(bad)
        if not bad:
            break
        exclusions.exclude(bad)
    return history
