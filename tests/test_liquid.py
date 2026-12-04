"""The liquid's mesh velocity, which Cycles reads to blur the falling water."""

import pytest
from conftest import ROOT, printed, run_blender


def test_falling_water_stores_its_velocity_in_metres_a_second(tmp_path):
    output = run_blender(
        "-P", ROOT / "tests/blender/liquid_velocity.py", "--", tmp_path / "drop.blend"
    )
    # Free fall gains 9.81 m/s each second. The domain is shorter in z than
    # across, and the scene runs at 30 fps, so a scale that skipped either
    # would miss by a factor.
    assert printed(output, "VELOCITY ")["fall"] == pytest.approx(-9.81, rel=0.15)
