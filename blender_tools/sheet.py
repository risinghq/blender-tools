"""Contact sheets: frames rendered as tiles of a fixed width, dots drawn on
them, and the tiles written as one PNG."""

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


def _frame_compositor(clip):
    tree = bpy.data.node_groups.new("blender-tools clip frame", "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    node = tree.nodes.new("CompositorNodeMovieClip")
    node.clip = clip
    out = tree.nodes.new("NodeGroupOutput")
    tree.links.new(node.outputs["Image"], out.inputs[0])
    return tree


@contextmanager
def clip_render(scene, clip):
    """Render settings that output the clip's frames as they are, restored
    afterwards."""
    tree = _frame_compositor(clip)
    changes = [
        (scene.render, "engine", "BLENDER_WORKBENCH"),
        (scene, "compositing_node_group", tree),
        (scene.render.image_settings, "file_format", "PNG"),
        (scene.view_settings, "view_transform", "Standard"),
        (scene.view_settings, "look", "None"),
        (scene.render, "filepath", scene.render.filepath),
    ]
    saved = [(owner, name, getattr(owner, name)) for owner, name, _ in changes]
    frame = scene.frame_current
    for owner, name, value in changes:
        setattr(owner, name, value)
    try:
        yield
    finally:
        for owner, name, value in saved:
            setattr(owner, name, value)
        bpy.data.node_groups.remove(tree)
        scene.frame_set(frame)
