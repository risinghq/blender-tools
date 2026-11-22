"""Equirectangular panoramas as Blender's Environment Texture reads them.
Plain numpy, no bpy.

A world direction (x, y, z) sits at u = 0.5 - atan2(y, x) / 2 pi across
and v = 0.5 + asin(z) / pi up from the bottom row: +X in the middle, +Y a
quarter in from the left, and +Z along the top.
"""

import numpy as np

LUMINANCE = np.array([0.2126, 0.7152, 0.0722])
COARSE = (64, 32)
MIN_SEEN = 0.5


def directions(width, height):
    """Unit world directions through the centres of a width x height
    panorama's pixels, (height, width, 3), rows from the bottom."""
    u = (np.arange(width) + 0.5) / width
    v = (np.arange(height) + 0.5) / height
    azimuth = (0.5 - u) * 2 * np.pi
    elevation = (v - 0.5) * np.pi
    az, el = np.meshgrid(azimuth, elevation)
    return np.stack([np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)], axis=-1)


def pixel(directions_, width, height):
    """The (column, row) of the pixel each world direction falls in, rows
    from the bottom."""
    d = np.asarray(directions_, float).reshape(-1, 3)
    d = d / np.linalg.norm(d, axis=1, keepdims=True)
    u = 0.5 - np.arctan2(d[:, 1], d[:, 0]) / (2 * np.pi)
    v = 0.5 + np.arcsin(np.clip(d[:, 2], -1, 1)) / np.pi
    column = np.clip((u * width).astype(int), 0, width - 1)
    row = np.clip((v * height).astype(int), 0, height - 1)
    return column, row


def solid_angles(width, height):
    """Each pixel's solid angle, (height, width): they sum to 4 pi."""
    v = (np.arange(height + 1)) / height
    band = np.diff(np.sin((v - 0.5) * np.pi)) * 2 * np.pi / width
    return np.repeat(band[:, None], width, axis=1)


def _halve(values):
    """Sums of 2 x 2 blocks: rows pair up, and columns, which wrap round the
    panorama, pair up too. An odd last row stays alone."""
    if values.shape[0] % 2:
        values = np.concatenate([values, np.zeros_like(values[:1])])
    if values.shape[1] % 2:
        values = np.concatenate([values, values[:, :1]], axis=1)
    return values[0::2] + values[1::2]


def _halve_both(values):
    rows = _halve(values)
    return _halve(rows.swapaxes(0, 1)).swapaxes(0, 1)


def _double(values, shape):
    """values grown to shape, twice its size, and smoothed by a 1 2 1 kernel
    that wraps across and stops at the top and bottom rows."""
    grown = np.repeat(np.repeat(values, 2, axis=0), 2, axis=1)[: shape[0], : shape[1]]
    across = (np.roll(grown, 1, axis=1) + 2 * grown + np.roll(grown, -1, axis=1)) / 4
    up = np.concatenate([across[:1], across[:-1]])
    down = np.concatenate([across[1:], across[-1:]])
    return (up + 2 * across + down) / 4


def fill(rgb, seen):
    """rgb, (height, width, 3), with each direction that seen does not mark
    filled smoothly from the seen ones on its side of the horizon, the
    nearer weighing more. Seen pixels keep their values.

    The sky behind the camera is walls and ceiling, lit like the walls
    ahead, not the desk the camera looked down at: filled across the
    horizon, it takes the desk's colour and casts it on the CG. A side with
    nothing seen is filled from the other."""
    rgb = np.asarray(rgb, float)
    seen = np.asarray(seen, bool)
    if not seen.any():
        raise ValueError("no direction is seen, so there is nothing to fill from")
    whole = _pull_push(rgb, seen)
    out = rgb.copy()
    horizon = rgb.shape[0] // 2
    for rows in (slice(0, horizon), slice(horizon, None)):
        side = _pull_push(rgb[rows], seen[rows]) if seen[rows].any() else whole[rows]
        out[rows] = np.where(seen[rows][..., None], rgb[rows], side)
    return out


def _pull_push(rgb, seen):
    """Every pixel of rgb painted from the seen ones, the nearer weighing
    more: a pull-push pyramid, which averages the seen
    pixels into ever coarser levels and paints each hole from the finest
    level that reaches it, smoothed."""
    weight = seen.astype(float)
    levels = [(rgb * weight[..., None], weight)]
    while min(levels[-1][1].shape) > 1:
        total, count = levels[-1]
        levels.append((_halve_both(total), _halve_both(count)))
    total, count = levels[-1]
    estimate = total.sum(axis=(0, 1)) / count.sum() * np.ones_like(total)
    for total, count in reversed(levels[:-1]):
        coarse = _double(estimate, count.shape)
        own = np.divide(
            total, count[..., None], out=np.zeros_like(total), where=count[..., None] > 0
        )
        share = np.clip(count, 0, 1)[..., None]
        estimate = share * own + (1 - share) * coarse
    return estimate


def irradiance(rgb, normal):
    """The light rgb, a panorama of radiance, puts on a surface facing
    normal, unblocked: the sum of radiance times the cosine over the
    hemisphere."""
    rgb = np.asarray(rgb, float)
    height, width = rgb.shape[:2]
    cosine = np.clip(directions(width, height) @ np.asarray(normal, float), 0, None)
    weights = cosine * solid_angles(width, height)
    return (rgb * weights[..., None]).sum(axis=(0, 1))


def brightest(rgb, seen, angle, min_elevation=0.0):
    """The direction whose cap of angle across, in radians, holds the
    brightest seen light, at least min_elevation above the horizon, and
    the cap's mean radiance. Only caps at least MIN_SEEN seen count.
    Returns None when no cap does."""
    rgb = np.asarray(rgb, float)
    height, width = rgb.shape[:2]
    luminance = rgb @ LUMINANCE
    area = solid_angles(width, height)
    weight = np.asarray(seen, float) * area
    steps = int(np.log2(width // COARSE[0]))
    sums = [luminance * weight, weight, area, rgb * weight[..., None]]
    for _ in range(max(steps, 0)):
        sums = [_halve_both(s) for s in sums]
    lit, seen_area, full_area, colour = sums
    rows, columns = seen_area.shape
    dirs = directions(columns, rows).reshape(-1, 3)
    lit, seen_area, full_area = lit.ravel(), seen_area.ravel(), full_area.ravel()
    colour = colour.reshape(-1, 3)
    inside = dirs @ dirs.T >= np.cos(angle / 2)
    cap_seen = inside @ seen_area
    cap_full = inside @ full_area
    mean = np.divide(inside @ lit, cap_seen, out=np.zeros_like(cap_seen), where=cap_seen > 0)
    ok = (cap_seen >= MIN_SEEN * cap_full) & (dirs[:, 2] >= np.sin(min_elevation))
    if not ok.any():
        return None
    best = int(np.argmax(np.where(ok, mean, -np.inf)))
    return dirs[best], (inside[best] @ colour) / cap_seen[best]
