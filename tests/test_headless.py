import shutil
import subprocess
import sys

import pytest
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


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_phone_footage_tracks_as_a_plate_from_its_metadata_focal(clips, tmp_path):
    footage = tmp_path / "phone.mov"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-framerate", "24", "-i", str(clips / "motion" / "f_%04d.png")]
        + ["-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-movflags", "use_metadata_tags"]
        + ["-metadata", "com.apple.quicktime.model=iPhone 15"]
        + ["-metadata", "com.apple.quicktime.camera.focal_length.35mm_equivalent=34"]
        + [str(footage)],
        check=True,
    )
    plate = tmp_path / "phone-plate"
    ingested = subprocess.run(
        [sys.executable, str(ROOT / "bin/ingest"), str(footage), "--out", str(plate)],
        capture_output=True,
        text=True,
    )
    assert ingested.returncode == 0, ingested.stdout + ingested.stderr

    report = track(plate, tmp_path / "track", name=plate.name)

    assert report["verdict"] == "good", report["reasons"]
    assert report["frames"]["solved"] == 60
    assert report["clip"]["fps"] == 24
    assert report["focal_length_mm"]["source"] == "plate"
    assert report["focal_check"]["agrees"] is True, report["focal_check"]
    assert abs(report["focal_length_mm"]["solved"] - 32.0) < 1.0
    assert report["plate"]["device"]["model"] == "iPhone 15"
