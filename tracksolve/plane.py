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
PLANE_MARGIN = 0.25
RANK_ITERATIONS = 6000
MAX_PLANES = 5
MIN_PLANE_POINTS = 6
MAX_SHARED = 0.5
MAX_GAP = 100.0
SEE_THROUGH = 2.0
OUTLINE_DIRECTIONS = 90
FACING_DEG = 45.0
LEVEL_DEG = 10.0


def plane_through(points):
    """Least-squares plane through points.

    Returns (centroid, axes): axes rows are the direction of most spread in
    the plane, the other direction in the plane, and the normal.
    """
    points = np.asarray(points, float)
    centroid = points.mean(axis=0)
    _, spread, axes = np.linalg.svd(points - centroid, full_matrices=False)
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


def _refined(points, inliers, threshold):
    for _ in range(3):
        centroid, axes = plane_through(points[inliers])
        refined = residuals(points, centroid, axes[2]) <= threshold
        if np.array_equal(refined, inliers) or refined.sum() < MIN_POINTS:
            break
        inliers = refined
    return inliers


def _hypotheses(points, threshold, seed, iterations):
    """Inlier masks of the planes through random triples of points, the
    most inliers first, each mask once."""
    rng = np.random.default_rng(seed)
    picks = np.array(
        [rng.choice(len(points), MIN_POINTS, replace=False) for _ in range(iterations)]
    )
    a, b, c = (points[picks[:, i]] for i in range(3))
    normals = np.cross(b - a, c - a)
    length = np.linalg.norm(normals, axis=1)
    good = length > 0
    normals = normals[good] / length[good, None]
    offsets = (a[good] * normals).sum(axis=1)
    masks = np.abs(normals @ points.T - offsets[:, None]) <= threshold
    masks = masks[np.argsort(-masks.sum(axis=1), kind="stable")]
    _, first = np.unique(masks, axis=0, return_index=True)
    return masks[np.sort(first)]


def largest_patch(points_xy, gap):
    """Mask of the largest group of points_xy that each lie within gap of
    another in the group."""
    points_xy = np.asarray(points_xy, float)
    near = np.linalg.norm(points_xy[:, None] - points_xy[None], axis=2) <= gap
    unseen = np.ones(len(points_xy), bool)
    best = np.zeros(len(points_xy), bool)
    while unseen.any():
        group = np.zeros(len(points_xy), bool)
        reached = np.zeros(len(points_xy), bool)
        reached[np.argmax(unseen)] = True
        while reached.any():
            group |= reached
            reached = near[reached].any(axis=0) & ~group
        unseen &= ~group
        if group.sum() > best.sum():
            best = group
    return best


def within(points_xy, region_xy, directions=OUTLINE_DIRECTIONS):
    """Mask of points_xy inside the convex outline of region_xy: between the
    region's extremes along each of directions evenly spread directions."""
    angles = np.linspace(0, np.pi, directions, endpoint=False)
    across = np.c_[np.cos(angles), np.sin(angles)]
    span = np.asarray(region_xy, float) @ across.T
    seen = np.atleast_2d(np.asarray(points_xy, float)) @ across.T
    return np.all((seen >= span.min(axis=0)) & (seen <= span.max(axis=0)), axis=1)


def seen_through(points, inliers, centroid, axes, threshold, sightings):
    """Mask of the points seen through the plane: from a camera more than
    SEE_THROUGH thresholds in front of it, past its points' outline, to a
    point more than that far behind it. axes[2] is the normal, pointing to
    the front.

    sightings is (eyes, index): each camera position that saw a point, and
    that point's index.
    """
    eyes, index = sightings
    margin = SEE_THROUGH * threshold
    eye_side = (eyes - centroid) @ axes[2]
    point_side = (points[index] - centroid) @ axes[2]
    crossing = ~inliers[index] & (eye_side > margin) & (point_side < -margin)
    hidden = np.zeros(len(points), bool)
    if not crossing.any():
        return hidden
    t = eye_side[crossing] / (eye_side[crossing] - point_side[crossing])
    eye = eyes[crossing]
    where = eye + t[:, None] * (points[index[crossing]] - eye)
    basis = axes[:2]
    inside = within((where - centroid) @ basis.T, (points[inliers] - centroid) @ basis.T)
    hidden[index[crossing][inside]] = True
    return hidden


def facing(normal, rights, ups):
    """floor, wall or ceiling, the degrees between the cameras' mean up axis
    and normal, and the plane's mean roll in degrees against the cameras'
    right axes rights.

    normal points to the cameras' side, so a floor lies below them. A
    camera held level sees a floor or a ceiling with no roll, so a plane
    that faces up or down but rolls over LEVEL_DEG is no floor or ceiling.
    """
    normal = np.asarray(normal, float)
    up = np.asarray(ups, float).mean(axis=0)
    up /= np.linalg.norm(up)
    tilt = float(np.degrees(np.arccos(np.clip(normal @ up, -1, 1))))
    roll = float(np.degrees(np.abs(np.arcsin(np.clip(np.asarray(rights) @ normal, -1, 1)))).mean())
    if roll <= LEVEL_DEG and tilt <= FACING_DEG:
        return "floor", tilt, roll
    if roll <= LEVEL_DEG and tilt >= 180 - FACING_DEG:
        return "ceiling", tilt, roll
    return "wall", tilt, roll


def _shared(inliers, planes):
    return any((inliers & p["inliers"]).sum() > MAX_SHARED * inliers.sum() for p in planes)


def ranked_planes(points, threshold, sightings, cameras, seed=0, iterations=RANK_ITERATIONS):
    """Up to MAX_PLANES distinct planes among points, the most points first.

    A plane holds the points within threshold of it that form one patch,
    with no gap over MAX_GAP thresholds, at least MIN_PLANE_POINTS, and
    shares at most MAX_SHARED of them with a plane ranked above it. Points
    farther off are another surface that happens to share the plane. A
    surface the footage shows has every camera in front of it and hides
    what is behind it, so a plane with one of the camera
    matrices cameras less than SEE_THROUGH thresholds in front of it, or
    with a point seen through it, is left out. Each plane is a dict: its
    inlier mask, centroid, axes with the normal toward the cameras, the RMS
    distance of its points, and its facing, tilt and roll.
    """
    points = np.asarray(points, float)
    if len(points) < MIN_POINTS:
        raise ValueError(f"finding a surface needs {MIN_POINTS} solved points, not {len(points)}")
    sightings = (np.asarray(sightings[0], float), np.asarray(sightings[1], int))
    cameras = np.asarray(cameras, float)
    eyes = cameras[:, :3, 3]
    rights, ups = (
        cameras[:, :3, i] / np.linalg.norm(cameras[:, :3, i], axis=1)[:, None] for i in (0, 1)
    )
    planes, tried = [], set()
    for mask in _hypotheses(points, threshold, seed, iterations):
        if len(planes) == MAX_PLANES or mask.sum() < MIN_PLANE_POINTS:
            break
        inliers = _refined(points, mask, threshold)
        key = inliers.tobytes()
        if key in tried or inliers.sum() < MIN_PLANE_POINTS:
            continue
        tried.add(key)
        if _shared(inliers, planes):
            continue
        centroid, axes = plane_through(points[inliers])
        index = np.flatnonzero(inliers)
        flat = (points[index] - centroid) @ axes[:2].T
        inliers = np.zeros(len(points), bool)
        inliers[index[largest_patch(flat, MAX_GAP * threshold)]] = True
        if inliers.sum() < MIN_PLANE_POINTS or _shared(inliers, planes):
            continue
        centroid, axes = plane_through(points[inliers])
        if np.median((eyes - centroid) @ axes[2]) < 0:
            axes = axes * [[1], [-1], [-1]]
        if ((eyes - centroid) @ axes[2]).min() <= SEE_THROUGH * threshold:
            continue
        if seen_through(points, inliers, centroid, axes, threshold, sightings).any():
            continue
        kind, tilt, roll = facing(axes[2], rights, ups)
        distance = residuals(points[inliers], centroid, axes[2])
        planes.append(
            {
                "inliers": inliers,
                "centroid": centroid,
                "axes": axes,
                "rms": float(np.sqrt(np.mean(distance**2))),
                "facing": kind,
                "tilt_deg": tilt,
                "roll_deg": roll,
            }
        )
    planes.sort(key=lambda p: -int(p["inliers"].sum()))
    return planes


def default_pick(planes):
    """Index of the floor-like plane with the most points, or 0 when no
    plane faces up: a drop or a simulation needs ground."""
    floors = [i for i, p in enumerate(planes) if p["facing"] == "floor"]
    return floors[0] if floors else 0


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


def sheet_check(corners, real):
    """The sides of the sheet with 4 corners, in any order, against its
    real (long, short) sides.

    The corners are put in order around their centre. The long side is
    the mean of the two longer opposite sides, the short side the mean of
    the other two, and each error is the measured side over the real one,
    less 1.
    """
    corners = np.asarray(corners, float)
    centre = corners.mean(axis=0)
    _, _, axes = np.linalg.svd(corners - centre)
    flat = (corners - centre) @ axes[:2].T
    ring = corners[np.argsort(np.arctan2(flat[:, 1], flat[:, 0]))]
    sides = np.linalg.norm(np.roll(ring, -1, axis=0) - ring, axis=1)
    long, short = sorted([(sides[0] + sides[2]) / 2, (sides[1] + sides[3]) / 2], reverse=True)
    return {
        "sides_m": [round(float(s), 5) for s in sides],
        "long_m": round(float(long), 5),
        "short_m": round(float(short), 5),
        "long_error": round(float(long / real[0] - 1), 5),
        "short_error": round(float(short / real[1] - 1), 5),
    }


def heights(matrix, camera_matrices):
    """Each camera's height above Z = 0 after matrix."""
    return [float((matrix @ np.asarray(c, float))[2, 3]) for c in camera_matrices]
