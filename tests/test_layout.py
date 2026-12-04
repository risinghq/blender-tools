import json
from pathlib import Path

import numpy as np
import pytest
from conftest import (
    REFUSED,
    copy,
    done,
    measure,
    oriented,
    shell,
    steps,
    true_box,
    true_pixels,
)

BOX = 2
HOLDOUT_FRAME = 1
TOP_FRAME = 60
CUBE = 0.3
CHANGED = 0.02
ROOM_DEPTH = 0.5
# Cells of 0.02 keep a liquid bake to seconds; the pour must be wider than one.
COARSE_POUR = ("--voxel", 0.02, "--radius", 0.03, "--seconds", 0.5)


def in_camera(matrix, point):
    """point in the camera's frame, in the world's units: a scene camera
    carries the scale of the origin it hangs from."""
    m = np.array(matrix, float)
    m[:3, :3] /= np.linalg.norm(m[:3, :3], axis=0)
    return (np.linalg.inv(m) @ np.r_[point, 1.0])[:3]


def true_scale(blend, truth_path):
    """How many true metres one metre of the scene is: the scene's scale
    comes from tracked markers, a few percent off."""
    rows = measure(blend, truth_path)["camera"]
    return float(np.mean([r["true"] / r["height"] for r in rows]))


def test_a_holdout_clicked_on_a_box_matches_it_and_hides_a_cube_behind_it(ground):
    _, truth_path, _ = ground
    blend, _ = oriented(ground, "holdout")
    truth = json.loads(truth_path.read_text())
    scale = true_scale(blend, truth_path)
    centre, size, corners = true_box(truth, BOX)
    footprint = true_pixels(truth, HOLDOUT_FRAME, corners[:3])
    near_top = (corners[4] + corners[5]) / 2
    top = true_pixels(truth, TOP_FRAME, [near_top])[0]

    out = steps(
        blend,
        ["holdout", HOLDOUT_FRAME, footprint, "box", None, [TOP_FRAME, top], "Box"],
        ["cameras"],
        ["objects", 1, CUBE, 0.5, 1, {}],
        ["save", "holdout-dropped.blend"],
    )
    holdout, cameras = out[0]["result"], out[1]["result"]
    assert holdout["kind"] == "rectangle" and holdout["height_from"] == "top click", holdout
    np.testing.assert_allclose(np.multiply(holdout["dimensions"], scale), [size] * 3, rtol=0.02)
    camera = cameras[HOLDOUT_FRAME - 1]
    seen = in_camera(camera, holdout["centre"]) * scale
    true = in_camera(truth["frames"][str(HOLDOUT_FRAME)], centre)
    assert np.linalg.norm(seen - true) <= 0.02 * np.linalg.norm(true), (seen, true)

    eye = np.asarray(camera)[:2, 3]
    middle = np.asarray(holdout["centre"][:2])
    away = (middle - eye) / np.linalg.norm(middle - eye)
    behind = middle + away * (size / 2 + CUBE / 2 + 0.05)
    cube = out[2]["result"]["cubes"][0]["name"]
    out = steps(
        blend.with_name("holdout-dropped.blend"),
        ["place", cube, behind.tolist()],
        ["render", [HOLDOUT_FRAME], "with"],
        ["render", [HOLDOUT_FRAME], "without", ["Box"]],
        ["render", [HOLDOUT_FRAME], "plate", [cube]],
    )
    with_box, without_box, plate = (np.load(o["result"][0])[..., :3] for o in out[1:])
    cube_shows = np.abs(without_box - plate).max(axis=2) > CHANGED
    still_shows = np.abs(with_box - plate).max(axis=2) > CHANGED
    hidden = cube_shows & ~still_shows
    assert hidden.sum() >= 0.4 * cube_shows.sum(), (hidden.sum(), cube_shows.sum())
    assert (still_shows & ~cube_shows).sum() <= 0.01 * cube_shows.sum()

    lid_height = size / 4
    lid = steps(
        blend.with_name("holdout-dropped.blend"),
        [
            "holdout",
            HOLDOUT_FRAME,
            true_pixels(truth, HOLDOUT_FRAME, corners[4:7]),
            "box",
            lid_height / scale,
            None,
            "Lid",
            "Box",
        ],
    )[0]["result"]
    assert lid["on"] == "Box", lid
    assert lid["base"] * scale == pytest.approx(size, rel=0.02)
    np.testing.assert_allclose(np.multiply(lid["dimensions"][:2], scale), [size] * 2, rtol=0.03)
    seen = in_camera(camera, lid["centre"]) * scale
    true = in_camera(
        truth["frames"][str(HOLDOUT_FRAME)], centre + [0, 0, size / 2 + lid_height / 2]
    )
    assert np.linalg.norm(seen - true) <= 0.02 * np.linalg.norm(true), (seen, true)


def wall_plane(found):
    planes = found["ranked"]["planes"]
    return next(i + 1 for i, p in enumerate(planes) if p["facing"] == "wall")


def test_a_wall_proxy_stops_cubes_that_slide_into_it(motion):
    _, folder = motion
    blend = copy(folder / "f_0001.blend", "wall")
    found = done("surface", blend, "--find")
    wall = wall_plane(found)
    tracks = ",".join(found["ranked"]["planes"][wall - 1]["tracks"])
    named = done("proxy", blend, "--tracks", tracks, "--margin", 4)["planes"][0]
    proxies = done("proxy", blend, "--planes", wall, "--margin", 4)
    row = proxies["planes"][0]
    assert named["facing"] == row["facing"] == "wall"
    np.testing.assert_allclose(named["normal"], row["normal"], atol=1e-6)
    np.testing.assert_allclose(named["outline"], row["outline"], atol=1e-6)
    normal = np.asarray(row["normal"])
    level = np.r_[normal[:2], 0.0] / np.linalg.norm(normal[:2])
    pull = (-2 * 9.81 * level + [0, 0, -9.81]).tolist()
    drop = [4, CUBE, 0.2, 1, {}]
    plane = [row["centre"], row["normal"]]

    out = steps(
        blend,
        ["gravity", pull],
        ["proxy", [], 4],
        ["objects", *drop],
        ["lowest", *plane],
        ["proxy", [wall], 4],
        ["objects", *drop],
        ["lowest", *plane],
    )
    through, stopped = out[3]["result"], out[6]["result"]
    assert min(through.values()) < -CUBE, through
    # A cube may come to rest against another one that touches the wall, so
    # only the nearest must touch it; none may pass through.
    assert min(stopped.values()) <= 0.1 * CUBE, stopped
    for name, gap in stopped.items():
        assert gap >= -0.02 * CUBE, (name, gap)


def test_a_wall_outlined_on_a_frame_fits_the_wall_from_the_points_inside(clips, motion):
    _, folder = motion
    blend = copy(folder / "f_0001.blend", "outlined")
    truth = json.loads((clips / "motion" / "truth.json").read_text())
    found = done("surface", blend, "--find")
    ranked = done("proxy", blend, "--planes", wall_plane(found))["planes"][0]
    # A patch of the back wall at Y = 34, above the boxes in front of it.
    patch = [[-2.0, 34.0, 5.5], [4.0, 34.0, 5.5], [4.0, 34.0, 8.0], [-2.0, 34.0, 8.0]]
    corners = [",".join(f"{v:.3f}" for v in p) for p in true_pixels(truth, 1, patch)]

    report = done("proxy", blend, "--wall", 1, *corners, "--margin", 4)
    outlined, row = report["outlined"][0], report["planes"][0]
    assert outlined["added"] > 0 and len(outlined["tracks"]) >= 6, outlined
    assert row["facing"] == "wall" and row["points"] == len(outlined["tracks"]), row
    cos = abs(np.dot(row["normal"], ranked["normal"]))
    assert cos >= np.cos(np.radians(2)), (row["normal"], ranked["normal"])

    target = copy(blend, "outline-refused")
    before = target.read_bytes()
    tiny = true_pixels(truth, 1, [[0.0, 34.0, 6.0], [0.1, 34.0, 6.0], [0.1, 34.0, 6.1]])
    for wall, said in [
        (corners[:2], "outline the wall with 3 or more corners (2 given)"),
        ([",".join(f"{v:.3f}" for v in p) for p in tiny], "the outline holds"),
    ]:
        proc = shell("proxy", target, "--wall", 1, *wall)
        assert proc.returncode == REFUSED, proc.stdout + proc.stderr
        assert f"refused: {said}" in proc.stdout, proc.stdout
        assert target.read_bytes() == before


def test_a_clicked_room_floor_is_as_deep_as_the_clicks_and_catches_a_cube_off_the_edge(ground):
    _, truth_path, _ = ground
    blend, _ = oriented(ground, "room-floor")
    truth = json.loads(truth_path.read_text())
    scale = true_scale(blend, truth_path)
    _, _, corners = true_box(truth, BOX)
    edge = corners[0]
    below = edge - [0.0, 0.0, ROOM_DEPTH]
    clicks = [",".join(f"{v:.3f}" for v in p) for p in true_pixels(truth, 1, [edge, below])]

    room = done("proxy", blend, "--floor", 1, *clicks)["room_floor"]
    assert room["from"] == "clicks", room
    assert room["depth"] * scale == pytest.approx(ROOM_DEPTH, rel=0.02), room

    out = steps(
        blend,
        ["objects", 1, CUBE, 0.2, 1, {}],
        ["fall", "Cube 01", 0.2],
        ["lowest", [0.0, 0.0, -room["depth"]], [0.0, 0.0, 1.0]],
    )
    gap = out[2]["result"]["Cube 01"]
    assert -0.02 * CUBE <= gap <= 0.02 * CUBE, (out[1], gap, room)


def test_a_collection_from_another_file_drops_with_a_shape_for_each_geometry(ground):
    blend, _ = oriented(ground, "collection")
    out = steps(blend, ["library", "mix"])
    report = done(
        "drop",
        blend,
        "--collection",
        "Mix",
        "--from",
        out[0]["result"],
        "--count",
        8,
        "--scale",
        "0.8,1.2",
        "--tilt",
        30,
    )

    shapes = {p["name"]: p["collision_shape"] for p in report["source"]["prototypes"]}
    assert shapes == {
        "Ball": "CONVEX_HULL",
        "Cone": "CONVEX_HULL",
        "Cube": "CONVEX_HULL",
        "Ring": "MESH",
    }
    assert len(report["cubes"]) == 8
    for body in report["cubes"]:
        assert body["lowest"] >= -0.02 * 0.2 * body["scale"], body
        assert 0.8 <= body["scale"] <= 1.2, body
        assert body["collision_shape"] == shapes[body["prototype"]], body


def test_a_shattered_cube_keeps_its_volume_and_breaks_some_glue_on_landing(ground):
    blend, _ = oriented(ground, "shatter")
    report = done("drop", blend, "--preset", "shatter")

    pieces = report["cubes"]
    glue = report["glue"]
    assert len(pieces) == 20 and {p["body"] for p in pieces} == {1}
    assert 0 < glue["broken"] < glue["joints"], glue
    for piece in pieces:
        assert piece["lowest"] >= -0.02 * 0.2, piece
    total = steps(blend, ["volume"])[0]["result"]
    assert total == pytest.approx(0.2**3, rel=1e-3)

    whole = done("drop", blend, "--count", 2)
    assert whole["glue"] is None and len(whole["cubes"]) == 2
    assert steps(blend, ["volume"])[0]["result"] == pytest.approx(2 * 0.1**3, rel=1e-3)


def test_rerunning_drop_replaces_legacy_cubes(ground):
    blend, _ = oriented(ground, "legacy-source")
    legacy = Path(steps(blend, ["legacy", "legacy"])[0]["result"])
    assert steps(legacy, ["roles"])[0]["result"]["cube"] == {
        "objects": 1,
        "meshes": 1,
        "materials": 1,
        "collections": 1,
    }

    report = done("drop", legacy, "--count", 3)
    roles = steps(legacy, ["roles"])[0]["result"]
    assert [c["name"] for c in report["cubes"]] == [f"Cube {i:02d}" for i in (1, 2, 3)]
    assert "cube" not in roles, roles
    assert roles["dropped"]["objects"] == 3, roles


def test_smoke_from_a_clicked_point_on_the_floor_rises(ground):
    blend, _ = oriented(ground, "smoke")
    truth = json.loads(ground[1].read_text())
    click = true_pixels(truth, 1, [[-0.1, 2.0, 0.0]])[0]

    at = ",".join(f"{v:.3f}" for v in click)
    report = done(
        "smoke", blend, "--at", 1, at, "--radius", 0.08, "--preset", "draft", "--voxel", 0.04
    )

    assert report["emitter"]["clicked"] is True, report["emitter"]
    # Draft turns the noise pass off; the explicit voxel wins over its 0.02.
    assert report["domain"]["noise"] is False
    assert report["domain"]["voxel"] == 0.04
    assert report["plume"]["top"] > 0.3, report["plume"]
    assert blend.with_name("smoke-smoke").is_dir()


def test_smoke_clicked_on_a_holdout_rests_on_its_top_and_refuses_its_side(ground):
    _, truth_path, _ = ground
    blend, _ = oriented(ground, "smoke-top")
    truth = json.loads(truth_path.read_text())
    centre, size, corners = true_box(truth, BOX)
    footprint = true_pixels(truth, HOLDOUT_FRAME, corners[:3])
    top = true_pixels(truth, TOP_FRAME, [(corners[4] + corners[5]) / 2])[0]
    out = steps(
        blend,
        ["holdout", HOLDOUT_FRAME, footprint, "box", None, [TOP_FRAME, top], "Box"],
        ["save", "smoke-top-box.blend"],
    )
    holdout = out[0]["result"]
    boxed = blend.with_name("smoke-top-box.blend")
    lid = holdout["centre"][2] + holdout["dimensions"][2] / 2

    eye = np.asarray(truth["frames"][str(TOP_FRAME)], float)[:3, 3]
    sides = [(corners[i] + corners[(i + 1) % 4]) / 2 + [0, 0, size / 2] for i in range(4)]
    near = min(sides, key=lambda p: np.linalg.norm(p - eye))
    side = ",".join(f"{v:.3f}" for v in true_pixels(truth, TOP_FRAME, [near])[0])
    refused = shell("smoke", boxed, "--at", TOP_FRAME, side, "--preset", "draft")
    assert refused.returncode == REFUSED and "side of Box" in refused.stdout, refused.stdout

    middle = ",".join(
        f"{v:.3f}" for v in true_pixels(truth, TOP_FRAME, [centre + [0, 0, size / 2]])[0]
    )
    report = done(
        "smoke",
        boxed,
        "--at",
        TOP_FRAME,
        middle,
        "--radius",
        0.05,
        "--preset",
        "draft",
        "--voxel",
        0.04,
    )
    assert report["emitter"]["low"][2] == pytest.approx(lid, abs=0.02), (report["emitter"], lid)


def test_fire_from_a_clicked_point_glows_orange_in_the_render(ground):
    blend, _ = oriented(ground, "fire")
    truth = json.loads(ground[1].read_text())
    click = true_pixels(truth, 1, [[-0.1, 2.0, 0.0]])[0]

    at = ",".join(f"{v:.3f}" for v in click)
    done("smoke", blend, "--at", 1, at, "--kind", "fire", "--radius", 0.08, "--preset", "draft")
    out = steps(blend, ["render", [8], "lit"], ["render", [8], "dark", ["Smoke Domain"]])
    lit, dark = (np.load(o["result"][0]) for o in out)

    # The flame lights the plate behind it bright and more red than blue. A
    # blackbody flame from the temperature grid added under 0.5 red here.
    added = lit[..., :3] - dark[..., :3]
    flame = (added[..., 0] > 0.5) & (added[..., 0] > added[..., 2] + 0.1)
    assert flame.sum() > 200, flame.sum()


def test_glass_that_bends_no_ray_shows_the_footage_behind_it(ground):
    blend, _ = oriented(ground, "glass")
    side = 0.3
    out = steps(
        blend,
        ["matte", "Glass", [-0.6, -0.5], side, 0.0, 0.5],
        ["grainless"],
        ["render", [1], "opaque"],
        ["glass", "Glass"],
        ["render", [1], "glass"],
        ["render", [1], "plate", ["Glass"]],
    )
    assert all("result" in o for o in out), out
    opaque, seen, plate = (np.load(out[i]["result"][0])[..., :3] for i in (2, 4, 5))
    hides = np.abs(opaque - plate).max(axis=2)
    cube = hides > CHANGED
    error = np.abs(seen - plate).max(axis=2)[cube].mean()

    # A refracted ray that lands on the surface sees the plate there, so
    # glass of IOR 1 shows the footage as if it were not there. The render's
    # pixel filter softens the plate's edges by about a pixel.
    assert cube.sum() > 100, cube.sum()
    assert error < 0.1 * hides[cube].mean(), (error, hides[cube].mean())


def _ply_points(path):
    data = path.read_bytes()
    return np.frombuffer(data[data.index(b"end_header\n") + 11 :], "<f4").reshape(-1, 3)


def test_sand_poured_over_a_clicked_point_streams_into_a_cone_that_rests(ground):
    blend, _ = oriented(ground, "sand")
    truth = json.loads(ground[1].read_text())
    click = true_pixels(truth, 1, [[-0.1, 2.0, 0.0]])[0]

    at = ",".join(f"{v:.3f}" for v in click)
    report = done("sand", blend, "--at", 1, at, "--preset", "draft", "--seconds", 0.5)

    assert report["source"]["clicked"] is True, report["source"]
    assert report["voxel"] == 0.01
    assert report["below_surface"] == 0, report
    assert report["poured"] == report["grains"], report
    assert report["resting"] > 0.9 * report["poured"], report
    frames = sorted(blend.with_name("sand-sand").glob("grains_*.ply"))
    first, last = report["frames"]
    assert len(frames) == last - first + 1
    # A stream: the nozzle lets grains out over time, not as one block.
    assert len(_ply_points(frames[0])) < report["grains"] / 4
    # A cone: the pile stands highest over the stream and slopes down to its
    # rim, where a block dropped at once spreads into a flat layer.
    pile = _ply_points(frames[-1])
    off = np.hypot(*(pile[:, :2] - pile[:, :2].mean(axis=0)).T)
    reach = np.percentile(off, 95)
    top = pile[:, 2].max()
    assert pile[off < reach / 4, 2].max() > 0.8 * top, (reach, top)
    assert np.median(pile[off > 0.75 * reach, 2]) < 0.3 * top, (reach, top)


def test_liquid_poured_over_a_clicked_point_stops_and_holds_one_puddle(ground):
    blend, _ = oriented(ground, "liquid")
    truth = json.loads(ground[1].read_text())
    click = true_pixels(truth, 1, [[-0.1, 2.0, 0.0]])[0]

    at = ",".join(f"{v:.3f}" for v in click)
    report = done("liquid", blend, "--at", 1, at, *COARSE_POUR, "--seconds", 0.1)

    assert report["source"]["clicked"] is True, report["source"]
    assert report["domain"]["voxel"] == 0.02
    liquid = report["liquid"]
    # A third of a litre, poured over the first frames, leaves a puddle on
    # the floor to the last frame, short of the found surface's edges, where
    # it would drain away. A stream still falling from the pour 0.3 up would
    # reach over 0.2.
    assert liquid["frame"] == report["frames"][1], liquid
    assert liquid["top"] < 0.1, liquid
    assert liquid["low"] > -0.02, liquid
    assert liquid["reaches"] == [], liquid
    # The water poured lies 3 mm deep, held by surface tension.
    puddle = report["puddle"]
    poured = np.pi * 0.03**2 * 1.0 * 0.1
    assert puddle["area"] * 0.003 == pytest.approx(poured, rel=0.05), puddle
    assert puddle["spills"] is False, puddle
    assert blend.with_name("liquid-liquid").is_dir()


def test_a_puddle_spreads_past_the_walls_of_a_narrow_domain(ground):
    blend, _ = oriented(ground, "liquid-narrow")
    truth = json.loads(ground[1].read_text())
    at = ",".join(f"{v:.3f}" for v in true_pixels(truth, 1, [[-0.1, 2.0, 0.0]])[0])

    report = done("liquid", blend, "--at", 1, at, *COARSE_POUR, "--seconds", 0.1, "--around", 0.1)

    # The domain's walls stand 0.13 from the pour. Its third of a litre lies
    # 3 mm deep, 0.17 across, as on an open floor; capped at the walls it
    # would cover a fifth less.
    poured = np.pi * 0.03**2 * 1.0 * 0.1
    assert report["puddle"]["area"] * 0.003 == pytest.approx(poured, rel=0.05), report["puddle"]


def test_liquid_poured_on_an_outlined_surface_runs_off_its_edges(ground):
    blend, _ = oriented(ground, "liquid-edge")
    truth = json.loads(ground[1].read_text())
    x, y = -0.1, 2.0
    corners = [
        [x + dx, y + dy, 0.0] for dx, dy in ((-0.1, -0.1), (0.1, -0.1), (0.1, 0.1), (-0.1, 0.1))
    ]
    outline = [",".join(f"{v:.3f}" for v in p) for p in true_pixels(truth, 1, corners)]
    click = ",".join(f"{v:.3f}" for v in true_pixels(truth, 1, [[x, y, 0.0]])[0])

    surface = done("surface", blend, "--outline", 1, *outline)
    report = done("liquid", blend, "--at", 1, click, *COARSE_POUR)

    assert surface["outlined"]["frame"] == 1, surface
    assert "Surface" in " ".join(report["colliders"]), report["colliders"]
    # A 0.2 table under the pour: the water spills over its edges, and what
    # is left on the last frame is falling below the table's top, where an
    # endless floor would have held it at 0.
    assert report["liquid"]["top"] < -0.02, report["liquid"]
    # 3 mm of water over the table's top holds 0.12 l of the 1.4 l poured.
    assert report["puddle"]["spills"] is True, report["puddle"]


def test_cloth_dropped_over_a_clicked_point_and_over_an_object_comes_to_rest_on_them(ground):
    blend, _ = oriented(ground, "drape")
    truth = json.loads(ground[1].read_text())
    click = ",".join(f"{v:.3f}" for v in true_pixels(truth, 1, [[-0.1, 2.0, 0.0]])[0])

    report = done("drape", blend, "--at", 1, click, "--preset", "draft")

    assert report["source"]["clicked"] is True, report["source"]
    assert report["cloth"]["cell"] == 0.02
    rest = report["rest"]
    # Dropped flat from 0.3, the sheet lies flat on the floor by the last frame.
    assert rest["low"] > -0.02 and rest["top"] < 0.05, rest
    assert report["warning"] is None, report["warning"]

    steps(blend, ["own_cube", "Box", [0.3, 0.0], CUBE])
    report = done("drape", blend, "--object", "Box", "--preset", "draft")

    rest = report["rest"]
    assert "Box" in report["colliders"], report["colliders"]
    # A 0.6 sheet over a 0.3 cube rests on its top and hangs 0.15 down
    # each side, so it narrows from 0.6 and stays off the floor.
    assert CUBE - 0.02 < rest["top"] < CUBE + 0.05, rest
    assert 0.05 < rest["low"] < CUBE - 0.1, rest
    assert max(rest["spread"]) < 0.58, rest


def test_a_new_solve_clears_the_simulations_and_gives_back_the_filled_objects(ground):
    blend, _ = oriented(ground, "resolve")
    truth = json.loads(ground[1].read_text())
    click = ",".join(f"{v:.3f}" for v in true_pixels(truth, 1, [[-0.1, 2.0, 0.0]])[0])
    steps(blend, ["own_cube", "Jug", [0.3, 0.0], 0.1], ["own_cube", "Box", [-0.3, 0.0], 0.1])
    done("smoke", blend, "--at", 1, click, "--preset", "draft", "--voxel", 0.04)
    done("sand", blend, "--object", "Box", "--preset", "draft")
    done("liquid", blend, "--object", "Jug", "--voxel", 0.02, "--seconds", 0.5)
    done("drape", blend, "--object", "Jug", "--preset", "draft")
    caches = [blend.with_name(f"resolve-{kind}") for kind in ("smoke", "liquid")]
    before = steps(blend, ["leftovers"])[0]["result"]
    assert {"Jug", "Box"} <= set(before["hidden"]), before
    assert "Jug" in before["fluid"] and len(before["keys"]) == 4, before
    assert "Jug" in before["drape"] and before["untagged"] == [], before
    # Smoke bakes OpenVDB and liquid .uni, both under data/.
    assert all(list(c.glob("data/*")) for c in caches)

    cleared, left = (s["result"] for s in steps(blend, ["clear"], ["leftovers"]))

    assert cleared is True
    assert left["blocks"] == [] and left["keys"] == [], left
    assert left["fluid"] == [] and left["drape"] == [], left
    assert not {"Jug", "Box"} & set(left["hidden"]), left
    assert not any(list(c.glob("data/*")) for c in caches)


@pytest.mark.parametrize(
    "surfaced, calls, refusals",
    [
        (
            False,
            [
                ["proxy", [1], 0.05],
                ["holdout", 1, [[100, 300], [200, 300], [200, 250]], "box", 0.3],
                ["objects", 2, 0.1, 0.5, 1, {"source": {"object": "Nothing"}}],
            ],
            ["Set a surface first"] * 3,
        ),
        (
            True,
            [
                ["proxy", [99], 0.05],
                ["proxy", [1], -1],
                ["proxy", [], 0.05, [["Nothing", "Track", "Track.001"]]],
                ["proxy", [], 0.05, [], 0],
                ["holdout", 1, [[100, 300], [200, 300], [300, 300]], "box", 0.3],
                ["holdout", 1, [[100, 300], [200, 300]], "box", 0.3],
                ["holdout", 1, [[100, 300], [200, 300], [200, 250]], "box", None],
                ["holdout", 1, [[100, 300], [200, 300]], "cylinder", None, [60, [5, 5]]],
                ["unhold", "Nothing"],
                ["objects", 2, 0.1, 0.5, 1, {"source": {"object": "Nothing"}}],
                [
                    "objects",
                    2,
                    0.1,
                    0.5,
                    1,
                    {"source": {"collection": "Mix", "from": "/no/such.blend"}},
                ],
                ["objects", 2, 0.1, 0.5, 1, {"tilt": 200}],
                ["objects", 2, 0.1, 0.5, 1, {"pieces": 0}],
                ["objects", 2, 0.1, 0.5, 1, {"pieces": 4, "strength": -1}],
            ],
            [
                "pick planes from 1 to",
                "the margin cannot be below 0",
                "no solved track named Nothing",
                "the room floor's depth must be above 0",
                "the 3 corners lie on a line",
                "a box takes 3 or 4 footprint corners (2 given)",
                "Enter the object's height",
                "the top click is not above the footprint",
                "no holdout named Nothing",
                "the file has no object named Nothing",
                "no file at /no/such.blend",
                "the tilt range is from 0 to 180 degrees",
                "break each body into 1 to 200 pieces",
                "the glue's strength cannot be below 0",
            ],
        ),
    ],
    ids=["before the surface", "after the surface"],
)
def test_refused_layout_steps_change_nothing(ground, surfaced, calls, refusals):
    blend, _, facts = ground
    first = [["find"], ["surface", facts["ground"]]] if surfaced else []
    out = steps(blend, *first, ["state"], *calls, ["state"])[len(first) :]
    said = [o.get("refused", "") for o in out[1:-1]]
    assert all(s.startswith(r) for s, r in zip(said, refusals, strict=True)), said
    assert out[0]["result"] == out[-1]["result"]


def test_shell_layout_steps_refuse_with_exit_2_and_leave_the_file(ground):
    blend, _, _ = ground
    target = copy(blend, "refused-layout")
    before = target.read_bytes()
    for name, *args in [
        ["proxy", "--planes", "1"],
        ["holdout", "--frame", 1, "--footprint", "100,60", "200,60", "200,110", "--height", 1],
        ["drop", "--object", "Nothing"],
        ["smoke", "--at", 1, "100,60"],
    ]:
        proc = shell(name, target, *args)
        assert proc.returncode == REFUSED, proc.stdout + proc.stderr
        assert "refused: Set a surface first" in proc.stdout
        assert target.read_bytes() == before
