"""A plate: a folder bin/ingest wrote, with footage as a constant-rate
numbered image sequence and plate.json, the report of what the footage
said about itself. Reading a plate needs no ffmpeg and no bpy, so the
addons read it inside Blender.
"""

import math
from fractions import Fraction
from pathlib import Path

from . import report as reports

REPORT = "plate.json"
SENSOR_WIDTH = 36.0
FULL_FRAME_DIAGONAL = math.hypot(36.0, 24.0)


def is_plate(path):
    """True for a plate folder or its plate.json."""
    path = Path(path)
    return (path / REPORT).is_file() or (path.name == REPORT and path.is_file())


def folder(path):
    """The plate folder of a plate folder or of its plate.json."""
    path = Path(path)
    return path.parent if path.name == REPORT else path


def first_frame(path):
    """The first image of the plate at path, a folder or its plate.json."""
    plate = reports.read(folder(path) / REPORT)
    return folder(path) / plate["plate"]["first"]


def read(frame):
    """The plate report whose sequence frame is part of, or None for a clip
    that is not a plate."""
    frame = Path(frame)
    path = frame.parent / REPORT
    if not path.is_file():
        return None
    plate = reports.read(path)
    stem, _, ext = plate["plate"]["pattern"].partition("#")
    if not (frame.name.startswith(stem) and frame.name.endswith(ext.lstrip("#"))):
        return None
    return plate


def rate(plate):
    """The plate's frame rate as a Fraction."""
    return Fraction(plate["plate"]["rate"])


def focal_from_35mm(equivalent, width, height, sensor_width=SENSOR_WIDTH):
    """The focal length in mm, on a camera whose sensor is sensor_width mm
    wide across the image, that sees what a 35 mm equivalent focal sees.

    The 35 mm equivalent keeps the angle across the diagonal (CIPA DC-008,
    the EXIF FocalLengthIn35mmFilm), so it scales by the full-frame
    diagonal over the image diagonal; Blender's tracking camera measures
    its sensor across the image width.
    """
    focal_px = equivalent * math.hypot(width, height) / FULL_FRAME_DIAGONAL
    return focal_px * sensor_width / width


def start_focal(plate, sensor_width=SENSOR_WIDTH):
    """The focal the plate's metadata gives for a sensor sensor_width mm
    wide, or None when it gives no 35 mm equivalent."""
    equivalent = plate["lens"]["focal_35mm_mm"]
    if equivalent is None:
        return None
    width, height = plate["plate"]["width"], plate["plate"]["height"]
    return round(focal_from_35mm(equivalent, width, height, sensor_width), 2)
