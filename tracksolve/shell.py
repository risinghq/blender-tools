"""bin/surface, bin/scale, bin/drop, bin/preview and bin/lens: the steps
after the solve, run in headless Blender on the .blend bin/track wrote.
Plain Python, no bpy."""

import argparse
from pathlib import Path

from blender_tools import job as jobs
from blender_tools.runner import binary, host_path

from .lengths import PRESETS, RECTANGLES

DROP_DEFAULTS = {"count": 12, "size": 0.1, "height": 0.5, "seed": 1}
PREVIEW_DEFAULTS = {"samples": 16, "percentage": 50}


def _surface(parser):
    parser.description = (
        "Fit the surface to the tracks named, or to the plane found among "
        "the solved points, and orient the scene on it. With --rect, then fit "
        "its plane and the scale to a rectangle of known size clicked on it."
    )
    parser.add_argument("tracks", nargs="*", help="3 or more track names on the surface")
    parser.add_argument(
        "--find",
        action="store_true",
        help="rank the planes among the solved points and use the largest floor-like one",
    )
    parser.add_argument(
        "--pick", type=int, metavar="N", help="with --find, use plane N of the ranked list"
    )
    parser.add_argument(
        "--densify",
        action="store_true",
        help="then track more features inside the surface and add those on its plane",
    )
    parser.add_argument(
        "--rect",
        action="store_true",
        help="last, fit the plane and the scale to a rectangle of known size on the surface",
    )
    parser.add_argument(
        "--frame",
        dest="frames",
        type=int,
        action="append",
        help="with --rect, a frame the corners are clicked on; repeat with --corners",
    )
    parser.add_argument(
        "--corners",
        nargs=4,
        type=_point,
        action="append",
        metavar="X,Y",
        help="with --rect, the rectangle's 4 corners in pixels from the frame's top left, "
        "in order around it",
    )
    parser.add_argument("--preset", choices=list(RECTANGLES), help="with --rect, its size")
    parser.add_argument(
        "--size", type=_point, metavar="W,H", help="with --rect, its sides in metres"
    )


def _rect_error(args):
    frames, corners = args["frames"] or [], args["corners"] or []
    if not args["rect"]:
        if frames or corners or args["preset"] or args["size"]:
            return "--frame, --corners, --preset and --size go with --rect"
        return None
    if not frames or len(frames) != len(corners):
        return "with --rect, pass --frame and --corners once for each frame"
    if len(set(frames)) != len(frames):
        return "with --rect, pass each --frame once"
    if (args["preset"] is None) == (args["size"] is None):
        return "with --rect, pass --preset or --size"
    return None


def _point(text):
    try:
        x, y = (float(v) for v in text.split(","))
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{text!r} is not x,y") from e
    return [x, y]


def _scale(parser):
    parser.description = (
        "Scale the scene so two tracks, or two points clicked on a frame, are a real length apart."
    )
    parser.add_argument("first", nargs="?", help="track name")
    parser.add_argument("second", nargs="?", help="track name")
    parser.add_argument(
        "length", nargs="?", type=float, help="the real distance between them in metres"
    )
    parser.add_argument("--frame", type=int, help="the frame the points are on")
    parser.add_argument(
        "--points",
        nargs=2,
        type=_point,
        metavar="X,Y",
        help="two points in pixels from the frame's top left, cast onto the surface",
    )
    parser.add_argument(
        "--length", dest="real", type=float, metavar="METRES", help="their real distance"
    )
    parser.add_argument("--preset", choices=list(PRESETS), help="a known length")
    parser.add_argument(
        "--corners",
        nargs=2,
        type=_point,
        metavar="X,Y",
        help="the sheet's other two corners, to check its sides against the preset's sheet",
    )


def _scale_error(args):
    by_tracks = args["first"] is not None
    if by_tracks:
        if args["length"] is None or args["points"] or args["frame"] is not None:
            return "name 2 tracks and their length, or pass --frame and --points"
        return None
    if args["points"] is None or args["frame"] is None:
        return "name 2 tracks and their length, or pass --frame and --points"
    if (args["real"] is None) == (args["preset"] is None):
        return "with --points, pass --length or --preset"
    return None


def _drop(parser):
    parser.description = (
        "Drop rigid-body cubes onto the surface, bake their fall and set the "
        "render up to lay them over the footage."
    )
    for key, value in DROP_DEFAULTS.items():
        parser.add_argument(f"--{key}", type=type(value), default=value, help=f"default {value}")


def _preview(parser):
    parser.description = "Render a preview video and a contact sheet of the composite."
    for key, value in PREVIEW_DEFAULTS.items():
        parser.add_argument(f"--{key}", type=type(value), default=value, help=f"default {value}")


def _lens(parser):
    parser.description = (
        "Write the solved lens as ST-maps that undistort and redistort, the clip "
        "undistorted onto a canvas that holds every pixel, and a report."
    )
    parser.add_argument(
        "--out", type=Path, help="output folder (default: BLEND-lens next to the .blend)"
    )


STEPS = {
    "surface": (_surface, ("report", "-surface.json")),
    "scale": (_scale, ("report", "-scale.json")),
    "drop": (_drop, ("report", "-drop.json")),
    "preview": (
        _preview,
        ("report", "-preview.json"),
        ("video", "-preview.mp4"),
        ("sheet", "-preview.png"),
    ),
    "lens": (
        _lens,
        ("report", "-lens.json"),
        ("undistort", "-undistort.exr"),
        ("redistort", "-redistort.exr"),
        ("plate", "-undistorted"),
    ),
}


def arguments(name, argv):
    parser = argparse.ArgumentParser(prog=name)
    parser.add_argument("blend", type=Path, help="the solved .blend bin/track wrote")
    STEPS[name][0](parser)
    args = vars(parser.parse_args(argv))
    if name == "surface":
        if args["tracks"] and args["find"]:
            parser.error("name 3 or more tracks, or pass --find")
        if not (args["tracks"] or args["find"] or args["densify"] or args["rect"]):
            parser.error("name 3 or more tracks, or pass --find, --densify or --rect")
        if args["pick"] is not None and not args["find"]:
            parser.error("--pick picks from the planes --find ranks")
        error = _rect_error(args)
        if error:
            parser.error(error)
    if name == "scale":
        error = _scale_error(args)
        if error:
            parser.error(error)
        if args["first"] is None:
            args["length"] = args.pop("real")
        else:
            args.pop("real")
    blend = args.pop("blend").resolve()
    if "out" in args:
        args["out"] = (args["out"] or blend.with_name(f"{blend.stem}-{name}")).resolve()
    return blend, args


def job(name, blend, args, blender):
    """The job spec and the files it writes: beside blend, or in the
    folder args["out"] names."""
    folder = args.pop("out", blend.parent)
    folder.mkdir(parents=True, exist_ok=True)
    files = {kind: folder / (blend.stem + ext) for kind, ext in STEPS[name][1:]}
    spec = {"command": name, **args}
    spec.update({kind: host_path(path, blender) for kind, path in files.items()})
    return spec, files


def main(name, argv=None):
    blend, args = arguments(name, argv)
    blender = binary()
    spec, files = job(name, blend, args, blender)
    jobs.run(name, "tracksolve.headless", spec, blend=blend, blender=blender)
    print("\n".join(f"{kind}: {path}" for kind, path in files.items()))
