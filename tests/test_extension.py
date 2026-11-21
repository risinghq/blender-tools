import os
import subprocess
import tomllib

from conftest import ROOT, blender_binary, printed, run_blender


def test_built_extension_installs_and_tracks_the_open_clip(clips, tmp_path):
    blender = blender_binary()
    subprocess.run(
        ["sh", str(ROOT / "tools/build-extension.sh")],
        check=True,
        capture_output=True,
        env={**os.environ, "BLENDER": blender},
    )
    manifest = ROOT / "extensions/track_solve/blender_manifest.toml"
    version = tomllib.loads(manifest.read_text())["version"]
    user = tmp_path / "user"
    user.mkdir()
    output = run_blender(
        "--factory-startup",
        "-P",
        ROOT / "tests/blender/run_extension.py",
        "--",
        ROOT / f"dist/track_solve-{version}.zip",
        clips / "motion" / "f_0001.png",
        env={**os.environ, "BLENDER_USER_RESOURCES": str(user)},
    )

    results = printed(output, "EXTRESULT ")
    assert results.pop("set_surface_with_2") is False
    assert results == dict.fromkeys(results, ["FINISHED"])
    report = printed(output, "EXTREPORT ")
    assert report["frames"]["solved"] == report["frames"]["total"] == 60
    assert report["verdict"] == "good", report["reasons"]
    steps = printed(output, "EXTSTEPS ")
    assert steps["surface"]["units"] == steps["drop"]["units"] == "metres"
    assert steps["drop"]["count"] == len(steps["drop"]["cubes"]) == 3
