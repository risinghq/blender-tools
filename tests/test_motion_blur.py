"""The shutter read from a plate's motion blur."""

import numpy as np
import pytest

from blender_tools.tracksolve.grain import _gaussian
from blender_tools.tracksolve.motion_blur import blur_length, shutter


def _texture(seed, blur=None):
    """A 240 x 320 frame of soft random texture with no preferred
    direction, made at twice the size and averaged down. blur is (dx, dy,
    k): the frame averaged over 2k + 1 whole steps of (dx, dy) at twice the
    size, taps a half step apart in the frame."""
    rng = np.random.default_rng(seed)
    image = _gaussian(rng.normal(size=(480, 640)), 3.0)
    if blur:
        dx, dy, k = blur
        steps = range(-k, k + 1)
        image = sum(np.roll(image, (j * dy, j * dx), axis=(0, 1)) for j in steps) / len(steps)
    return image.reshape(240, 2, 320, 2).mean(axis=(1, 3))


@pytest.mark.parametrize(
    ("dx", "dy", "k"),
    [(1, 0, 8), (0, 1, 3), (1, 1, 6)],
    ids=["horizontal", "vertical-short", "diagonal"],
)
def test_blur_length_recovers_a_known_line_blur(dx, dy, k):
    # The continuous line with the taps' variance: their offsets j * |d| / 2
    # have a mean square of |d|^2 * k * (k + 1) / 12.
    length = np.hypot(dx, dy) * np.sqrt(k * (k + 1))
    # The still frame is other content from the same texture, as a moving
    # camera sees.
    found = blur_length(_texture(1, (dx, dy, k)), _texture(2), np.arctan2(dy, dx))
    assert found == pytest.approx(length, rel=0.05), (dx, dy, k, length, found)


def test_blur_across_the_motion_reads_no_blur():
    assert blur_length(_texture(1, (1, 0, 8)), _texture(2), np.pi / 2) == 0.0


def test_shutter_is_the_median_blur_over_speed():
    median, quartiles = shutter([(3.0, 10.0), (6.0, 20.0), (1.0, 10.0), (9.0, 20.0)])
    assert median == pytest.approx(0.3)
    assert quartiles[0] < median < quartiles[1]
    assert shutter([]) is None
