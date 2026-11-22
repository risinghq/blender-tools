"""A plate's frames as scene-linear numpy arrays, and float panoramas
written as EXR.

Blender reads an 8-bit frame as the values the file stores, so an sRGB
frame goes through a table of Blender's own sRGB to scene-linear
conversion. A float frame is converted to scene linear by Blender as it
loads it, from the colour space set on the image.
"""

import hashlib

import bpy
import numpy as np
from mathutils import Color

from . import plate as plates
from .lens_maps import RAW, sequence_files, write_image

SRGB = "sRGB"
SCENE_LINEAR = "Linear Rec.709"


def _srgb_table():
    return np.array(
        [Color((v, v, v)).from_srgb_to_scene_linear()[0] for v in np.arange(256) / 255],
        np.float32,
    )


class Frames:
    """Reads frames stored in colour_space as (height, width, 3)
    scene-linear float32 arrays, rows from the bottom, and keeps the last
    keep read."""

    def __init__(self, colour_space, keep=4):
        self.colour_space = colour_space
        self.keep = keep
        self.cache = {}
        self.table = None

    def read(self, path):
        path = str(path)
        if path in self.cache:
            return self.cache[path]
        image = bpy.data.images.load(path, check_existing=False)
        try:
            is_float = image.is_float
            if not is_float and self.colour_space != SRGB:
                raise ValueError(f"an 8-bit frame in {self.colour_space} cannot be read as linear")
            image.colorspace_settings.name = self.colour_space if is_float else RAW
            width, height = image.size
            flat = np.empty(width * height * image.channels, np.float32)
            image.pixels.foreach_get(flat)
            pixels = flat.reshape(height, width, image.channels)[..., :3]
        finally:
            bpy.data.images.remove(image)
        if not is_float:
            if self.table is None:
                self.table = _srgb_table()
            pixels = self.table[np.rint(pixels * 255).astype(np.int32)]
        if len(self.cache) >= self.keep:
            self.cache.pop(next(iter(self.cache)))
        self.cache[path] = pixels
        return pixels


def plate_frames(clip):
    """The clip's frame files, the Frames reader of their colour space, and
    where that came from: plate.json, or the clip's own setting for a clip
    that is not a plate."""
    files = sequence_files(clip)
    plate = plates.read(files[0])
    if plate:
        return files, Frames(plate["plate"]["colour_space"]), "plate.json"
    return files, Frames(clip.colorspace_settings.name), "clip"


def footage_key(clip):
    """The SHA-256 of an image sequence's first frame, None for a movie:
    what a measurement of the plate is stored against. It survives the
    plate being copied to another folder or host, and changes with the
    footage."""
    if clip.source != "SEQUENCE":
        return None
    return hashlib.sha256(sequence_files(clip)[0].read_bytes()).hexdigest()


def to_srgb(linear):
    """Scene-linear values as the 8-bit sRGB values, over 255, whose
    Blender conversion lands nearest them."""
    table = _srgb_table()
    linear = np.asarray(linear, np.float32)
    upper = np.clip(np.searchsorted(table, linear), 0, 255)
    lower = np.clip(upper - 1, 0, 255)
    nearer = np.where(np.abs(table[lower] - linear) <= np.abs(table[upper] - linear), lower, upper)
    return nearer / 255.0


def write_panorama(path, rgb, alpha=None):
    """Write rgb, (height, width, 3) scene-linear rows from the bottom, and
    alpha, 1 without it, as a 32-bit float EXR, and return it loaded as a
    scene-linear image whose alpha is a channel of its own."""
    height, width = rgb.shape[:2]
    rgba = np.ones((height, width, 4), np.float32)
    rgba[..., :3] = rgb
    if alpha is not None:
        rgba[..., 3] = alpha
    write_image(path, rgba)
    for old in [i for i in bpy.data.images if bpy.path.abspath(i.filepath) == str(path)]:
        bpy.data.images.remove(old)
    image = bpy.data.images.load(str(path))
    image.colorspace_settings.name = SCENE_LINEAR
    image.alpha_mode = "CHANNEL_PACKED"
    return image
