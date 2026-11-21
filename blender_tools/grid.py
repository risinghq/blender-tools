"""A numbered grid: a test image whose cells are numbered from the top left,
so a picture of it shows which way up and which way round it is."""

import tempfile
from pathlib import Path

import blf
import bpy
import imbuf
import numpy as np

COLUMNS = 8
ROWS = 5
CELL_PX = 160
BORDER_PX = 6
LIGHT = (0.92, 0.92, 0.88, 1.0)
DARK = (0.12, 0.32, 0.62, 1.0)
CORNER = (0.85, 0.15, 0.1, 1.0)
LINE = (0.02, 0.02, 0.02, 1.0)
TEXT_PX = 64


def _cells(columns, rows):
    """RGBA pixels, top row first: a chequer of cells with dark lines
    between them and the top left cell red."""
    height, width = rows * CELL_PX, columns * CELL_PX
    y, x = np.mgrid[0:height, 0:width]
    column, row = x // CELL_PX, y // CELL_PX
    pixels = np.where(((column + row) % 2 == 0)[..., None], LIGHT, DARK).astype(np.float32)
    pixels[(row == 0) & (column == 0)] = CORNER
    lines = (x % CELL_PX < BORDER_PX // 2) | (x % CELL_PX >= CELL_PX - BORDER_PX // 2)
    lines |= (y % CELL_PX < BORDER_PX // 2) | (y % CELL_PX >= CELL_PX - BORDER_PX // 2)
    pixels[lines] = LINE
    return pixels


def numbered_grid(name="Numbered grid", columns=COLUMNS, rows=ROWS):
    """A packed Blender image of columns x rows cells numbered 1 from the
    top left across each row, the top left cell red."""
    pixels = _cells(columns, rows)
    height, width = pixels.shape[:2]
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "grid.png")
        image = bpy.data.images.new(name, width, height)
        image.pixels.foreach_set(pixels[::-1].ravel())
        image.filepath_raw = path
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
        buffer = imbuf.load(path)
        with blf.bind_imbuf(0, buffer, display_name="sRGB"):
            blf.size(0, TEXT_PX)
            for row in range(rows):
                for column in range(columns):
                    text = str(row * columns + column + 1)
                    dark = (row + column) % 2 == 1 or (row, column) == (0, 0)
                    blf.color(0, *((1, 1, 1, 1) if dark else (0, 0, 0, 1)))
                    w, h = blf.dimensions(0, text)
                    blf.position(
                        0,
                        (column + 0.5) * CELL_PX - w / 2,
                        height - (row + 0.5) * CELL_PX - h / 2,
                        0,
                    )
                    blf.draw_buffer(0, text)
        imbuf.write(buffer, filepath=path)
        grid = bpy.data.images.load(path)
        grid.name = name
        grid.pack()
    return grid
