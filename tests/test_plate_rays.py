"""What water and chrome see of the world through plate_rays."""

import pytest
from conftest import ROOT, printed, run_blender


def test_a_mirror_sees_the_ceiling_above_the_frame_and_the_plate_past_its_side(tmp_path):
    output = run_blender("-P", ROOT / "tests/blender/plate_ceiling.py", "--", tmp_path)
    seen = printed(output, "MIRRORS ")
    assert seen["top"] == pytest.approx(seen["ceiling"], abs=0.02)
    # The plate is dark, so a ray past the frame's side that met the ceiling
    # would come back several times brighter.
    assert seen["side"] < seen["ceiling"] / 2
