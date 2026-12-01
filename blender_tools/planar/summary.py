"""Short lines that state a planar track's result. Plain Python, no bpy."""

from ..core.lines import frame_ranges, number, unit


def planar_lines(name, summary):
    """Lines for the summary planar.planar_track stores of the plane track
    name."""
    frames = summary["frames"]
    kept = "Blender's plane solver" if summary["solver"] == "blender" else "the fit"
    counted = f"{frames['tracked']} of {frames['total']} frames"
    if frames.get("solved"):
        counted = (
            f"{frames['tracked']} tracked and {frames['solved']} solved of {frames['total']} frames"
        )
    lines = [
        f"{name}: {summary['verdict']}, {counted}",
        f"Fit error: worst {number(summary['fit_error_px'])} px; corner drift: worst "
        + (
            f"{number(summary['drift_px'])} px" if summary["drift_px"] is not None else "unmeasured"
        ),
        f"Blender's solver drifts {number(summary['blender_drift_px'])} px from the fit, "
        f"{kept} kept",
        f"Features on the plane: at least {summary['features_min']} a frame",
    ]
    if frames["failed"]:
        lines.append(f"Failed: {len(frames['failed'])} frames, {frame_ranges(frames['failed'])}")
    plane = summary["plane_3d"]
    if plane and plane["placed"]:
        u = unit(plane)
        normal = ", ".join(f"{v:.3f}" for v in plane["normal"])
        width, height = plane["size"]
        lines.append(f"3D plane: {number(width)} x {number(height)} {u}, normal ({normal})")
        if plane["corner_rms"] is not None:
            lines.append(
                f"3D plane to the 2D track: {number(plane['corner_rms'])} px RMS, "
                f"{number(plane['corner_rms_before'])} px before refining"
            )
    elif plane:
        lines.append(f"No 3D plane: {plane['reason']}")
    return lines
