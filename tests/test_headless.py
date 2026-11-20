from conftest import ROOT, printed, run_blender, track


def test_moving_camera_matches_its_true_path(clips, tmp_path):
    report = track(clips / "motion" / "f_0001.png", tmp_path)

    assert report["frames"]["solved"] == report["frames"]["total"] == 60
    assert report["error_px"]["average"] < 1.0
    assert report["verdict"] == "good", report["reasons"]
    assert (tmp_path / "f_0001.png").stat().st_size > 0

    path = printed(
        run_blender(
            tmp_path / "f_0001.blend",
            "-P",
            ROOT / "tests/blender/compare_paths.py",
            "--",
            clips / "motion" / "truth.json",
        ),
        "PATHRESULT ",
    )
    assert path["frames"] == 60
    assert path["max_rotation_deg"] < 2.0
    assert path["clip_size"] == [640, 360]


def test_rotating_camera_is_named_little_parallax(clips, tmp_path):
    report = track(clips / "rotate" / "f_0001.png", tmp_path)

    assert "little_parallax" in report["flags"]
    assert any(reason.startswith("little parallax") for reason in report["reasons"])
    assert report["solver"] == "tripod"
