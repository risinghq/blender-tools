import numpy as np
import pytest

from blender_tools.tracksolve.footprint import (
    box_footprint,
    circle_footprint,
    depth_below,
    grown,
    top_height,
    wall_points,
)


def area(ring):
    x, y = np.asarray(ring).T
    return (x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2


@pytest.mark.parametrize(
    "clicks, corners",
    [
        pytest.param(
            [(0, 0), (2, 0), (2.5, 1)], [(0, 0), (2, 0), (2, 1), (0, 1)], id="3 corners, squared"
        ),
        pytest.param(
            [(0, 0), (0, 1), (2, 1)], [(2, 0), (2, 1), (0, 1), (0, 0)], id="3 corners, clockwise"
        ),
        pytest.param(
            [(0, 0), (3, 0), (2, 1), (0, 1)], [(0, 0), (3, 0), (2, 1), (0, 1)], id="any quad"
        ),
    ],
)
def test_box_footprint_completes_and_orders_the_corners(clicks, corners):
    found = box_footprint(clicks)
    np.testing.assert_allclose(found, corners, atol=1e-12)
    assert area(found) > 0


@pytest.mark.parametrize(
    "clicks, message",
    [
        pytest.param([(0, 0), (0, 0), (1, 1)], "the first 2 corners are the same", id="same"),
        pytest.param([(0, 0), (1, 0), (2, 0.005)], "the 3 corners lie on a line", id="line"),
        pytest.param([(0, 0), (1, 1), (1, 0), (0, 1)], "do not go around", id="crossed"),
        pytest.param([(0, 0), (1, 0)], "a box takes 3 or 4", id="2 clicks"),
    ],
)
def test_box_footprint_refuses_what_is_not_a_footprint(clicks, message):
    with pytest.raises(ValueError, match=message):
        box_footprint(clicks)


@pytest.mark.parametrize(
    "clicks",
    [
        pytest.param([(1, 2), (1, 2.5)], id="centre and rim"),
        pytest.param([(1.5, 2), (1, 2.5), (0.5, 2)], id="3 rim points"),
    ],
)
def test_circle_footprint_finds_centre_and_radius(clicks):
    centre, radius = circle_footprint(clicks)
    np.testing.assert_allclose(centre, (1, 2), atol=1e-12)
    assert radius == pytest.approx(0.5)


SQUARE = [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)]


@pytest.mark.parametrize(
    "shape",
    [
        pytest.param(("box", np.array(SQUARE)), id="box"),
        pytest.param(("cylinder", (np.zeros(2), 0.5)), id="cylinder"),
    ],
)
def test_a_ray_through_the_near_top_edge_gives_the_height(shape):
    eye = np.array([0.0, -3.0, 2.0])
    edge = np.array([0.0, -0.5, 0.7])
    assert top_height(eye, edge - eye, shape) == pytest.approx(0.7)
    with pytest.raises(ValueError, match="not above the footprint"):
        top_height(eye, np.array([2.0, 1.0, -0.2]), shape)


@pytest.mark.parametrize(
    "below, message",
    [
        pytest.param([1.0, 0.0, -0.4], None, id="below the edge"),
        pytest.param([1.0, 0.0, 0.3], "not below the edge", id="above the edge"),
        pytest.param([-3.0, 0.0, -0.4], "behind the camera", id="behind the camera"),
        pytest.param([-2.0, 0.0, -2.0], "straight down", id="straight down"),
    ],
)
def test_the_room_floor_is_where_the_floor_click_passes_under_the_edge(below, message):
    eye = np.array([-2.0, 0.0, 2.0])
    ray = np.asarray(below) - eye
    if message is None:
        assert depth_below([1.0, 0.0], eye, ray) == pytest.approx(0.4)
        return
    with pytest.raises(ValueError, match=message):
        depth_below([1.0, 0.0], eye, ray)


def test_grown_rings_each_point_with_a_polygon_that_holds_the_margin():
    margin = 0.1
    out = grown(SQUARE, margin).reshape(len(SQUARE), -1, 2)
    for corner, ring in zip(np.array(SQUARE), out, strict=True):
        edges = np.roll(ring, -1, axis=0) - ring
        normals = np.c_[edges[:, 1], -edges[:, 0]] / np.linalg.norm(edges, axis=1)[:, None]
        reach = np.abs(np.sum((ring - corner) * normals, axis=1))
        np.testing.assert_allclose(reach, margin, rtol=1e-9)
    assert grown(SQUARE, 0.0).tolist() == np.array(SQUARE, float).tolist()


def test_a_wall_reaches_down_to_the_surface():
    points = np.array([[x, 2.0, z] for x in (-1.0, 0.0, 1.0) for z in (1.0, 1.5, 2.0)])
    centroid, axes, flat = wall_points(points, [[0.0, -3.0, 1.5]], 0.0)
    np.testing.assert_allclose(axes[2], [0, -1, 0], atol=1e-9)
    heights = centroid[2] + flat @ axes[:2, 2]
    assert heights.min() == pytest.approx(0.0, abs=1e-9)
    assert heights.max() == pytest.approx(2.0)
