"""The shapes that stand in for the real room: footprints of real objects
on the surface, the height a click on an object's top edge gives, the depth
of the room's floor below the surface, and the outlines of the planes
around the surface. Plain numpy, no bpy.

Footprints are 2D, in the surface's frame, with the surface's normal as Z.
"""

import math

import numpy as np

from ..core.plane import plane_through

DISC_SIDES = 16
MIN_SIDE = 1e-6
THIN = 0.01
FLOOR_REACH = 0.2


def grown(points_xy, margin):
    """Points whose convex hull is the convex hull of points_xy grown by
    margin on every side: each point ringed by a polygon that holds the
    disc of radius margin."""
    points_xy = np.asarray(points_xy, float).reshape(-1, 2)
    if margin <= 0:
        return points_xy
    angles = np.linspace(0, 2 * math.pi, DISC_SIDES, endpoint=False)
    ring = margin / math.cos(math.pi / DISC_SIDES) * np.c_[np.cos(angles), np.sin(angles)]
    return (points_xy[:, None, :] + ring[None]).reshape(-1, 2)


def _turns(ring):
    edges = np.roll(ring, -1, axis=0) - ring
    after = np.roll(edges, -1, axis=0)
    return edges[:, 0] * after[:, 1] - edges[:, 1] * after[:, 0]


def box_footprint(points_xy):
    """The 4 corners, counter-clockwise, of the footprint through 3 or 4
    points in order around it. 3 points are 3 corners of a rectangle: the
    4th completes it, with the second side square to the first. 4 points
    are any convex quad."""
    p = np.asarray(points_xy, float).reshape(-1, 2)
    if len(p) == 3:
        a, b, c = p
        side = b - a
        if side @ side < MIN_SIDE**2:
            raise ValueError("the first 2 corners are the same point")
        across = (c - b) - ((c - b) @ side) / (side @ side) * side
        if np.linalg.norm(across) < THIN * np.linalg.norm(side):
            raise ValueError("the 3 corners lie on a line")
        p = np.array([a, b, b + across, a + across])
    elif len(p) != 4:
        raise ValueError(f"a box takes 3 or 4 footprint corners, not {len(p)}")
    turns = _turns(p)
    if np.all(turns < 0):
        p, turns = p[::-1], -turns[::-1]
    if not np.all(turns > MIN_SIDE**2):
        raise ValueError("the 4 corners do not go around a convex footprint in order")
    return p


def circle_footprint(points_xy):
    """(centre, radius) of a round footprint from its centre and a point on
    its rim, or from 3 points on its rim."""
    p = np.asarray(points_xy, float).reshape(-1, 2)
    if len(p) == 2:
        radius = float(np.linalg.norm(p[1] - p[0]))
        if radius < MIN_SIDE:
            raise ValueError("the centre and the rim are the same point")
        return p[0], radius
    if len(p) != 3:
        raise ValueError(f"a cylinder takes its centre and a rim point, or 3 rim points: {len(p)}")
    a, b, c = p
    lhs = 2 * np.array([b - a, c - a])
    if abs(np.linalg.det(lhs)) < 4 * THIN * np.linalg.norm(b - a) * np.linalg.norm(c - a):
        raise ValueError("the 3 rim points lie on a line")
    centre = np.linalg.solve(lhs, [b @ b - a @ a, c @ c - a @ a])
    return centre, float(np.linalg.norm(a - centre))


def _box_entry(origin, ray, corners):
    """The ray's parameter where it enters the upright prism over the convex
    corners, counter-clockwise, through a side, or None."""
    best = None
    for a, b in zip(corners, np.roll(corners, -1, axis=0), strict=True):
        edge = b - a
        outward = np.array([edge[1], -edge[0]])
        facing = ray[:2] @ outward
        if facing >= 0:
            continue
        t = (a - origin[:2]) @ outward / facing
        hit = origin[:2] + t * ray[:2]
        along = (hit - a) @ edge / (edge @ edge)
        if t > 0 and -1e-9 <= along <= 1 + 1e-9 and (best is None or t < best):
            best = t
    return best


def _circle_entry(origin, ray, centre, radius):
    d, o = ray[:2], origin[:2] - centre
    a, b, c = d @ d, 2 * o @ d, o @ o - radius**2
    if a < 1e-18 or c <= 0:
        return None
    root = b * b - 4 * a * c
    if root < 0:
        return None
    t = (-b - math.sqrt(root)) / (2 * a)
    return t if t > 0 else None


def top_height(origin, ray, shape, base=0.0):
    """The height over base at which the ray from origin along ray, in the
    surface's frame, enters the side of the upright object over shape, whose
    bottom is base above the surface: the near top edge the ray was clicked
    through. shape is ("box", corners) or ("cylinder", (centre, radius)).

    Refuses with ValueError when the ray misses the side, starts inside the
    footprint, or meets it at or below the object's bottom."""
    origin, ray = np.asarray(origin, float), np.asarray(ray, float)
    kind, footprint = shape
    if kind == "box":
        t = _box_entry(origin, ray, np.asarray(footprint, float))
    else:
        t = _circle_entry(origin, ray, *footprint)
    if t is None:
        raise ValueError("the top click is not above the footprint as the camera sees it")
    height = float(origin[2] + t * ray[2]) - base
    if height <= 0:
        raise ValueError("the top click meets the object at or below its bottom")
    return height


def depth_below(edge_xy, origin, ray):
    """How far below the surface the ray from origin along ray, in the
    surface's frame, passes the vertical line through edge_xy: the depth
    of the room's floor when edge_xy is on the surface's edge and the ray
    was clicked through the floor straight below it.

    Refuses with ValueError when the ray runs along the vertical, passes it
    behind the camera, or passes it at or above the surface."""
    origin, ray = np.asarray(origin, float), np.asarray(ray, float)
    across = np.asarray(edge_xy, float) - origin[:2]
    flat = ray[:2]
    if flat @ flat < MIN_SIDE**2:
        raise ValueError("the floor click looks straight down, which sets no depth")
    t = float(across @ flat / (flat @ flat))
    if t <= 0:
        raise ValueError("the floor click passes the edge behind the camera")
    depth = -float(origin[2] + t * ray[2])
    if depth <= 0:
        raise ValueError("the floor click is not below the edge point")
    return depth


def wall_frame(points, cameras):
    """(centroid, axes) of the plane through points, in the scene where the
    surface is Z = 0: axes rows are its level direction, its direction up
    the plane and its normal toward the mean of the camera positions."""
    centroid, axes = plane_through(points)
    normal = axes[2]
    if (np.asarray(cameras, float).mean(axis=0) - centroid) @ normal < 0:
        normal = -normal
    level = np.cross([0.0, 0.0, 1.0], normal)
    if np.linalg.norm(level) < 1e-6:
        level = axes[0]
    level /= np.linalg.norm(level)
    up = np.cross(normal, level)
    return centroid, np.array([level, up, normal])


def wall_points(points, cameras, margin):
    """(centroid, axes, points_xy): the plane through points, and points in
    its own frame whose hull is the wall: the points, carried down the
    plane to the surface when it leans less than its normal allows, grown
    by margin."""
    centroid, axes = wall_frame(points, cameras)
    flat = (np.asarray(points, float) - centroid) @ axes[:2].T
    up = axes[1]
    if up[2] > FLOOR_REACH:
        heights = centroid[2] + flat[:, 1] * up[2]
        down = np.c_[flat[:, 0], flat[:, 1] - heights / up[2]]
        flat = np.r_[flat, down]
    return centroid, axes, grown(flat, margin)


def on_plane(centroid, axes, points_xy):
    """3D points of points_xy in the frame of the plane (centroid, axes)."""
    return np.asarray(centroid, float) + np.asarray(points_xy, float) @ np.asarray(axes)[:2]
