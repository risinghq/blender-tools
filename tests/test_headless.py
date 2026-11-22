import json
import os
import shutil
import subprocess
import sys

import pytest
from conftest import (
    BLENDER_TIMEOUT,
    ROOT,
    blender_binary,
    oriented,
    printed,
    run_blender,
    shell,
    track,
)

LENS_NODE = ROOT / "tests/blender/lens_node.py"
EXPORT_CHECK = ROOT / "tests/blender/export_check.py"


def test_moving_camera_matches_its_true_path(clips, motion):
    report, out = motion

    assert report["frames"]["solved"] == report["frames"]["total"] == 60
    assert report["error_px"]["average"] < 1.0
    assert report["verdict"] == "good", report["reasons"]
    assert (out / "f_0001.png").stat().st_size > 0
    low, high = report["focal_curve"]["range_mm"]
    assert low < 32 < high and high - low < 8, report["focal_curve"]
    assert report["focal_curve"]["open"] == [False, False]
    assert report["rolling_shutter"]["readout_frames"] < 0.1

    path = printed(
        run_blender(
            out / "f_0001.blend",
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


def test_lens_maps_round_trip_and_match_blenders_distortion_node(motion, tmp_path):
    blend = tmp_path / "lens.blend"
    run_blender(motion[1] / "f_0001.blend", "-P", LENS_NODE, "--", "set", blend, -0.15, 0.03, 0.01)
    lens = subprocess.run(
        [sys.executable, str(ROOT / "bin/lens"), str(blend), "--out", str(tmp_path / "maps")],
        capture_output=True,
        text=True,
        timeout=BLENDER_TIMEOUT,
        env={**os.environ, "BLENDER": blender_binary()},
    )
    assert lens.returncode == 0, lens.stdout + lens.stderr
    report_path = tmp_path / "maps" / "lens-lens.json"
    report = json.loads(report_path.read_text())

    assert report["lens"]["coefficients"] == pytest.approx({"k1": -0.15, "k2": 0.03, "k3": 0.01})
    assert report["plate"]["frames"] == 60
    width, height = report["overscan"]["size"]
    assert width > 640 and height > 360
    check = printed(
        run_blender(blend, "-P", LENS_NODE, "--", "compare", report_path, tmp_path), "LENS "
    )
    assert check["sizes"] == {"undistort": [height, width], "redistort": [360, 640]}
    assert check["round_trip"]["rms"] < 0.1
    for kind in ("Undistort", "Distort"):
        assert check["node"][kind]["rms"] < 0.01, check["node"]


def test_exported_camera_lines_up_with_the_undistorted_plate(ground, tmp_path):
    target, _ = oriented(ground, "export")
    blend = tmp_path / "export.blend"
    run_blender(target, "-P", LENS_NODE, "--", "set", blend, -0.15, 0.03, 0.01, 12, -8)
    proc = shell("export", blend)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report_path = tmp_path / "export-export" / "export-export.json"
    report = json.loads(report_path.read_text())

    assert report["scene"]["objects"] == ["Surface"]
    assert report["scene"]["camera"]["resolution"] == report["overscan"]["size"]
    check = printed(run_blender(blend, "-P", EXPORT_CHECK, "--", report_path), "EXPORT ")
    assert set(check) == {"fbx", "abc", "usd"}
    for kind, row in check.items():
        assert row["worst"] < 0.1, (kind, row)
        assert row["meshes"] == 1, (kind, row)


def test_rolling_shutter_is_named_on_a_clip_read_row_by_row(shutter_clips, tmp_path):
    truth = json.loads((shutter_clips / "shake_rs" / "truth.json").read_text())
    report = track(
        shutter_clips / "shake_rs" / "f_0001.png",
        tmp_path,
        settings=[f"focal_length={truth['lens']}", "focal_samples=0"],
    )

    rolling = report["rolling_shutter"]
    assert "rolling_shutter" in report["flags"], rolling
    assert abs(rolling["readout_frames"] - truth["readout_frames"]) < 0.2, rolling
    assert report["verdict"] != "good"
    assert any("rolling shutter is what keeps" in r for r in report["reasons"])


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
