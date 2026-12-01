"""Camera solves, keyframe choice and the outlier cleaning rounds."""

from ..core.geometry import homography_residual, implausible_points
from ..core.tracks import Exclusions, live_at, live_frames, pixel

MIN_COMMON_TRACKS = 12
KEYFRAME_SAMPLES = 9
CLEAN_ERROR = 0.3
FOCAL_SPREAD = 1.6
START_NUDGE = 1.01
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

    def drop(self):
        self.editor.discard(self.copy)
        self.copy = None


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


def starts(focals, candidates, refine_focal):
    """(start focal, keyframe pair or None) of each start, in order: each
    seed twice, the second time from a focal START_NUDGE times longer, or
    from the same focal when the focal is not refined."""
    nudge = START_NUDGE if refine_focal else 1.0
    return [
        (round(focal * factor, 4), pair)
        for focal in focals
        for pair in [None, *candidates]
        for factor in (1.0, nudge)
    ]


class _Reached:
    """The best rounds of the starts, grouped by the tracks they excluded.

    A group keeps the copy of the first start that reached it and the index
    of every start that did. A group two starts reached is agreed. A copy
    that can no longer be kept, ranked at or below the best agreed group, is
    discarded as soon as that is known.
    """

    def __init__(self):
        self.groups = {}
        self.agreed = None

    def add(self, index, chain):
        key = frozenset(chain.excluded)
        group = self.groups.get(key)
        if group is None:
            group = self.groups[key] = {"best": chain, "starts": []}
        else:
            chain.drop()
        group["starts"].append(index)
        if len(group["starts"]) == 2 and (
            self.agreed is None or _rank(group["best"].result) > _rank(self.agreed["best"].result)
        ):
            self.agreed = group
        if self.agreed is not None:
            floor = _rank(self.agreed["best"].result)
            for other in self.groups.values():
                if other is not self.agreed and _rank(other["best"].result) <= floor:
                    other["best"].drop()
        return group

    def kept(self):
        """The best agreed group, else the best group of all."""
        if self.agreed is not None:
            return self.agreed
        return max(self.groups.values(), key=lambda g: _rank(g["best"].result))

    def drop_others(self, kept):
        for group in self.groups.values():
            if group is not kept:
                group["best"].drop()


def solve_rounds(editor, o, total, candidates, tripod, focals, log):
    """Run the rounds from each start in turn, a start focal of focals with
    Blender's own keyframe choice or a candidate pair, and end with the clip
    in the best round two starts agree on.

    A seed's error before the intrinsics are refined does not tell which
    seed refines to the best solve: from a poor seed or start focal the
    refined focal can drift far from the lens, or settle in another minimum.
    So each start runs its rounds with every track in use, and costs about
    as much as the first. On real footage the rounds of one start can end on
    other tracks each run, while an end two starts reach with the same
    tracks excluded is one they reach every run. So the kept round is the
    best one two starts agree on, or the best of all when no two agree. The
    starts stop when the kept round is clean. The clip is then replaced by
    the copy of that round, and the tracks it excluded are deleted.
    Returns (history of the kept start, its best round, one summary per
    start, the number of starts that reached the kept round).
    """
    cam = editor.clip.tracking.camera
    exclusions = Exclusions(editor.clip.tracking.tracks)
    reached = _Reached()
    seeds = []
    for index, (focal, pair) in enumerate(starts(focals, candidates, o["refine_focal"])):
        exclusions.restore(())
        cam.focal_length = focal
        _no_distortion(cam)
        chain = _Best(editor)
        history = _rounds(editor, o, total, pair, tripod, exclusions, chain, log)
        group = reached.add(index, chain)
        seeds.append(
            {
                "start_focal": focal,
                "keyframes": history[0]["keyframes"],
                "seed_error": history[0]["error"],
                "error": chain.result["error"],
                "focal": chain.result["focal"],
                "rounds": len(history),
                "same_tracks_as": group["starts"][0] if len(group["starts"]) > 1 else None,
            }
        )
        log(
            f"start {focal} mm {history[0]['keyframes']}: "
            f"{chain.result['error']} px, focal {chain.result['focal']} mm"
        )
        if reached.agreed is not None and clean(reached.agreed["best"].result, total):
            break
    kept = reached.kept()
    reached.drop_others(kept)
    best = kept["best"]
    editor.replace_clip(best.copy)
    tracks = editor.clip.tracking.tracks
    editor.delete([tracks[n] for n in best.excluded])
    return best.history, best.result, seeds, len(kept["starts"])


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
