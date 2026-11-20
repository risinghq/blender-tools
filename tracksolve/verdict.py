"""The verdict on a solve, from its numbers alone. No bpy."""

MIN_LIVE_TRACKS = 8
LITTLE_PARALLAX = 0.002
MIN_SOLVED_FRACTION = 0.5
GOOD_ERROR = 1.0
USABLE_ERROR = 3.0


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


def assess(stats):
    """Return {"verdict", "flags", "reasons"}.

    stats holds valid, unsolved_frames, total_frames, average_error,
    min_live_tracks, min_live_frame, parallax_px, height, tripod and
    implausible_depth.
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

    solved_fraction = 1 - len(unsolved) / total
    if solved_fraction < MIN_SOLVED_FRACTION or error > USABLE_ERROR:
        verdict = "failed"
    elif flags:
        verdict = "usable"
    else:
        verdict = "good"
    return {"verdict": verdict, "flags": flags, "reasons": reasons}
