import pytest

from blender_tools.autotrack.verdict import assess, focal_range
from blender_tools.core.lines import frame_ranges

_RANGE = {
    "within": 0.1,
    "best_mm": 32.0,
    "best_error_px": 0.2,
    "range_mm": [30.0, 34.0],
    "open": [False, False],
}


def _rolling(readout, before, after):
    return {
        "readout_frames": readout,
        "readout_ms": round(readout / 24 * 1000, 2),
        "error_px": {"global_shutter": before, "rolling_shutter": after},
        "drop": round(1 - after / before, 3),
    }


SOLID = {
    "valid": True,
    "unsolved_frames": [],
    "total_frames": 60,
    "average_error": 0.4,
    "min_live_tracks": 40,
    "min_live_frame": 30,
    "parallax_px": 20.0,
    "height": 1080,
    "tripod": False,
    "implausible_depth": 0,
}


@pytest.mark.parametrize(
    ("change", "verdict", "flags", "reason"),
    [
        pytest.param({}, "good", [], None, id="solid solve"),
        pytest.param(
            {"valid": False}, "failed", ["no_solve"], "no camera path", id="no reconstruction"
        ),
        pytest.param(
            {"unsolved_frames": [1, 2, 3, 9]},
            "usable",
            ["frames_unsolved"],
            "4 of 60 frames have no camera: 1-3, 9",
            id="some frames unsolved",
        ),
        pytest.param(
            {"unsolved_frames": list(range(1, 41))},
            "failed",
            ["frames_unsolved"],
            "40 of 60 frames",
            id="most frames unsolved",
        ),
        pytest.param(
            {"min_live_tracks": 5, "min_live_frame": 44},
            "usable",
            ["few_tracks"],
            "frame 44 has 5 live tracks",
            id="too few live tracks",
        ),
        pytest.param(
            {"parallax_px": 0.6, "tripod": True},
            "usable",
            ["little_parallax"],
            "the tripod solve used is the honest model",
            id="rotation only, tripod solve",
        ),
        pytest.param(
            {"parallax_px": 0.6},
            "usable",
            ["little_parallax"],
            "a tripod solve is the honest model",
            id="rotation only, free solve",
        ),
        pytest.param(
            {"parallax_px": 3.0, "height": 1080},
            "good",
            [],
            None,
            id="parallax above noise at 1080 lines",
        ),
        pytest.param(
            {"parallax_px": 1.0, "height": 360},
            "good",
            [],
            None,
            id="parallax threshold scales with height",
        ),
        pytest.param(
            {"implausible_depth": 3},
            "usable",
            ["implausible_depth"],
            "3 solved points sit at, near or behind the camera",
            id="points at the camera",
        ),
        pytest.param(
            {"average_error": 2.2},
            "usable",
            ["high_error"],
            "average error is 2.20 px",
            id="error above good",
        ),
        pytest.param(
            {"average_error": 7.4},
            "failed",
            ["high_error"],
            "average error is 7.40 px",
            id="error above usable",
        ),
        pytest.param(
            {"rolling_shutter": _rolling(0.75, 0.59, 0.37)},
            "usable",
            ["rolling_shutter"],
            "rolling shutter is what keeps the solve from good",
            id="skew explains over a third of the residual",
        ),
        pytest.param(
            {"rolling_shutter": _rolling(0.2, 0.4, 0.36)},
            "good",
            [],
            "explains 10% of the residual",
            id="skew explains under a third",
        ),
        pytest.param(
            {"rolling_shutter": _rolling(0.0, 0.4, 0.4)},
            "good",
            [],
            "no rolling shutter",
            id="no skew",
        ),
        pytest.param(
            {"focal_range": {**_RANGE, "open": [True, False]}},
            "usable",
            ["focal_unconstrained"],
            "shorter focals than the ones tried may fit as well",
            id="focal range open below",
        ),
        pytest.param(
            {"focal_range": _RANGE},
            "good",
            [],
            "focal 30.0 to 34.0 mm solves within 10% of the best error, 0.2 px at 32.0 mm",
            id="focal range closed",
        ),
        pytest.param(
            {"agreeing_starts": 1},
            "usable",
            ["unrepeatable"],
            "no two solve starts ended on the same tracks",
            id="no two starts agree",
        ),
        pytest.param({"agreeing_starts": 2}, "good", [], None, id="two starts agree"),
    ],
)
def test_assess(change, verdict, flags, reason):
    result = assess({**SOLID, **change})
    assert result["verdict"] == verdict
    assert result["flags"] == flags
    if reason is None:
        assert result["reasons"] == []
    else:
        assert any(reason in r for r in result["reasons"]), result["reasons"]


@pytest.mark.parametrize(
    ("frames", "text"),
    [([], ""), ([7], "7"), ([1, 2, 3, 9], "1-3, 9"), ([5, 4, 10, 11], "4-5, 10-11")],
)
def test_frame_ranges(frames, text):
    assert frame_ranges(frames) == text


@pytest.mark.parametrize(
    ("curve", "range_mm", "best_mm", "ends"),
    [
        pytest.param(
            [[20, 0.9, 60], [25, 0.5, 60], [30, 0.3, 60], [35, 0.32, 60], [40, 0.6, 60]],
            [30, 35],
            30,
            [False, False],
            id="a minimum inside the spread",
        ),
        pytest.param(
            [[20, 0.31, 60], [25, 0.3, 60], [30, 0.32, 60], [35, 0.5, 60]],
            [20, 30],
            25,
            [True, False],
            id="flat down to the shortest focal",
        ),
        pytest.param(
            [[20, 0.2, 40], [25, 0.31, 60], [30, 0.3, 60], [35, 0.32, 60]],
            [25, 35],
            30,
            [False, True],
            id="a solve that misses frames is not in the range",
        ),
        pytest.param(
            [[20, 0.3, 60], [25, 0.9, 60], [30, 0.31, 60]],
            [20, 20],
            20,
            [True, False],
            id="the range stops at the first focal over the limit",
        ),
        pytest.param([[20, None, 0], [25, 0.3, 50]], None, None, None, id="no full solve"),
    ],
)
def test_focal_range(curve, range_mm, best_mm, ends):
    found = focal_range(curve, 60)
    if range_mm is None:
        assert found is None
        return
    assert (found["range_mm"], found["best_mm"], found["open"]) == (range_mm, best_mm, ends)
