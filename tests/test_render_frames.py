from blender_tools.tracksolve import render_frames


def test_clearing_a_range_keeps_the_frames_outside_it(tmp_path):
    for frame in (39, 40, 41, 42):
        (tmp_path / f"{frame:04d}.exr").write_bytes(b"x")
    (tmp_path / "0041.png").write_bytes(b"x")

    render_frames.clear(tmp_path, ".exr", 41, 116)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["0039.exr", "0040.exr", "0041.png"]
    assert [p.name for p in render_frames.files(tmp_path, ".exr", 1, 116)] == [
        "0039.exr",
        "0040.exr",
    ]


def test_clearing_makes_a_missing_folder(tmp_path):
    render_frames.clear(tmp_path / "comp", ".png", 1, 2)
    assert (tmp_path / "comp").is_dir()
