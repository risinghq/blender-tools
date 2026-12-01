import json
import os
import shutil
import struct
import subprocess
import sys

import numpy as np
import pytest
from conftest import BLENDER_TIMEOUT, ROOT, blender_binary, printed, run_blender, track

from blender_tools.core.lens import Lens
from blender_tools.tracksolve import quad3d
from blender_tools.tracksolve.quad import carry, inside

REFUSED = 2
REFERENCE = 30
SCREEN_ASPECT = 2.4 / 1.5
MAGENTA = (255, 0, 255)
OUT_OF_VIEW_RMS_PX = 2.0
OUTLINE_PX = 2.0
EDGE_ROWS = 3
CUT_FRAME = 26
PHONE = Lens("POLYNOMIAL", 1120.0, (960.0, 540.0), (1920, 1080))
MONITOR = np.array(
    [[-1.29, 0.11, -1.5], [-0.66, 0.05, -1.62], [-0.64, -0.72, -1.62], [-1.28, -0.75, -1.5]]
)
TILT_DEG = 4.0
OFFSET = 0.04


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


def write_tga(path, rgb, size=(64, 40)):
    """A solid rgb image, an uncompressed TGA."""
    width, height = size
    header = struct.pack("<3B2HB4H2B", 0, 0, 2, 0, 0, 0, 0, 0, width, height, 24, 0)
    path.write_bytes(header + bytes(rgb[::-1]) * (width * height))


def in_view(quad, size):
    return bool(((quad >= 0) & (quad <= size)).all())


def outline_distance(points, quad):
    """How far each of points (N x 2) is from the outline of quad."""
    start, end = quad, np.roll(quad, -1, axis=0)
    edge = end - start
    along = np.einsum("nkd,kd->nk", points[:, None] - start, edge) / np.sum(edge**2, axis=1)
    nearest = start + np.clip(along, 0, 1)[..., None] * edge
    return np.linalg.norm(points[:, None] - nearest, axis=2).min(axis=1)


@pytest.fixture(scope="module")
def panned(planar_clips, tmp_path_factory):
    """The clip that turns away from the screen and back, with the camera
    solve of its truth's cameras, its truth and its width in pixels."""
    clip = planar_clips / "planar_pan"
    blend = tmp_path_factory.mktemp("panned") / "f_0001.blend"
    run_blender("-P", ROOT / "tests/blender/truth_solve.py", "--", clip, blend)
    width = struct.unpack(">I", (clip / "f_0001.png").read_bytes()[16:20])[0]
    return blend, json.loads((clip / "truth.json").read_text()), width


def test_solved_camera_keeps_the_insert_on_the_screen_while_it_is_out_of_view(panned, tmp_path):
    blend, truth, _ = panned
    insert = tmp_path / "magenta.tga"
    write_tga(insert, MAGENTA)
    proc = planar(blend, "--frame", 1, "--corners", *corners(truth, 1), "--image", insert)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(blend.with_name("f_0001-planar.json").read_text())

    frames = report["frames"]
    assert report["verdict"] in ("good", "usable"), report["reasons"]
    assert frames["failed"] == []
    assert frames["solved"] > 0
    assert frames["tracked"] + frames["solved"] == frames["total"]
    assert report["plane_3d"]["reprojection_px"]["corner_rms"] <= 1.0

    size = np.array(report["clip"]["size"])
    true = {int(f): np.array(c) for f, c in truth["screen"]["pixels"].items()}
    away = [f for f, c in true.items() if not in_view(c, size)]
    assert all(frames["by_frame"][str(f)] == "solved" for f in away)
    errors = np.concatenate(
        [np.linalg.norm(np.array(report["corners"][str(f)]) - true[f], axis=1) for f in away]
    )
    rms = float(np.sqrt(np.mean(errors**2)))
    assert rms <= OUT_OF_VIEW_RMS_PX, f"corners out of view are {rms:.3f} px RMS from the truth"

    width, height = size
    ys, xs = np.mgrid[0:height, 0:width] + 0.5
    pixels = np.c_[xs.ravel(), ys.ravel()]
    screen = {f: inside(pixels, true[f]).reshape(height, width) for f in away}
    partly = [f for f in away if screen[f].any()]
    wholly = [f for f in away if f not in partly]
    shown = [*partly, wholly[len(wholly) // 2]]
    files = printed(
        run_blender(
            blend,
            "-P",
            ROOT / "tests/blender/render_inserts.py",
            "--",
            tmp_path / "renders",
            *shown,
        ),
        "INSERTS ",
    )
    for frame, path in zip(shown, files, strict=True):
        rgb = np.load(path)
        drawn = (rgb[..., 0] > 0.5) & (rgb[..., 1] < 0.25) & (rgb[..., 2] > 0.5)
        expected = screen[frame]
        if not expected.any():
            assert not drawn.any(), f"frame {frame}: the insert shows while the screen is away"
            continue
        wrong = outline_distance(pixels[(drawn ^ expected).ravel()], true[frame])
        assert wrong.size == 0 or wrong.max() <= OUTLINE_PX, (
            f"frame {frame}: the insert misses the screen by {wrong.max():.2f} px"
        )
        edge = int(np.flatnonzero(expected.any(axis=0)).max())
        assert edge == width - 1, f"frame {frame}: the screen does not reach the frame's edge"
        rows = abs(int(drawn[:, edge].sum()) - int(expected[:, edge].sum()))
        assert rows <= EDGE_ROWS, f"frame {frame}: the frame's edge cuts {rows} rows off the insert"


def test_plane_far_from_a_short_track_fills_no_frame(panned):
    blend, truth, width = panned
    short = blend.with_name("short.blend")
    shutil.copy(blend, short)
    cut = np.array(truth["screen"]["pixels"][str(CUT_FRAME)])
    cut[:, 0] = np.minimum(cut[:, 0], width)
    given = [f"{x},{y}" for x, y in cut]
    proc = planar(short, "--frame", CUT_FRAME, "--corners", *given)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(short.with_name("short-planar.json").read_text())

    plane = report["plane_3d"]["reprojection_px"]
    assert report["frames"]["solved"] == 0, plane
    assert report["verdict"] == "failed", report["reasons"]
    assert plane["disagree"] == sorted(int(f) for f in plane["per_frame"]), plane


def turn(axis, degrees):
    x, y, z = np.asarray(axis, float) / np.linalg.norm(axis)
    angle = np.radians(degrees)
    cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + np.sin(angle) * cross + (1 - np.cos(angle)) * cross @ cross


def phone(frame, frames=45):
    """A camera that rises, falls and drifts right over frames, as a hand
    holds a phone."""
    t = frame / (frames - 1)
    matrix = np.eye(4)
    matrix[:3, :3] = turn((1, 0, 0), 3 * np.sin(2 * np.pi * t)) @ turn((0, 1, 0), -2 * t)
    matrix[:3, 3] = [0.3 * t, 0.25 * np.sin(np.pi * t), 0.1 * t]
    return matrix


def quad_on(corners):
    corners = np.asarray(corners, float)
    normal = np.cross(corners[1] - corners[0], corners[3] - corners[0])
    return quad3d.Quad3D.from_corners(corners, normal)


def test_refined_plane_matches_tracked_corners_within_one_pixel():
    monitor = quad_on(MONITOR)
    cameras = {f: phone(f) for f in range(45)}
    seen = {f: carry(monitor.homography(m, PHONE), quad3d.UNIT) for f, m in cameras.items()}
    centre = MONITOR.mean(axis=0)
    tilted = (MONITOR - centre) @ turn(monitor.axes[0], TILT_DEG).T + centre
    start = quad_on(tilted + OFFSET * monitor.normal)

    refined, used = quad3d.refine(start, cameras, seen, PHONE, noise=1.5)

    assert used == sorted(cameras)
    errors = np.concatenate(
        [
            np.linalg.norm(carry(refined.homography(m, PHONE), quad3d.UNIT) - seen[f], axis=1)
            for f, m in cameras.items()
        ]
    )
    rms = float(np.sqrt(np.mean(errors**2)))
    assert rms <= 1.0, f"the refined plane's corners are {rms:.3f} px RMS from the tracked ones"
