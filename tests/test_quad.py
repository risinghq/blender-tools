import numpy as np
import pytest

from blender_tools.tracksolve import quad

REFERENCE = 10
FRAMES = range(1, 31)


def moved(frame):
    """A homography that turns, slides and tilts the plane a little more
    each frame away from REFERENCE."""
    t = (frame - REFERENCE) / 20
    c, s = np.cos(0.3 * t), np.sin(0.3 * t)
    return np.array([[c, -s, 40 * t], [s, c, -25 * t], [2e-4 * t, -1e-4 * t, 1.0]])


CORNERS = np.array([[150, 120], [480, 140], [470, 380], [130, 360]], float)
CLUSTER = range(24, 30)


def scene(outliers, gap, crowd):
    """Features on a plane by frame, with noise, outliers that slide off it,
    the frames in gap where only 3 features are seen, and the frames in
    crowd where only the 6 in a 20 px corner of the plane are."""
    rng = np.random.default_rng(3)
    plane = rng.uniform([100, 100], [500, 400], size=(30, 2))
    plane[CLUSTER.start :] = rng.uniform([100, 100], [120, 120], size=(len(CLUSTER), 2))
    tracks = {}
    for i, point in enumerate(plane):
        obs = {}
        for frame in FRAMES:
            if (frame in gap and i >= 3) or (frame in crowd and i not in CLUSTER):
                continue
            xy = quad.carry(moved(frame), [point])[0] + rng.normal(0, 0.1, 2)
            if i in outliers and frame > REFERENCE:
                xy += [3.0 * (frame - REFERENCE), 0]
            obs[frame] = tuple(xy)
        tracks[f"t{i}"] = obs
    return plane, tracks


@pytest.mark.parametrize(
    ("outliers", "gap", "crowd"),
    [
        pytest.param(set(), set(), set(), id="clean"),
        pytest.param(
            {0, 1, 2, 3, 4, 5, 6, 7}, set(), set(), id="a quarter of the features slide off"
        ),
        pytest.param({4}, {20, 21}, set(), id="two frames with 3 features"),
        pytest.param(set(), set(), {25, 26, 27}, id="three frames with the features in a corner"),
    ],
)
def test_track_plane_follows_the_plane_and_names_the_frames_it_cannot_fit(outliers, gap, crowd):
    _, tracks = scene(outliers, gap, crowd)
    fit = quad.track_plane(tracks, REFERENCE, 1.0, CORNERS, noise_limit=1.0)
    assert sorted(set(FRAMES) - set(fit.homographies)) == sorted(gap | crowd)
    assert fit.uncertain == sorted(crowd)
    for frame, h in fit.homographies.items():
        error = np.linalg.norm(quad.carry(h, CORNERS) - quad.carry(moved(frame), CORNERS), axis=1)
        assert error.max() < 0.5, f"frame {frame}: corners {error.max():.2f} px off"
        assert not set(fit.rejected) & set(fit.inliers[frame]), f"frame {frame}"
    assert {f"t{i}" for i in outliers} <= set(fit.rejected)


@pytest.mark.parametrize(
    ("corners", "message"),
    [
        pytest.param([[0, 0], [100, 0], [0, 100], [100, 100]], "convex", id="crossed"),
        pytest.param([[0, 0], [5, 0], [5, 5], [0, 5]], "square pixels", id="tiny"),
        pytest.param([[-900, 0], [-800, 0], [-800, 100], [-900, 100]], "outside", id="off frame"),
    ],
)
def test_quad_refusal_names_what_is_wrong(corners, message):
    assert message in quad.quad_refusal(corners, (640, 360))


@pytest.mark.parametrize(
    ("h", "keeps"),
    [
        pytest.param(moved(25), True, id="turned, slid and tilted"),
        pytest.param(np.diag([-1.0, 1.0, 1.0]), False, id="mirrored"),
        pytest.param(np.array([[1, 0, 0], [0, 1, 0], [-1 / 300, 0, 1.0]]), False, id="horizon"),
        pytest.param(-moved(25), True, id="the same homography scaled by -1"),
    ],
)
def test_keeps_shape_refuses_a_homography_no_plane_in_view_makes(h, keeps):
    assert quad.keeps_shape(h, CORNERS) is keeps


def test_ordered_keeps_the_first_corner_and_turns_clockwise_as_shown():
    shown = quad.to_blender([[10, 10], [10, 90], [90, 90], [90, 10]], 100)
    np.testing.assert_array_equal(
        quad.to_blender(quad.ordered(shown), 100), [[10, 10], [90, 10], [90, 90], [10, 90]]
    )
