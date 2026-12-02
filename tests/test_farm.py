"""bin/render --hosts against a fake cap: each host is a home folder on this
machine, and the host "flaky" takes the upload but fails every Blender run."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import BLENDER_TIMEOUT, ROOT, blender_binary, done, oriented, true_pixels

from blender_tools.core import farm

FAKE_CAP = """#!/usr/bin/env python3
import os, subprocess, sys
from pathlib import Path

host, script = sys.argv[2], sys.argv[-1]
home = Path(os.environ["FAKE_HOMES"]) / host
blender = home / ".cache/cap/blender"
if not blender.exists():
    blender.parent.mkdir(parents=True)
    blender.symlink_to(os.environ["FAKE_BLENDER_DIR"])
if host == "flaky" and "--python-exit-code" in script:
    print("flaky: Blender crashed")
    sys.exit(1)
sys.exit(subprocess.run(["sh", "-c", script], env={**os.environ, "HOME": str(home)}).returncode)
"""


@pytest.mark.parametrize(
    ("first", "last", "hosts", "size", "batches"),
    [
        pytest.param(1, 116, 4, None, 15, id="four batches a host, the last one short"),
        pytest.param(1, 4, 2, None, 4, id="a frame a batch when frames are few"),
        pytest.param(10, 19, 1, 3, 4, id="a set size"),
    ],
)
def test_split_covers_every_frame_once(first, last, hosts, size, batches):
    split = farm.split(first, last, hosts, size)
    assert len(split) == batches, split
    assert [f for a, b in split for f in range(a, b + 1)] == list(range(first, last + 1))


def _fleet(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cap = bin_dir / "cap"
    cap.write_text(FAKE_CAP)
    cap.chmod(0o755)
    blender = blender_binary()
    return {
        **os.environ,
        "BLENDER": blender,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_HOMES": str(tmp_path / "homes"),
        "FAKE_BLENDER_DIR": str(Path(blender).resolve().parents[1]),
    }


def _render(env, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "bin/render"), *map(str, args)],
        capture_output=True,
        text=True,
        timeout=BLENDER_TIMEOUT,
        env=env,
    )


def _pixels(png):
    """The PNG's image data chunks: the pixels as the encoder wrote them,
    without the metadata that names the render's time."""
    data, at, idat = png.read_bytes(), 8, b""
    while at < len(data):
        size = int.from_bytes(data[at : at + 4], "big")
        if data[at + 4 : at + 8] == b"IDAT":
            idat += data[at + 8 : at + 8 + size]
        at += 12 + size
    return idat


def test_a_render_over_hosts_matches_one_here_and_survives_a_failing_host(ground, tmp_path):
    blend, _ = oriented(ground, "farm")
    done("drop", blend, "--count", 4, "--size", 0.2, "--seed", 1)
    common = ("--frames", 1, 4, "--samples", 2, "--percentage", 25)
    here = done("render", blend, *common, "--out", blend.parent)
    env = _fleet(tmp_path)

    fleet = ("--hosts", "a,flaky", "--batch", 1)
    out = _render(env, blend, *common, *fleet, "--out", tmp_path / "farm")
    assert out.returncode == 0, out.stdout + out.stderr
    report = json.loads((tmp_path / "farm/farm-render.json").read_text())
    assert sorted(report["hosts"]["a"]["batches"]) == [[1, 1], [2, 2], [3, 3], [4, 4]]
    assert report["hosts"]["a"]["failed"] is None
    assert report["hosts"]["flaky"]["batches"] == []
    assert "Blender exited with 1" in report["hosts"]["flaky"]["failed"]
    for key in ("frames", "samples", "resolution", "grain", "shutter"):
        assert report[key] == here[key], key
    assert report["passes"]["count"] == report["comp"]["count"] == 4
    local = sorted(blend.with_name("farm-comp").glob("*.png"))
    farmed = sorted((tmp_path / "farm/farm-comp").glob("*.png"))
    assert [p.name for p in farmed] == [p.name for p in local]
    for a, b in zip(local, farmed, strict=True):
        assert _pixels(a) == _pixels(b), b.name
    assert not list((tmp_path / "homes/a/.cache/blender-tools/runs").iterdir())

    out = _render(env, blend, *common, "--hosts", "flaky", "--out", tmp_path / "none")
    assert out.returncode == 1, out.stdout + out.stderr
    assert "every host stopped with frame 1, frame 2, frame 3, frame 4 left" in out.stderr


@pytest.mark.parametrize(
    ("step", "args", "frame"),
    [
        pytest.param("sand", (), 20, id="sand reads its PLY cache through Format String"),
        pytest.param("liquid", ("--seconds", 0.5), 6, id="liquid with particles in the .blend"),
        pytest.param("drape", (), 12, id="drape with its bake packed in the .blend"),
    ],
)
def test_a_simulation_renders_on_a_host_from_the_cache_it_was_sent(
    ground, tmp_path, step, args, frame
):
    blend, _ = oriented(ground, step)
    click = true_pixels(json.loads(ground[1].read_text()), 1, [[-0.1, 2.0, 0.0]])[0]
    at = ",".join(f"{v:.3f}" for v in click)
    done(step, blend, "--at", 1, at, "--preset", "draft", *args)
    common = ("--frames", frame, frame, "--samples", 2, "--percentage", 25)
    done("render", blend, *common, "--out", blend.parent)

    out = _render(_fleet(tmp_path), blend, *common, "--hosts", "a", "--out", tmp_path / "farm")
    assert out.returncode == 0, out.stdout + out.stderr
    name = f"{frame:04}.png"
    here = blend.with_name(f"{step}-comp") / name
    assert _pixels(tmp_path / f"farm/{step}-comp" / name) == _pixels(here)
