"""Short lines that state a step's result, for the panel and the shell.
Plain Python, no bpy."""

from .verdict import frame_ranges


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


def lens_lines(report):
    lens = report["lens"]
    over = report["overscan"]
    width, height = lens["size"]
    canvas_width, canvas_height = over["size"]
    terms = ", ".join(f"{k} {_n(v)}" for k, v in lens["coefficients"].items())
    trip = report["round_trip_px"]
    return [
        f"Lens: {lens['model'].lower()}, {terms}",
        f"Focal: {_n(lens['focal_px'])} px, {_n(lens['focal_mm'])} mm "
        f"on {_n(lens['sensor_width_mm'])} mm",
        f"Overscan: {width}x{height} to {canvas_width}x{canvas_height}, "
        f"{over['pad_px'][0]} and {over['pad_px'][1]} px each side",
        f"Round trip: {trip['rms']:.2g} px RMS, worst {trip['worst']:.2g} px",
    ]


def planar_lines(name, summary):
    """Lines for the summary planar.planar_track stores of the plane track
    name."""
    frames = summary["frames"]
    kept = "Blender's plane solver" if summary["solver"] == "blender" else "the fit"
    lines = [
        f"{name}: {summary['verdict']}, {frames['tracked']} of {frames['total']} frames",
        f"Fit error: worst {_n(summary['fit_error_px'])} px; corner drift: worst "
        + (f"{_n(summary['drift_px'])} px" if summary["drift_px"] is not None else "unmeasured"),
        f"Blender's solver drifts {_n(summary['blender_drift_px'])} px from the fit, {kept} kept",
        f"Features on the plane: at least {summary['features_min']} a frame",
    ]
    if frames["failed"]:
        lines.append(f"Failed: {len(frames['failed'])} frames, {frame_ranges(frames['failed'])}")
    plane = summary["plane_3d"]
    if plane and plane["placed"]:
        unit = _unit(plane)
        normal = ", ".join(f"{v:.3f}" for v in plane["normal"])
        width, height = plane["size"]
        lines.append(f"3D plane: {_n(width)} x {_n(height)} {unit}, normal ({normal})")
    elif plane:
        lines.append(f"No 3D plane: {plane['reason']}")
    return lines


def drop_lines(drop):
    unit = _unit(drop)
    lines = [
        f"{drop['count']} cubes of {_n(drop['size'])} {unit}, seed {drop['seed']}",
        f"{drop['resting']} of {drop['count']} at rest on frame {drop['frames'][1]}",
    ]
    if drop["warning"]:
        lines.append(f"Warning: {drop['warning']}")
    return lines
