"""Where dropped bodies start and land. Plain numpy, no bpy.

Cameras are (world matrix, lens) pairs: the matrix looks down -Z and may
carry a uniform scale, and lens is the clip's blender_tools.lens.Lens, so a
point is in view where the distorted plate shows it.

A body is the corners of its bounding box about its origin, scaled and not
yet rotated. A rotation is a unit quaternion (w, x, y, z).
"""

import math

import numpy as np

VIEW_INSET = 0.08
MIN_SPACING = 1.2
# A body lands this many of its sizes inside the outline. The spread picks the
# farthest points, so without it bodies land on the edge, tumble and slide off:
# on the operator's desk clip, 1 to 2 of 12 cubes did, sliding up to 1.8 sizes.
EDGE_SIZES = 2.0
RAISE_STEP = 0.1
MAX_RAISES = 400

UNIT_CUBE = np.array([[x, y, z] for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)])


def in_view(camera, points, inset=0.0):
    matrix, lens = camera
    uv, shown = lens.shown(matrix, points)
    width, height = lens.size
    lo = np.array([inset * width, inset * height])
    hi = np.array([width, height]) - lo
    return shown & np.all((uv >= lo) & (uv <= hi), axis=1)


def inside(points_xy, polygon):
    """Mask of the points inside the convex polygon, in either winding."""
    polygon = np.asarray(polygon, float)
    edges = np.roll(polygon, -1, axis=0) - polygon
    offsets = np.asarray(points_xy, float)[:, None, :] - polygon[None, :, :]
    turns = edges[None, :, 0] * offsets[..., 1] - edges[None, :, 1] * offsets[..., 0]
    return np.all(turns >= 0, axis=1) | np.all(turns <= 0, axis=1)


def edge_distance(points_xy, polygon):
    """Each point's distance to the nearest edge line of the convex polygon."""
    polygon = np.asarray(polygon, float)
    edges = np.roll(polygon, -1, axis=0) - polygon
    offsets = np.asarray(points_xy, float)[:, None, :] - polygon[None, :, :]
    turns = edges[None, :, 0] * offsets[..., 1] - edges[None, :, 1] * offsets[..., 0]
    return np.abs(turns / np.linalg.norm(edges, axis=1)).min(axis=1)


def candidates(outline, size):
    """Points on Z = 0 on a grid of half the body size, EDGE_SIZES body sizes
    inside the outline: the convex polygon around the surface's tracks,
    where the footage shows a surface. The plane reaches further, past the
    edge of a real table."""
    outline = np.asarray(outline, float)
    (x0, y0), (x1, y1) = outline.min(axis=0), outline.max(axis=0)
    gx, gy = np.meshgrid(np.arange(x0, x1, size / 2), np.arange(y0, y1, size / 2))
    grid = np.c_[gx.ravel(), gy.ravel()]
    grid = grid[inside(grid, outline)]
    grid = grid[edge_distance(grid, outline) >= EDGE_SIZES * size]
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

    Refuses when that farthest point is closer than MIN_SPACING body sizes.
    """
    if not len(points):
        raise ValueError("no part of the surface stays in the camera's view while the objects fall")
    xy = points[:, :2]
    chosen = [int(rng.integers(len(points)))]
    gap = np.linalg.norm(xy - xy[chosen[0]], axis=1)
    while len(chosen) < count:
        far = int(np.argmax(gap))
        if gap[far] < MIN_SPACING * size:
            raise ValueError(
                f"only {len(chosen)} objects of this size fit on the part of the surface in view"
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


def body_size(bodies):
    """The longest side of the largest body's bounding box."""
    return max(float(np.ptp(np.asarray(b, float), axis=0).max()) for b in bodies)


def plan_fall(outline, cameras, bodies, rotations, height, seed, gravity, fps):
    """Landing points and start heights of bodies turned by rotations, with
    each point in view of every camera from the first until the highest
    body can have fallen to the surface. cameras are one per frame, from
    the first.

    The cameras after that are left out: a clip that pans off the surface
    once the bodies are down would refuse every drop. The window and the
    points depend on each other, so the window grows until it covers the
    fall of the points chosen in it."""
    size = body_size(bodies)
    end = 1
    while True:
        points = landing_points(outline, cameras[:end], len(bodies), size, seed)
        starts = [
            start_height(p, q, body, height, cameras[0])
            for p, q, body in zip(points, rotations, bodies, strict=True)
        ]
        need = 1 + fall_frames(max(starts), gravity, fps)
        if need <= end or end == len(cameras):
            return points, starts
        end = min(need, len(cameras))


def random_rotations(count, seed, tilt_deg=180.0, spin_deg=360.0):
    """count random rotations: the body's Z tilted up to tilt_deg from up,
    with the cosine of the tilt uniform, toward a uniform heading, after a
    turn of up to spin_deg about its Z. The full ranges are uniform over all
    rotations."""
    rng = np.random.default_rng([seed, 1])
    cos_tilt = rng.uniform(math.cos(math.radians(tilt_deg)), 1.0, count)
    tilt = np.arccos(np.clip(cos_tilt, -1.0, 1.0))
    heading = rng.uniform(0.0, 2 * math.pi, count)
    spin = rng.uniform(0.0, math.radians(spin_deg), count)
    lean = np.c_[np.cos(tilt / 2), -np.sin(tilt / 2) * np.sin(heading)]
    lean = np.c_[lean, np.sin(tilt / 2) * np.cos(heading), np.zeros(count)]
    turn = np.c_[np.cos(spin / 2), np.zeros((count, 2)), np.sin(spin / 2)]
    return np.array([multiply(a, b) for a, b in zip(lean, turn, strict=True)])


def random_scales(count, seed, low, high):
    """count uniform scale factors from low to high."""
    return np.random.default_rng([seed, 3]).uniform(low, high, count)


def multiply(a, b):
    """The quaternion product a b."""
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array(
        [
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        ]
    )


def rotation_matrix(q):
    w, x, y, z = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
        ]
    )


def corners(centre, q, body):
    return np.asarray(centre, float) + np.asarray(body, float) @ rotation_matrix(q).T


def start_height(point, q, body, height, camera):
    """The lowest origin height, from height up, at which the body above
    point is out of the camera's view."""
    size = body_size([body])
    z = height
    for _ in range(MAX_RAISES):
        if not in_view(camera, corners([point[0], point[1], z], q, body)).any():
            return z
        z += max(size, RAISE_STEP * z)
    raise ValueError("the camera sees straight up, so no height starts an object out of view")
