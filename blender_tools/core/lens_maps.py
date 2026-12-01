"""The Blender side of a clip's lens: read it from the clip's tracking
camera, write its ST-maps as 32-bit float EXR, and undistort the clip's
image sequence onto the enlarged canvas."""

import re
from pathlib import Path

import bpy
import numpy as np

from . import lens as lenses

RAW = "Non-Color"


def clip_lens(clip):
    """The Lens of clip's tracking camera."""
    camera = clip.tracking.camera
    if abs(camera.pixel_aspect - 1.0) > 1e-6:
        raise ValueError(f"the clip's pixel aspect is {camera.pixel_aspect:g}: only square pixels")
    model = camera.distortion_model
    return lenses.Lens(
        model,
        camera.focal_length_pixels,
        tuple(camera.principal_point_pixels),
        tuple(clip.size),
        {name: getattr(camera, name) for name in lenses.COEFFICIENTS[model]},
    )


def _pixels(image):
    width, height = image.size
    flat = np.empty(width * height * image.channels, np.float32)
    image.pixels.foreach_get(flat)
    return flat.reshape(height, width, image.channels)


def read_image(path):
    """The values in the image file at path, (height, width, channels) with
    rows from the bottom, as the file stores them, and the image, which the
    caller removes."""
    image = bpy.data.images.load(str(path), check_existing=False)
    image.colorspace_settings.name = RAW
    return _pixels(image), image


def write_image(path, pixels, like=None):
    """Write pixels, RGBA rows from the bottom, to path as the values the
    file stores. Without like, as a 32-bit float EXR. With like, an image
    read_image read, in its format and bit depth."""
    height, width = pixels.shape[:2]
    is_float = like.is_float if like else True
    image = bpy.data.images.new(Path(path).name, width, height, alpha=True, float_buffer=is_float)
    try:
        image.colorspace_settings.name = RAW
        image.pixels.foreach_set(pixels.astype(np.float32).ravel())
        image.filepath_raw = str(path)
        image.file_format = like.file_format if like else "OPEN_EXR"
        image.use_half_precision = like.use_half_precision if like else False
        image.save()
    finally:
        bpy.data.images.remove(image)


def write_map(path, st):
    """Write an ST-map, (height, width, 2), as an EXR with red = x and
    green = y, blue 0 and alpha 1."""
    height, width = st.shape[:2]
    rgba = np.zeros((height, width, 4), np.float32)
    rgba[..., :2] = st
    rgba[..., 3] = 1.0
    write_image(path, rgba)


def sequence_files(clip):
    """The image files of clip, an image sequence, one per frame."""
    if clip.source != "SEQUENCE":
        raise ValueError("the clip is a movie: make a plate of it with bin/ingest and track that")
    first = Path(bpy.path.abspath(clip.filepath, library=clip.library))
    match = re.fullmatch(r"(.*?)(\d+)", first.stem)
    if match is None:
        return [first]
    head, digits = match.groups()
    start = int(digits)
    return [
        first.with_name(f"{head}{start + i:0{len(digits)}d}{first.suffix}")
        for i in range(clip.frame_duration)
    ]


def undistort_sequence(files, undistort, folder):
    """Read each file through the undistort ST-map and write it, with the
    same name, format and colour space, to folder. The canvas outside the
    source is transparent."""
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for path in files:
        pixels, image = read_image(path)
        try:
            if pixels.shape[2] == 3:
                pixels = np.concatenate([pixels, np.ones(pixels.shape[:2] + (1,), np.float32)], -1)
            target = folder / path.name
            write_image(target, lenses.sample(pixels, undistort), like=image)
        finally:
            bpy.data.images.remove(image)
        written.append(str(target))
    return written


def write_lens(clip, files):
    """Write the ST-maps of clip's lens to files["undistort"] and
    files["redistort"], and the clip's frames undistorted to
    files["plate"], a folder. Returns the lens report."""
    lens = clip_lens(clip)
    area = lenses.canvas(lens)
    undistort = lenses.undistort_map(lens, area)
    redistort = lenses.redistort_map(lens, area)
    frames = sequence_files(clip)
    missing = [str(p) for p in frames if not p.is_file()]
    if missing:
        raise ValueError(f"the clip's frames are missing: {', '.join(missing[:3])}")
    write_map(files["undistort"], undistort)
    write_map(files["redistort"], redistort)
    written = undistort_sequence(frames, undistort, Path(files["plate"]))
    errors = lenses.round_trip(undistort, redistort, lens.size)
    camera = clip.tracking.camera
    return {
        "lens": lens.report(camera.sensor_width),
        "overscan": {
            **area.report(),
            "sensor_width_mm": round(camera.sensor_width * area.size[0] / lens.size[0], 4),
        },
        "maps": {
            "undistort": str(files["undistort"]),
            "redistort": str(files["redistort"]),
            "convention": "red = x, green = y, 0 to 1 from the bottom left corner",
        },
        "plate": {"folder": str(files["plate"]), "frames": len(written), "first": written[0]},
        "round_trip_px": {
            "rms": float(np.sqrt(np.mean(errors**2))),
            "worst": float(errors.max()),
            "points": len(errors),
        },
    }
