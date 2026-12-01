import os
import subprocess
import sys
import zipfile

from conftest import ROOT, blender_binary, printed, run_blender


def test_demos_unzip_to_a_blend_ready_for_their_extension(clips, tmp_path):
    cached = tmp_path / "clips"
    cached.mkdir()
    (cached / "solve").symlink_to(clips)
    out = tmp_path / "demos"
    built = subprocess.run(
        [sys.executable, str(ROOT / "tools/demos.py"), "track_solve", "drop"]
        + ["--out", str(out), "--clips", str(cached)],
        capture_output=True,
        text=True,
        env={**os.environ, "BLENDER": blender_binary()},
    )
    assert built.returncode == 0, built.stdout + built.stderr

    shown = {}
    for addon in ("track_solve", "drop"):
        with zipfile.ZipFile(out / f"{addon}.zip") as demo:
            demo.extractall(tmp_path / "unzipped")
        blend = tmp_path / "unzipped" / addon / f"{addon}.blend"
        checked = run_blender(blend, "-P", ROOT / "tests/blender/demo_check.py")
        shown[addon] = printed(checked, "DEMO ")

    for demo in shown.values():
        assert demo["clip"] == "//footage/f_0001.png" and demo["loads"], demo
    assert shown["track_solve"]["tracks"] == 0 and not shown["track_solve"]["solved"]
    drop = shown["drop"]
    assert drop["solved"] and drop["units"] == "metres", drop
    assert drop["drop_refusal"] is None, drop
