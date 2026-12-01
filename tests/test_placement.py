import numpy as np
import pytest

from blender_tools.core.lens import Lens
from blender_tools.tracksolve.placement import (
    EDGE_SIZES,
    UNIT_CUBE,
    corners,
    edge_distance,
    fall_frames,
    in_view,
    inside,
    landing_points,
    plan_fall,
    random_rotations,
    random_scales,
    rotation_matrix,
    start_height,
)

FOCAL = 560.0
LENS = Lens("POLYNOMIAL", FOCAL, (320.0, 180.0), (640, 360))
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


def cubes(count, size):
    return [size * UNIT_CUBE] * count


TRIANGLE = [(-3, 1), (3, 1), (0, 6)]


@pytest.mark.parametrize(
    "cameras",
    [
        pytest.param(cameras_at(-0.5, 0.0, 0.5), id="views that overlap"),
        pytest.param(cameras_at(-2.0, 0.0, 2.0), id="views that share a strip"),
    ],
)
def test_landing_points_are_inside_the_outline_in_view_on_every_camera_and_apart(cameras):
    points = landing_points(TRIANGLE, cameras, 8, 0.2, seed=3)

    assert len(points) == 8
    assert np.all(points[:, 2] == 0)
    assert inside(points[:, :2], TRIANGLE).all()
    assert edge_distance(points[:, :2], TRIANGLE).min() >= EDGE_SIZES * 0.2
    for camera in cameras:
        assert in_view(camera, points).all()
    gaps = np.linalg.norm(points[:, None, :2] - points[None, :, :2], axis=2)
    assert gaps[~np.eye(8, dtype=bool)].min() >= 1.2 * 0.2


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
            WIDE, cameras_at(-8, 8), 3, "while the objects fall", id="views that share no surface"
        ),
        pytest.param(box(-0.5, 0.5, 2.0, 3.0), cameras_at(0), 200, "only", id="too many cubes"),
    ],
)
def test_landing_points_refuse_what_cannot_fit(outline, cameras, count, message):
    with pytest.raises(ValueError, match=message):
        landing_points(outline, cameras, count, 0.2, seed=1)


def _seen(lens, pinhole_x):
    """Whether the camera through lens sees the point that a pinhole lens
    puts at pinhole_x on the middle row."""
    camera = np.eye(4)
    point = [(pinhole_x - 320.0) / FOCAL, 0.0, -1.0]
    return bool(in_view((camera, lens), [point])[0])


@pytest.mark.parametrize(
    ("coefficients", "pinhole_x", "seen"),
    [
        pytest.param({"k1": -0.15}, 650.0, True, id="barrel shows a point past the pinhole edge"),
        pytest.param({"k1": 0.1}, 635.0, False, id="pincushion pushes a point off the edge"),
        pytest.param({"k1": -0.15}, 320 + 3 * FOCAL, False, id="barrel folds a far point back"),
        pytest.param({}, 630.0, True, id="no distortion keeps the pinhole edge"),
    ],
)
def test_a_point_is_in_view_where_the_distorted_plate_shows_it(coefficients, pinhole_x, seen):
    lens = Lens("POLYNOMIAL", FOCAL, (320.0, 180.0), (640, 360), coefficients)
    assert _seen(lens, pinhole_x) is seen


def test_landing_points_reach_the_frame_edge_a_barrel_lens_shows():
    barrel = Lens("POLYNOMIAL", FOCAL, (320.0, 180.0), (640, 360), {"k1": -0.2})
    camera = looking_down([0, 0, 1.6], 0)
    pinhole = landing_points(WIDE, [(camera, LENS)], 30, 0.1, seed=2)
    distorted = landing_points(WIDE, [(camera, barrel)], 30, 0.1, seed=2)

    assert np.abs(distorted[:, 0]).max() > np.abs(pinhole[:, 0]).max() + 0.05
    assert in_view((camera, barrel), distorted, 0.08).all()


def test_plan_fall_keeps_each_point_in_view_until_the_bodies_are_down():
    cameras = cameras_at(*np.linspace(-0.5, 0.5, 15), *[50.0] * 15)
    bodies = cubes(6, 0.2)
    rotations = random_rotations(6, seed=3)
    points, starts = plan_fall(TRIANGLE, cameras, bodies, rotations, 0.5, 3, 9.81, 10)

    down = 1 + fall_frames(max(starts), 9.81, 10)
    assert down <= 15
    for camera in cameras[:down]:
        assert in_view(camera, points).all()
    for p, q, z, body in zip(points, rotations, starts, bodies, strict=True):
        assert z >= 0.5
        assert not in_view(cameras[0], corners([p[0], p[1], z], q, body)).any()


def test_plan_fall_refuses_a_pan_off_the_surface_while_the_bodies_fall():
    with pytest.raises(ValueError, match="while the objects fall"):
        plan_fall(
            TRIANGLE,
            cameras_at(0, 0, 50, 50),
            cubes(6, 0.2),
            random_rotations(6, 3),
            0.5,
            3,
            9.81,
            10,
        )


@pytest.mark.parametrize(
    "pitch", [pytest.param(0, id="straight down"), pytest.param(70, id="towards the horizon")]
)
def test_start_height_starts_each_cube_out_of_view(pitch):
    camera = (looking_down([0, 0, 1.6], pitch), LENS)
    rotations = random_rotations(6, seed=2)
    body = 0.2 * UNIT_CUBE
    for q, x in zip(rotations, np.linspace(-0.3, 0.3, 6), strict=True):
        point = (x, 4.0 if pitch else 0.1)
        z = start_height(point, q, body, 0.5, camera)
        assert z >= 0.5
        assert not in_view(camera, corners([*point, z], q, body)).any()
        assert in_view(camera, corners([*point, 0.1], q, body)).any()


@pytest.mark.parametrize(
    ("tilt", "spin", "most_tilt", "most_spin"),
    [
        pytest.param(0, 0, 0, 0, id="upright and unturned"),
        pytest.param(0, 90, 0, 90, id="turned about Z only"),
        pytest.param(30, 360, 30, 360, id="tilted up to 30 degrees"),
        pytest.param(180, 360, 180, 360, id="any rotation"),
    ],
)
def test_random_rotations_stay_in_their_ranges(tilt, spin, most_tilt, most_spin):
    rotations = random_rotations(400, 5, tilt, spin)
    matrices = np.array([rotation_matrix(q) for q in rotations])
    up = np.degrees(np.arccos(np.clip(matrices[:, 2, 2], -1, 1)))

    assert np.allclose(np.linalg.norm(rotations, axis=1), 1)
    assert up.max() <= most_tilt + 1e-6
    if most_tilt == 0:
        turned = np.degrees(np.arctan2(matrices[:, 1, 0], matrices[:, 0, 0])) % 360
        assert turned.max() <= most_spin + 1e-6
    if most_tilt == 180:
        assert up.max() > 150 and up.min() < 30


def test_random_scales_stay_in_their_range_and_repeat_for_a_seed():
    scales = random_scales(200, 4, 0.5, 1.5)
    assert scales.min() >= 0.5 and scales.max() <= 1.5
    assert np.array_equal(scales, random_scales(200, 4, 0.5, 1.5))
