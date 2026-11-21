"""The Blender side of bin/track and the commands after it: a blender_tools
job whose JSON names the command and holds its arguments and output paths.
"""

import bpy

from blender_tools.job import main, refuse, say
from blender_tools.lens_maps import write_lens

from .drop import drop_cubes
from .editor import save_blend
from .pipeline import track_clip
from .render import preview
from .scene import FOUND_KEY, SURFACE_KEY, stored
from .sheet import contact_sheet, track_labels
from .summary import drop_lines, found_lines, lens_lines, scale_lines, surface_lines
from .surface import find_surface, set_scale, set_surface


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
    if job["find"]:
        names = find_surface(scene, clip)
        say(found_lines(stored(scene, FOUND_KEY))[0])
    report = set_surface(scene, clip, names)
    for line in surface_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return {**report, "found": job["find"]}


def scale(job):
    scene, clip = _solved()
    report = set_scale(scene, clip, [job["first"], job["second"]], job["length"])
    for line in scale_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return {**report, "surface": stored(scene, SURFACE_KEY)}


def drop(job):
    scene, clip = _solved()
    report = drop_cubes(scene, clip, job["count"], job["size"], job["height"], job["seed"])
    for line in drop_lines(report):
        say(line)
    save_blend(bpy.data.filepath)
    return report


def lens(job):
    _, clip = _solved()
    report = write_lens(clip, job)
    for line in lens_lines(report):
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


COMMANDS = {
    "track": track,
    "surface": surface,
    "scale": scale,
    "drop": drop,
    "preview": preview_step,
    "lens": lens,
}

if __name__ == "__main__":
    main(COMMANDS)
