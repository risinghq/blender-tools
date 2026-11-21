"""The verdict on a solve, from its numbers alone. No bpy."""

MIN_LIVE_TRACKS = 8
LITTLE_PARALLAX = 0.002
MIN_SOLVED_FRACTION = 0.5
GOOD_ERROR = 1.0
USABLE_ERROR = 3.0
FOCAL_TOLERANCE = 0.1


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

    solved_fraction = 1 - len(unsolved) / total
    if solved_fraction < MIN_SOLVED_FRACTION or error > USABLE_ERROR:
        verdict = "failed"
    elif flags:
        verdict = "usable"
    else:
        verdict = "good"
    return {"verdict": verdict, "flags": flags, "reasons": reasons}
