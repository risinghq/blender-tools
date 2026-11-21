"""Equirectangular panoramas as Blender's Environment Texture reads them.
Plain numpy, no bpy.

A world direction (x, y, z) sits at u = 0.5 - atan2(y, x) / 2 pi across
and v = 0.5 + asin(z) / pi up from the bottom row: +X in the middle, +Y a
quarter in from the left, and +Z along the top.
"""

import numpy as np


def directions(width, height):
    """Unit world directions through the centres of a width x height
    panorama's pixels, (height, width, 3), rows from the bottom."""
    u = (np.arange(width) + 0.5) / width
    v = (np.arange(height) + 0.5) / height
    azimuth = (0.5 - u) * 2 * np.pi
    elevation = (v - 0.5) * np.pi
    az, el = np.meshgrid(azimuth, elevation)
    return np.stack([np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)], axis=-1)


def pixel(directions_, width, height):
    """The (column, row) of the pixel each world direction falls in, rows
    from the bottom."""
    d = np.asarray(directions_, float).reshape(-1, 3)
    d = d / np.linalg.norm(d, axis=1, keepdims=True)
    u = 0.5 - np.arctan2(d[:, 1], d[:, 0]) / (2 * np.pi)
    v = 0.5 + np.arcsin(np.clip(d[:, 2], -1, 1)) / np.pi
    column = np.clip((u * width).astype(int), 0, width - 1)
    row = np.clip((v * height).astype(int), 0, height - 1)
    return column, row


def solid_angles(width, height):
    """Each pixel's solid angle, (height, width): they sum to 4 pi."""
    v = (np.arange(height + 1)) / height
    band = np.diff(np.sin((v - 0.5) * np.pi)) * 2 * np.pi / width
    return np.repeat(band[:, None], width, axis=1)
