import hashlib
import json
import math

import numpy as np
import pytest
from conftest import (
    FIXTURE_SIZE,
    REFUSED,
    copy,
    done,
    oriented,
    shell,
    steps,
    true_box,
    true_pixels,
)

BOXES = (0, 1, 2)
MARGIN_PX = 20
INSET = 0.2
CARD_INSET = 0.25
SUN_DEG = 2.0
POINT_SHARE = 0.05
COLOUR_SHARE = 0.03
SOFT_SHARE = 0.1
# W/m2: a card of albedo 0.8 under it renders about 0.08, a part of the
# room's reference light.
LAMP_STRENGTH = 0.3


def in_frame(pixels):
    width, height = FIXTURE_SIZE
    return all(
        MARGIN_PX <= x <= width - MARGIN_PX and MARGIN_PX <= y <= height - MARGIN_PX
        for x, y in pixels
    )


def seen_on(truth, points):
    """The frames whose true camera sees every point well inside the frame."""
    frames = []
    for frame in truth["frames"]:
        try:
            pixels = true_pixels(truth, frame, points)
        except AssertionError:
            continue
        if in_frame(pixels):
            frames.append(int(frame))
    return frames


def cast(light, point):
    """Where light casts point onto the ground."""
    point = np.asarray(point, float)
    if light["kind"] == "sun":
        ray = np.asarray(light["direction"], float)
    else:
        ray = np.asarray(light["position"], float) - point
    return point - point[2] / ray[2] * ray


def scene_from_truth(truth, cameras):
    """The turn, scale and shift that take the truth's world to the scene:
    the turn from the cameras' axes, the scale and shift from their
    positions."""
    true = [np.array(truth["frames"][str(i + 1)]) for i in range(len(cameras))]
    seen = [np.array(m) for m in cameras]
    summed = sum(
        (s[:3, :3] / np.linalg.norm(s[:3, :3], axis=0)) @ t[:3, :3].T
        for s, t in zip(seen, true, strict=True)
    )
    u, _, vt = np.linalg.svd(summed)
    turn = u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt
    a = np.array([t[:3, 3] for t in true])
    b = np.array([s[:3, 3] for s in seen])
    a0, b0 = a - a.mean(axis=0), b - b.mean(axis=0)
    scale = float(((a0 @ turn.T) * b0).sum() / (a0**2).sum())
    return turn, scale, b.mean(axis=0) - scale * turn @ a.mean(axis=0)


def box_holdout(truth, index):
    """A holdout step over box index, its footprint and the middle of its
    near top edge clicked on frames the true camera sees them on."""
    _, _, corners = true_box(truth, index)
    near_top = (corners[4] + corners[5]) / 2
    footprint = seen_on(truth, corners[:3])
    tops = [f for f in seen_on(truth, [near_top]) if f != footprint[0]]
    assert footprint and tops, (index, footprint, tops)
    first, last = footprint[0], max(tops, key=lambda f: abs(f - footprint[0]))
    return [
        "holdout",
        first,
        true_pixels(truth, first, corners[:3]),
        "box",
        None,
        [last, true_pixels(truth, last, [near_top])[0]],
        f"Box {index}",
    ]


def box_pair(truth, index, light):
    """A holdout step over box index and a shadow pair on its top face,
    clicked on frames the true camera sees them on."""
    _, _, corners = true_box(truth, index)
    eye = np.array(truth["frames"]["1"])[:3, 3]
    near = min(range(4, 8), key=lambda i: np.linalg.norm(corners[i] - eye))
    point = corners[near] + INSET * (corners[4:].mean(axis=0) - corners[near])
    shadow = cast(light, point)
    holdout = box_holdout(truth, index)
    clicked = seen_on(truth, [point, shadow])
    assert clicked, (index, clicked)
    frame = clicked[len(clicked) // 2]
    pixels = true_pixels(truth, frame, [point, shadow])
    return holdout, [frame, *pixels], point


def point_arg(pixel):
    return f"{pixel[0]:.3f},{pixel[1]:.3f}"


def pair_args(pairs):
    return [
        a
        for frame, shown, shadow in pairs
        for a in ("--pair", frame, *map(point_arg, (shown, shadow)))
    ]


def card_click(truth):
    """The grey card's corners, inset, on a frame the camera sees it on."""
    card = truth["card"]
    (x, y), half = card["centre"], card["side"] / 2 * (1 - CARD_INSET)
    ring = [
        (x - half, y - half, 0),
        (x + half, y - half, 0),
        (x + half, y + half, 0),
        (x - half, y + half, 0),
    ]
    frame = seen_on(truth, ring)[0]
    return [frame, *map(point_arg, true_pixels(truth, frame, ring))]


def penumbra(truth, light, point):
    """The inner and outer edge of point's shadow under the sun's disc: the
    shadows the disc's top and bottom edge cast."""
    toward = np.asarray(light["direction"], float)
    half = math.radians(light["angle_deg"]) / 2
    level = np.r_[toward[:2], 0.0] / np.linalg.norm(toward[:2])
    up = np.cross(np.cross(level, [0, 0, 1]), toward)
    up /= np.linalg.norm(up)
    edges = [
        cast({"kind": "sun", "direction": toward * math.cos(half) + s * up * math.sin(half)}, point)
        for s in (1, -1)
    ]
    frame = seen_on(truth, edges)[0]
    return [frame, *map(point_arg, true_pixels(truth, frame, edges))]


def lit_blend(ground, lit_clips, name):
    """The oriented ground clip with holdouts over the boxes, its clip
    pointed at the lit footage, and the shadow pairs the truth's light
    casts."""
    truth = json.loads((lit_clips / f"lit_{name}" / "truth.json").read_text())
    light = truth["light"]
    blend, _ = oriented(ground, f"light-{name}")
    rows = [box_pair(truth, i, light) for i in BOXES]
    out = steps(
        blend,
        *(holdout for holdout, _, _ in rows),
        ["footage", str(lit_clips / f"lit_{name}" / "f_0001.png")],
        ["cameras"],
        ["save", f"light-{name}-lit.blend"],
    )
    assert all("result" in o for o in out), out
    cameras = out[-2]["result"]
    return blend.with_name(f"light-{name}-lit.blend"), truth, rows, cameras


@pytest.mark.parametrize("name", ["sun", "point"])
def test_shadow_pairs_from_a_known_light_give_it_back(ground, lit_clips, name):
    blend, truth, rows, cameras = lit_blend(ground, lit_clips, name)
    light = truth["light"]
    turn, scale, shift = scene_from_truth(truth, cameras)
    pairs = [pair for _, pair, _ in rows] if name == "point" else [rows[0][1], rows[1][1]]
    extra = ["--penumbra", *penumbra(truth, light, rows[0][2])] if name == "sun" else []
    report = done(
        "light",
        blend,
        *pair_args(pairs),
        *extra,
        "--reference",
        *card_click(truth),
        "--albedo",
        truth["card"]["albedo"],
        "--ambient",
        0,
        "--environment",
    )

    assert report["kind"] == name and not report["chosen"], report
    assert [p["on"] for p in report["pairs"]] == [f"holdout Box {i}" for i in range(len(pairs))]
    if name == "sun":
        seen = np.asarray(report["direction"])
        true = turn @ np.asarray(light["direction"])
        off = math.degrees(math.acos(np.clip(seen @ true / np.linalg.norm(true), -1, 1)))
        assert off <= SUN_DEG, (seen, true, off)
        assert report["size"]["from"] == "penumbra"
        assert report["size"]["angle_deg"] == pytest.approx(light["angle_deg"], rel=SOFT_SHARE)
        lit = np.multiply(report["colour"], report["strength"])
        np.testing.assert_allclose(
            lit, np.multiply(light["colour"], light["strength"]), rtol=COLOUR_SHARE
        )
    else:
        seen = np.asarray(report["position"])
        true = scale * turn @ np.asarray(light["position"]) + shift
        middle = np.mean([np.asarray(r["object"]) for r in report["pairs"]], axis=0)
        assert np.linalg.norm(seen - true) <= POINT_SHARE * np.linalg.norm(true - middle), (
            seen,
            true,
        )
        colour = np.asarray(light["colour"]) / max(light["colour"])
        np.testing.assert_allclose(report["colour"], colour, rtol=COLOUR_SHARE)
    reference = report["reference"]
    assert max(abs(v) for v in reference["difference_pct"]) <= 100 * COLOUR_SHARE, reference
    environment = report["environment"]
    assert environment["path"] == str(blend.with_name(f"{blend.stem}-environment.exr"))
    assert blend.with_name(f"{blend.stem}-environment.exr").is_file()
    assert 0 < environment["seen_pct"] < 100


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "case, args, message",
    [
        ("no pairs", ["--penumbra", 1, "300,200", "310,200"], "Click a shadow pair first"),
        ("bare ground", ["--pair", 1, "320,300", "330,320"], "add a holdout on that object"),
        ("unsolved frame", ["--pair", 999, "320,300", "330,320"], "frame 999"),
        ("albedo alone", ["--albedo", 0.5], "--albedo"),
        ("shadows without pairs", ["--mode", "shadows"], "Click a shadow pair first"),
        (
            "soft before a bake",
            ["--reference", 1, "300,250", "340,250", "340,280", "300,280"],
            "Bake the environment first",
        ),
        ("soft key of 1.5", ["--soft-key", 1.5], "soft key's share"),
        ("nothing", [], None),
    ],
)
def test_a_refused_light_step_exits_2_and_leaves_the_file(ground, case, args, message):
    blend, _ = oriented(ground, f"light-refused-{case.replace(' ', '-')}")
    before = digest(blend)
    proc = shell("light", blend, *args)
    assert proc.returncode == REFUSED, proc.stdout + proc.stderr
    if message:
        assert message in proc.stdout + proc.stderr
    assert digest(blend) == before
    assert not blend.with_name(f"{blend.stem}-environment.exr").exists()


def test_a_refused_step_after_a_fitted_light_keeps_the_light(ground, lit_clips):
    blend, truth, rows, _ = lit_blend(ground, lit_clips, "sun")
    first = done("light", blend, *pair_args([rows[0][1]]))
    target = copy(blend, "light-kept")
    before = digest(target)
    refusals = [
        ["--pair", rows[0][1][0], "320,300", "330,320", "--environment"],
        ["--environment", "--reference", *card_click(truth), "--albedo", 1.5],
    ]
    for args in refusals:
        proc = shell("light", target, *args)
        assert proc.returncode == REFUSED, proc.stdout + proc.stderr
        assert digest(target) == before
        assert not list(target.parent.glob("*light-kept*environment*.exr"))
    again = done("light", target, "--type", "sun")
    assert again["direction"] == first["direction"]


ROOM_SHARE = 0.15
ROOM_SPOT = (1.6, 3.0)
ROOM_RENDER = [100, 64, True]
STRIP = np.linspace(0.1, 0.9, 17)
OUT = np.arange(0.08, 1.0, 0.04)
NEAR = 0.2
FAR = 0.7
FACE = np.linspace(0.25, 0.75, 7)
LUMINANCE = np.array([0.2126, 0.7152, 0.0722])


def box_samples(centre, size, turn, eye):
    """Points around and on a box standing at centre: on the ground in front
    of each bottom edge that faces eye, OUT sides away, and on its top and
    on the face above the bottom edge nearest eye."""
    c, s, half = math.cos(turn), math.sin(turn), size / 2
    square = [(-half, -half), (half, -half), (half, half), (-half, half)]
    bottom = np.array(
        [(centre[0] + c * u - s * v, centre[1] + s * u + c * v, 0) for u, v in square]
    )
    middle = np.array([centre[0], centre[1], 0.0])
    up = np.array([0, 0, size])
    sides = []
    for a, b in ((bottom[i], bottom[(i + 1) % 4]) for i in range(4)):
        outward = (a + b) / 2 - middle
        outward /= np.linalg.norm(outward)
        sides.append((np.linalg.norm((a + b) / 2 - eye), a, b - a, outward))
    sides.sort(key=lambda side: side[0])
    facing = [side for side in sides if side[3] @ (eye - middle) > 0]
    _, a, along, outward = sides[0]
    return {
        "ground": [
            a + t * along + d * size * outward
            for _, a, along, outward in facing
            for d in OUT
            for t in STRIP
        ],
        "top": [a + u * along - v * size * outward + up for u in FACE for v in FACE],
        "front": [a + u * along + v * up for u in FACE for v in FACE],
        "corners": [*bottom, *(bottom + up)],
    }


def at(image, pixels):
    """The luminance of image, rows from the bottom, at pixels from the top
    left."""
    height = image.shape[0]
    pixels = np.asarray(pixels)
    columns = pixels[:, 0].astype(int)
    rows = height - 1 - pixels[:, 1].astype(int)
    return image[rows, columns] @ LUMINANCE


def shading(ground, top, front):
    """The darkening at the base, 1 - the ground's value over its value far
    out, per distance on each side and over the sides; its depth near the
    base and its reach, the distance in sides that holds its area at that
    depth; and the top face over the front face."""
    values = np.median(np.reshape(ground, (-1, len(OUT), len(STRIP))), axis=2)
    sides = 1 - values / np.median(values[:, OUT >= FAR], axis=1, keepdims=True)
    shade = sides.mean(axis=0)
    depth = float(shade[OUT < NEAR].mean())
    reach = float(np.trapezoid(shade[OUT < FAR], OUT[OUT < FAR]) / depth)
    return {
        "sides": np.round(1 - sides, 3).tolist(),
        "depth": depth,
        "reach": reach,
        "ratio": float(np.mean(top) / np.mean(front)),
    }


def test_reference_calibration_counts_a_lamp_the_scene_already_has(ground, room_clip):
    truth = json.loads((room_clip / "truth.json").read_text())
    blend, _ = oriented(ground, "room-lamp")
    out = steps(
        blend,
        box_holdout(truth, truth["room"]["box"]),
        ["footage", str(room_clip / "f_0001.png")],
        ["lamp", LAMP_STRENGTH],
        ["save", "room-lamp-lit.blend"],
    )
    assert all("result" in o for o in out), out
    report = done(
        "light",
        blend.with_name("room-lamp-lit.blend"),
        "--environment",
        "--reference",
        *card_click(truth),
        "--albedo",
        truth["card"]["albedo"],
    )
    reference = report["reference"]
    assert max(abs(v) for v in reference["difference_pct"]) <= 100 * COLOUR_SHARE, reference
    assert min(reference["other"]) > 0, reference


def test_reference_on_a_holdout_top_sets_its_card_on_that_top(ground, room_clip):
    truth = json.loads((room_clip / "truth.json").read_text())
    index = truth["room"]["box"]
    blend, _ = oriented(ground, "room-top")
    out = steps(
        blend,
        box_holdout(truth, index),
        ["footage", str(room_clip / "f_0001.png")],
        ["cameras"],
        ["save", "room-top-lit.blend"],
    )
    assert all("result" in o for o in out), out
    _, scale, _ = scene_from_truth(truth, out[-2]["result"])
    _, _, corners = true_box(truth, index)
    top = corners[4:8]
    ring = top + CARD_INSET * (top.mean(axis=0) - top)
    frame = seen_on(truth, ring)[0]
    report = done(
        "light",
        blend.with_name("room-top-lit.blend"),
        "--environment",
        "--reference",
        frame,
        *map(point_arg, true_pixels(truth, frame, ring)),
        "--albedo",
        truth["room"]["albedo"],
    )
    reference = report["reference"]
    assert reference["height"] == pytest.approx(scale * top[0, 2], rel=0.1), reference
    assert max(abs(v) for v in reference["difference_pct"]) <= 100 * COLOUR_SHARE, reference


def test_soft_light_grounds_and_shapes_a_cube_like_the_real_box(ground, room_clip):
    """No frame sees the room's window, so the baked environment holds its
    light but not its direction: the darkening at the base is compared
    over the sides of the base the camera sees, not side by side."""
    truth = json.loads((room_clip / "truth.json").read_text())
    room = truth["room"]
    index = room["box"]
    blend, _ = oriented(ground, "room")
    out = steps(
        blend,
        box_holdout(truth, index),
        ["footage", str(room_clip / "f_0001.png")],
        ["cameras"],
        ["save", "room-lit.blend"],
    )
    assert all("result" in o for o in out), out
    cameras = out[-2]["result"]
    lit = blend.with_name("room-lit.blend")
    report = done(
        "light",
        lit,
        "--environment",
        "--reference",
        *card_click(truth),
        "--albedo",
        truth["card"]["albedo"],
    )
    assert report["mode"] == "soft" and "no shadow pair" in report["mode_from"], report
    assert max(abs(v) for v in report["reference"]["difference_pct"]) <= 100 * COLOUR_SHARE
    assert report["reference"]["other"] == pytest.approx([0, 0, 0], abs=1e-4)

    centre, size, _ = true_box(truth, index)
    turn = math.radians(truth["boxes"][index]["turn_deg"])
    spot = np.array([*ROOM_SPOT, 0.0])
    eye = np.array(truth["frames"]["1"])[:3, 3]
    real = box_samples(centre, size, turn, eye)
    beside = box_samples(spot, size, turn, eye)
    frame = max(seen_on(truth, real["corners"] + beside["corners"] + beside["ground"]))
    eye = np.array(truth["frames"][str(frame)])[:3, 3]
    real = box_samples(centre, size, turn, eye)

    rotation, scale, shift = scene_from_truth(truth, cameras)
    heading = rotation @ [math.cos(turn), math.sin(turn), 0.0]
    yaw = math.atan2(heading[1], heading[0])
    placed = scale * rotation @ spot + shift
    cg = box_samples(placed, scale * size, yaw, np.array(cameras[frame - 1])[:3, 3])
    assert len(cg["ground"]) == len(real["ground"])
    parts = ("ground", "top", "front")
    out = steps(
        lit,
        ["matte", "Matte Cube", placed[:2].tolist(), scale * size, yaw, room["albedo"]],
        *(["pixels", frame, np.asarray(cg[part]).tolist()] for part in parts),
        ["render", [frame], "room-cg", [], *ROOM_RENDER],
        ["render", [frame], "room-plate", ["Matte Cube"], *ROOM_RENDER],
    )
    assert all("result" in o for o in out), out
    rendered, plate = (np.load(o["result"][0]) for o in out[-2:])
    shown = dict(zip(parts, (o["result"] for o in out[1:4]), strict=True))
    seen = {part: true_pixels(truth, frame, real[part]) for part in parts}
    measured = {
        "real": shading(*(at(plate, seen[part]) for part in parts)),
        "cg": shading(
            at(rendered, shown["ground"]) / at(plate, shown["ground"]),
            at(rendered, shown["top"]),
            at(rendered, shown["front"]),
        ),
    }
    print("ROOM", json.dumps({"frame": frame, "sides": np.round(OUT, 2).tolist(), **measured}))
    for key in ("depth", "reach", "ratio"):
        assert measured["cg"][key] == pytest.approx(measured["real"][key], rel=ROOM_SHARE), (
            key,
            measured,
        )
