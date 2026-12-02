import json
import os
import subprocess
import sys

import pytest
from conftest import ROOT, blender_binary, printed, run_blender


def test_extension_installs_from_the_built_repository_and_tracks_the_open_clip(
    clips, repository, tmp_path
):
    env = {**os.environ, "BLENDER": blender_binary()}
    repo, user = repository, tmp_path / "user"
    version = json.loads((repo / "index.json").read_text())["data"][0]["version"]
    install = [sys.executable, str(ROOT / "bin/install"), "--repo", str(repo), "--user", str(user)]
    first = subprocess.run(install, capture_output=True, text=True, env=env)
    again = subprocess.run(install, capture_output=True, text=True, env=env)
    assert first.returncode == again.returncode == 0, first.stderr + again.stderr
    addons = (
        "track_solve",
        "set_from_footage",
        "light_match",
        "drop",
        "planar_insert",
        "smoke",
        "sand",
        "liquid",
        "drape",
    )
    for addon in addons:
        assert f"installed blender_tools.{addon} {version}" in first.stdout
        assert f"blender_tools.{addon} {version} is up to date" in again.stdout

    output = run_blender(
        "-P",
        ROOT / "tests/blender/run_extension.py",
        "--",
        clips / "motion" / "f_0001.png",
        tmp_path / "panel.blend",
        env={**env, "BLENDER_USER_RESOURCES": str(user)},
        factory=False,
    )

    results = printed(output, "EXTRESULT ")
    assert results.pop("set_surface_with_2") is False
    assert results.pop("densify_ready") is True
    assert results.pop("clicked_frame") == 1
    assert results.pop("rectangle") == [["1"], [1.0, 0.5]]
    depth = results.pop("room_floor_depth")
    outlined = results.pop("outlined_selected")
    assert results.pop("light_after_clear") is None
    assert "Click a shadow pair first" in results.pop("bake_in_shadows_mode")
    assert results.pop("light_after_bake") is None
    # Set Scale, in set_from_footage, rebuilds the light light_match made.
    assert results.pop("light_rebuilt") < 1e-5
    assert results.pop("preset_albedo") == pytest.approx(0.18)
    assert not list(tmp_path.glob("*environment*"))
    assert results == dict.fromkeys(results, ["FINISHED"])
    report = printed(output, "EXTREPORT ")
    assert report["frames"]["solved"] == report["frames"]["total"] == 60
    assert report["verdict"] == "good", report["reasons"]
    steps = printed(output, "EXTSTEPS ")
    assert steps["surface"]["units"] == steps["drop"]["units"] == "metres"
    # The Dice preset sets the size; the count set after it wins.
    assert steps["drop"]["count"] == len(steps["drop"]["cubes"]) == 3
    assert steps["drop"]["size"] == pytest.approx(0.016)
    # warp and newton load from the wheels the Sand archive carries.
    sand = steps["sand"]
    assert sand["voxel"] == 0.04 and sand["below_surface"] == 0, sand
    proxies = [p["object"] for p in steps["proxies"]["planes"]]
    proxies.append(steps["proxies"]["room_floor"]["object"])
    dropped = [c["name"] for c in steps["drop"]["cubes"]]
    assert sorted(sand["colliders"]) == sorted([*dropped, *proxies, "Holdout 1"]), sand
    kept, wall = steps["proxies"]["planes"]
    assert kept["facing"] == wall["facing"] == "wall", steps["proxies"]["planes"]
    assert sorted(wall["tracks"]) == outlined and len(outlined) >= 6, (wall, outlined)
    room = steps["proxies"]["room_floor"]
    assert room["from"] == "clicks" and room["depth"] > 0, room
    assert depth == pytest.approx(room["depth"], rel=1e-5), (depth, room)
    assert [h["name"] for h in steps["holdouts"]] == ["Holdout 1"]
    assert [p["on"] for p in steps["light"]["pairs"]] == ["holdout Holdout 1"]
    assert steps["light"]["fitted"]["kind"] == "sun"
    planar = steps["planar"]["Planar"]
    assert planar["plane_3d"]["placed"], planar["plane_3d"]
    assert planar["plane_3d"]["units"] == "metres"
