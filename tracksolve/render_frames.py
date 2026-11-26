"""The frame files a render writes into its passes and comp folders. Plain
Python, no bpy.

Blender names a frame's file by its number, zero-padded to 4 digits, and the
format's extension, as `0041.exr` and `0041.png`.
"""

from pathlib import Path

KINDS = (("passes", ".exr"), ("comp", ".png"))


def files(folder, suffix, first, last):
    """The files in folder for frames first to last that exist."""
    paths = (Path(folder) / f"{frame:04d}{suffix}" for frame in range(first, last + 1))
    return [path for path in paths if path.exists()]


def clear(folder, suffix, first, last):
    """Make folder and remove its files for frames first to last, so a frame
    an interrupted render left half written is not taken for a new one. The
    other frames stay, so a render resumed over a range fills the same
    folder."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    for path in files(folder, suffix, first, last):
        path.unlink()
