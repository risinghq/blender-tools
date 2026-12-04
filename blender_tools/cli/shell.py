"""bin/surface, bin/scale, bin/proxy, bin/holdout, bin/matte, bin/light, bin/drop,
bin/smoke, bin/sand, bin/liquid, bin/drape, bin/preview, bin/render, bin/lens and
bin/export: the steps after the solve, run in headless Blender on the .blend
bin/track wrote. Plain Python, no bpy."""

import argparse
from pathlib import Path

from ..core import job as jobs
from ..core.runner import binary, host_path
from ..lightmatch.references import REFERENCES
from ..setbuild.lengths import PRESETS, RECTANGLES
from ..simulate.presets import (
    DRAPE,
    DRAPE_DEFAULTS,
    DROP,
    LIQUID,
    LIQUID_DEFAULTS,
    SAND,
    SAND_DEFAULTS,
    SMOKE,
    SMOKE_DEFAULTS,
)
from . import fleet_render

DROP_DEFAULTS = {"count": 12, "size": 0.1, "height": 0.5, "seed": 1}
DROP_RANGES = {"tilt": 180.0, "spin": 360.0}
PROXY_MARGIN = 0.05
HOLDOUT_SHAPES = ("box", "cylinder")
PREVIEW_DEFAULTS = {"samples": 16, "percentage": 50}
RENDER_DEFAULTS = {"samples": 64, "percentage": 100}
REFERENCE_DEFAULTS = {"albedo": 0.8, "ambient": 0.3}
SMOKE_KINDS = ("smoke", "fire", "both")
SMOKE_HELP = {
    "radius": "the clicked emitter's radius in the scene's units",
    "voxel": "the simulation's cell size",
    "around": "the domain's reach beyond the emitter's path at the sides",
    "above": "the domain's reach above the emitter's path",
    "density": "the smoke material's density",
}
SAND_HELP = {
    "radius": "the clicked pour's nozzle radius in the scene's units",
    "above": "the nozzle's height above the clicked point",
    "speed": "the pour's downward speed as it leaves the nozzle, per second",
    "seconds": "how long the clicked pour runs",
    "voxel": "the simulation's cell size; each holds 27 particles",
    "friction": "the grains' friction, the tangent of the pile's slope",
}
LIQUID_HELP = {
    "radius": "the clicked pour's radius in the scene's units",
    "above": "the pour's height above the clicked point",
    "speed": "the clicked pour's downward speed per second",
    "seconds": "how long the clicked pour runs",
    "voxel": "the simulation's cell size",
    "around": "the domain's reach beyond the source's path at the sides",
}
DRAPE_HELP = {
    "size": "the square sheet's side in the scene's units",
    "above": "the sheet's starting height above the point or the object's top",
    "cell": "the sheet's cell size",
    "bend": "how easily the sheet folds, from 0 to 1",
    "friction": "how much the sheet holds on to what it lands on",
}
STEP_PRESETS = {
    "drop": DROP,
    "smoke": SMOKE,
    "sand": SAND,
    "liquid": LIQUID,
    "drape": DRAPE,
    "light": REFERENCES,
}


def _preset_flag(parser, presets, text):
    named = "; ".join(f"{key}: {about}" for key, (_, about, _) in presets.items())
    parser.add_argument("--preset", choices=list(presets), help=f"{text}. {named}")


def _settings(parser, helps, defaults):
    """A float flag for each setting in helps, defaulting to defaults."""
    for key, text in helps.items():
        value = defaults[key]
        parser.add_argument(f"--{key}", type=float, default=value, help=f"{text} (default {value})")


def _parse(parser, name, argv):
    """argv parsed, with a step's --preset values as the defaults, so a flag
    given beside the preset wins."""
    args = vars(parser.parse_args(argv))
    if name not in STEP_PRESETS:
        return args
    preset = args.pop("preset")
    if preset is None:
        return args
    parser.set_defaults(**STEP_PRESETS[name][preset][2])
    args = vars(parser.parse_args(argv))
    args.pop("preset")
    return args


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
    lower = parser.add_mutually_exclusive_group()
    lower.add_argument(
        "--lower-depth",
        type=float,
        metavar="D",
        help="then move the surface this far down, in the scene's units, onto what the "
        "tracked surface rests on",
    )
    lower.add_argument(
        "--lower",
        nargs=3,
        metavar=("F", "X,Y", "X,Y"),
        help="then move the surface down by the depth a frame shows: a point on the surface's "
        "edge and the point straight below it, in pixels from the frame's top left",
    )
    parser.add_argument(
        "--outline",
        nargs="+",
        metavar="F X,Y",
        help="last, bound the surface by a frame and 3 or more of its corners, in pixels from "
        "the frame's top left: a table's edges",
    )


def _surface_error(args):
    try:
        if args["lower"] is not None:
            args["lower"] = _frame_points(args["lower"])
        if args["outline"] is not None:
            args["outline"] = _frame_points(args["outline"])
    except argparse.ArgumentTypeError as e:
        return str(e)
    if args["outline"] is not None and len(args["outline"]) < 4:
        return "--outline takes a frame and 3 or more corners"
    return _rect_error(args)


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
        "Drop rigid bodies onto the surface, bake their fall against the surface, "
        "the proxies and the holdouts, and set the render up to lay them over the "
        "footage. Cubes unless --object or --collection names what to drop."
    )
    for key, value in DROP_DEFAULTS.items():
        parser.add_argument(f"--{key}", type=type(value), default=value, help=f"default {value}")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--object", metavar="NAME", help="drop copies of this object")
    source.add_argument(
        "--collection", metavar="NAME", help="drop copies of this collection's objects, mixed"
    )
    parser.add_argument(
        "--from",
        dest="source_file",
        type=Path,
        metavar="FILE",
        help="take the object or collection from this .blend instead of the open one",
    )
    parser.add_argument(
        "--tilt",
        type=float,
        default=DROP_RANGES["tilt"],
        metavar="DEG",
        help="tilt each body up to this far from upright, 0 to 180 (default 180)",
    )
    parser.add_argument(
        "--spin",
        type=float,
        default=DROP_RANGES["spin"],
        metavar="DEG",
        help="turn each body up to this far about its own up axis, 0 to 360 (default 360)",
    )
    parser.add_argument(
        "--scale",
        type=_point,
        default=[1.0, 1.0],
        metavar="MIN,MAX",
        help="scale each body by a random factor in this range (default 1,1)",
    )
    parser.add_argument(
        "--pieces",
        type=int,
        default=1,
        metavar="N",
        help="break each body into N pieces glued together that come apart on impact "
        "(default 1, whole); the body must be a closed mesh",
    )
    parser.add_argument(
        "--strength",
        type=float,
        default=300.0,
        help="how hard the glue holds: 1 breaks under the body's own weight (default 300)",
    )
    _preset_flag(parser, DROP, "set the values this preset names")


def _drop_source(args):
    path = args.pop("source_file")
    named = {"object": args.pop("object"), "collection": args.pop("collection")}
    kind = next((k for k, v in named.items() if v), None)
    name = named.get(kind)
    if kind is None:
        if path:
            return "--from goes with --object or --collection"
        args["source"] = None
        return None
    args["source"] = {kind: name, "from": path.resolve() if path else None}
    return None


def _smoke(parser):
    parser.description = (
        "Emit smoke from a point clicked on the surface or from an object, bake it in a "
        "domain around the emitter with the surface, proxies, holdouts and dropped bodies "
        "as colliders, and set the render up to lay it over the footage."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--at",
        nargs=2,
        metavar=("F", "X,Y"),
        help="a frame and a point on the set, the surface or a holdout's top, in pixels "
        "from the frame's top left",
    )
    source.add_argument("--object", metavar="NAME", help="emit from this mesh object")
    kind = SMOKE_DEFAULTS["kind"]
    parser.add_argument("--kind", choices=SMOKE_KINDS, default=kind, help=f"default {kind}")
    _settings(parser, SMOKE_HELP, SMOKE_DEFAULTS)
    parser.add_argument(
        "--no-noise", dest="noise", action="store_false", help="bake without the noise upres"
    )
    _preset_flag(parser, SMOKE, "set the values this preset names")


def _sand(parser):
    parser.description = (
        "Pour sand from above a point clicked on the set or fill an object with it, "
        "bake it with the surface, proxies, holdouts and dropped bodies as colliders, and "
        "set the render up to lay it over the footage."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--at",
        nargs=2,
        metavar=("F", "X,Y"),
        help="a frame and a point on the set, the surface or a holdout's top, in pixels "
        "from the frame's top left",
    )
    source.add_argument("--object", metavar="NAME", help="fill this closed mesh with sand")
    _settings(parser, SAND_HELP, SAND_DEFAULTS)
    _preset_flag(parser, SAND, "set the values this preset names")


def _liquid(parser):
    parser.description = (
        "Pour water from above a point clicked on the set or fill an object with it, "
        "bake it in a domain around the source with the surface, proxies, holdouts and "
        "dropped bodies as colliders, and set the render up to lay it over the footage."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--at",
        nargs=2,
        metavar=("F", "X,Y"),
        help="a frame and a point on the set, the surface or a holdout's top, in pixels "
        "from the frame's top left",
    )
    source.add_argument("--object", metavar="NAME", help="fill this closed mesh with water")
    _settings(parser, LIQUID_HELP, LIQUID_DEFAULTS)
    _preset_flag(parser, LIQUID, "set the values this preset names")


def _drape(parser):
    parser.description = (
        "Drop a square sheet of cloth from above a point clicked on the set or over "
        "an object, bake it with the surface, proxies, holdouts and dropped bodies as "
        "colliders, and set the render up to lay it over the footage."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--at",
        nargs=2,
        metavar=("F", "X,Y"),
        help="a frame and a point on the set, the surface or a holdout's top, in pixels "
        "from the frame's top left",
    )
    source.add_argument("--object", metavar="NAME", help="drape the cloth over this mesh")
    _settings(parser, DRAPE_HELP, DRAPE_DEFAULTS)
    _preset_flag(parser, DRAPE, "set the values this preset names")


def _source_error(args, key):
    """Turn --at into a frame and a point, and --object into key."""
    if args["at"]:
        try:
            args["at"] = _frame_points(args["at"])
        except argparse.ArgumentTypeError as e:
            return str(e)
    args[key] = args.pop("object")
    return None


def _planes(text):
    try:
        return [int(v) for v in text.split(",") if v.strip()]
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{text!r} is not plane numbers like 1,3") from e


def _names(text):
    return [v.strip() for v in text.split(",") if v.strip()]


def _proxy(parser):
    parser.description = (
        "Build the proxy set: the surface cut to its outline as the floor, and the "
        "ranked planes kept and the planes through named tracks as walls, each a "
        "shadow catcher and a collider."
    )
    parser.add_argument(
        "--planes",
        type=_planes,
        default=[],
        metavar="N,M",
        help="the ranked planes bin/surface --find printed to keep as walls",
    )
    parser.add_argument(
        "--tracks",
        type=_names,
        action="append",
        default=[],
        metavar="NAME,NAME,...",
        help="3 or more solved tracks on a wall Find did not rank; repeat for more walls",
    )
    parser.add_argument(
        "--wall",
        nargs="+",
        action="append",
        default=[],
        metavar=("F", "X,Y"),
        help="a frame and 3 or more corners of a wall on it, in pixels from the frame's "
        "top left: features found inside are placed and fitted as a wall; repeat for more",
    )
    parser.add_argument(
        "--margin",
        type=float,
        default=PROXY_MARGIN,
        help=f"grow each outline this far, in the scene's units (default {PROXY_MARGIN})",
    )
    floor = parser.add_mutually_exclusive_group()
    floor.add_argument(
        "--floor-depth",
        type=float,
        metavar="D",
        help="add the room's floor this far below the surface, in the scene's units",
    )
    floor.add_argument(
        "--floor",
        nargs=3,
        metavar=("F", "X,Y", "X,Y"),
        help="add the room's floor from a frame, a point on the surface's edge and the "
        "point on the floor straight below it, in pixels from the frame's top left",
    )


def _proxy_error(args):
    try:
        if args["floor"] is not None:
            args["floor"] = _frame_points(args["floor"])
        args["wall"] = [_frame_points(wall) for wall in args["wall"]]
    except argparse.ArgumentTypeError as e:
        return str(e)
    return None


def _holdout(parser):
    parser.description = (
        "Mark a real object as a holdout: a box or a cylinder on the surface "
        "that hides CG behind it, catches shadows and collides."
    )
    parser.add_argument("--frame", type=int, required=True, help="the frame the clicks are on")
    parser.add_argument(
        "--footprint",
        nargs="+",
        type=_point,
        required=True,
        metavar="X,Y",
        help="in pixels from the frame's top left: a box's 3 corners (a rectangle) or 4 "
        "(any quad), in order around it; a cylinder's centre and a rim point, or 3 rim points",
    )
    parser.add_argument("--height", type=float, help="its height in the scene's units")
    parser.add_argument("--top-frame", type=int, help="a second frame the top edge is clicked on")
    parser.add_argument(
        "--top", type=_point, metavar="X,Y", help="a point on its near top edge on --top-frame"
    )
    parser.add_argument("--shape", choices=HOLDOUT_SHAPES, default="box", help="default box")
    parser.add_argument("--name", help="replace the holdout of this name (default Holdout N)")
    parser.add_argument(
        "--on",
        metavar="NAME",
        help="the holdout it stands on: the footprint is clicked on that holdout's top",
    )


def _matte(parser):
    parser.description = (
        "Follow a holdout's real object through the plate with SAM 2.1, so the CG behind "
        "the holdout shows around the object and not only around its box. A matted "
        "holdout catches no shadows."
    )
    parser.add_argument("--holdout", required=True, metavar="NAME", help="the holdout to matte")
    parser.add_argument(
        "--frame", type=int, help="the frame to start from (default: its footprint's frame)"
    )
    for flag, text in (("on", "on the object"), ("off", "off the object")):
        parser.add_argument(
            f"--{flag}",
            action="append",
            type=_point,
            default=[],
            metavar="X,Y",
            help=f"a point {text} on --frame, in pixels from the top left; repeat for more",
        )


def _holdout_error(args):
    by_top = args["top_frame"] is not None or args["top"] is not None
    if (args["height"] is not None) == by_top:
        return "pass --height, or --top-frame and --top"
    if by_top and (args["top_frame"] is None or args["top"] is None):
        return "pass --top-frame and --top together"
    return None


def _frame_points(values):
    frame, *points = values
    try:
        frame = int(frame)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{frame!r} is not a frame number") from e
    return [frame, *(_point(p) for p in points)]


def _light(parser):
    parser.description = (
        "Light the scene as the room was lit: fit a sun, a point or an area light to "
        "shadow pairs, size it from a penumbra, set its colour and strength and the "
        "world's from a white or grey reference, and bake the plate into an "
        "environment."
    )
    parser.add_argument(
        "--pair",
        dest="pairs",
        nargs=3,
        action="append",
        metavar=("F", "X,Y", "X,Y"),
        help="a frame, a point on a real object and the point of its shadow on the surface, "
        "in pixels from the frame's top left; repeat for more pairs",
    )
    parser.add_argument(
        "--type",
        choices=("sun", "point", "area"),
        help="the light's kind (default: a sun, or a point light when the pairs' rays meet)",
    )
    parser.add_argument(
        "--penumbra",
        nargs=3,
        metavar=("F", "X,Y", "X,Y"),
        help="a frame and the inner and outer edge of one shadow's penumbra",
    )
    parser.add_argument(
        "--reference",
        nargs="+",
        metavar="F X,Y",
        help="a frame and 3 or more points around a region of a white or grey surface",
    )
    parser.add_argument(
        "--albedo",
        type=float,
        help=f"with --reference, the surface's albedo (default {REFERENCE_DEFAULTS['albedo']})",
    )
    parser.add_argument(
        "--ambient",
        type=float,
        help="with --reference, the share of its light from the world "
        f"(default {REFERENCE_DEFAULTS['ambient']})",
    )
    parser.add_argument(
        "--environment",
        action="store_true",
        help="bake the plate into BLEND-environment.exr and light the world with it",
    )
    parser.add_argument(
        "--mode",
        choices=("soft", "shadows"),
        help="soft: light from the environment alone, or with --soft-key; shadows: from the "
        "shadow pairs (default: shadows with pairs, else soft)",
    )
    parser.add_argument(
        "--soft-key",
        type=float,
        help="in soft mode, the share of the reference's light from a large soft key where the "
        "environment is brightest (default 0)",
    )
    _preset_flag(parser, REFERENCES, "with --reference, the surface's albedo")


def _light_error(args):
    try:
        args["pairs"] = [_frame_points(p) for p in args["pairs"] or []]
        if args["penumbra"]:
            args["penumbra"] = _frame_points(args["penumbra"])
        if args["reference"]:
            args["reference"] = _frame_points(args["reference"])
    except argparse.ArgumentTypeError as e:
        return str(e)
    if args["reference"] and len(args["reference"]) < 4:
        return "--reference takes a frame and 3 or more points"
    if not args["reference"] and (args["albedo"] is not None or args["ambient"] is not None):
        return "--albedo, --ambient and --preset go with --reference"
    if args["mode"] == "shadows" and args["soft_key"] is not None:
        return "--soft-key goes with --mode soft"
    keys = ("pairs", "type", "penumbra", "reference", "environment", "mode")
    if not any(args[k] for k in keys) and args["soft_key"] is None:
        return "pass --pair, --type, --penumbra, --reference, --environment, --mode or --soft-key"
    for key, value in REFERENCE_DEFAULTS.items():
        if args[key] is None:
            args[key] = value
    return None


def _preview(parser):
    parser.description = "Render a preview video and a contact sheet of the composite."
    for key, value in PREVIEW_DEFAULTS.items():
        parser.add_argument(f"--{key}", type=type(value), default=value, help=f"default {value}")


def _render(parser):
    parser.description = (
        "Render the composite and every pass a comp needs, as multilayer EXR "
        "frames, and the composite as PNG frames."
    )
    for key, value in RENDER_DEFAULTS.items():
        parser.add_argument(f"--{key}", type=type(value), default=value, help=f"default {value}")
    parser.add_argument(
        "--frames",
        nargs=2,
        type=int,
        metavar=("FIRST", "LAST"),
        help="the frames to render (default: the whole clip)",
    )
    parser.add_argument(
        "--out", type=Path, help="output folder (default: BLEND-render next to the .blend)"
    )
    parser.add_argument(
        "--hosts",
        type=_hosts,
        metavar="HOST,...",
        help="split the frames over these fleet hosts, through cap",
    )
    parser.add_argument(
        "--batch",
        type=int,
        metavar="N",
        help="with --hosts, frames per batch (default: four batches per host)",
    )


def _hosts(text):
    hosts = [h for h in text.split(",") if h]
    if not hosts or len(set(hosts)) != len(hosts):
        raise argparse.ArgumentTypeError("name each host once, separated by commas")
    return hosts


def _lens(parser):
    parser.description = (
        "Write the solved lens as ST-maps that undistort and redistort, the clip "
        "undistorted onto a canvas that holds every pixel, and a report."
    )
    parser.add_argument(
        "--out", type=Path, help="output folder (default: BLEND-lens next to the .blend)"
    )


def _export(parser):
    parser.description = (
        "Hand the shot to a comp or a game engine: the solved camera and the layout as FBX, "
        "Alembic and USD, with the lens's ST-maps and the undistorted plate they line up with."
    )
    parser.add_argument(
        "--out", type=Path, help="output folder (default: BLEND-export next to the .blend)"
    )


STEPS = {
    "surface": (_surface, ("report", "-surface.json")),
    "scale": (_scale, ("report", "-scale.json")),
    "proxy": (_proxy, ("report", "-proxy.json")),
    "holdout": (_holdout, ("report", "-holdout.json")),
    "matte": (_matte, ("report", "-matte.json")),
    "light": (_light, ("report", "-light.json")),
    "drop": (_drop, ("report", "-drop.json")),
    "smoke": (_smoke, ("report", "-smoke.json")),
    "sand": (_sand, ("report", "-sand.json")),
    "liquid": (_liquid, ("report", "-liquid.json")),
    "drape": (_drape, ("report", "-drape.json")),
    "preview": (
        _preview,
        ("report", "-preview.json"),
        ("video", "-preview.mp4"),
        ("sheet", "-preview.png"),
    ),
    "render": (
        _render,
        ("report", "-render.json"),
        ("passes", "-passes"),
        ("comp", "-comp"),
    ),
    "lens": (
        _lens,
        ("report", "-lens.json"),
        ("undistort", "-undistort.exr"),
        ("redistort", "-redistort.exr"),
        ("plate", "-undistorted"),
    ),
    "export": (
        _export,
        ("report", "-export.json"),
        ("fbx", ".fbx"),
        ("abc", ".abc"),
        ("usd", ".usdc"),
        ("undistort", "-undistort.exr"),
        ("redistort", "-redistort.exr"),
        ("plate", "-undistorted"),
    ),
}


def arguments(name, argv):
    parser = argparse.ArgumentParser(prog=name)
    parser.add_argument("blend", type=Path, help="the solved .blend bin/track wrote")
    STEPS[name][0](parser)
    args = _parse(parser, name, argv)
    if name == "surface":
        if args["tracks"] and args["find"]:
            parser.error("name 3 or more tracks, or pass --find")
        steps = ("tracks", "find", "densify", "rect", "lower_depth", "lower", "outline")
        if not any(args[s] for s in steps):
            parser.error(
                "name 3 or more tracks, or pass --find, --densify, --rect, --lower or --outline"
            )
        if args["pick"] is not None and not args["find"]:
            parser.error("--pick picks from the planes --find ranks")
        error = _surface_error(args)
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
    if name == "proxy":
        error = _proxy_error(args)
        if error:
            parser.error(error)
    if name == "holdout":
        error = _holdout_error(args)
        if error:
            parser.error(error)
    if name == "drop":
        error = _drop_source(args)
        if error:
            parser.error(error)
    if name in ("smoke", "sand", "liquid", "drape"):
        error = _source_error(args, {"smoke": "emitter", "drape": "over"}.get(name, "source"))
        if error:
            parser.error(error)
    if name == "light":
        error = _light_error(args)
        if error:
            parser.error(error)
    if name == "render" and args["batch"] is not None:
        if not args["hosts"]:
            parser.error("--batch sizes the batches --hosts spreads")
        if args["batch"] < 1:
            parser.error("--batch takes at least 1 frame")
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
    if args.get("environment") is True:
        files["environment"] = folder / f"{blend.stem}-environment.exr"
        files["environment_preview"] = folder / f"{blend.stem}-environment.png"
    spec = {"command": name, **args}
    # Drop's source is a dict that may name a library file; Sand's and
    # Liquid's is an object's name.
    source = spec.get("source")
    if isinstance(source, dict) and source["from"]:
        spec["source"] = {**source, "from": host_path(source["from"], blender)}
    spec.update({kind: host_path(path, blender) for kind, path in files.items()})
    return spec, files


def main(name, argv=None):
    blend, args = arguments(name, argv)
    blender = binary()
    fleet = {key: args.pop(key) for key in ("hosts", "batch") if key in args}
    spec, files = job(name, blend, args, blender)
    if fleet.get("hosts"):
        fleet_render.render(blend, {**args, **fleet}, files, blender)
    else:
        jobs.run(name, "blender_tools.cli.headless", spec, blend=blend, blender=blender)
    print("\n".join(f"{kind}: {path}" for kind, path in files.items()))
