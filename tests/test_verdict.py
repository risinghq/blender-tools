import pytest

from tracksolve.verdict import assess, frame_ranges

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
