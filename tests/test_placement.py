import numpy as np
import pytest

from tracksolve.placement import (
    Lens,
    corners,
    fall_frames,
    in_view,
    inside,
    landing_points,
    plan_fall,
    random_rotations,
    start_height,
)

LENS = Lens(focal_px=560.0, centre=(320.0, 180.0), size=(640, 360))
WIDE = [(-10, -2), (10, -2), (10, 20), (-10, 20)]


def box(x0, x1, y0, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def looking_down(position, pitch_deg):
    """A camera at position, turned pitch_deg up from looking straight down,
    facing +Y."""
    a = np.radians(pitch_deg)
    m = np.eye(4)
    m[:3, :3] = [[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]]
    m[:3, 3] = position
    return m


def cameras_at(*xs):
    return [(looking_down([x, 0, 1.6], 60), LENS) for x in xs]


TRIANGLE = [(-3, 1), (3, 1), (0, 6)]


@pytest.mark.parametrize(
    "cameras",
    [
        pytest.param(cameras_at(-0.5, 0.0, 0.5), id="views that overlap"),
        pytest.param(cameras_at(-2.0, 0.0, 2.0), id="views that share a strip"),
    ],
)
def test_landing_points_are_inside_the_outline_in_view_on_every_camera_and_apart(cameras):
    points = landing_points(TRIANGLE, cameras, 12, 0.2, seed=3)

    assert len(points) == 12
    assert np.all(points[:, 2] == 0)
    assert inside(points[:, :2], TRIANGLE).all()
    for camera in cameras:
        assert in_view(camera, points).all()
    gaps = np.linalg.norm(points[:, None, :2] - points[None, :, :2], axis=2)
    assert gaps[~np.eye(12, dtype=bool)].min() >= 1.2 * 0.2


def test_landing_points_repeat_for_a_seed():
    cameras = [(looking_down([0, 0, 1.6], 60), LENS)]
    a = landing_points(WIDE, cameras, 5, 0.2, seed=9)
    b = landing_points(WIDE, cameras, 5, 0.2, seed=9)
    assert np.array_equal(a, b)


@pytest.mark.parametrize(
    ("outline", "cameras", "count", "message"),
    [
        pytest.param(
            box(50, 60, 50, 60), cameras_at(0), 3, "in the camera's view", id="surface out of view"
        ),
        pytest.param(
            WIDE, cameras_at(-8, 8), 3, "while the cubes fall", id="views that share no surface"
        ),
        pytest.param(box(-0.5, 0.5, 2.0, 3.0), cameras_at(0), 200, "only", id="too many cubes"),
    ],
)
def test_landing_points_refuse_what_cannot_fit(outline, cameras, count, message):
    with pytest.raises(ValueError, match=message):
        landing_points(outline, cameras, count, 0.2, seed=1)


def test_plan_fall_keeps_each_point_in_view_until_the_cubes_are_down():
    cameras = cameras_at(*np.linspace(-0.5, 0.5, 15), *[50.0] * 15)
    points, rotations, starts = plan_fall(TRIANGLE, cameras, 6, 0.2, 0.5, 3, 9.81, 10)

    down = 1 + fall_frames(max(starts), 9.81, 10)
    assert down <= 15
    for camera in cameras[:down]:
        assert in_view(camera, points).all()
    for p, q, z in zip(points, rotations, starts, strict=True):
        assert z >= 0.5
        assert not in_view(cameras[0], corners([p[0], p[1], z], q, 0.2)).any()


def test_plan_fall_refuses_a_pan_off_the_surface_while_the_cubes_fall():
    with pytest.raises(ValueError, match="while the cubes fall"):
        plan_fall(TRIANGLE, cameras_at(0, 0, 50, 50), 6, 0.2, 0.5, 3, 9.81, 10)


@pytest.mark.parametrize(
    "pitch", [pytest.param(0, id="straight down"), pytest.param(70, id="towards the horizon")]
)
def test_start_height_starts_each_cube_out_of_view(pitch):
    camera = (looking_down([0, 0, 1.6], pitch), LENS)
    rotations = random_rotations(6, seed=2)
    for q, x in zip(rotations, np.linspace(-0.3, 0.3, 6), strict=True):
        point = (x, 4.0 if pitch else 0.1)
        z = start_height(point, q, 0.2, 0.5, camera)
        assert z >= 0.5
        assert not in_view(camera, corners([*point, z], q, 0.2)).any()
        assert in_view(camera, corners([*point, 0.1], q, 0.2)).any()
