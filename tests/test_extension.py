import os
import subprocess

from conftest import ROOT, blender_binary, printed, run_blender


def test_built_extension_installs_and_tracks_the_open_clip(clips, tmp_path):
    blender = blender_binary()
    subprocess.run(
        ["sh", str(ROOT / "tools/build-extension.sh")],
        check=True,
        capture_output=True,
        env={**os.environ, "BLENDER": blender},
    )
    user = tmp_path / "user"
    user.mkdir()
    output = run_blender(
        "--factory-startup",
        "-P",
        ROOT / "tests/blender/run_extension.py",
        "--",
        ROOT / "dist/track_solve-1.0.0.zip",
        clips / "motion" / "f_0001.png",
        env={**os.environ, "BLENDER_USER_RESOURCES": str(user)},
    )

    assert "EXTRESULT ['FINISHED']" in output
    report = printed(output, "EXTREPORT ")
    assert report["frames"]["solved"] == report["frames"]["total"] == 60
    assert report["verdict"] == "good", report["reasons"]
