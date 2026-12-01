"""The plate's shutter, measured from its motion blur. Pure numpy, so it
imports outside Blender.

A phone writes no exposure time into its video, so the shutter is read
from the frames. A frame that moves v pixels is blurred along the motion
by shutter * v pixels, which weakens its gradients along the motion and
leaves them across it. Blurring a still frame along that direction until
its ratio of the two matches the moving frame's gives the blur length.
"""

import numpy as np

STILL = 3.0
MOVING = 8.0
# Longest blur tried, in pixels of the image measured; a frame that needs
# more is skipped, as its blur cannot be told from content.
MAX_BLUR = 20
MARGIN = MAX_BLUR // 2 + 2


def _shifted(image, dx, dy):
    """image moved by (dx, dy) pixels, bilinear, edges extended."""
    height, width = image.shape

    def taps(count, offset):
        at = np.clip(np.arange(count) - offset, 0, count - 1)
        low = np.floor(at).astype(int)
        return low, np.minimum(low + 1, count - 1), at - low

    y0, y1, fy = taps(height, dy)
    x0, x1, fx = taps(width, dx)
    rows = image[y0] * (1 - fy)[:, None] + image[y1] * fy[:, None]
    return rows[:, x0] * (1 - fx) + rows[:, x1] * fx


def _spread(shift, direction):
    """The variance along direction of a bilinear sample at shift: the
    shift's own square, and each axis's fraction f adds f * (1 - f)."""
    fraction = shift - np.floor(shift)
    return float((shift @ direction) ** 2 + (fraction * (1 - fraction)) @ direction**2)


def line_blurs(image, angle):
    """Yields (length, blurred): image averaged over taps half a pixel
    apart along angle, in radians from the x axis toward the y axis, from
    one tap to 2 * MAX_BLUR + 1. length is the continuous line blur with
    the same variance along angle, sqrt(12) times its standard deviation,
    as a discrete set of interpolated taps is wider than its span."""
    direction = np.array([np.cos(angle), np.sin(angle)])
    total, variance = image.copy(), _spread(np.zeros(2), direction)
    yield np.sqrt(12 * variance), image
    for k in range(1, MAX_BLUR + 1):
        for shift in (k * direction / 2, -k * direction / 2):
            total += _shifted(image, *shift)
            variance += _spread(shift, direction)
        yield np.sqrt(12 * variance / (2 * k + 1)), total / (2 * k + 1)


def anisotropy(image, angle):
    """The gradient energy of image along angle over that across it, inside
    MARGIN so the blur's extended edges do not count."""
    gy, gx = np.gradient(image[MARGIN:-MARGIN, MARGIN:-MARGIN])
    c, s = np.cos(angle), np.sin(angle)
    return float(np.mean((gx * c + gy * s) ** 2) / np.mean((gy * c - gx * s) ** 2))


def blur_length(moving, still, angle):
    """The length in pixels of the line blur along angle that gives still
    the anisotropy of moving: 0 when moving is as sharp, None when it is
    blurred past MAX_BLUR."""
    target = anisotropy(moving, angle)
    above = None
    for length, blurred in line_blurs(still, angle):
        ratio = anisotropy(blurred, angle)
        if ratio <= target:
            if above is None:
                return 0.0
            shorter, upper = above
            return shorter + (length - shorter) * (upper - target) / (upper - ratio)
        above = length, ratio
    return None


def shutter(samples):
    """The shutter, the fraction of a frame it is open, from (blur length,
    speed) samples in the same pixels: the median of their ratios and the
    interquartile range. None for no samples."""
    ratios = [length / speed for length, speed in samples]
    if not ratios:
        return None
    return float(np.median(ratios)), [float(q) for q in np.percentile(ratios, [25, 75])]
