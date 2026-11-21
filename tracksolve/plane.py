"""Planes through solved points and the frame a surface puts the scene in.

Plain numpy, no bpy. Points and matrices are in the solve's own space
unless a name says otherwise.
"""

import numpy as np

MIN_POINTS = 3
REJECT_SIGMAS = 3.0
MAD_TO_SIGMA = 1.4826
LINE_RATIO = 1e-3
NOISE_FLOOR = 1e-9
MAX_REFITS = 20
FIND_FRACTION = 0.01
FIND_ITERATIONS = 2000
PLANE_MARGIN = 0.25


def plane_through(points):
    """Least-squares plane through points.

    Returns (centroid, axes): axes rows are the direction of most spread in
    the plane, the other direction in the plane, and the normal.
    """
    points = np.asarray(points, float)
    centroid = points.mean(axis=0)
    _, spread, axes = np.linalg.svd(points - centroid)
    if spread[1] <= LINE_RATIO * spread[0]:
        raise ValueError("the tracks lie on a line, so they do not define a plane")
    return centroid, axes


def residuals(points, centroid, normal):
    return np.abs((np.asarray(points, float) - centroid) @ normal)


def fit_surface(points):
    """Fit a plane by least squares, rejecting outliers, and return a dict.

    A point is rejected when its distance to the plane is over REJECT_SIGMAS
    robust deviations of all the points' distances, then the plane is fitted
    again, until the rejected set stops changing. At most half the points
    are rejected, so a few points never fit only themselves.
    """
    points = np.asarray(points, float)
    if len(points) < MIN_POINTS:
        raise ValueError(f"a surface needs {MIN_POINTS} solved points, not {len(points)}")
    floor = NOISE_FLOOR * float(np.linalg.norm(points - points.mean(axis=0), axis=1).mean())
    fewest = max(MIN_POINTS, (len(points) + 1) // 2)
    used = np.ones(len(points), bool)
    for _ in range(MAX_REFITS):
        centroid, axes = plane_through(points[used])
        distance = residuals(points, centroid, axes[2])
        limit = max(floor, REJECT_SIGMAS * MAD_TO_SIGMA * float(np.median(distance)))
        keep = distance <= limit
        if keep.sum() < fewest:
            keep = distance <= np.sort(distance)[fewest - 1]
        if np.array_equal(keep, used):
            break
        used = keep
    centroid, axes = plane_through(points[used])
    distance = residuals(points, centroid, axes[2])
    return {"centroid": centroid, "axes": axes, "used": used, "residuals": distance}


def find_threshold(points, camera_positions):
    """The inlier distance for finding a plane: FIND_FRACTION of the median
    distance from the cameras' mean position to the points, so it follows
    the solve's arbitrary scale."""
    eye = np.asarray(camera_positions, float).mean(axis=0)
    return FIND_FRACTION * float(np.median(np.linalg.norm(np.asarray(points) - eye, axis=1)))


def ransac_plane(points, threshold, seed=0, iterations=FIND_ITERATIONS):
    """Mask of the points on the plane that holds the most of them."""
    points = np.asarray(points, float)
    if len(points) < MIN_POINTS:
        raise ValueError(f"finding a surface needs {MIN_POINTS} solved points, not {len(points)}")
    rng = np.random.default_rng(seed)
    picks = np.array(
        [rng.choice(len(points), MIN_POINTS, replace=False) for _ in range(iterations)]
    )
    a, b, c = (points[picks[:, i]] for i in range(3))
    normals = np.cross(b - a, c - a)
    length = np.linalg.norm(normals, axis=1)
    good = length > 0
    normals = normals[good] / length[good, None]
    distance = np.abs((points[None, :, :] - a[good, None, :]) @ normals[..., None])[..., 0]
    best = distance <= threshold
    inliers = best[np.argmax(best.sum(axis=1))]
    for _ in range(3):
        centroid, axes = plane_through(points[inliers])
        refined = residuals(points, centroid, axes[2]) <= threshold
        if np.array_equal(refined, inliers) or refined.sum() < MIN_POINTS:
            break
        inliers = refined
    return inliers


def surface_matrix(centroid, axes, camera_positions, camera_right):
    """The rigid 4x4 matrix from the solve's space to the surface's.

    The surface is Z = 0 with +Z on the cameras' side, the origin at
    centroid and +X along the points' long direction, signed to point the
    way camera_right does.
    """
    x, _, z = (np.asarray(v, float) for v in axes)
    if (np.asarray(camera_positions, float) - centroid).mean(axis=0) @ z < 0:
        z = -z
    if x @ np.asarray(camera_right, float) < 0:
        x = -x
    y = np.cross(z, x)
    m = np.eye(4)
    m[:3, :3] = [x, y, z]
    m[:3, 3] = -m[:3, :3] @ centroid
    return m


def scaled(matrix, factor):
    s = np.diag([factor, factor, factor, 1.0])
    return s @ np.asarray(matrix, float)


def transform(matrix, points):
    points = np.asarray(points, float)
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def plane_rectangle(points_xy, margin=PLANE_MARGIN):
    """(x min, x max, y min, y max) around points_xy, grown on every side by
    margin times the longer side."""
    points_xy = np.asarray(points_xy, float)
    low, high = points_xy.min(axis=0), points_xy.max(axis=0)
    grow = margin * float((high - low).max())
    return (low[0] - grow, high[0] + grow, low[1] - grow, high[1] + grow)


def scale_factor(a, b, length):
    """Scene units per solve unit that make points a and b length apart."""
    if length <= 0:
        raise ValueError("the length between the two tracks must be above 0")
    distance = float(np.linalg.norm(np.asarray(a, float) - np.asarray(b, float)))
    if distance == 0:
        raise ValueError("the two tracks have the same solved point")
    return length / distance, distance


def heights(matrix, camera_matrices):
    """Each camera's height above Z = 0 after matrix."""
    return [float((matrix @ np.asarray(c, float))[2, 3]) for c in camera_matrices]
