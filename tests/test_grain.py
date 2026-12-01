import numpy as np
import pytest

from blender_tools.tracksolve.grain import _gaussian, fit, statistics

HEIGHT, WIDTH = 360, 640
STD = 0.005


def _scene():
    """A frame of display values with what is not grain: a ramp, a soft
    gradient band and boxes with hard edges."""
    rows, columns = np.mgrid[0:HEIGHT, 0:WIDTH]
    frame = 0.3 + 0.2 * columns / WIDTH + 0.1 * np.sin(rows / 40)
    frame[100:200, 300:450] = 0.8
    frame[20:140, 40:120] = 0.1
    frame[250:330, 500:600] -= 0.15
    return frame


def _noise(coarse, rng):
    noise = rng.normal(0, 1, (HEIGHT, WIDTH))
    if coarse:
        noise = _gaussian(noise, 0.8)
    return STD * noise / noise.std()


@pytest.mark.parametrize("coarse", [False, True], ids=["fine", "coarse"])
def test_grain_reads_the_same_over_edges_and_gradients_as_on_a_flat_frame(coarse):
    noise = _noise(coarse, np.random.default_rng(1))
    flat_spread, flat_lag = statistics(0.5 + noise)
    spread, lag = statistics(_scene() + noise)
    assert spread == pytest.approx(flat_spread, rel=0.1)
    assert lag == pytest.approx(flat_lag, abs=0.05)


def test_coarser_grain_fits_a_larger_blur():
    rng = np.random.default_rng(2)
    fine = statistics(_scene() + _noise(False, rng))
    coarse = statistics(_scene() + _noise(True, rng))
    assert coarse[1] > fine[1] + 0.3, (fine, coarse)
    assert fit(*fine)[0] == 1
    assert fit(*coarse)[0] > 1
