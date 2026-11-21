import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from blender_tools.lens import Lens
from blender_tools.runner import LINUX_BLENDER, run_local

ROOT = Path(__file__).resolve().parents[1]
BLENDER_TIMEOUT = 900


def blender_binary():
    path = os.environ.get("BLENDER") or str(LINUX_BLENDER)
    if not Path(path).is_file():
        pytest.skip(f"no Blender at {path}: run tools/install-blender.sh or set BLENDER")
    return path


def run_blender(*args, env=None, factory=True):
    """Run Blender in the background and return its output. With factory,
    it starts without the user's preferences and extensions, so an installed
    blender_tools wheel cannot stand in for the repository's."""
    startup = ["--factory-startup"] if factory else []
    cmd = [blender_binary(), "-b", *startup, "--python-exit-code", "1", *map(str, args)]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, errors="replace", timeout=BLENDER_TIMEOUT, env=env
    )
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-4000:]
    return proc.stdout


def printed(output, prefix):
    """The JSON a Blender script printed after prefix."""
    line = next(line for line in output.splitlines() if line.startswith(prefix))
    return json.loads(line[len(prefix) :])


def track(clip, out, name=None, settings=()):
    """Run bin/track on clip with the options settings, KEY=VALUE each, and
    return its report, which bin/track names after the clip, or name for a
    plate."""
    options = [arg for setting in settings for arg in ("--set", setting)]
    proc = subprocess.run(
        [sys.executable, str(ROOT / "bin" / "track"), str(clip), "--out", str(out), *options],
        capture_output=True,
        text=True,
        timeout=BLENDER_TIMEOUT,
        env={**os.environ, "BLENDER": blender_binary()},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads((out / f"{name or clip.stem}.json").read_text())


@pytest.fixture(scope="session", autouse=True)
def blender_user(tmp_path_factory):
    """The Blender user folder of every Blender a test starts, its own, so
    no test reads or changes the user's preferences and extensions."""
    folder = tmp_path_factory.mktemp("blender-user")
    os.environ["BLENDER_USER_RESOURCES"] = str(folder)
    return folder


@pytest.fixture(scope="session")
def repository(tmp_path_factory):
    """The extension repository tools/build.py builds, once per test run."""
    repo = tmp_path_factory.mktemp("build") / "repository"
    subprocess.run(
        [sys.executable, str(ROOT / "tools/build.py"), "--out", str(repo)],
        check=True,
        capture_output=True,
        env={**os.environ, "BLENDER": blender_binary()},
    )
    return repo


def _render(out, kind):
    code, tail = run_local(
        blender_binary(), module="blender_tools.fixtures", args=[out, kind], show=lambda _: None
    )
    assert code == 0, "".join(tail)
    return out


@pytest.fixture(scope="session")
def clips(tmp_path_factory):
    """The synthetic clips, rendered once per test run."""
    return _render(tmp_path_factory.mktemp("clips"), "solve")


@pytest.fixture(scope="session")
def planar_clips(tmp_path_factory):
    """The clips of a screen seen from a moving camera: planar keeps it in
    view, planar_pan turns away from it and back. Rendered once per test
    run."""
    return _render(tmp_path_factory.mktemp("planar"), "planar")


@pytest.fixture(scope="session")
def planar_clip(planar_clips):
    return planar_clips / "planar"


@pytest.fixture(scope="session")
def shutter_clips(tmp_path_factory):
    """The shaking clips, one with a global and one with a rolling shutter,
    rendered once per test run."""
    return _render(tmp_path_factory.mktemp("shutter"), "shutter")


@pytest.fixture(scope="session")
def lit_clips(tmp_path_factory):
    """The ground clip's camera path rendered with Cycles under a known sun
    and a known point light, once per test run."""
    return _render(tmp_path_factory.mktemp("lit"), "lit")


@pytest.fixture(scope="session")
def room_clip(tmp_path_factory):
    """The ground clip's camera path rendered with Cycles under a known
    room's soft light, once per test run."""
    return _render(tmp_path_factory.mktemp("room"), "room") / "room"


REFUSED = 2


def shell(name, *args):
    """Run bin/NAME with args and return the finished process."""
    return subprocess.run(
        [sys.executable, str(ROOT / "bin" / name), *map(str, args)],
        capture_output=True,
        text=True,
        timeout=BLENDER_TIMEOUT,
        env={**os.environ, "BLENDER": blender_binary()},
    )


def done(name, *args):
    proc = shell(name, *args)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    blend = args[0]
    return json.loads(blend.with_name(f"{blend.stem}-{name}.json").read_text())


FIXTURE_SIZE = (640, 360)


def true_box(truth, index):
    """The fixture's box: its centre, its side, and its 8 corners, bottom
    first, counter-clockwise from above."""
    box = truth["boxes"][index]
    (x, y), size = box["centre"], box["size"]
    turn = math.radians(box["turn_deg"])
    c, s = math.cos(turn), math.sin(turn)
    half = size / 2
    square = [(-half, -half), (half, -half), (half, half), (-half, half)]
    flat = [(x + c * u - s * v, y + s * u + c * v) for u, v in square]
    corners = np.array([(px, py, z) for z in (0.0, size) for px, py in flat])
    return np.array([x, y, half]), size, corners


def true_pixels(truth, frame, points):
    """points as the true camera sees them on frame, from the top left."""
    width, height = FIXTURE_SIZE
    focal = truth["lens"] / truth["sensor"] * width
    lens = Lens("POLYNOMIAL", focal, (width / 2, height / 2), FIXTURE_SIZE)
    pixels, depth = lens.project(np.array(truth["frames"][str(frame)]), np.asarray(points))
    assert (depth > 0).all()
    return [[float(x), height - float(y)] for x, y in pixels]


def measure(blend, truth):
    output = run_blender(blend, "-P", ROOT / "tests/blender/measure_ground.py", "--", truth)
    return printed(output, "GROUND ")


def steps(blend, *calls):
    output = run_blender(blend, "-P", ROOT / "tests/blender/steps.py", "--", json.dumps(calls))
    return printed(output, "STEPS ")


@pytest.fixture(scope="session")
def ground(clips, tmp_path_factory):
    """The solved ground clip and what the truth says about its tracks."""
    out = tmp_path_factory.mktemp("ground")
    track(clips / "ground" / "f_0001.png", out)
    truth = clips / "ground" / "truth.json"
    blend = out / "f_0001.blend"
    facts = measure(blend, truth)
    assert all(m["gap_px"] < 4 for m in facts["markers"]), facts["markers"]
    facts["distance"] = json.loads(truth.read_text())["marker_distance"]
    return blend, truth, facts


def copy(blend, name):
    """A copy beside blend, so the clip's relative path still resolves."""
    target = blend.with_name(f"{name}.blend")
    shutil.copy(blend, target)
    return target


def oriented(ground, name):
    blend, _, facts = ground
    target = copy(blend, name)
    found = done("surface", target, "--find")
    a, b = (m["track"] for m in facts["markers"])
    done("scale", target, a, b, facts["distance"])
    return target, found


@pytest.fixture(scope="session")
def motion(clips, tmp_path_factory):
    """The motion clip's report and the folder bin/track wrote it to."""
    out = tmp_path_factory.mktemp("motion")
    return track(clips / "motion" / "f_0001.png", out), out
