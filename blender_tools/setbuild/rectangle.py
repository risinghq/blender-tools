"""The plane and the scale a rectangle of known size gives, from its four
corners clicked on one solved frame or more. Plain numpy, no bpy.

The rectangle is a pose in the solve's space, its centre and rotation, and
a scale, solve units per metre: seven numbers, fitted by least squares to
the clicked corners' pixels on every frame they were clicked on, and to the
surface's solved points, which lie on its plane. One view of a rectangle
fixes its size against its distance, but not how far along the rays it
lies in solve units: moving it away and scaling it up looks the same. The
points fix that distance and the plane's tilt. A hand click is off by a
few pixels, so one view's tilt can be off by degrees. Many points on many
frames pin the tilt far better. A point's offset from the plane counts as
the pixels it moves the point in the first camera's view, under a Cauchy
loss of POINT_PX, so a point that stands well off the surface barely pulls.
"""

import numpy as np

from ..core import rays

MIN_POINTS = 3
# Past this many pixels a point's pull flattens: it is likely on something
# standing on the surface, a mouse or a speaker. Picked on the operator's desk
# clip, where 10 left every desk-level track within 0.6 cm of the plane.
POINT_PX = 10.0
ITERATIONS = 100
STEP = 1e-6
TOLERANCE = 1e-12
LOCAL = np.array([(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)])


def _rotation(vector):
    """The rotation matrix of a rotation vector, by Rodrigues' formula."""
    angle = float(np.linalg.norm(vector))
    if angle < 1e-15:
        return np.eye(3)
    k = np.asarray(vector, float) / angle
    cross = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(angle) * cross + (1 - np.cos(angle)) * cross @ cross


def _corners(params, base, size):
    """The rectangle's corners in the solve's space, in click order."""
    centre, turn, log_units = params[:3], params[3:6], params[6]
    rotation = _rotation(turn) @ base
    local = np.c_[LOCAL * size, np.zeros(4)]
    return centre + np.exp(log_units) * local @ rotation.T


def _start(cameras, lens, clicks, start, size):
    """The fit's start: the first frame's corners cast onto the start
    plane, read as a rectangle of size."""
    frame = min(clicks)
    centroid, normal = start
    hits = []
    for pixel in clicks[frame]:
        hit = rays.cast(cameras[frame], lens, pixel, centroid, normal)
        if hit is None:
            shown = ", ".join(f"{v:.0f}" for v in pixel)
            raise ValueError(f"the corner at {shown} on frame {frame} is not on the surface")
        hits.append(hit)
    q = np.array(hits)
    x = (q[1] - q[0]) + (q[2] - q[3])
    x /= np.linalg.norm(x)
    y = (q[3] - q[0]) + (q[2] - q[1])
    y -= (y @ x) * x + (y @ normal) * normal
    y /= np.linalg.norm(y)
    base = np.c_[x, y, np.cross(x, y)]
    along = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2
    across = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
    units = (along / size[0] + across / size[1]) / 2
    return np.r_[q.mean(axis=0), np.zeros(3), np.log(units)], base


def _aligned(camera, lens, corners, pixels):
    """pixels turned to start from the corner nearest where camera sees the
    first of corners, keeping their order around the rectangle."""
    seen, _ = lens.project(camera, corners)
    pixels = np.asarray(pixels, float)
    shift = min(range(4), key=lambda s: float(np.linalg.norm(np.roll(pixels, -s, axis=0) - seen)))
    return [tuple(p) for p in np.roll(pixels, -shift, axis=0)]


def _residual(params, base, size, cameras, lens, clicks, points, weights):
    corners = _corners(params, base, size)
    out = []
    for frame, pixels in clicks.items():
        seen, depth = lens.project(cameras[frame], corners)
        gap = seen - np.asarray(pixels, float)
        gap[depth <= 0] = 1e6
        out.append(gap.ravel())
    normal = (_rotation(params[3:6]) @ base)[:, 2]
    off = weights * ((points - params[:3]) @ normal) / POINT_PX
    out.append(POINT_PX * np.sign(off) * np.sqrt(np.log1p(off**2)))
    return np.concatenate(out)


def _least_squares(residual, params, steps):
    """Levenberg-Marquardt on residual(params) with a forward difference
    Jacobian, each parameter nudged by its own step."""
    r = residual(params)
    cost = r @ r
    damping = None
    for _ in range(ITERATIONS):
        jacobian = np.stack(
            [
                (residual(params + h * e) - r) / h
                for h, e in zip(steps, np.eye(len(params)), strict=True)
            ],
            axis=1,
        )
        normal = jacobian.T @ jacobian
        gradient = jacobian.T @ r
        if damping is None:
            damping = 1e-3 * float(np.diag(normal).max())
        while True:
            step = np.linalg.solve(normal + damping * np.diag(np.diag(normal)), -gradient)
            moved = residual(params + step)
            if moved @ moved < cost:
                break
            damping *= 10
            if damping > 1e12:
                return params, r
        params, r, before = params + step, moved, cost
        cost = r @ r
        damping /= 10
        if before - cost <= TOLERANCE * before:
            break
    return params, r


def _angles(ring):
    """The angle in degrees at each corner of the ring."""
    out = []
    for i in range(4):
        a, b = ring[i - 1] - ring[i], ring[(i + 1) % 4] - ring[i]
        cos = a @ b / (np.linalg.norm(a) * np.linalg.norm(b))
        out.append(float(np.degrees(np.arccos(np.clip(cos, -1, 1)))))
    return out


def _frame_check(camera, lens, pixels, centre, normal, metres, size):
    """The clicked corners of one frame cast onto the fitted plane: their
    sides in metres and their errors against size, and their angles."""
    hits = [rays.cast(camera, lens, p, centre, normal) for p in pixels]
    if any(h is None for h in hits):
        raise ValueError("a clicked corner's ray misses the fitted plane: check the clicks")
    ring = np.array(hits) * metres
    sides = np.linalg.norm(np.roll(ring, -1, axis=0) - ring, axis=1)
    pairs = [(sides[0] + sides[2]) / 2, (sides[1] + sides[3]) / 2]
    angles = _angles(ring)
    return {
        "sides_m": [round(float(s), 5) for s in sides],
        "side_errors": [round(float(p / s - 1), 5) for p, s in zip(pairs, size, strict=True)],
        "angles_deg": [round(a, 3) for a in angles],
        "worst_angle_error_deg": round(max(abs(a - 90) for a in angles), 3),
    }


def fit_rectangle(cameras, lens, clicks, size, start, points):
    """The plane and the scale that make the corners clicked on each frame
    the image of one rectangle of size (width, height) metres, lying on the
    plane of points.

    cameras maps a frame to its 4x4 camera matrix in the solve's space,
    clicks a frame to the rectangle's 4 corners in pixels, origin bottom
    left, in order around it from any corner. start is (point, normal) of
    the plane to start from; points are the surface's solved points, an
    (n, 3) array, MIN_POINTS or more. The rectangle's first side, corners 1
    to 2, is taken as the width or the height, whichever fits better.

    Returns the rectangle's centre, its axes (along the width, along the
    height, the normal toward the first camera), its corners, metres per
    solve unit, the RMS reprojection error in pixels, and per frame the
    clicked corners cast onto the fitted plane against size. Raises
    ValueError when a frame has no camera, a frame has not 4 corners or a
    corner's ray misses the start plane or the fitted one.
    """
    for frame, pixels in clicks.items():
        if frame not in cameras:
            raise ValueError(f"frame {frame} has no solved camera")
        if len(pixels) != 4:
            raise ValueError(f"click the rectangle's 4 corners on frame {frame}, not {len(pixels)}")
    points = np.asarray(points, float).reshape(-1, 3)
    if len(points) < MIN_POINTS:
        raise ValueError(f"the surface needs {MIN_POINTS} solved points or more, not {len(points)}")
    point, normal = (np.asarray(v, float) for v in start)
    normal = normal / np.linalg.norm(normal)
    frame = min(clicks)
    first = np.asarray(cameras[frame], float)[:3, 3]
    distance = float(abs((first - point) @ normal))
    weights = lens.focal_px / np.linalg.norm(points - first, axis=1)
    steps = np.r_[np.full(3, STEP * distance), np.full(4, STEP)]

    def fit(params, base, order, clicked):
        return _least_squares(
            lambda p: _residual(p, base, order, cameras, lens, clicked, points, weights),
            params,
            steps,
        )

    alone = {frame: clicks[frame]}
    best = None
    for order in (tuple(size), tuple(size)[::-1]):
        params, base = _start(cameras, lens, alone, (point, normal), order)
        params, r = fit(params, base, order, alone)
        if best is None or r @ r < best[2] @ best[2]:
            best = (params, base, r, order)
    params, base, r, order = best
    if len(clicks) > 1:
        corners = _corners(params, base, order)
        clicks = {f: _aligned(cameras[f], lens, corners, c) for f, c in clicks.items()}
        params, r = fit(params, base, order, clicks)
    rotation = _rotation(params[3:6]) @ base
    centre = params[:3]
    up = rotation[:, 2] if (first - centre) @ rotation[:, 2] > 0 else -rotation[:, 2]
    metres = float(np.exp(-params[6]))
    pixels = r[: -len(points)].reshape(-1, 2)
    return {
        "centre": centre,
        "axes": np.array([rotation[:, 0], rotation[:, 1], up]),
        "corners": _corners(params, base, order),
        "size_m": list(order),
        "metres_per_unit": metres,
        "reprojection_px": float(np.sqrt((pixels**2).sum(axis=1).mean())),
        "frames": {
            frame: _frame_check(cameras[frame], lens, clicks[frame], centre, up, metres, order)
            for frame in sorted(clicks)
        },
    }
