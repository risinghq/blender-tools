"""bin/surface, bin/scale, bin/drop and bin/preview: the steps after the
solve, run in headless Blender on the .blend bin/track wrote. Plain
Python, no bpy."""

import argparse
from pathlib import Path

from blender_tools import job as jobs
from blender_tools.runner import binary, host_path

DROP_DEFAULTS = {"count": 12, "size": 0.1, "height": 0.5, "seed": 1}
PREVIEW_DEFAULTS = {"samples": 16, "percentage": 50}


def _surface(parser):
    parser.description = (
        "Fit the surface to the tracks named, or to the plane found among "
        "the solved points, and orient the scene on it."
    )
    parser.add_argument("tracks", nargs="*", help="3 or more track names on the surface")
    parser.add_argument(
        "--find", action="store_true", help="use the tracks of the largest plane found"
    )


def _scale(parser):
    parser.description = "Scale the scene so two tracks are a real length apart."
    parser.add_argument("first", help="track name")
    parser.add_argument("second", help="track name")
    parser.add_argument("length", type=float, help="the real distance between them in metres")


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
}


def arguments(name, argv):
    parser = argparse.ArgumentParser(prog=name)
    parser.add_argument("blend", type=Path, help="the solved .blend bin/track wrote")
    STEPS[name][0](parser)
    args = vars(parser.parse_args(argv))
    if name == "surface" and bool(args["tracks"]) == args["find"]:
        parser.error("name 3 or more tracks, or pass --find")
    return args.pop("blend").resolve(), args


def job(name, blend, args, blender):
    files = {kind: blend.with_name(blend.stem + ext) for kind, ext in STEPS[name][1:]}
    spec = {"command": name, **args}
    spec.update({kind: host_path(path, blender) for kind, path in files.items()})
    return spec, files


def main(name, argv=None):
    blend, args = arguments(name, argv)
    blender = binary()
    spec, files = job(name, blend, args, blender)
    jobs.run(name, "tracksolve.headless", spec, blend=blend, blender=blender)
    print("\n".join(f"{kind}: {path}" for kind, path in files.items()))
