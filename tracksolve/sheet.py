"""The contact sheet: solved points drawn over frames spread over the clip,
and the image that names each solved point's track."""

import tempfile

import blf
import imbuf
import numpy as np

from blender_tools.sheet import (
    DOT,
    RING_RADIUS,
    TILE_WIDTH,
    clip_render,
    draw_dots,
    render_tile,
    sheet_frames,
    write_png,
    write_sheet,
)

from .tracks import live_at

LABEL_WIDTH = 1280
LABEL_SIZE = 13
LABEL_GAP = 7
LABEL_TILES = 12
FONT = 0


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


def contact_sheet(scene, clip, path):
    """Write a 3 x 3 sheet of frames with the solved points over them.

    Each tile is TILE_WIDTH pixels wide whatever the clip size, so the dots
    are the same size on screen for every clip. Frames read top left to
    bottom right. Returns the frames shown.
    """
    frames = sheet_frames(scene.frame_start, scene.frame_end)
    scale = TILE_WIDTH / clip.size[0]
    tiles = []
    with clip_render(scene, clip), tempfile.TemporaryDirectory() as folder:
        for frame in frames:
            tile = render_tile(scene, frame, folder, TILE_WIDTH)
            draw_dots(tile, project(clip, frame) * scale)
            tiles.append(tile)
    write_sheet(tiles, path)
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
    with clip_render(scene, clip), tempfile.TemporaryDirectory() as folder:
        for frame, labels in plan:
            tile = render_tile(scene, frame, folder, LABEL_WIDTH)
            draw_dots(tile, [(u, v) for _, u, v in labels])
            tile[..., 3] = 1.0
            tiles.append(tile)
    write_png([[t] for t in tiles[::-1]], path)
    _draw_labels(path, plan, tiles[0].shape[0])
    return {"frames": [f for f, _ in plan], "unnamed": unnamed}
