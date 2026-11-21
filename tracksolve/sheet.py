"""The contact sheet: solved points drawn over frames spread over the clip,
and the image that names each solved point's track."""

import tempfile
from contextlib import contextmanager
from pathlib import Path

import blf
import bpy
import imbuf
import numpy as np

from .tracks import live_at

TILE_WIDTH = 640
COLUMNS = 3
DOT_RADIUS = 3
RING_RADIUS = 5
DOT = (1.0, 0.85, 0.1)
RING = (0.0, 0.0, 0.0)
LABEL_WIDTH = 1280
LABEL_SIZE = 13
LABEL_GAP = 7
LABEL_TILES = 12
FONT = 0


def sheet_frames(first, last, count=9):
    return sorted({first + round((last - first) * i / (count - 1)) for i in range(count)})


def project(clip, frame):
    """Pixel positions, origin bottom left, of the bundles whose tracks are
    live on frame."""
    return projected(clip, frame)[1]


def projected(clip, frame):
    """(track names, pixel positions) of the bundles whose tracks are live
    on frame and land inside it, origin bottom left."""
    rec = clip.tracking.objects.active.reconstruction
    camera = next((c for c in rec.cameras if c.frame == frame), None)
    tracks = [t for t in clip.tracking.tracks if t.has_bundle and live_at(t, frame)]
    if camera is None or not tracks:
        return [], np.empty((0, 2))
    world = np.c_[np.asarray([tuple(t.bundle) for t in tracks]), np.ones(len(tracks))]
    local = world @ np.linalg.inv(np.array(camera.matrix)).T
    ahead = local[:, 2] < 0
    names = [t.name for t, a in zip(tracks, ahead, strict=True) if a]
    x = local[ahead, 0] / -local[ahead, 2]
    y = local[ahead, 1] / -local[ahead, 2]
    tc = clip.tracking.camera
    if tc.distortion_model == "POLYNOMIAL":
        r2 = x * x + y * y
        k = 1 + tc.k1 * r2 + tc.k2 * r2**2 + tc.k3 * r2**3
        x, y = x * k, y * k
    cx, cy = tc.principal_point_pixels
    f = tc.focal_length_pixels
    u = f * x + cx
    v = f * y * tc.pixel_aspect + cy
    width, height = clip.size
    inside = (u >= 0) & (u < width) & (v >= 0) & (v < height)
    return [n for n, i in zip(names, inside, strict=True) if i], np.c_[u[inside], v[inside]]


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


def _frame_compositor(clip):
    tree = bpy.data.node_groups.new("tracksolve clip frame", "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    node = tree.nodes.new("CompositorNodeMovieClip")
    node.clip = clip
    out = tree.nodes.new("NodeGroupOutput")
    tree.links.new(node.outputs["Image"], out.inputs[0])
    return tree


def render_tile(scene, frame, folder, width):
    """Render frame through the compositor and return it scaled to width."""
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
    image = bpy.data.images.new("tracksolve sheet", sheet.shape[1], sheet.shape[0])
    image.pixels.foreach_set(sheet.ravel())
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)


@contextmanager
def _clip_render(scene, clip):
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


def contact_sheet(scene, clip, path):
    """Write a 3 x 3 sheet of frames with the solved points over them.

    Each tile is TILE_WIDTH pixels wide whatever the clip size, so the dots
    are the same size on screen for every clip. Frames read top left to
    bottom right. Returns the frames shown.
    """
    frames = sheet_frames(scene.frame_start, scene.frame_end)
    scale = TILE_WIDTH / clip.size[0]
    tiles = []
    with _clip_render(scene, clip), tempfile.TemporaryDirectory() as folder:
        for frame in frames:
            tile = render_tile(scene, frame, folder, TILE_WIDTH)
            draw_dots(tile, project(clip, frame) * scale)
            tile[..., 3] = 1.0
            tiles.append(tile)
    blank = np.ones_like(tiles[0])
    tiles += [blank] * (-len(tiles) % COLUMNS)
    # Blender images run bottom to top, so the first row of tiles goes last.
    rows = [tiles[i : i + COLUMNS] for i in range(0, len(tiles), COLUMNS)]
    write_png(rows[::-1], path)
    return frames


def _overlaps(box, boxes):
    return any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in boxes)


def label_plan(views, names, measure):
    """[(frame, [(name, u, v)])]: frames, and the labels drawn on each, that
    name every track in names once without two labels overlapping.

    views is {frame: (names, pixel positions)} in label pixels. measure
    gives a label's (width, height). A track whose label always collides
    stays unnamed, and is returned as the second item.
    """
    left = set(names)
    plan = []
    while left and len(plan) < LABEL_TILES:
        frame = max(views, key=lambda f: len(left.intersection(views[f][0])))
        boxes, placed = [], []
        for name, (u, v) in zip(*views[frame], strict=True):
            if name not in left:
                continue
            w, h = measure(name)
            box = (u - RING_RADIUS, v - h / 2, u + LABEL_GAP + w, v + h / 2)
            if _overlaps(box, boxes):
                continue
            boxes.append(box)
            placed.append((name, float(u), float(v)))
        if not placed:
            break
        left -= {p[0] for p in placed}
        plan.append((frame, placed))
    return plan, sorted(left)


def _measure(name):
    return blf.dimensions(FONT, name)


def _draw_labels(path, plan, tile_height):
    """Write each label beside its dot, light text on a dark outline."""
    image = imbuf.load(str(path))
    with blf.bind_imbuf(FONT, image, display_name="sRGB"):
        blf.size(FONT, LABEL_SIZE)
        for row, (_, labels) in enumerate(plan):
            offset = (len(plan) - 1 - row) * tile_height
            for name, u, v in labels:
                x, y = u + LABEL_GAP, offset + v - LABEL_SIZE / 3
                blf.color(FONT, 0, 0, 0, 1)
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    blf.position(FONT, x + dx, y + dy, 0)
                    blf.draw_buffer(FONT, name)
                blf.color(FONT, *DOT, 1)
                blf.position(FONT, x, y, 0)
                blf.draw_buffer(FONT, name)
    imbuf.write(image, filepath=str(path))


def track_labels(scene, clip, path):
    """Write frames, one above the other, with every solved point named by
    its track, so a shell user can pick tracks by name.

    Returns {"frames": [...], "unnamed": [...]}.
    """
    scale = LABEL_WIDTH / clip.size[0]
    names = [t.name for t in clip.tracking.tracks if t.has_bundle]
    views = {}
    for frame in range(scene.frame_start, scene.frame_end + 1):
        shown, points = projected(clip, frame)
        views[frame] = (shown, points * scale)
    blf.size(FONT, LABEL_SIZE)
    plan, unnamed = label_plan(views, names, _measure)
    if not plan:
        return {"frames": [], "unnamed": unnamed}
    tiles = []
    with _clip_render(scene, clip), tempfile.TemporaryDirectory() as folder:
        for frame, labels in plan:
            tile = render_tile(scene, frame, folder, LABEL_WIDTH)
            draw_dots(tile, [(u, v) for _, u, v in labels])
            tile[..., 3] = 1.0
            tiles.append(tile)
    write_png([[t] for t in tiles[::-1]], path)
    _draw_labels(path, plan, tiles[0].shape[0])
    return {"frames": [f for f, _ in plan], "unnamed": unnamed}
