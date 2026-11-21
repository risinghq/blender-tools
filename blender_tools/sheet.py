"""Previews: contact sheets of frames rendered as tiles of a fixed width,
with dots drawn on them and written as one PNG, and the frames rendered as
a video. Each render setting a preview changes is restored afterwards."""

import tempfile
from contextlib import contextmanager
from pathlib import Path

import bpy
import numpy as np

TILE_WIDTH = 640
COLUMNS = 3
DOT_RADIUS = 3
RING_RADIUS = 5
DOT = (1.0, 0.85, 0.1)
RING = (0.0, 0.0, 0.0)


def sheet_frames(first, last, count=9):
    """count frames spread evenly from first to last, both included."""
    return sorted({first + round((last - first) * i / (count - 1)) for i in range(count)})


def draw_dots(tile, points):
    """Draw each point as a dot of fixed size in tile pixels."""
    height, width = tile.shape[:2]
    yy, xx = np.mgrid[-RING_RADIUS : RING_RADIUS + 1, -RING_RADIUS : RING_RADIUS + 1]
    distance = np.hypot(xx, yy)
    ring = distance <= RING_RADIUS
    dot = distance <= DOT_RADIUS
    for u, v in np.rint(points).astype(int):
        if not (RING_RADIUS <= u < width - RING_RADIUS and RING_RADIUS <= v < height - RING_RADIUS):
            continue
        block = tile[v - RING_RADIUS : v + RING_RADIUS + 1, u - RING_RADIUS : u + RING_RADIUS + 1]
        block[ring, :3] = RING
        block[dot, :3] = DOT


def render_tile(scene, frame, folder, width):
    """Render frame and return it as RGBA pixels scaled to width, origin
    bottom left."""
    scene.frame_set(frame)
    path = str(Path(folder) / f"{frame}.png")
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(path)
    image.scale(width, round(width * image.size[1] / image.size[0]))
    pixels = np.empty(image.size[0] * image.size[1] * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    tile = pixels.reshape(image.size[1], image.size[0], 4)
    bpy.data.images.remove(image)
    return tile


def write_png(rows, path):
    """Write rows of RGBA tiles, the bottom row first, as one PNG at path."""
    sheet = np.concatenate([np.concatenate(r, axis=1) for r in rows], axis=0)
    image = bpy.data.images.new("blender-tools sheet", sheet.shape[1], sheet.shape[0])
    image.pixels.foreach_set(sheet.ravel())
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)


def write_sheet(tiles, path, columns=COLUMNS):
    """Write tiles as an opaque grid that reads top left to bottom right,
    the last row padded with white. Blender images run bottom to top, so
    the first row of tiles is written last."""
    tiles = list(tiles)
    for tile in tiles:
        tile[..., 3] = 1.0
    tiles += [np.ones_like(tiles[0])] * (-len(tiles) % columns)
    rows = [tiles[i : i + columns] for i in range(0, len(tiles), columns)]
    write_png(rows[::-1], path)


def render_sheet(scene, path):
    """Render sheet_frames of the scene's frame range as tiles and write
    them as one sheet at path. Returns the frames."""
    settings = scene.render.image_settings
    changes = [
        (settings, "media_type", "IMAGE"),
        (settings, "file_format", "PNG"),
        (settings, "color_mode", "RGBA"),
        (scene.render, "filepath", scene.render.filepath),
    ]
    frames = sheet_frames(scene.frame_start, scene.frame_end)
    with changed(changes), tempfile.TemporaryDirectory() as folder:
        write_sheet([render_tile(scene, f, folder, TILE_WIDTH) for f in frames], path)
    return frames


def _frame_compositor(clip):
    tree = bpy.data.node_groups.new("blender-tools clip frame", "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    node = tree.nodes.new("CompositorNodeMovieClip")
    node.clip = clip
    out = tree.nodes.new("NodeGroupOutput")
    tree.links.new(node.outputs["Image"], out.inputs[0])
    return tree


@contextmanager
def changed(changes):
    """Each (owner, name, value) in changes set, and set back afterwards in
    the same order, so a setting whose choices hang on an earlier one, as
    the file format hangs on the media type, comes after it."""
    saved = [(owner, name, getattr(owner, name)) for owner, name, _ in changes]
    for owner, name, value in changes:
        setattr(owner, name, value)
    try:
        yield
    finally:
        for owner, name, value in saved:
            setattr(owner, name, value)


@contextmanager
def clip_render(scene, clip, tree=None):
    """Render settings that output the clip's frames as they are, or as the
    compositor node group tree makes them, restored afterwards."""
    own = tree is None
    if own:
        tree = _frame_compositor(clip)
    changes = [
        (scene.render, "engine", "BLENDER_WORKBENCH"),
        (scene.render, "compositor_device", "CPU"),
        (scene, "compositing_node_group", tree),
        (scene.render.image_settings, "media_type", "IMAGE"),
        (scene.render.image_settings, "file_format", "PNG"),
        (scene.view_settings, "view_transform", "Standard"),
        (scene.view_settings, "look", "None"),
        (scene.render, "filepath", scene.render.filepath),
    ]
    frame = scene.frame_current
    try:
        with changed(changes):
            yield
    finally:
        if own:
            bpy.data.node_groups.remove(tree)
        scene.frame_set(frame)


def write_video(scene, path, percentage=100):
    """Render the scene's frames to an H.264 file at path, at percentage of
    the render size. The render settings are restored afterwards."""
    settings = scene.render.image_settings
    ffmpeg = scene.render.ffmpeg
    changes = [
        (scene.render, "resolution_percentage", percentage),
        (settings, "media_type", "VIDEO"),
        (settings, "file_format", "FFMPEG"),
        (settings, "color_mode", "RGB"),
        (ffmpeg, "format", "MPEG4"),
        (ffmpeg, "codec", "H264"),
        (ffmpeg, "constant_rate_factor", "MEDIUM"),
        (scene.render, "use_file_extension", False),
        (scene.render, "filepath", str(path)),
    ]
    with changed(changes):
        bpy.ops.render.render(animation=True)
