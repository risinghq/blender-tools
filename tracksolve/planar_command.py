"""bin/planar. Plain Python, no bpy."""

import argparse
import json
from pathlib import Path

from blender_tools import job as jobs
from blender_tools import plate
from blender_tools.runner import binary, host_path

from .options import PLANAR_DEFAULTS, parse_pairs

DEFAULT_NAME = "Planar"


def _corner(text):
    try:
        x, y = (float(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"a corner is x,y in pixels, not {text!r}") from None
    return [x, y]


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="planar",
        description="Track a flat thing in a clip from its 4 corners on one frame, pin an "
        "image to it, and write a plane track, a JSON report, a contact sheet PNG and a "
        "half-size preview video.",
    )
    parser.add_argument(
        "source",
        type=Path,
        help="a .blend with a clip, such as the one bin/track wrote, a video file, the "
        "first image of a sequence, or a plate folder or plate.json bin/ingest wrote",
    )
    parser.add_argument("--frame", type=int, required=True, help="the frame the corners are on")
    parser.add_argument(
        "--corners",
        type=_corner,
        nargs=4,
        required=True,
        metavar="X,Y",
        help="the 4 corners in image pixels from the top left, in order around the quad, "
        "the first where the image's top left goes",
    )
    parser.add_argument(
        "--image",
        type=Path,
        help="a still, a video, the first image of a sequence or a folder of one "
        "(default: a numbered grid)",
    )
    parser.add_argument(
        "--name",
        default=DEFAULT_NAME,
        help=f"the plane track's name, added to the file names (default {DEFAULT_NAME})",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="output folder (default: beside the .blend, or CLIP-planar beside the clip)",
    )
    parser.add_argument(
        "--set",
        dest="options",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="change a tracking option; repeatable. Options and defaults: "
        + ", ".join(f"{k}={v}" for k, v in PLANAR_DEFAULTS.items()),
    )
    args = parser.parse_args(argv)
    if not args.name.strip() or "/" in args.name:
        parser.error("--name needs a name without /")
    try:
        args.options = parse_pairs(args.options, PLANAR_DEFAULTS)
    except ValueError as e:
        parser.error(str(e))
    if args.image is not None and not args.image.exists():
        parser.error(f"--image: {args.image} does not exist")
    source = args.source.resolve()
    if not source.exists():
        parser.error(f"{args.source} does not exist")
    return source, args


def job(source, args, blender):
    """The job spec and the files it writes. A .blend is changed in place;
    a clip gets a new .blend in the output folder."""
    blend = source if source.suffix == ".blend" else None
    clip = None
    if blend is None:
        clip = plate.first_frame(source) if plate.is_plate(source) else source
        stem = plate.folder(source).name if plate.is_plate(source) else source.stem
        out = args.out or source.with_name(f"{stem}-planar")
    else:
        stem = source.stem
        out = args.out or source.parent
    if args.name != DEFAULT_NAME:
        stem = f"{stem}-{args.name}"
    files = {
        kind: out.resolve() / f"{stem}-planar{ext}"
        for kind, ext in (("report", ".json"), ("sheet", ".png"), ("video", ".mp4"))
    }
    files["blend"] = blend or out.resolve() / f"{stem}-planar.blend"
    spec = {
        "command": "planar",
        "clip": host_path(clip, blender) if clip else None,
        "frame": args.frame,
        "corners": args.corners,
        "image": host_path(args.image.resolve(), blender) if args.image else None,
        "name": args.name,
        "options": args.options,
    }
    spec.update({kind: host_path(path, blender) for kind, path in files.items()})
    return spec, blend, files


def main(argv=None):
    source, args = arguments(argv)
    blender = binary()
    spec, blend, files = job(source, args, blender)
    jobs.run("planar", "tracksolve.headless", spec, blend=blend, blender=blender)
    report = json.loads(files["report"].read_text(encoding="utf-8"))
    lines = [f"  - {reason}" for reason in report["reasons"]]
    lines += [f"{kind}: {path}" for kind, path in files.items() if kind != "report"]
    print("\n".join(lines))
