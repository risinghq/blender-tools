import numpy as np
import pytest

from blender_tools.tracksolve.shadows import fit, penumbra_size, shadow_of

SUN = {"kind": "sun", "direction": np.array([0.6, -0.2, 0.8]) / np.linalg.norm([0.6, -0.2, 0.8])}
LAMP = {"kind": "point", "position": np.array([0.5, 1.0, 2.0])}
OBJECTS = np.array([[0.0, 0.0, 0.3], [1.0, 0.2, 0.2], [0.4, -0.8, 0.5]])


@pytest.mark.parametrize(
    "case, light, count, kind, picked",
    [
        ("one pair is a sun", LAMP, 1, None, "sun"),
        ("pairs under a sun agree on it", SUN, 3, None, "sun"),
        ("pairs under a lamp meet at it", LAMP, 3, None, "point"),
        ("an area light sits where the rays meet", LAMP, 2, "area", "area"),
        ("a chosen sun fits a lamp's pairs", LAMP, 3, "sun", "sun"),
    ],
)
def test_the_pairs_pick_and_place_the_light(case, light, count, kind, picked):
    objects = OBJECTS[:count]
    found = fit(objects, shadow_of(light, objects), kind)
    assert found["kind"] == picked, case
    assert found["chosen"] == (kind is not None), case
    if picked == "sun" and light is SUN:
        np.testing.assert_allclose(found["direction"], SUN["direction"], atol=1e-9)
    if picked in ("point", "area"):
        np.testing.assert_allclose(found["position"], LAMP["position"], atol=1e-9)


@pytest.mark.parametrize(
    "case, objects, shadows, kind, message",
    [
        ("no pairs", np.zeros((0, 3)), np.zeros((0, 3)), None, "click at least 1"),
        (
            "an object on the surface",
            np.array([[0.0, 0.0, 0.0]]),
            np.array([[0.1, 0.0, 0.0]]),
            None,
            "lies on the surface",
        ),
        ("a lamp from one pair", OBJECTS[:1], shadow_of(LAMP, OBJECTS[:1]), "point", "2 or more"),
        (
            "rays that agree on a sun",
            OBJECTS,
            shadow_of(SUN, OBJECTS),
            "point",
            "do not meet above",
        ),
    ],
)
def test_pairs_no_light_casts_are_refused(case, objects, shadows, kind, message):
    with pytest.raises(ValueError, match=message):
        fit(objects, shadows, kind)


def test_a_slightly_off_click_still_reads_as_a_sun():
    shadows = shadow_of(SUN, OBJECTS) + [[0.004, 0, 0], [-0.004, 0, 0], [0, 0.004, 0]]
    assert fit(OBJECTS, shadows)["kind"] == "sun"


@pytest.mark.parametrize(
    "case, light, size",
    [
        ("a sun's angle", SUN, np.radians(2.0)),
        ("a lamp's diameter", LAMP, 0.1),
    ],
)
def test_a_penumbra_gives_the_light_its_size(case, light, size):
    obj = OBJECTS[0]
    if light["kind"] == "sun":
        ray = light["direction"]
        side = np.cross(ray, [0.0, 0.0, 1.0])
        side /= np.linalg.norm(side)
        edges = [
            {"kind": "sun", "direction": np.cos(size / 2) * ray + s * np.sin(size / 2) * side}
            for s in (1, -1)
        ]
    else:
        ray = light["position"] - obj
        side = np.cross(ray, [0.0, 0.0, 1.0])
        side /= np.linalg.norm(side)
        edges = [
            {"kind": "point", "position": light["position"] + s * size / 2 * side} for s in (1, -1)
        ]
    inner, outer = (shadow_of(edge, [obj])[0] for edge in edges)
    assert penumbra_size(light, obj, inner, outer) == pytest.approx(size, rel=0.01), case
