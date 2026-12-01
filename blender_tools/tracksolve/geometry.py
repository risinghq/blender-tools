"""Geometry on plain arrays, with no bpy, so it runs and tests anywhere."""

import numpy as np

NEAR_FRACTION = 0.05


def _normaliser(points):
    centre = points.mean(axis=0)
    spread = np.sqrt(((points - centre) ** 2).sum(axis=1)).mean() or 1.0
    s = np.sqrt(2.0) / spread
    return np.array([[s, 0, -s * centre[0]], [0, s, -s * centre[1]], [0, 0, 1]])


def fit_homography(a, b):
    """Least-squares homography mapping points a onto points b (N x 2)."""
    ta, tb = _normaliser(a), _normaliser(b)
    ha = np.c_[a, np.ones(len(a))] @ ta.T
    hb = np.c_[b, np.ones(len(b))] @ tb.T
    rows = []
    for (x, y, _), (u, v, _) in zip(ha, hb, strict=True):
        rows.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u])
        rows.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
    _, _, vt = np.linalg.svd(np.asarray(rows))
    h = vt[-1].reshape(3, 3)
    return np.linalg.inv(tb) @ h @ ta


def _transfer_error(h, a, b):
    mapped = np.c_[a, np.ones(len(a))] @ h.T
    return np.linalg.norm(mapped[:, :2] / mapped[:, 2:3] - b, axis=1)


def homography_residual(a, b, refits=4):
    """Median pixel distance between b and a mapped by a homography.

    A camera that only rotates moves every point by one homography, so the
    residual is tracking noise. Translation past points at different depths
    adds parallax that no homography explains. Each refit uses only the half
    of the points that fit best, so drifting tracks do not bend the fit.
    """
    a, b = np.asarray(a, float), np.asarray(b, float)
    errors = _transfer_error(fit_homography(a, b), a, b)
    for _ in range(refits):
        best = errors <= np.median(errors)
        errors = _transfer_error(fit_homography(a[best], b[best]), a, b)
    return float(np.median(errors))


def implausible_points(cameras, points):
    """Indices of points at, near or behind a camera that sees them.

    cameras maps a frame to the camera's 4x4 world matrix, looking down -Z.
    points is a list of (xyz, frames the point is seen on). A point counts
    when its depth on any of its frames is under NEAR_FRACTION of the median
    depth of all points.
    """
    inverses = {f: np.linalg.inv(np.asarray(m, float)) for f, m in cameras.items()}
    depths = []
    for xyz, frames in points:
        p = np.append(np.asarray(xyz, float), 1.0)
        depths.append([-(inverses[f] @ p)[2] for f in frames if f in inverses])
    seen = [d for ds in depths for d in ds]
    if not seen:
        return []
    near = NEAR_FRACTION * float(np.median(seen))
    return [i for i, ds in enumerate(depths) if ds and min(ds) <= near]
