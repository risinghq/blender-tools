"""The verdict on a solve, from its numbers alone. No bpy."""

MIN_LIVE_TRACKS = 8
LITTLE_PARALLAX = 0.002
MIN_SOLVED_FRACTION = 0.5
GOOD_ERROR = 1.0
USABLE_ERROR = 3.0
FOCAL_TOLERANCE = 0.1
FOCAL_WITHIN = 0.1
ROLLING_DROP = 1 / 3


def frame_ranges(frames):
    """'3-5, 9' for [3, 4, 5, 9]."""
    spans = []
    for frame in sorted(frames):
        if spans and frame == spans[-1][1] + 1:
            spans[-1][1] = frame
        else:
            spans.append([frame, frame])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in spans)


def little_parallax(parallax_px, height):
    """True when the most parallax between two frames is under 0.2% of the
    frame height: 2 px at 1080 lines, the size of tracking noise."""
    return parallax_px < LITTLE_PARALLAX * height


def focal_check(metadata_mm, solved_mm, tolerance=FOCAL_TOLERANCE):
    """Whether the solved focal agrees with the one the footage's metadata
    gives, both in mm on the same sensor width, or None without both.

    The tolerance covers three things the solve cannot see: the metadata's
    35 mm equivalent is rounded to whole mm, about 2% at 26 mm; it may be
    measured on the sensor's 4:3 frame rather than the 16:9 video, 9% apart
    on the diagonal; and digital stabilisation crops each frame, which
    lengthens the focal by a few percent.
    """
    if metadata_mm is None or solved_mm is None:
        return None
    ratio = solved_mm / metadata_mm
    return {
        "metadata_mm": metadata_mm,
        "solved_mm": round(solved_mm, 2),
        "ratio": round(ratio, 3),
        "tolerance": tolerance,
        "agrees": abs(ratio - 1) <= tolerance,
    }


def focal_range(curve, total, within=FOCAL_WITHIN):
    """The focals the clip cannot tell from the best one, or None when no
    fixed focal solve reached every frame.

    curve holds [focal mm, error px or None, solved frames] for solves with
    the focal fixed, from the shortest focal up. The best is the least error
    of the solves that reach all total frames; the range is the unbroken
    run of such solves around it within the fraction within of its error.
    An end of the range is open when the run reaches the end of the curve:
    the clip allows focals beyond the ones tried.
    """
    full = [error is not None and solved == total for _, error, solved in curve]
    if not any(full):
        return None
    best = min((i for i, ok in enumerate(full) if ok), key=lambda i: curve[i][1])
    limit = curve[best][1] * (1 + within)

    def near(i):
        return 0 <= i < len(curve) and full[i] and curve[i][1] <= limit

    low, high = best, best
    while near(low - 1):
        low -= 1
    while near(high + 1):
        high += 1
    return {
        "samples": curve,
        "within": within,
        "best_mm": curve[best][0],
        "best_error_px": curve[best][1],
        "range_mm": [curve[low][0], curve[high][0]],
        "open": [low == 0, high == len(curve) - 1],
    }


def _range_line(found):
    low, high = found["range_mm"]
    line = (
        f"focal {low:.1f} to {high:.1f} mm solves within {found['within'] * 100:g}% of the "
        f"best error, {found['best_error_px']:g} px at {found['best_mm']:.1f} mm"
    )
    ends = [
        name for name, is_open in zip(("shorter", "longer"), found["open"], strict=True) if is_open
    ]
    if ends:
        line += f"; {' and '.join(ends)} focals than the ones tried may fit as well"
    return line


def _rolling_line(rolling):
    ms, drop = rolling["readout_ms"], rolling["drop"]
    error = rolling["error_px"]
    if rolling["readout_frames"] == 0:
        return "no rolling shutter: no row by row readout explains any of the residual"
    line = (
        f"a rolling shutter readout of {ms:g} ms explains {drop * 100:.0f}% of the "
        f"residual, {error['global_shutter']:g} to {error['rolling_shutter']:g} px"
    )
    if drop > ROLLING_DROP:
        line += (
            ": rolling shutter is what keeps the solve from good, since the solve "
            "takes each frame as taken at one instant"
        )
    return line


def _focal_line(check):
    agrees = "agrees with" if check["agrees"] else "disagrees with"
    return (
        f"the solved focal {check['solved_mm']} mm {agrees} the {check['metadata_mm']} mm "
        f"the footage's metadata gives (ratio {check['ratio']}, tolerance "
        f"{check['tolerance'] * 100:g}%)"
    )


def assess(stats):
    """Return {"verdict", "flags", "reasons"}.

    stats holds valid, unsolved_frames, total_frames, average_error,
    min_live_tracks, min_live_frame, parallax_px, height, tripod and
    implausible_depth, and focal_check when the footage gave a focal. A
    focal that agrees is a reason without a flag; one that disagrees is
    flagged focal_disagrees.

    stats may also hold rolling_shutter, what shutter.rolling_shutter
    found, and focal_range, what focal_range found. Each is a reason; a
    readout that drops the residual by more than ROLLING_DROP is flagged
    rolling_shutter, and a range open at an end focal_unconstrained.
    agreeing_starts, how many solve starts reached the kept solve, is
    flagged unrepeatable under 2.
    """
    if not stats["valid"]:
        return {
            "verdict": "failed",
            "flags": ["no_solve"],
            "reasons": ["the solver found no camera path"],
        }
    flags, reasons = [], []
    unsolved = stats["unsolved_frames"]
    total = stats["total_frames"]
    error = stats["average_error"]

    if unsolved:
        flags.append("frames_unsolved")
        reasons.append(
            f"{len(unsolved)} of {total} frames have no camera: {frame_ranges(unsolved)}"
        )
    if stats["min_live_tracks"] < MIN_LIVE_TRACKS:
        flags.append("few_tracks")
        reasons.append(
            f"frame {stats['min_live_frame']} has {stats['min_live_tracks']} "
            f"live tracks; a solid solve needs {MIN_LIVE_TRACKS}"
        )
    if little_parallax(stats["parallax_px"], stats["height"]):
        flags.append("little_parallax")
        model = (
            "the tripod solve used is the honest model"
            if stats["tripod"]
            else "a tripod solve is the honest model"
        )
        reasons.append(
            f"little parallax: the camera mostly rotates, so depth is unreliable and {model}"
        )
    if stats["implausible_depth"]:
        flags.append("implausible_depth")
        reasons.append(
            f"{stats['implausible_depth']} solved points sit at, near or "
            "behind the camera, so their depth is wrong"
        )
    if error > GOOD_ERROR:
        flags.append("high_error")
        reasons.append(f"average error is {error:.2f} px, above {GOOD_ERROR} px")
    check = stats.get("focal_check")
    if check:
        if not check["agrees"]:
            flags.append("focal_disagrees")
        reasons.append(_focal_line(check))
    rolling = stats.get("rolling_shutter")
    if rolling:
        if rolling["drop"] > ROLLING_DROP:
            flags.append("rolling_shutter")
        reasons.append(_rolling_line(rolling))
    found = stats.get("focal_range")
    if found:
        if any(found["open"]):
            flags.append("focal_unconstrained")
        reasons.append(_range_line(found))
    agreeing = stats.get("agreeing_starts")
    if agreeing is not None and agreeing < 2:
        flags.append("unrepeatable")
        reasons.append(
            "no two solve starts ended on the same tracks, so another run may keep another solve"
        )

    solved_fraction = 1 - len(unsolved) / total
    if solved_fraction < MIN_SOLVED_FRACTION or error > USABLE_ERROR:
        verdict = "failed"
    elif flags:
        verdict = "usable"
    else:
        verdict = "good"
    return {"verdict": verdict, "flags": flags, "reasons": reasons}
