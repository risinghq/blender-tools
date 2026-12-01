import numpy as np
import pytest

from blender_tools.core import panorama

WIDTH, HEIGHT = 128, 64
DIRECTIONS = panorama.directions(WIDTH, HEIGHT)
X, Y, Z = DIRECTIONS[..., 0], DIRECTIONS[..., 1], DIRECTIONS[..., 2]
RED, BLUE, GREY = [1.0, 0.1, 0.1], [0.1, 0.1, 1.0], [0.4, 0.4, 0.4]


def _unit(direction):
    return np.asarray(direction, float) / np.linalg.norm(direction)


def _value(rgb, direction):
    column, row = (int(v[0]) for v in panorama.pixel(direction, WIDTH, HEIGHT))
    return rgb[row, column]


def _cap(direction, degrees):
    return DIRECTIONS @ _unit(direction) >= np.cos(np.radians(degrees / 2))


SIDES = np.where((X > 0)[..., None], RED, BLUE)
LAYERS = np.where((Z > 0)[..., None], RED, BLUE)


@pytest.mark.parametrize(
    "rgb, seen, probe, nearer, farther",
    [
        pytest.param(SIDES, Z < 0, (1, 0, 0.2), RED, BLUE, id="the wall above the red side"),
        pytest.param(SIDES, Z < 0, (-1, 0, 1), BLUE, RED, id="the ceiling above the blue side"),
        pytest.param(LAYERS, X > 0, (-1, 2, -1), BLUE, RED, id="the floor behind the camera"),
        pytest.param(LAYERS, X > 0, (-1, 2, 1), RED, BLUE, id="the ceiling behind the camera"),
    ],
)
def test_fill_paints_unseen_directions_from_the_nearer_seen(rgb, seen, probe, nearer, farther):
    filled = panorama.fill(rgb, seen)
    assert np.array_equal(filled[seen], rgb[seen])
    value = _value(filled, probe)
    assert np.abs(value - nearer).sum() < np.abs(value - farther).sum()


def test_fill_paints_the_sky_from_the_seen_sky_only():
    seen = (Z < 0) | _cap((1, 0, 1), 40)
    filled = panorama.fill(LAYERS, seen)
    for probe in [(-1, 0, 0.05), (0, -1, 0.05), (-1, 1, 0.5)]:
        assert _value(filled, probe) == pytest.approx(RED), probe
    for probe in [(-1, 0, -0.05), (0, 1, -0.5)]:
        assert _value(filled, probe) == pytest.approx(BLUE), probe


def test_fill_keeps_one_seen_colour_everywhere():
    rgb = np.broadcast_to(GREY, (HEIGHT, WIDTH, 3))
    filled = panorama.fill(rgb, _cap((1, 0, 0), 30))
    assert filled == pytest.approx(rgb, abs=1e-9)


def test_fill_refuses_a_panorama_nothing_saw():
    with pytest.raises(ValueError, match="no direction is seen"):
        panorama.fill(np.ones((HEIGHT, WIDTH, 3)), np.zeros((HEIGHT, WIDTH), bool))


WINDOW = _unit((1, 1, 0.6))
LOW = _unit((1, -1, -0.6))
LIT = np.where(_cap(WINDOW, 30)[..., None], 4.0, 0.2) * np.ones(3)
LOW_LIT = np.where(_cap(LOW, 30)[..., None], 4.0, 0.2) * np.ones(3)
ALL = np.ones((HEIGHT, WIDTH), bool)


@pytest.mark.parametrize(
    "rgb, seen, window",
    [
        pytest.param(LIT, ALL, True, id="the window"),
        pytest.param(LIT, ~_cap(WINDOW, 60), False, id="an unseen window does not count"),
        pytest.param(LOW_LIT, ALL, False, id="a window below the horizon limit does not count"),
    ],
)
def test_brightest_finds_the_brightest_seen_cap_above_the_limit(rgb, seen, window):
    direction, colour = panorama.brightest(rgb, seen, np.radians(40), np.radians(10))
    assert direction[2] >= np.sin(np.radians(10))
    if window:
        assert np.degrees(np.arccos(direction @ WINDOW)) < 8
        assert colour[0] > 2.0
    else:
        assert colour == pytest.approx([0.2] * 3, abs=1e-6)


def test_brightest_is_none_when_nothing_is_seen():
    assert panorama.brightest(LIT, np.zeros_like(ALL), np.radians(40), np.radians(10)) is None
