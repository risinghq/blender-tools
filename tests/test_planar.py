import json
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest
from conftest import BLENDER_TIMEOUT, ROOT, blender_binary, track

REFUSED = 2
REFERENCE = 30
SCREEN_ASPECT = 2.4 / 1.5


def planar(*args):
    return subprocess.run(
        [sys.executable, str(ROOT / "bin" / "planar"), *map(str, args)],
        capture_output=True,
        text=True,
        timeout=BLENDER_TIMEOUT,
        env={**os.environ, "BLENDER": blender_binary()},
    )


def corners(truth, frame=REFERENCE):
    return [f"{x},{y}" for x, y in truth["screen"]["pixels"][str(frame)]]


@pytest.fixture(scope="module")
def solved(planar_clip, tmp_path_factory):
    """The screen clip, solved, and its truth."""
    out = tmp_path_factory.mktemp("solved")
    track(planar_clip / "f_0001.png", out)
    return out / "f_0001.blend", json.loads((planar_clip / "truth.json").read_text())


def test_planar_track_follows_the_screen_and_places_it_in_3d(solved):
    blend, truth = solved
    proc = planar(blend, "--frame", REFERENCE, "--corners", *corners(truth))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(blend.with_name("f_0001-planar.json").read_text())

    assert report["frames"]["failed"] == []
    tracked = np.array([report["corners"][f] for f in truth["screen"]["pixels"]])
    true = np.array(list(truth["screen"]["pixels"].values()))
    rms = float(np.sqrt(np.mean(np.sum((tracked - true) ** 2, axis=-1))))
    assert rms <= 1.0, f"the tracked corners are {rms:.3f} px RMS from the truth"
    assert report["drift_px"]["worst"] < 1.0, report["drift_px"]

    plane = report["plane_3d"]
    width, height = plane["size"]
    assert plane["placed"], plane
    assert width / height == pytest.approx(SCREEN_ASPECT, rel=0.02)
    assert plane["reprojection_px"]["rms"] < 0.5
    for kind in ("contact_sheet", "video"):
        path = report[kind]["path"] if kind == "contact_sheet" else report[kind]
        assert os.path.getsize(path) > 0, kind


@pytest.mark.parametrize(
    ("source", "frame", "given", "message"),
    [
        pytest.param(
            "blend",
            REFERENCE,
            ["0,0", "100,0", "0,100", "100,100"],
            "do not make a convex quad",
            id="crossed corners on a .blend",
        ),
        pytest.param(
            "moved", REFERENCE, None, "footage is not at", id=".blend moved from its clip"
        ),
        pytest.param("clip", 500, None, "outside the clip", id="frame past the clip"),
    ],
)
def test_refused_planar_run_changes_nothing(
    solved, planar_clip, tmp_path, source, frame, given, message
):
    blend, truth = solved
    args = ["--frame", frame, "--corners", *(given or corners(truth))]
    if source != "clip":
        target = blend.with_name("refused.blend")
        if source == "moved":
            target = tmp_path / "away" / "from" / "refused.blend"
            target.parent.mkdir(parents=True)
        shutil.copy(blend, target)
        before = target.read_bytes()
        proc = planar(target, *args)
        assert target.read_bytes() == before
        assert not list(target.parent.glob("refused-*"))
    else:
        out = tmp_path / "out"
        proc = planar(planar_clip / "f_0001.png", *args, "--out", out)
        assert not out.exists()
    assert proc.returncode == REFUSED, proc.stdout + proc.stderr
    assert message in proc.stdout
