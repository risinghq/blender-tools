import numpy as np
import pytest

from blender_tools.core.lens import Lens, canvas, redistort_map, round_trip, undistort_map

SIZE = (480, 270)
FOCAL = 325.0
PRINCIPAL = (240.6, 134.3)


@pytest.mark.parametrize(
    "model, coefficients",
    [
        pytest.param("POLYNOMIAL", {"k1": -0.12, "k2": 0.02, "k3": 0.004}, id="polynomial"),
        pytest.param("DIVISION", {"division_k1": -0.1, "division_k2": 0.01}, id="division"),
        pytest.param(
            "NUKE",
            {"nuke_k1": -0.08, "nuke_k2": 0.01, "nuke_p1": 0.01, "nuke_p2": -0.005},
            id="nuke",
        ),
        pytest.param(
            "BROWN",
            {"brown_k1": -0.1, "brown_k2": 0.01, "brown_p1": 0.002, "brown_p2": -0.001},
            id="brown",
        ),
        pytest.param("POLYNOMIAL", {"k1": 0.08}, id="pincushion"),
    ],
)
def test_maps_undistort_onto_a_canvas_that_keeps_every_pixel_and_return_it(model, coefficients):
    lens = Lens(model, FOCAL, PRINCIPAL, SIZE, coefficients)
    area = canvas(lens)
    undistort = undistort_map(lens, area)
    redistort = redistort_map(lens, area)

    assert undistort.shape == (area.size[1], area.size[0], 2)
    assert redistort.shape == (SIZE[1], SIZE[0], 2)
    assert np.all((redistort > 0) & (redistort < 1)), "a source pixel falls off the canvas"
    errors = round_trip(undistort, redistort, SIZE)
    assert np.sqrt(np.mean(errors**2)) < 0.1
    points = np.random.default_rng(3).uniform((0, 0), SIZE, (500, 2))
    assert np.abs(lens.distort(lens.undistort(points)) - points).max() < 1e-6
