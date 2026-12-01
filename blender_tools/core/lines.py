"""The pieces of the short result lines each tool prints in its panel and
shell. Plain Python, no bpy."""


def unit(report):
    return "m" if report["units"] == "metres" else "solve units"


def number(value):
    return f"{value:.4g}"


def frame_ranges(frames):
    """'3-5, 9' for [3, 4, 5, 9]."""
    spans = []
    for frame in sorted(frames):
        if spans and frame == spans[-1][1] + 1:
            spans[-1][1] = frame
        else:
            spans.append([frame, frame])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in spans)
