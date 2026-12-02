"""A holdout's matte: the real object's outline on every frame, so the CG
behind the holdout shows around the object and not only around its box.

SAM 2.1 takes the holdout's box, projected onto one frame, and any clicks
on or off the object there, then follows the object forward and back
through the plate. Each mask is written as the render sees it, undistorted
at the clip's size, one PNG per frame named by scene frame.
"""

import shutil
from pathlib import Path

import bpy
import numpy as np

from ..core import segment
from ..core.footage import plate_frames, to_srgb
from ..core.lens import Canvas, sample, undistort_map
from ..core.lens_maps import RAW, clip_lens
from ..core.scene import (
    HOLDOUT,
    HOLDOUT_KEY,
    camera_matrices,
    reconstructed_cameras,
    solver_camera,
    store,
    stored,
    tagged,
)
from . import layout


def matte_refusal(scene, clip, name, frame):
    """Why the holdout named name cannot be matted from frame, or None."""
    reason = layout.layout_refusal(scene, clip)
    if reason:
        return reason
    if name not in layout.holdout_names(scene):
        return f"no holdout named {name}"
    if frame not in reconstructed_cameras(clip):
        return f"frame {frame} has no solved camera"
    if not bpy.data.filepath:
        return "Save the .blend first: the masks are written beside it"
    return None


def _box(scene, clip, name, frame):
    """The holdout's box on frame, [[left, top], [right, bottom]] in pixels
    from the top left, cut to the frame."""
    obj = next(o for o in tagged(HOLDOUT) if o.name == name)
    m = np.array(obj.matrix_world)
    corners = np.array([list(v.co) for v in obj.data.vertices]) @ m[:3, :3].T + m[:3, 3]
    camera = camera_matrices(solver_camera(scene, clip), clip)[frame]
    pixels, shown = clip_lens(clip).shown(camera, corners)
    if not shown.all():
        raise ValueError(f"{name} is not all in front of the camera on frame {frame}")
    width, height = clip.size
    left, bottom = np.clip(pixels.min(axis=0), 0, (width, height))
    right, top = np.clip(pixels.max(axis=0), 0, (width, height))
    if right - left < 1 or top - bottom < 1:
        raise ValueError(f"{name} is outside frame {frame}")
    return [[float(left), float(height - top)], [float(right), float(height - bottom)]]


def _write_mask(path, mask):
    """Write mask, (height, width) in 0..1 rows from the bottom, as an
    8-bit grey PNG."""
    height, width = mask.shape
    rgba = np.ones((height, width, 4), np.float32)
    rgba[..., :3] = mask[..., None]
    image = bpy.data.images.new(path.name, width, height, alpha=False, float_buffer=False)
    try:
        image.colorspace_settings.name = RAW
        image.pixels.foreach_set(rgba.ravel())
        image.filepath_raw = str(path)
        image.file_format = "PNG"
        image.save()
    finally:
        bpy.data.images.remove(image)


def _frames(reader, files):
    for path in files:
        yield to_srgb(reader.read(path))[::-1]


def matte(scene, clip, name, frame, models, on=(), off=(), show=print):
    """Track the holdout named name through the plate from frame, the one
    its footprint was clicked on when None, where its box and the pixels on
    and off, origin bottom left, mark the object, and give the holdout the
    matte. models is the folder SAM 2.1's files are kept in. Refuses with
    ValueError and changes nothing when a step cannot run."""
    records = stored(scene, HOLDOUT_KEY) or []
    if frame is None:
        frame = next((r["frame"] for r in records if r["name"] == name), None)
    reason = matte_refusal(scene, clip, name, frame)
    if reason:
        raise ValueError(reason)
    box = _box(scene, clip, name, frame)
    height = clip.size[1]
    clicks = [[x, height - y] for x, y in (*on, *off)]
    points = [*box, *clicks]
    labels = [2, 3, *[1] * len(on), *[0] * len(off)]
    tracker = segment.Tracker(segment.fetch_model(models, show))
    files, reader, _ = plate_frames(clip)
    seed = frame - clip.frame_start
    lens = clip_lens(clip)
    to_render = undistort_map(lens, Canvas((0, 0), lens.size))
    relative = f"//{Path(bpy.data.filepath).stem}-matte/{name}/"
    folder = Path(bpy.path.abspath(relative))
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    forward = tracker.track(_frames(reader, files[seed:]), points, labels, len(files))
    backward = tracker.track(_frames(reader, files[seed::-1]), points, labels, len(files))
    next(backward)
    coverage = {}
    runs = ((range(seed, len(files)), forward), (range(seed - 1, -1, -1), backward))
    for indices, masks in runs:
        for index, mask in zip(indices, masks, strict=True):
            number = clip.frame_start + index
            shown = sample(mask[::-1, :, None].astype(np.float32), to_render)[..., 0]
            _write_mask(folder / f"{number:04}.png", shown)
            coverage[number] = float(mask.mean())
            show(f"{name}: matte on frame {number}, {len(coverage)} of {len(files)}")
    first, last = clip.frame_start, clip.frame_start + len(files) - 1
    for record in records:
        if record["name"] == name:
            record["matte"] = {
                "folder": relative,
                "frames": [first, last],
                "seed": frame,
                "box": box,
                "on": [list(map(float, p)) for p in on],
                "off": [list(map(float, p)) for p in off],
            }
    store(scene, HOLDOUT_KEY, records)
    layout.rebuild(scene, clip)
    return {
        "name": name,
        "frames": [first, last],
        "folder": relative,
        "seed": frame,
        "box": box,
        "clicks": len(clicks),
        "coverage": round(coverage[frame], 6),
        "lost": sorted(f for f, c in coverage.items() if c == 0),
    }
