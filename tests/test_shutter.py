import math

import numpy as np
import pytest

from blender_tools.core.lens import Lens
from blender_tools.tracksolve.shutter import rolling_shutter

SIZE = (640, 360)
LENS = Lens("POLYNOMIAL", 560.0, (320.0, 180.0), SIZE, {})
FRAMES = 40
FPS = 30
NOISE_PX = 0.1


def _pose(t):
    """A handheld camera at frame t: walking sideways, shaking in pan and
    tilt, looking down -Z."""
    pan = 0.04 * math.sin(0.25 * t) + 0.015 * math.sin(0.5 * t + 1)
    tilt = 0.03 * math.sin(0.35 * t + 0.4)
    cp, sp, ct, st = math.cos(pan), math.sin(pan), math.cos(tilt), math.sin(tilt)
    yaw = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    pitch = np.array([[1, 0, 0], [0, ct, -st], [0, st, ct]])
    matrix = np.eye(4)
    matrix[:3, :3] = yaw @ pitch
    matrix[:3, 3] = (0.05 * t, 0.0, 0.0)
    return matrix


def _observe(points, frame, readout, rng):
    """Where a sensor that reads its rows top to bottom over readout
    frames sees points on frame, with tracking noise."""
    seen, _ = LENS.project(_pose(frame), points)
    for _ in range(3):
        row = (SIZE[1] - seen[:, 1]) / SIZE[1] - 0.5
        seen = np.array(
            [
                LENS.project(_pose(frame + readout * r), p[None])[0][0]
                for r, p in zip(row, points, strict=True)
            ]
        )
    return seen + rng.normal(0, NOISE_PX, seen.shape)


@pytest.mark.parametrize(
    "readout",
    [pytest.param(0.0, id="global shutter"), pytest.param(0.6, id="rolling shutter")],
)
def test_rolling_shutter_finds_the_readout_the_rows_were_read_over(readout):
    rng = np.random.default_rng(11)
    points = np.c_[rng.uniform(-8, 10, 150), rng.uniform(-5, 5, 150), rng.uniform(-25, -6, 150)]
    tracks = [({}, point) for point in points]
    for frame in range(FRAMES):
        seen = _observe(points, frame, readout, rng)
        for (markers, _), pixel in zip(tracks, seen, strict=True):
            if 0 <= pixel[0] < SIZE[0] and 0 <= pixel[1] < SIZE[1]:
                markers[frame] = tuple(pixel)
    cameras = {frame: _pose(frame) for frame in range(FRAMES)}

    found = rolling_shutter(LENS, cameras, [(p, m) for m, p in tracks], FPS)

    assert abs(found["readout_frames"] - readout) < 0.05, found["readout_frames"]
