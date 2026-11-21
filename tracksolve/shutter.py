"""Rolling shutter: the readout time that best explains a solve's
reprojection residual. No bpy.

A sensor that reads its rows from top to bottom sees a row at height r,
from -0.5 at the top to 0.5 at the bottom, s * r frames after the middle
row, where s is the readout time in frames. A point that moves v pixels
per frame then lands s * r * v pixels from where a global shutter puts it.

The solve has already bent its cameras, its points and its lens to fit
what they can of that shift, so the residual holds only the part none of
them explains. The fit compares the residual with that part: the skew
r * v with every direction the solve could move its projections in
projected out, to first order. The points are eliminated through their
3 x 3 blocks, as bundle adjustment does, so the solve stays the size of
the cameras.

Turning, moving or scaling every camera and point together changes no
projection, so the cameras' system has SIMILARITY directions it cannot
fix, with eigenvalues under 1e-10 of the largest. The system is solved by
its symmetric eigendecomposition, leaving out those SIMILARITY smallest
eigenvalues always and any other under GAUGE of the largest. A least
squares solve by numpy's lstsq gets the smallest singular values of some
such systems wrong by orders of magnitude, counts a gauge direction as
fixed, and fits the skew with cameras moved by 1e13, which leaves no
readout to find.
"""

import dataclasses

import numpy as np

MIN_POINTS = 8
STEP = 1e-4
MAX_READOUT = 1.0
GAUGE = 1e-9
SIMILARITY = 7


def _offset(camera, axis, step, depth):
    """camera moved by step along or about its own axis 0 to 5: x, y, z
    translations scaled by depth, then x, y, z rotations."""
    delta = np.eye(4)
    if axis < 3:
        delta[axis, 3] = step * depth
    else:
        a, b = [i for i in range(3) if i != axis - 3]
        c, s = np.cos(step), np.sin(step)
        delta[a, a] = delta[b, b] = c
        delta[a, b], delta[b, a] = -s, s
    return camera @ delta


def _intrinsics(lens):
    """The lens with its focal, then each coefficient, nudged by STEP."""
    nudged = [dataclasses.replace(lens, focal_px=lens.focal_px * (1 + STEP))]
    for name in lens.coefficients:
        changed = {**lens.coefficients, name: lens.coefficients[name] + STEP}
        nudged.append(dataclasses.replace(lens, coefficients=changed))
    return nudged


def _velocity(lens, cameras, frame, points, projected):
    """Image motion of points in pixels per frame, from the cameras on the
    frames around frame, or None when neither neighbour is solved. With
    two solved frames on each side the five point difference keeps a
    handheld shake of 0.5 radians a frame within 1%, where the central
    difference loses 4%."""
    near = [cameras.get(frame + k) for k in (-2, -1, 1, 2)]
    if all(c is not None for c in near):
        far_before, before, after, far_after = (lens.project(c, points)[0] for c in near)
        return (8 * (after - before) - (far_after - far_before)) / 12
    before, after = near[1], near[2]
    if before is not None and after is not None:
        return (lens.project(after, points)[0] - lens.project(before, points)[0]) / 2
    if after is not None:
        return lens.project(after, points)[0] - projected
    if before is not None:
        return projected - lens.project(before, points)[0]
    return None


def _frame(lens, nudged, camera, points, observed, velocity, projected, depth):
    """Residual, skew r * v, and the derivatives of the projections by the
    camera and lens (N, 2, 6 + lens terms) and by the points (N, 2, 3)."""
    height = lens.size[1]
    row = (height - observed[:, 1]) / height - 0.5
    scale = float(np.median(depth))
    columns = [
        (lens.project(_offset(camera, axis, STEP, scale), points)[0] - projected) / STEP
        for axis in range(6)
    ]
    columns += [(other.project(camera, points)[0] - projected) / STEP for other in nudged]
    by_point = []
    for axis in range(3):
        moved = points.copy()
        moved[:, axis] += STEP * scale
        by_point.append((lens.project(camera, moved)[0] - projected) / STEP)
    return (
        observed - projected,
        row[:, None] * velocity,
        np.stack(columns, axis=-1),
        np.stack(by_point, axis=-1),
    )


def _unexplained(frames, cameras_count, intrinsic_count, point_count):
    """Each frame's skew less its least squares fit by every camera, lens
    and point term, to first order."""
    size = 6 * cameras_count + intrinsic_count
    a = np.zeros((size, size))
    b = np.zeros((size, point_count, 3))
    d = np.zeros((point_count, 3, 3))
    bc = np.zeros(size)
    bp = np.zeros((point_count, 3))
    for _, _, skew, by_camera, by_point, seen, columns in frames:
        a[np.ix_(columns, columns)] += np.einsum("nri,nrj->ij", by_camera, by_camera)
        b[columns[:, None], seen[None, :]] += np.einsum("nri,nrk->ink", by_camera, by_point)
        d[seen] += np.einsum("nri,nrj->nij", by_point, by_point)
        bc[columns] += np.einsum("nri,nr->i", by_camera, skew)
        bp[seen] += np.einsum("nri,nr->ni", by_point, skew)
    d_inv = np.linalg.pinv(d)
    b_d = np.einsum("cpk,pkl->cpl", b, d_inv)
    schur = a - np.einsum("cpl,dpl->cd", b_d, b)
    rhs = bc - np.einsum("cpl,pl->c", b_d, bp)
    values, vectors = np.linalg.eigh((schur + schur.T) / 2)
    kept = values > GAUGE * values[-1]
    kept[:SIMILARITY] = False
    c = vectors[:, kept] @ ((vectors[:, kept].T @ rhs) / values[kept])
    p = np.einsum("pkl,pl->pk", d_inv, bp - np.einsum("cpk,c->pk", b, c))
    return [
        skew
        - np.einsum("nri,i->nr", by_camera, c[columns])
        - np.einsum("nrk,nk->nr", by_point, p[seen])
        for _, _, skew, by_camera, by_point, seen, columns in frames
    ]


def rolling_shutter(lens, cameras, tracks, fps):
    """The readout time that best explains the residual of a solve.

    lens is a blender_tools.lens.Lens, cameras maps a frame to its 4x4
    world matrix, tracks is a list of (bundle xyz, {frame: observed pixel
    position}), and fps the frame rate. Returns the readout in frames and
    milliseconds, the mean distance of the markers from their projections
    without and with the skew modelled, which without it is the solve's
    average error, the fraction it drops by, and the readout each frame
    alone gives; None when no frame has MIN_POINTS points and a solved
    neighbour. The readout is the least squares fit, from 0 to MAX_READOUT.
    """
    by_frame = {}
    for index, (_, markers) in enumerate(tracks):
        for frame, pixel in markers.items():
            if frame in cameras:
                by_frame.setdefault(frame, []).append((index, pixel))
    bundles = np.array([bundle for bundle, _ in tracks], float).reshape(-1, 3)
    nudged = _intrinsics(lens)
    frames = []
    for frame in sorted(by_frame):
        seen = np.array([i for i, _ in by_frame[frame]], int)
        if len(seen) < MIN_POINTS:
            continue
        points = bundles[seen]
        observed = np.array([p for _, p in by_frame[frame]], float)
        projected, depth = lens.project(cameras[frame], points)
        velocity = _velocity(lens, cameras, frame, points, projected)
        if velocity is None:
            continue
        parts = _frame(lens, nudged, cameras[frame], points, observed, velocity, projected, depth)
        frames.append((frame, *parts, seen))
    if not frames:
        return None
    count, extra = len(frames), len(nudged)
    frames = [
        (*f, np.r_[np.arange(6 * i, 6 * i + 6), np.arange(6 * count, 6 * count + extra)])
        for i, f in enumerate(frames)
    ]
    skews = _unexplained(frames, count, extra, len(bundles))
    per_frame = []
    for (frame, residual, *_), skew in zip(frames, skews, strict=True):
        weight = float(np.sum(skew**2))
        if weight > 0:
            per_frame.append([frame, round(float(np.sum(skew * residual)) / weight, 3)])
    e = np.concatenate([f[1] for f in frames])
    u = np.concatenate(skews)
    weight = float(np.sum(u**2))
    readout = float(np.clip(np.sum(u * e) / weight, 0.0, MAX_READOUT)) if weight > 0 else 0.0
    before = float(np.mean(np.linalg.norm(e, axis=1)))
    after = float(np.mean(np.linalg.norm(e - readout * u, axis=1)))
    return {
        "readout_frames": round(readout, 3),
        "readout_ms": round(readout / fps * 1000, 2),
        "error_px": {"global_shutter": round(before, 4), "rolling_shutter": round(after, 4)},
        "drop": round(1 - after / before, 3) if before > 0 else 0.0,
        "points": len(e),
        "per_frame": per_frame,
    }
