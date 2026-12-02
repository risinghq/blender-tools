import fcntl
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest

from blender_tools.core.lens import Lens
from blender_tools.core.runner import LINUX_BLENDER, run_local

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
    extension's code cannot stand in for the repository's."""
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
        # The tests install into this host's Blender, so one platform's
        # wheels are enough.
        [sys.executable, ROOT / "tools/build.py", "--out", repo, "--platform", "linux-x64"],
        check=True,
        capture_output=True,
        env={**os.environ, "BLENDER": blender_binary()},
    )
    return repo


FIXTURE_CACHE = (
    Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "blender-tools" / "fixtures"
)
FIXTURE_SOURCES = ("blender_tools/core/fixtures.py", "blender_tools/core/panorama.py")


@contextmanager
def _locked(path):
    """Hold an exclusive lock on path while the block runs, so one xdist
    worker builds what the others then read."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _rendered(kind):
    """The folder of the clips blender_tools.core.fixtures renders for kind.

    The render is a pure function of the fixture code and the Blender that
    runs it, so the clips live in FIXTURE_CACHE under their hash and render
    once per change to either, not once per test run. Tests only read them.
    """
    blender = Path(blender_binary()).resolve()
    digest = hashlib.sha256(f"{blender} {blender.stat().st_mtime_ns}".encode())
    for source in FIXTURE_SOURCES:
        digest.update((ROOT / source).read_bytes())
    folder = FIXTURE_CACHE / f"{kind}-{digest.hexdigest()[:16]}"
    with _locked(FIXTURE_CACHE / f"{kind}.lock"):
        if not folder.is_dir():
            for stale in FIXTURE_CACHE.glob(f"{kind}-*"):
                shutil.rmtree(stale)
            partial = FIXTURE_CACHE / f"{kind}.partial"
            code, tail = run_local(
                str(blender),
                module="blender_tools.core.fixtures",
                args=[partial, kind],
                show=lambda _: None,
            )
            assert code == 0, "".join(tail)
            partial.rename(folder)
    return folder


def _shared(tmp_path_factory, name, build):
    """build(folder)'s JSON result, run once per test run in a folder every
    xdist worker sees. Tests add copies beside what it wrote, never change
    it."""
    base = tmp_path_factory.getbasetemp()
    run = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
    folder = run / name
    result = folder / "built.json"
    with _locked(run / f"{name}.lock"):
        if not result.is_file():
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
            result.write_text(json.dumps(build(folder)))
    return folder, json.loads(result.read_text())


@pytest.fixture(scope="session")
def clips():
    """The synthetic clips."""
    return _rendered("solve")


@pytest.fixture(scope="session")
def planar_clips():
    """The clips of a screen seen from a moving camera: planar keeps it in
    view, planar_pan turns away from it and back."""
    return _rendered("planar")


@pytest.fixture(scope="session")
def planar_clip(planar_clips):
    return planar_clips / "planar"


@pytest.fixture(scope="session")
def shutter_clips():
    """The shaking clip read row by row by a rolling shutter."""
    return _rendered("shutter")


@pytest.fixture(scope="session")
def lit_clips():
    """The ground clip's camera path rendered with Cycles under a known sun
    and a known point light."""
    return _rendered("lit")


@pytest.fixture(scope="session")
def room_clip():
    """The ground clip's camera path rendered with Cycles under a known
    room's soft light."""
    return _rendered("room") / "room"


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
    truth = clips / "ground" / "truth.json"

    def build(out):
        track(clips / "ground" / "f_0001.png", out)
        facts = measure(out / "f_0001.blend", truth)
        facts["distance"] = json.loads(truth.read_text())["marker_distance"]
        return facts

    out, facts = _shared(tmp_path_factory, "ground", build)
    assert all(m["gap_px"] < 4 for m in facts["markers"]), facts["markers"]
    return out / "f_0001.blend", truth, facts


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
    out, report = _shared(
        tmp_path_factory, "motion", lambda out: track(clips / "motion" / "f_0001.png", out)
    )
    return report, out
