import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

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
def planar_clip(tmp_path_factory):
    """The clip of a screen seen from a moving camera, rendered once per
    test run."""
    return _render(tmp_path_factory.mktemp("planar"), "planar") / "planar"


@pytest.fixture(scope="session")
def shutter_clips(tmp_path_factory):
    """The shaking clips, one with a global and one with a rolling shutter,
    rendered once per test run."""
    return _render(tmp_path_factory.mktemp("shutter"), "shutter")
