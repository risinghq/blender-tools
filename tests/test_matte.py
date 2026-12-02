import json
from pathlib import Path

import numpy as np
from conftest import FIXTURE_SIZE, REFUSED, done, oriented, shell, steps, true_box, true_pixels
from test_light import box_holdout, seen_on

# SAM 2.1 Tiny's masks follow the box's edges to a pixel or two; a box
# 75 px across loses about a twentieth of its area to a 1 px band.
MIN_IOU = 0.9


def _turn(a, b, c):
    """Positive when a, b, c turn counter-clockwise."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _hull(points):
    """The convex hull of points, counter-clockwise."""
    points = sorted(map(tuple, points))

    def half(run):
        out = []
        for p in run:
            while len(out) > 1 and _turn(out[-2], out[-1], p) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]

    return np.array(half(points) + half(points[::-1]))


def silhouette(truth, frame, corners):
    """The pixels, rows from the bottom, whose centres the true camera
    sees inside the box on frame."""
    width, height = FIXTURE_SIZE
    shown = np.array(true_pixels(truth, frame, corners))
    shown[:, 1] = height - shown[:, 1]
    hull = _hull(shown)
    xs, ys = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    inside = np.ones((height, width), bool)
    for a, b in zip(hull, np.roll(hull, -1, axis=0), strict=True):
        inside &= (b[0] - a[0]) * (ys - a[1]) - (b[1] - a[1]) * (xs - a[0]) >= 0
    return inside


def test_a_matte_follows_the_box_through_the_shot(ground, room_clip):
    """The room's matte box stands out from the grey ground by its shading
    alone. The lit clips' boxes wear the ground's own speckle, which hides
    them from a segmenter as it would from an eye."""
    truth = json.loads((room_clip / "truth.json").read_text())
    index = truth["room"]["box"]
    name = f"Box {index}"
    blend, _ = oriented(ground, "matte")
    out = steps(
        blend,
        box_holdout(truth, index),
        ["footage", str(room_clip / "f_0001.png")],
        ["save", "matte-plate.blend"],
    )
    assert all("result" in o for o in out), out
    target = blend.with_name("matte-plate.blend")
    report = done("matte", target, "--holdout", name)
    first, last = report["frames"]
    assert (first, last) == (1, len(truth["frames"]))

    _, _, corners = true_box(truth, index)
    seen = seen_on(truth, corners)
    assert not set(report["lost"]) & set(seen), report["lost"]
    far = max(seen, key=lambda f: abs(f - report["seed"]))
    checked = sorted({report["seed"], seen[0], seen[-1], far} & set(seen))
    folder = Path(target.parent, report["folder"].removeprefix("//"))
    [masks, wiring] = steps(
        target,
        ["masks", [str(folder / f"{f:04}.png") for f in checked]],
        ["holdout_matte", name],
    )
    for frame, path in zip(checked, masks["result"], strict=True):
        mask = np.load(path) > 0.5
        true = silhouette(truth, frame, corners)
        iou = (mask & true).sum() / (mask | true).sum()
        assert iou > MIN_IOU, (frame, iou)

    shown = wiring["result"]
    assert not shown["catcher"]
    assert shown["source"] == "SEQUENCE"
    files = {int(f): Path(p) for f, p in shown["files"].items()}
    assert all(p == folder / f"{f:04}.png" for f, p in files.items()), files


def test_matte_refuses_a_holdout_that_does_not_exist(ground):
    blend, _ = oriented(ground, "matte-missing")
    proc = shell("matte", blend, "--holdout", "Box 9")
    assert proc.returncode == REFUSED, proc.stdout + proc.stderr
    assert "no holdout named Box 9" in proc.stdout + proc.stderr
