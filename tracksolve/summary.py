"""Short lines that state a step's result, for the panel and the shell.
Plain Python, no bpy."""


def _unit(report):
    return "m" if report["units"] == "metres" else "solve units"


def _n(value):
    return f"{value:.4g}"


def found_lines(found):
    return [
        f"{found['found']} of {found['solved']} solved tracks lie on one plane",
        "They are selected: check them, then Set Surface",
    ]


def surface_lines(surface):
    unit = _unit(surface)
    h = surface["camera_height"]
    r = surface["residual"]
    return [
        f"Points: {surface['points']['used']} used, {surface['points']['rejected']} rejected",
        f"Residual: RMS {_n(r['rms'])}, worst {_n(r['worst'])} {unit}",
        f"Camera height: first {_n(h['first'])}, last {_n(h['last'])} {unit}",
        f"Lowest {_n(h['min'])} (frame {h['min_frame']}), "
        f"highest {_n(h['max'])} (frame {h['max_frame']}) {unit}",
    ]


def scale_lines(scale):
    return [
        f"Metric: {scale['tracks'][0]} to {scale['tracks'][1]} is {_n(scale['length_m'])} m",
        f"1 solve unit = {_n(scale['factor'])} m",
    ]


def drop_lines(drop):
    unit = _unit(drop)
    lines = [
        f"{drop['count']} cubes of {_n(drop['size'])} {unit}, seed {drop['seed']}",
        f"{drop['resting']} of {drop['count']} at rest on frame {drop['frames'][1]}",
    ]
    if drop["warning"]:
        lines.append(f"Warning: {drop['warning']}")
    return lines
