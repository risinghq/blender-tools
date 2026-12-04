"""What water and chrome see of the world through plate_rays."""

import pytest
from conftest import ROOT, printed, run_blender


def test_a_mirror_sees_the_room_above_the_frame_and_the_plate_past_its_side(tmp_path):
    output = run_blender("-P", ROOT / "tests/blender/plate_room.py", "--", tmp_path)
    seen = printed(output, "MIRRORS ")
    assert seen["window"] == pytest.approx(seen["WINDOW"], rel=0.05)
    assert seen["wall"] == pytest.approx(seen["WALL"], abs=0.02)
    assert seen["side"] == pytest.approx(seen["PLATE"], abs=0.01)
