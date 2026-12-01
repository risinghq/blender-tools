"""Short lines that state the lens and export results. Plain Python, no
bpy."""

from ..core.lines import number


def lens_lines(report):
    lens = report["lens"]
    over = report["overscan"]
    width, height = lens["size"]
    canvas_width, canvas_height = over["size"]
    terms = ", ".join(f"{k} {number(v)}" for k, v in lens["coefficients"].items())
    trip = report["round_trip_px"]
    return [
        f"Lens: {lens['model'].lower()}, {terms}",
        f"Focal: {number(lens['focal_px'])} px, {number(lens['focal_mm'])} mm "
        f"on {number(lens['sensor_width_mm'])} mm",
        f"Overscan: {width}x{height} to {canvas_width}x{canvas_height}, "
        f"{over['pad_px'][0]} and {over['pad_px'][1]} px each side",
        f"Round trip: {trip['rms']:.2g} px RMS, worst {trip['worst']:.2g} px",
    ]


def export_lines(report):
    camera = report["camera"]
    width, height = camera["resolution"]
    first, last = report["frames"]
    return [
        f"Camera: {number(camera['focal_mm'])} mm on {number(camera['sensor_width_mm'])} mm, "
        f"{width}x{height}, frames {first} to {last} at {number(report['fps'])} fps",
        f"Objects: {', '.join(report['objects']) or 'none'}",
    ]
