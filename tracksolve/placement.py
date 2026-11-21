"""Where dropped cubes start and land. Plain numpy, no bpy.

Cameras are (world matrix, view) pairs: the matrix looks down -Z and may
carry a uniform scale, and view is a Lens of the clip's pixels.
"""

import math
from dataclasses import dataclass

import numpy as np

VIEW_INSET = 0.08
MIN_SPACING = 1.2
RAISE_STEP = 0.1
MAX_RAISES = 400

UNIT_CUBE = np.array([[x, y, z] for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)])


@dataclass(frozen=True)
class Lens:
    focal_px: float
    centre: tuple
    size: tuple


def pixels(camera, points):
    """Pixel positions, origin bottom left, of points, and a mask of the
    points in front of the camera."""
    matrix, lens = camera
    matrix = np.asarray(matrix, float)
    rotation = matrix[:3, :3] / np.linalg.norm(matrix[:3, :3], axis=0)
    local = (np.asarray(points, float) - matrix[:3, 3]) @ rotation
    depth = -local[:, 2]
    ahead = depth > 1e-9
    safe = np.where(ahead, depth, 1.0)
    uv = lens.focal_px * local[:, :2] / safe[:, None] + np.asarray(lens.centre)
    return uv, ahead


def in_view(camera, points, inset=0.0):
    uv, ahead = pixels(camera, points)
    width, height = camera[1].size
    lo = np.array([inset * width, inset * height])
    hi = np.array([width, height]) - lo
    return ahead & np.all((uv >= lo) & (uv <= hi), axis=1)


def inside(points_xy, polygon):
    """Mask of the points inside the convex polygon, in either winding."""
    polygon = np.asarray(polygon, float)
    edges = np.roll(polygon, -1, axis=0) - polygon
    offsets = np.asarray(points_xy, float)[:, None, :] - polygon[None, :, :]
    turns = edges[None, :, 0] * offsets[..., 1] - edges[None, :, 1] * offsets[..., 0]
    return np.all(turns >= 0, axis=1) | np.all(turns <= 0, axis=1)


def candidates(outline, size):
    """Points on Z = 0 on a grid of half the cube size, inside the outline:
    the convex polygon around the surface's tracks, where the footage shows
    a surface. The plane reaches further, past the edge of a real table."""
    outline = np.asarray(outline, float)
    (x0, y0), (x1, y1) = outline.min(axis=0), outline.max(axis=0)
    gx, gy = np.meshgrid(np.arange(x0, x1, size / 2), np.arange(y0, y1, size / 2))
    grid = np.c_[gx.ravel(), gy.ravel()]
    grid = grid[inside(grid, outline)]
    return np.c_[grid, np.zeros(len(grid))]


def seen_by_all(points, cameras):
    """The points every camera sees VIEW_INSET inside its frame."""
    seen = np.ones(len(points), bool)
    for camera in cameras:
        seen &= in_view(camera, points, VIEW_INSET)
    return points[seen]


def spread(points, count, size, rng):
    """count of points spread over all of them: a random first point, then
    each time the point farthest from those already picked.

    Refuses when that farthest point is closer than MIN_SPACING cube sizes.
    """
    if not len(points):
        raise ValueError("no part of the surface stays in the camera's view while the cubes fall")
    xy = points[:, :2]
    chosen = [int(rng.integers(len(points)))]
    gap = np.linalg.norm(xy - xy[chosen[0]], axis=1)
    while len(chosen) < count:
        far = int(np.argmax(gap))
        if gap[far] < MIN_SPACING * size:
            raise ValueError(
                f"only {len(chosen)} cubes of this size fit on the part of the surface in view"
            )
        chosen.append(far)
        gap = np.minimum(gap, np.linalg.norm(xy - xy[far], axis=1))
    return points[chosen]


def landing_points(outline, cameras, count, size, seed):
    """count spread points inside the outline, in view of every camera."""
    rng = np.random.default_rng(seed)
    return spread(seen_by_all(candidates(outline, size), cameras), count, size, rng)


def fall_frames(height, gravity, fps):
    """Frames a body at rest takes to fall height under gravity."""
    return math.ceil(math.sqrt(2 * max(height, 0.0) / gravity) * fps)


def plan_fall(outline, cameras, count, size, height, seed, gravity, fps):
    """Landing points, rotations and start heights of count cubes, with each
    point in view of every camera from the first until the highest cube can
    have fallen to the surface. cameras are one per frame, from the first.

    The cameras after that are left out: a clip that pans off the surface
    once the cubes are down would refuse every drop. The window and the
    points depend on each other, so the window grows until it covers the
    fall of the points chosen in it."""
    rotations = random_rotations(count, seed)
    end = 1
    while True:
        points = landing_points(outline, cameras[:end], count, size, seed)
        starts = [
            start_height(p, q, size, height, cameras[0])
            for p, q in zip(points, rotations, strict=True)
        ]
        need = 1 + fall_frames(max(starts), gravity, fps)
        if need <= end or end == len(cameras):
            return points, rotations, starts
        end = min(need, len(cameras))


def random_rotations(count, seed):
    """count uniform random unit quaternions (w, x, y, z)."""
    q = np.random.default_rng([seed, 1]).normal(size=(count, 4))
    return q / np.linalg.norm(q, axis=1, keepdims=True)


def rotation_matrix(q):
    w, x, y, z = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
        ]
    )


def corners(centre, q, size):
    return np.asarray(centre, float) + size * UNIT_CUBE @ rotation_matrix(q).T


def start_height(point, q, size, height, camera):
    """The lowest centre height, from height up, at which the cube above
    point is out of the camera's view."""
    z = height
    for _ in range(MAX_RAISES):
        if not in_view(camera, corners([point[0], point[1], z], q, size)).any():
            return z
        z += max(size, RAISE_STEP * z)
    raise ValueError("the camera sees straight up, so no height starts a cube out of view")
