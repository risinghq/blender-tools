import numpy as np
import pytest

from blender_tools.tracksolve.geometry import homography_residual, implausible_points

FOCAL = 800.0
CENTRE = np.array([480.0, 270.0])


def camera(position, yaw_deg=0.0):
    """World matrix of a camera at position looking down -Z, turned by yaw."""
    a = np.radians(yaw_deg)
    m = np.eye(4)
    m[:3, :3] = [[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]]
    m[:3, 3] = position
    return m


def image(points, world):
    local = (np.c_[points, np.ones(len(points))] @ np.linalg.inv(world).T)[:, :3]
    return FOCAL * local[:, :2] / -local[:, 2:3] + CENTRE


def scene_points(count=200, seed=1):
    rng = np.random.default_rng(seed)
    xy = rng.uniform(-1, 1, (count, 2)) * [6, 3]
    depth = rng.uniform(4, 30, count)
    return np.c_[xy * depth[:, None] / 10, -depth]


@pytest.mark.parametrize(
    ("second", "low", "high"),
    [
        pytest.param(camera([0, 0, 0], 8), 0.0, 0.01, id="rotation only"),
        pytest.param(camera([1.0, 0, 0]), 5.0, None, id="sideways travel"),
    ],
)
def test_homography_residual_measures_parallax(second, low, high):
    points = scene_points()
    a, b = image(points, camera([0, 0, 0])), image(points, second)
    residual = homography_residual(a, b)
    assert residual >= low
    if high is not None:
        assert residual <= high


def test_homography_residual_ignores_a_few_drifting_tracks():
    points = scene_points()
    a, b = image(points, camera([0, 0, 0])), image(points, camera([0, 0, 0], 8))
    b[:20] += np.random.default_rng(2).uniform(-80, 80, (20, 2))
    assert homography_residual(a, b) < 0.01


def test_implausible_points_finds_points_at_or_behind_the_camera():
    cameras = {1: camera([0, 0, 0]), 2: camera([0, 0, -2])}
    points = [
        ((0, 0, -10), [1, 2]),
        ((1, 0, -12), [1, 2]),
        ((0, 1, -9), [1, 2]),
        ((0, 0, -2.1), [1, 2]),
        ((0, 0, 1), [1]),
        ((0, 0, -1), [1]),
    ]
    assert implausible_points(cameras, points) == [3, 4]


def test_implausible_points_ignores_cameras_that_do_not_see_the_point():
    cameras = {1: camera([0, 0, 0]), 2: camera([0, 0, -20])}
    points = [((0, 0, -10), [1]), ((0, 1, -12), [1]), ((1, 0, -8), [1])]
    assert implausible_points(cameras, points) == []
