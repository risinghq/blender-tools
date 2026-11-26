import numpy as np
import pytest
from conftest import REFUSED, copy, done, measure, oriented, shell, steps


def assert_true_height(blend, truth):
    result = measure(blend, truth)
    assert result["units"] == "METRIC"
    for row in result["camera"]:
        assert row["height"] == pytest.approx(row["true"], rel=0.05), row
        assert row["up_deg"] < 2.0, row


def test_found_surface_and_scale_put_the_camera_at_its_true_height(ground):
    _, truth, facts = ground
    blend, found = oriented(ground, "height")

    ranked = found["ranked"]
    assert len(ranked["planes"]) > 1
    assert ranked["pick"] == ranked["default"]
    assert ranked["planes"][ranked["pick"]]["facing"] == "floor"
    on_plane = set(found["tracks"]["used"] + found["tracks"]["rejected"])
    assert not on_plane & set(facts["raised"])
    assert len(on_plane & set(facts["ground"])) >= 0.95 * len(facts["ground"])
    assert_true_height(blend, truth)


def test_densify_adds_points_on_the_floor_and_none_from_the_boxes(ground):
    blend, truth, _ = ground
    target = copy(blend, "densify")
    report = done("surface", target, "--densify")

    assert report["found"] is True
    added = report["densify"]["tracks"]
    facts = measure(target, truth)
    assert len(added) >= 20, report["densify"]
    assert not set(added) & set(facts["raised"])
    assert len(set(added) & set(facts["ground"])) >= 0.9 * len(added)
    assert report["densify"]["rms_after"] <= report["densify"]["rms_before"]
    assert report["points"]["used"] == report["densify"]["points_after"]


def test_clicked_scale_puts_the_camera_at_its_true_height(ground):
    blend, truth, facts = ground
    target = copy(blend, "clicked")
    done("surface", target, "--find")
    frame, (a, b) = list(facts["marker_pixels"].items())[-1]
    points = [f"{x},{y}" for x, y in (a, b)]
    report = done(
        "scale", target, "--frame", frame, "--points", *points, "--length", facts["distance"]
    )

    assert report["tracks"] == []
    assert report["frame"] == int(frame)
    assert_true_height(target, truth)


@pytest.mark.parametrize("count", [1, 3], ids=["one frame", "three frames"])
def test_rectangle_fit_turns_a_plane_5_degrees_off_onto_the_true_one(ground, count):
    blend, truth, facts = ground
    corners = facts["pad_corners"]
    frames = list(corners)
    picked = [frames[0], frames[len(frames) // 2], frames[-1]][:count]
    name = f"rect-{count}.blend"
    out = steps(
        blend,
        ["surface", facts["ground"]],
        ["tilt", 5],
        ["rect", {f: corners[f] for f in picked}, [facts["pad_size"]] * 2],
        ["save", name],
        ["surface", facts["ground"]],
    )
    assert sorted(out[4]["result"]["known_rectangle"]["clicks"]) == sorted(picked)
    known = out[2]["result"]["scale"]["known_rectangle"]
    assert known["tilt_change_deg"] == pytest.approx(5, abs=1), known
    for row in known["frames"].values():
        assert max(abs(e) for e in row["side_errors"]) < 0.03, known
        assert row["worst_angle_error_deg"] < 2, known
    result = measure(blend.with_name(name), truth)
    for row in result["camera"]:
        assert row["height"] == pytest.approx(row["true"], rel=0.03), row
        assert row["up_deg"] < 1.0, row


def test_rect_alone_finds_the_surface_and_fits_the_rectangle(ground):
    blend, truth, facts = ground
    target = copy(blend, "rect-shell")
    frame, corners = next(iter(facts["pad_corners"].items()))
    side = facts["pad_size"]
    report = done(
        "surface",
        target,
        "--rect",
        "--frame",
        frame,
        "--corners",
        *(f"{x},{y}" for x, y in corners),
        "--size",
        f"{side},{side}",
    )

    assert report["found"] is True
    known = report["scale"]["known_rectangle"]
    assert max(abs(e) for e in known["frames"][frame]["side_errors"]) < 0.03, known
    assert_true_height(target, truth)


def test_floor_check_names_a_plane_that_cuts_through_the_scene(ground):
    blend, _, facts = ground
    out = steps(blend, ["surface", facts["ground"]], ["tilt", 19])
    level, tilted = (o["result"]["floor_check"] for o in out)
    assert level["flags"] == [], level
    assert "cuts_through" in tilted["flags"], tilted
    assert len(tilted["warnings"]) == len(tilted["flags"]), tilted


def test_scale_before_surface_gives_the_same_scene(ground):
    blend, _, facts = ground
    a, b = (m["track"] for m in facts["markers"])
    names = facts["ground"]
    out = steps(
        blend,
        ["surface", names],
        ["scale", a, b, facts["distance"]],
        ["cameras"],
        ["clear"],
        ["scale", a, b, facts["distance"]],
        ["surface", names],
        ["cameras"],
    )
    assert out[1]["result"] == out[4]["result"]
    np.testing.assert_allclose(out[2]["result"], out[6]["result"], atol=1e-5)


def test_refused_steps_change_nothing(ground):
    blend, _, facts = ground
    a, b = facts["ground"][:2]
    frame, pixels = list(facts["marker_pixels"].items())[0]
    rect = dict(list(facts["pad_corners"].items())[:1])
    out = steps(
        blend,
        ["state"],
        ["surface", [a, b]],
        ["scale", a, "no such track", 1.0],
        ["drop", 4, 0.1, 0.5, 1],
        ["densify"],
        ["clicked", int(frame), pixels, 1.0],
        ["rect", rect, [1.0, 1.0]],
        ["pick", 0],
        ["find", 9],
        ["state"],
    )
    assert [o.get("refused", "")[:12] for o in out[1:-1]] == [
        "Select 3 or ",
        "no track nam",
        "Set a surfac",
        "Set the surf",
        "Set the surf",
        "Set the surf",
        "Find the sur",
        "pick a plane",
    ]
    assert out[0]["result"] == out[-1]["result"]

    m, n = (m["track"] for m in facts["markers"])
    out = steps(
        blend,
        ["detach"],
        ["state"],
        ["surface", facts["ground"]],
        ["scale", m, n, facts["distance"]],
        ["drop", 4, 0.1, 0.5, 1],
        ["densify"],
        ["clicked", int(frame), pixels, 1.0],
        ["rect", rect, [1.0, 1.0]],
        ["state"],
    )
    assert {o.get("refused") for o in out[2:-1]} == {
        "the scene has no camera that follows the solve"
    }
    assert out[1]["result"] == out[-1]["result"]

    before = blend.read_bytes()
    proc = shell("surface", blend, a, b)
    assert proc.returncode == REFUSED, proc.stdout + proc.stderr
    assert "refused: Select 3 or more tracks" in proc.stdout
    assert blend.read_bytes() == before


def test_densify_refusal_changes_nothing_when_clicked_scale_cannot_be_recast(ground):
    blend, _, facts = ground
    frame, pixels = list(facts["marker_pixels"].items())[0]
    out = steps(
        blend,
        ["surface", facts["ground"]],
        ["clicked", int(frame), pixels, 1.0],
        ["unsolved_click"],
        ["state"],
        ["densify"],
        ["state"],
    )
    assert "has no solved camera" in out[4].get("refused", ""), out[4]
    assert out[3]["result"] == out[5]["result"]


def test_dropped_cubes_rest_on_the_surface_and_a_second_drop_replaces_the_first(ground):
    _, truth, _ = ground
    blend, _ = oriented(ground, "drop")

    done("drop", blend, "--count", 6, "--size", 0.15, "--seed", 1)
    first = measure(blend, truth)
    second_report = done("drop", blend, "--count", 4, "--size", 0.2, "--seed", 2)
    second = measure(blend, truth)

    cubes = second["cubes"]
    assert sorted(c["name"] for c in cubes) == sorted(c["name"] for c in second_report["cubes"])
    assert len(cubes) == 4
    for cube in cubes:
        assert cube["size"] == pytest.approx(0.2)
        assert -1e-4 * cube["size"] <= cube["lowest"] <= 0.02 * cube["size"], cube
    kept = {c["name"] for c in first["cubes"]} | {c["name"] for c in cubes}
    assert set(first["objects"]) - kept == set(second["objects"]) - kept

    preview = done("preview", blend, "--samples", 2, "--percentage", 25)
    assert preview["resolution"] == [160, 90]
    assert blend.with_name("drop-preview.mp4").stat().st_size > 0
    assert blend.with_name("drop-preview.png").stat().st_size > 0

    out = shell("render", blend, "--frames", 0, 2, "--out", blend.parent)
    assert out.returncode == REFUSED, out.stdout + out.stderr
    render = done(
        "render", blend, "--frames", 1, 2, "--samples", 2, "--percentage", 25, "--out", blend.parent
    )
    assert render["resolution"] == [160, 90]
    assert render["passes"]["count"] == render["comp"]["count"] == 2
    exrs = sorted(blend.with_name("drop-passes").glob("*.exr"))
    assert len(exrs) == 2
    layers = {name.rsplit(".", 1)[0] for name in _exr_channels(exrs[0])}
    assert layers == {"Composite", "CG", "Shadow Catcher", "AO", "Depth", "Vector"}, layers
    assert len(list(blend.with_name("drop-comp").glob("*.png"))) == 2

    again = done(
        "render", blend, "--frames", 2, 2, "--samples", 2, "--percentage", 25, "--out", blend.parent
    )
    assert again["passes"]["count"] == again["comp"]["count"] == 1
    assert sorted(p.name for p in blend.with_name("drop-comp").glob("*.png")) == [
        "0001.png",
        "0002.png",
    ]


def _exr_channels(path):
    """The channel names an OpenEXR file's headers list, over every part of
    a multipart file. Each header is a run of attributes, name, type, size
    and value, ended by a null byte; a multipart file ends its headers with
    an empty one."""
    data = path.read_bytes()
    multipart = data[5] & 0x10
    names, at = [], 8
    while data[at] != 0:
        while data[at] != 0:
            name_end = data.index(b"\0", at)
            type_end = data.index(b"\0", name_end + 1)
            size = int.from_bytes(data[type_end + 1 : type_end + 5], "little")
            value = data[type_end + 5 : type_end + 5 + size]
            if data[at:name_end] == b"channels":
                i = 0
                while value[i] != 0:
                    end = value.index(b"\0", i)
                    names.append(value[i:end].decode())
                    i = end + 1 + 16
            at = type_end + 5 + size
        at += 1
        if not multipart:
            break
    return names
