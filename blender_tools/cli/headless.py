"""The Blender side of bin/track and the commands after it: a blender_tools
job whose JSON names the command and holds its arguments and output paths.
"""

from pathlib import Path

import bpy

from ..autotrack.export import export_scene
from ..autotrack.pipeline import track_clip
from ..autotrack.sheet import contact_sheet, track_labels
from ..autotrack.summary import export_lines, lens_lines
from ..core import plate as plates
from ..core import relocate
from ..core.editor import save_blend
from ..core.job import main, refuse, say
from ..core.lens_maps import write_lens
from ..core.scene import (
    FOUND_KEY,
    GRAIN_KEY,
    SHUTTER_KEY,
    SURFACE_KEY,
    load_clip,
    match_scene,
    stored,
)
from ..lightmatch import light as lights
from ..lightmatch.summary import light_lines
from ..planar import insert as inserts
from ..planar import planar as planars
from ..planar.summary import planar_lines
from ..platecomp.grain_nodes import plate_grain
from ..platecomp.plate_shutter import plate_shutter
from ..platecomp.render import check_render, preview, render
from ..setbuild import matte as mattes
from ..setbuild.densify import densify, densify_wall
from ..setbuild.layout import add_holdout, set_proxies
from ..setbuild.lengths import RECTANGLES
from ..setbuild.summary import (
    densify_lines,
    found_lines,
    holdout_lines,
    matte_lines,
    proxy_lines,
    scale_lines,
    surface_lines,
)
from ..setbuild.surface import (
    clicked_scale,
    find_surface,
    lower_surface,
    outline_surface,
    rectangle_surface,
    set_scale,
    set_surface,
)
from ..simulate.drape import add_drape
from ..simulate.drop import drop_objects
from ..simulate.liquid import add_liquid
from ..simulate.sand import add_sand
from ..simulate.smoke import add_smoke
from ..simulate.summary import drape_lines, drop_lines, liquid_lines, sand_lines, smoke_lines

MODELS = Path.home() / ".cache" / "blender-tools" / "models"


def _solved():
    scene = bpy.context.scene
    clip = scene.active_clip
    if clip is None or not clip.tracking.objects.active.reconstruction.is_valid:
        refuse("the file has no solved clip: run bin/track first")
    return scene, clip


def track(job):
    # The factory startup file holds a cube, a light and a camera, which
    # would show in a render over the footage.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    report = track_clip(job["clip"], job["options"], save=job["blend"], log=say)
    scene = bpy.context.scene
    frames = contact_sheet(scene, scene.active_clip, job["sheet"])
    report["contact_sheet"] = {"path": job["sheet"], "frames": frames}
    labels = track_labels(scene, scene.active_clip, job["labels"])
    report["track_labels"] = {"path": job["labels"], **labels}
    return report


def surface(job):
    scene, clip = _solved()
    names = job["tracks"]
    ranked = None
    find = job["find"] or not (names or stored(scene, SURFACE_KEY))
    if find:
        pick = job.get("pick")
        names = find_surface(scene, clip, None if pick is None else pick - 1)
        ranked = stored(scene, FOUND_KEY)
        for line in found_lines(ranked):
            say(line)
    report = set_surface(scene, clip, names) if names else stored(scene, SURFACE_KEY)
    densified = None
    if job.get("densify"):
        densified, report = densify(scene, clip, log=say)
        say(densify_lines(densified))
    scale_report = None
    if job.get("rect"):
        preset = job.get("preset")
        size = RECTANGLES[preset][1:] if preset else job["size"]
        clicks = {
            frame: _bottom_left(clip, corners)
            for frame, corners in zip(job["frames"], job["corners"], strict=True)
        }
        done = rectangle_surface(scene, clip, clicks, size, preset)
        report, scale_report = done["surface"], done["scale"]
        for line in scale_lines(scale_report):
            say(line)
    if job.get("lower_depth") is not None or job.get("lower"):
        clicks = None
        if job.get("lower"):
            frame, edge, below = job["lower"]
            clicks = (frame, *_bottom_left(clip, [edge, below]))
        report = lower_surface(scene, clip, job.get("lower_depth"), clicks)
    if job.get("outline"):
        frame, *corners = job["outline"]
        report = outline_surface(scene, clip, frame, _bottom_left(clip, corners))
    for line in surface_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return {
        **report,
        "found": find,
        "ranked": ranked,
        "densify": densified,
        "scale": scale_report,
    }


def _bottom_left(clip, points):
    return [(x, clip.size[1] - y) for x, y in points or ()]


def scale(job):
    scene, clip = _solved()
    if job.get("points"):
        report = clicked_scale(
            scene,
            clip,
            job["frame"],
            _bottom_left(clip, job["points"]),
            job.get("length"),
            job.get("preset"),
            _bottom_left(clip, job.get("corners")),
        )
    else:
        report = set_scale(scene, clip, [job["first"], job["second"]], job["length"])
    for line in scale_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return {**report, "surface": stored(scene, SURFACE_KEY)}


def proxy(job):
    scene, clip = _solved()
    clicks = None
    if job.get("floor"):
        frame, edge, below = job["floor"]
        clicks = (frame, *_bottom_left(clip, [edge, below]))
    outlined = [
        densify_wall(scene, clip, frame, _bottom_left(clip, corners))
        for frame, *corners in job.get("wall", [])
    ]
    report = set_proxies(
        scene,
        clip,
        job["planes"],
        job["margin"],
        [*job["tracks"], *(o["tracks"] for o in outlined)],
        floor_depth=job.get("floor_depth"),
        floor_clicks=clicks,
    )
    if outlined:
        report = {**report, "outlined": outlined}
    for line in proxy_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def holdout(job):
    scene, clip = _solved()
    top = None
    if job.get("top") is not None:
        top = (job["top_frame"], _bottom_left(clip, [job["top"]])[0])
    report = add_holdout(
        scene,
        clip,
        job["frame"],
        _bottom_left(clip, job["footprint"]),
        job["shape"],
        job.get("height"),
        top,
        job.get("name"),
        job.get("on"),
    )
    for line in holdout_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def matte(job):
    scene, clip = _solved()
    report = mattes.matte(
        scene,
        clip,
        job["holdout"],
        job.get("frame"),
        MODELS,
        _bottom_left(clip, job["on"]),
        _bottom_left(clip, job["off"]),
        say,
    )
    for line in matte_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def _light_steps(job, scene, clip):
    if job["pairs"]:
        pairs = [(frame, *_bottom_left(clip, [shown, cast])) for frame, shown, cast in job["pairs"]]
        lights.set_pairs(scene, clip, pairs, job.get("type"))
    elif job.get("type"):
        lights.set_kind(scene, clip, job["type"])
    if job.get("penumbra"):
        frame, inner, outer = job["penumbra"]
        lights.set_penumbra(scene, clip, frame, *_bottom_left(clip, [inner, outer]))
    mode = {"mode": job.get("mode"), "soft_key": job.get("soft_key")}
    chosen = any(v is not None for v in mode.values())
    if job.get("environment"):
        lights.bake_environment(scene, clip, job["environment"], **mode)
        chosen = False
    if job.get("reference"):
        frame, *points = job["reference"]
        lights.set_reference(
            scene, clip, frame, _bottom_left(clip, points), job["albedo"], job["ambient"], **mode
        )
        chosen = False
    if chosen:
        lights.set_mode(scene, clip, **mode)


def light(job):
    scene, clip = _solved()
    report = lights.light_step(scene, clip, lambda: _light_steps(job, scene, clip))
    for line in light_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def drop(job):
    scene, clip = _solved()
    report = drop_objects(
        scene,
        clip,
        job["count"],
        job["size"],
        job["height"],
        job["seed"],
        job.get("source"),
        job.get("tilt", 180.0),
        job.get("spin", 360.0),
        job.get("scale", (1.0, 1.0)),
        job.get("pieces", 1),
        job.get("strength", 300.0),
    )
    for line in drop_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def smoke(job):
    scene, clip = _solved()
    at = None
    if job.get("at"):
        frame, point = job["at"]
        at = (frame, _bottom_left(clip, [point])[0])
    report = add_smoke(
        scene,
        clip,
        at,
        job.get("emitter"),
        job["kind"],
        job["radius"],
        job["voxel"],
        job["around"],
        job["above"],
        job["density"],
        job["noise"],
    )
    for line in smoke_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def sand(job):
    scene, clip = _solved()
    at = None
    if job.get("at"):
        frame, point = job["at"]
        at = (frame, _bottom_left(clip, [point])[0])
    report = add_sand(
        scene,
        clip,
        at,
        job.get("source"),
        job["radius"],
        job["above"],
        job["speed"],
        job["seconds"],
        job["voxel"],
        job["friction"],
    )
    for line in sand_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def liquid(job):
    scene, clip = _solved()
    at = None
    if job.get("at"):
        frame, point = job["at"]
        at = (frame, _bottom_left(clip, [point])[0])
    report = add_liquid(
        scene,
        clip,
        at,
        job.get("source"),
        job["radius"],
        job["above"],
        job["speed"],
        job["seconds"],
        job["voxel"],
        job["around"],
    )
    for line in liquid_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def drape(job):
    scene, clip = _solved()
    at = None
    if job.get("at"):
        frame, point = job["at"]
        at = (frame, _bottom_left(clip, [point])[0])
    report = add_drape(
        scene,
        clip,
        at,
        job.get("over"),
        job["size"],
        job["above"],
        job["cell"],
        job["bend"],
        job["friction"],
    )
    for line in drape_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def lens(job):
    _, clip = _solved()
    report = write_lens(clip, job)
    for line in lens_lines(report):
        say(line)
    return report


def export(job):
    scene, clip = _solved()
    report = write_lens(clip, job)
    report["scene"] = export_scene(scene, clip, job)
    for line in lens_lines(report) + export_lines(report["scene"]):
        say(line)
    return report


def preview_step(job):
    scene, clip = _solved()
    frames = preview(scene, job["video"], job["sheet"], job["samples"], job["percentage"])
    pct = job["percentage"] / 100
    return {
        "video": job["video"],
        "sheet": {"path": job["sheet"], "frames": frames},
        "samples": job["samples"],
        "resolution": [
            round(scene.render.resolution_x * pct),
            round(scene.render.resolution_y * pct),
        ],
        "frames": [scene.frame_start, scene.frame_end],
    }


def _render_facts(scene, job, first, last):
    pct = job["percentage"] / 100
    return {
        "frames": [first, last],
        "samples": job["samples"],
        "resolution": [
            round(scene.render.resolution_x * pct),
            round(scene.render.resolution_y * pct),
        ],
        "grain": stored(scene, GRAIN_KEY),
        "shutter": stored(scene, SHUTTER_KEY),
    }


def render_step(job):
    scene, _ = _solved()
    first, last = job["frames"] or (scene.frame_start, scene.frame_end)
    exrs, pngs = render(
        scene, job["passes"], job["comp"], first, last, job["samples"], job["percentage"]
    )
    return {
        "passes": {"folder": job["passes"], "count": len(exrs)},
        "comp": {"folder": job["comp"], "count": len(pngs)},
        **_render_facts(scene, job, first, last),
    }


def render_plan(job):
    """Check a render split over fleet hosts and measure the plate for it:
    save a copy of the file, holding the grain and shutter, to job["blend"]
    for the hosts to open, and list what it reads from outside itself."""
    scene, clip = _solved()
    first, last = job["frames"] or (scene.frame_start, scene.frame_end)
    check_render(scene, first, last)
    plate_grain(scene, clip)
    plate_shutter(scene, clip)
    external = relocate.external()
    bpy.ops.wm.save_as_mainfile(filepath=job["blend"], copy=True)
    return {**_render_facts(scene, job, first, last), "external": external}


def _planar_clip(job):
    """The scene and clip the planar step works on: the open file's, or the
    clip the job names loaded into an empty scene."""
    if not job["clip"]:
        scene = bpy.context.scene
        if scene.active_clip is None:
            refuse("the file has no clip: run bin/track first, or give a clip")
        return scene, scene.active_clip
    bpy.ops.wm.read_factory_settings(use_empty=True)
    plate = plates.read(job["clip"])
    clip = load_clip(job["clip"])
    if plate:
        clip.colorspace_settings.name = plate["plate"]["colour_space"]
    scene = bpy.context.scene
    match_scene(scene, clip, plates.rate(plate) if plate else None)
    return scene, clip


def planar(job):
    scene, clip = _planar_clip(job)
    insert = inserts.load_insert(job["image"])
    name = job["name"]
    report = planars.planar_track(
        scene, clip, job["frame"], job["corners"], name, insert, say, job["options"]
    )
    for line in planar_lines(name, planars.stored(scene)[name]):
        say(line)
    Path(job["report"]).parent.mkdir(parents=True, exist_ok=True)
    planes = planars.inserts(clip, scene)
    tree = inserts.compositor(
        clip,
        planes,
        inserts.lit_levels(scene, clip, planes),
        plate_shutter(scene, clip)["shutter"],
    )
    frames = inserts.preview(scene, clip, tree, job["video"], job["sheet"])
    save_blend(job["blend"])
    return {
        **report,
        "blend": job["blend"],
        "contact_sheet": {"path": job["sheet"], "frames": frames},
        "video": job["video"],
    }


COMMANDS = {
    "track": track,
    "surface": surface,
    "scale": scale,
    "proxy": proxy,
    "holdout": holdout,
    "matte": matte,
    "light": light,
    "drop": drop,
    "smoke": smoke,
    "sand": sand,
    "liquid": liquid,
    "drape": drape,
    "preview": preview_step,
    "render": render_step,
    "render_plan": render_plan,
    "lens": lens,
    "export": export,
    "planar": planar,
}

if __name__ == "__main__":
    # As the light_match extension does, so a stored light follows the set.
    lights.register_follow()
    main(COMMANDS)
