import numpy as np
import pytest

from tracksolve.plane import (
    fit_surface,
    heights,
    plane_rectangle,
    ransac_plane,
    scale_factor,
    scaled,
    surface_matrix,
    transform,
)


def tilted_frame(seed):
    """A random rotation and offset: the arbitrary space a solve lands in."""
    rng = np.random.default_rng(seed)
    q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    if np.linalg.det(q) < 0:
        q[:, 0] = -q[:, 0]
    return q, rng.normal(size=3) * 5


def ground(count, seed, noise=0.0, long_side=4.0, short_side=1.0):
    rng = np.random.default_rng(seed)
    xy = rng.uniform(-1, 1, (count, 2)) * [long_side, short_side]
    return np.c_[xy, rng.normal(0, noise, count)]


def to_solve(points, frame):
    rotation, offset = frame
    return np.asarray(points) @ rotation.T + offset


def test_fit_surface_rejects_points_off_the_plane():
    points = ground(80, 1, noise=0.002)
    points[:6, 2] += [0.5, 0.8, -0.6, 1.0, 0.3, -0.4]
    fit = fit_surface(points)
    assert not fit["used"][:6].any()
    assert fit["used"][6:].mean() > 0.95
    assert abs(abs(fit["axes"][2][2]) - 1) < 1e-4


@pytest.mark.parametrize(
    ("points", "message"),
    [
        pytest.param([[0, 0, 0], [1, 0, 0]], "needs 3", id="two points"),
        pytest.param([[0, 0, 0], [1, 1, 1], [2, 2, 2], [3, 3, 3]], "on a line", id="a line"),
    ],
)
def test_fit_surface_refuses_too_little_to_define_a_plane(points, message):
    with pytest.raises(ValueError, match=message):
        fit_surface(points)


def test_fit_surface_keeps_exactly_coplanar_points():
    fit = fit_surface([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])
    assert fit["used"].all()


def test_ransac_plane_finds_the_largest_plane_and_not_the_boxes():
    floor = ground(150, 2, noise=0.003, long_side=10, short_side=10)
    rng = np.random.default_rng(3)
    wall = np.c_[rng.uniform(-3, 3, 60), np.full(60, 6.0), rng.uniform(0.5, 4, 60)]
    boxes = rng.uniform([-5, -5, 0.4], [5, 5, 2.0], (50, 3))
    frame = tilted_frame(4)
    points = to_solve(np.r_[floor, wall, boxes], frame)
    cameras = to_solve([[0, -12, 2], [3, -12, 2.5]], frame)
    from tracksolve.plane import find_threshold

    found = ransac_plane(points, find_threshold(points, cameras))
    assert found[:150].mean() > 0.95
    assert not found[150:].any()


def test_surface_matrix_puts_the_points_on_z0_facing_the_camera():
    flat = ground(60, 5, long_side=5, short_side=1)
    frame = tilted_frame(6)
    points = to_solve(flat, frame)
    eye = to_solve([[0, -3, 2]], frame)
    right = frame[0] @ [1, 0, 0]
    fit = fit_surface(points)
    m = surface_matrix(fit["centroid"], fit["axes"], eye, right)

    local = transform(m, points)
    assert np.abs(local[:, 2]).max() < 1e-9
    assert np.allclose(local.mean(axis=0), 0)
    assert transform(m, eye)[0, 2] == pytest.approx(2.0)
    assert m[0, :3] @ frame[0] @ [1, 0, 0] > np.cos(np.radians(5))
    assert np.linalg.det(m[:3, :3]) == pytest.approx(1.0)


def test_scale_and_surface_compose_in_either_order():
    frame = tilted_frame(7)
    points = to_solve(ground(30, 8), frame)
    camera = np.eye(4)
    camera[:3, 3] = to_solve([[0, 0, 1.5]], frame)[0]
    factor, distance = scale_factor(points[0], points[1], 2.5)
    fit = fit_surface(points)
    m = surface_matrix(fit["centroid"], fit["axes"], camera[None, :3, 3], frame[0][:, 0])
    s = scaled(m, factor)

    a, b = transform(s, points[:2])
    assert np.linalg.norm(a - b) == pytest.approx(2.5)
    assert distance == pytest.approx(np.linalg.norm(points[0] - points[1]))
    assert heights(s, [camera])[0] == pytest.approx(1.5 * factor)


@pytest.mark.parametrize(
    ("a", "b", "length", "message"),
    [
        pytest.param([0, 0, 0], [1, 0, 0], 0.0, "above 0", id="zero length"),
        pytest.param([1, 2, 3], [1, 2, 3], 1.0, "same solved point", id="same point"),
    ],
)
def test_scale_factor_refuses_a_length_it_cannot_use(a, b, length, message):
    with pytest.raises(ValueError, match=message):
        scale_factor(a, b, length)


def test_plane_rectangle_covers_the_points_with_a_margin():
    x0, x1, y0, y1 = plane_rectangle([[0, 0], [4, 1], [2, -1]], margin=0.25)
    assert (x0, x1, y0, y1) == (-1.0, 5.0, -2.0, 2.0)
