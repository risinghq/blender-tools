"""The grain of a frame: its spread and coarseness, and the Blur node
settings that reproduce it. Pure numpy, so it imports outside Blender.

Grain is measured on display values, the frame's sRGB code values over
255, as a phone's grain is roughly constant there through the mid tones.
The residual of a frame minus its gaussian blur, in the flat regions,
gives its spread and its lag-1 correlation, how coarse it is. Blender's
compositor makes grain from white noise blurred by a Gaussian Blur node;
the size whose lag-1 is nearest the plate's sets the coarseness, and the
amplitude scales its residual to the plate's spread.
"""

import numpy as np

BORDER = 8
SIGMA = 2.0
FLAT_SIGMA = 3.0
FLAT_PERCENTILE = 30
# Blur node size: the lag-1 correlation and the residual spread, per unit
# of noise amplitude, that statistics() reads from uniform white noise
# blurred at that size. Measured on Blender 5.3; size 0 reads as size 1.
BLUR = {1: (-0.04, 0.2668), 2: (0.43, 0.108), 3: (0.67, 0.0594)}
# Linear change per display unit of sRGB at linear level L is
# 2.4 / 1.055 * L ** (1.4 / 2.4), and 1 / 12.92 on the toe.
SLOPE, EXPONENT, TOE = 2.4 / 1.055, 1.4 / 2.4, 1 / 12.92


def _gaussian(image, sigma):
    """image blurred by a separable gaussian, edges extended."""
    radius = int(np.ceil(3 * sigma))
    weights = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
    weights /= weights.sum()
    for axis in (0, 1):
        padded = np.pad(image, [(radius, radius) if a == axis else (0, 0) for a in (0, 1)], "edge")
        image = sum(
            w * np.take(padded, range(i, i + image.shape[axis]), axis=axis)
            for i, w in enumerate(weights)
        )
    return image


def statistics(display):
    """The grain spread and lag-1 correlation of display, a (height, width)
    frame of display values, measured where the image is flat.

    Texture finer than FLAT_SIGMA passes as flat and reads as grain. It is
    not gated out by the residual's strength: a phone's codec smooths the
    grain away in large flat areas, so the grain is uneven and the
    weakest regions are not the typical ones."""
    smooth = _gaussian(display, FLAT_SIGMA)
    gradient = np.hypot(*np.gradient(smooth))
    flat = gradient < np.percentile(gradient, FLAT_PERCENTILE)
    flat[:BORDER] = flat[-BORDER:] = False
    flat[:, :BORDER] = flat[:, -BORDER:] = False
    residual = display - _gaussian(display, SIGMA)
    pairs = flat[:, :-1] & flat[:, 1:]
    lag = np.corrcoef(residual[:, :-1][pairs], residual[:, 1:][pairs])[0, 1]
    return float(residual[flat].std()), float(lag)


def fit(spread, lag):
    """The Blur size and noise amplitude whose grain reads as spread and
    lag."""
    size = min(BLUR, key=lambda s: abs(BLUR[s][0] - lag))
    return size, spread / BLUR[size][1]
