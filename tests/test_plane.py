import numpy as np
import pytest

from blender_tools.tracksolve.plane import (
    default_pick,
    find_threshold,
    fit_surface,
    heights,
    plane_rectangle,
    ranked_planes,
    scale_factor,
    scaled,
    sheet_check,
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


def looking(eye, target):
    """A camera matrix at eye looking at target, level, -Z forward, +Y up."""
    back = np.asarray(eye, float) - target
    back /= np.linalg.norm(back)
    right = np.cross([0, 0, 1], back)
    right /= np.linalg.norm(right)
    m = np.eye(4)
    m[:3, :3] = np.c_[right, np.cross(back, right), back]
    m[:3, 3] = eye
    return m


def room(seed, floor=60, wall=120, boxes=30, far=0, through=0):
    """Labelled points of a room seen by cameras walking along x at 1.6 m:
    a floor at z = 0 in front of them, a larger wall at y = 8 behind it,
    boxes on the floor, a patch at z = 0 far beyond the floor, and points
    behind the wall."""
    rng = np.random.default_rng(seed)
    parts = {
        "floor": np.c_[rng.uniform(-2, 2, (floor, 2)) + [0, 4], rng.normal(0, 0.003, floor)],
        "wall": np.c_[
            rng.uniform(-4, 4, wall), rng.normal(8, 0.003, wall), rng.uniform(0.2, 3, wall)
        ],
        "boxes": rng.uniform([-2, 2, 0.3], [2, 6, 1.2], (boxes, 3)),
        "far": np.c_[rng.uniform(-1, 1, (far, 2)) + [0, 40], np.zeros(far)],
        "through": np.c_[
            rng.uniform(-3, 3, through), np.full(through, 11.0), rng.uniform(0.5, 2.5, through)
        ],
    }
    labels = np.concatenate([[name] * len(p) for name, p in parts.items()])
    cameras = [looking([x, 0, 1.6], [x, 5, 0]) for x in np.linspace(-1, 1, 8)]
    return np.concatenate(list(parts.values())), labels, np.array(cameras)


def rank(points, cameras):
    frame = tilted_frame(9)
    rotation, offset = frame
    solved = to_solve(points, frame)
    moved = cameras.copy()
    moved[:, :3, :3] = rotation @ cameras[:, :3, :3]
    moved[:, :3, 3] = to_solve(cameras[:, :3, 3], frame)
    eyes = np.repeat(moved[:, :3, 3], len(points), axis=0)
    index = np.tile(np.arange(len(points)), len(moved))
    threshold = find_threshold(solved, moved[:, :3, 3])
    return ranked_planes(solved, threshold, (eyes, index), moved)


@pytest.mark.parametrize(
    ("scene", "picked"),
    [
        pytest.param(room(1), "floor", id="the floor though the wall has more points"),
        pytest.param(room(2, far=12), "floor", id="the floor without a far patch on its plane"),
        pytest.param(room(3, through=40), "floor", id="the floor and no wall seen through"),
        pytest.param(room(4, floor=0, boxes=10), "wall", id="the wall when there is no floor"),
    ],
)
def test_ranked_planes_default_to_the_largest_floor(scene, picked):
    points, labels, cameras = scene
    planes = rank(points, cameras)
    chosen = planes[default_pick(planes)]

    assert chosen["facing"] == picked
    on = labels[chosen["inliers"]]
    assert set(on) == {picked}
    assert len(on) >= 0.95 * (labels == picked).sum()
    if (labels == "through").any():
        wall = labels == "wall"
        assert all((p["inliers"] & wall).sum() < 0.5 * wall.sum() for p in planes)


def test_ranked_planes_leave_out_a_plane_the_cameras_cross():
    points, labels, cameras = room(5, wall=0, boxes=0)
    rng = np.random.default_rng(6)
    crossed = np.c_[np.zeros(80), rng.uniform(-3, 8, 80), rng.uniform(0.2, 3, 80)]
    planes = rank(np.r_[points, crossed], cameras)
    assert [p["inliers"][: len(points)].all() for p in planes] == [True]


@pytest.mark.parametrize(
    ("corners", "long_error", "short_error"),
    [
        pytest.param([[0, 0, 0], [0.297, 0.21, 0], [0.297, 0, 0], [0, 0.21, 0]], 0, 0, id="a4"),
        pytest.param(
            [[0, 0, 0], [0.3, 0, 0], [0.3, 0.3, 0], [0, 0.3, 0]],
            0.3 / 0.297 - 1,
            0.3 / 0.21 - 1,
            id="square",
        ),
    ],
)
def test_sheet_check_measures_sides_from_corners_in_any_order(corners, long_error, short_error):
    check = sheet_check(corners, (0.297, 0.210))
    assert check["long_error"] == pytest.approx(long_error, abs=1e-5)
    assert check["short_error"] == pytest.approx(short_error, abs=1e-5)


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
