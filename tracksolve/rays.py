"""Rays through a solved camera, where they meet a plane, and the point
that cameras' rays agree on. Plain numpy, no bpy.

A camera is the 4x4 world matrix the solve stores, looking down -Z with +Y
up. A lens is a blender_tools.lens.Lens, which owns the pixel convention and
the distortion models.
"""

import numpy as np

REFINE_ITERATIONS = 10
STEP = 1e-6
MIN_VIEWS = 2


def _rotation(matrix):
    matrix = np.asarray(matrix, float)
    return matrix[:3, :3] / np.linalg.norm(matrix[:3, :3], axis=0)


def directions(matrix, lens, pixels):
    """Unit world directions of the rays from the camera through pixels."""
    flat = lens.to_normalised(pixels)
    local = np.c_[flat, -np.ones(len(flat))]
    world = local @ _rotation(matrix).T
    return world / np.linalg.norm(world, axis=1, keepdims=True)


def cast(matrix, lens, pixel, centroid, normal):
    """Where the ray through pixel meets the plane through centroid with
    normal, or None when the ray runs parallel to it or meets it behind the
    camera."""
    origin = np.asarray(matrix, float)[:3, 3]
    ray = directions(matrix, lens, [pixel])[0]
    normal = np.asarray(normal, float)
    facing = ray @ normal
    if abs(facing) < 1e-12:
        return None
    t = (np.asarray(centroid, float) - origin) @ normal / facing
    return origin + t * ray if t > 0 else None


def _errors(matrices, lens, pixels, point):
    out = []
    for matrix, pixel in zip(matrices, pixels, strict=True):
        seen, depth = lens.project(matrix, [point])
        out.append(seen[0] - pixel if depth[0] > 0 else np.full(2, 1e6))
    return np.concatenate(out)


def _refine(residual, params):
    """Gauss-Newton on residual(params) with a numeric Jacobian."""
    params = np.asarray(params, float)
    r = residual(params)
    for _ in range(REFINE_ITERATIONS):
        scale = STEP * max(1.0, float(np.abs(params).max()))
        jacobian = np.stack(
            [(residual(params + scale * e) - r) / scale for e in np.eye(len(params))], axis=1
        )
        step = np.linalg.lstsq(jacobian, -r, rcond=None)[0]
        moved = residual(params + step)
        if (moved**2).sum() >= (r**2).sum():
            break
        params, r = params + step, moved
    return params, float(np.sqrt((r**2).reshape(-1, 2).sum(axis=1).mean()))


def triangulate(matrices, lens, pixels):
    """The point that best explains pixels seen by the cameras matrices,
    and its RMS reprojection error in pixels.

    Starts from the point nearest every ray, then refines the reprojection
    error. Returns None for fewer than MIN_VIEWS views or rays that do not
    cross in front of the cameras.
    """
    if len(matrices) < MIN_VIEWS:
        return None
    origins = np.array([np.asarray(m, float)[:3, 3] for m in matrices])
    rays = np.concatenate([directions(m, lens, [p]) for m, p in zip(matrices, pixels, strict=True)])
    if not np.isfinite(rays).all():
        return None
    across = np.eye(3)[None] - rays[:, :, None] * rays[:, None, :]
    lhs = across.sum(axis=0)
    if np.linalg.cond(lhs) > 1e12:
        return None
    start = np.linalg.solve(lhs, (across @ origins[:, :, None]).sum(axis=0)[:, 0])
    point, rms = _refine(lambda x: _errors(matrices, lens, pixels, x), start)
    depths = [lens.project(m, [point])[1][0] for m in matrices]
    if min(depths) <= 0:
        return None
    return point, rms
