"""A tracking camera's lens: the four distortion models of Blender's movie
tracking, as libmv applies them, the projection of 3D points through them,
and the ST-maps that undistort and redistort a plate. Plain Python and
numpy, no bpy.

Pixel positions follow Blender's tracking: x right and y up from the bottom
left corner of the image, so the centre of pixel (i, j) is (i + 0.5, j + 0.5).
Normalised positions are undistorted, relative to the principal point and
divided by the focal length in pixels.
"""

import math
from dataclasses import dataclass, field

import numpy as np

COEFFICIENTS = {
    "POLYNOMIAL": ("k1", "k2", "k3"),
    "DIVISION": ("division_k1", "division_k2"),
    "NUKE": ("nuke_k1", "nuke_k2", "nuke_p1", "nuke_p2"),
    "BROWN": ("brown_k1", "brown_k2", "brown_k3", "brown_k4", "brown_p1", "brown_p2"),
}
NEWTON_STEPS = 30
NEWTON_TOLERANCE = 1e-12
JACOBIAN_STEP = 1e-7
SHOWN_DEPTH = 1e-9
SHOWN_ROUND_TRIP = 1e-6


def _polynomial(x, y, c):
    r2 = x * x + y * y
    radial = 1 + c["k1"] * r2 + c["k2"] * r2 * r2 + c["k3"] * r2**3
    return x * radial, y * radial


def _division(x, y, c):
    r2 = x * x + y * y
    radial = 1 + c["division_k1"] * r2 + c["division_k2"] * r2 * r2
    return x / radial, y / radial


def _brown(x, y, c):
    x2, y2, xy2 = x * x, y * y, 2 * x * y
    r2 = x2 + y2
    radial = (
        1 + (((c["brown_k4"] * r2 + c["brown_k3"]) * r2 + c["brown_k2"]) * r2 + c["brown_k1"]) * r2
    )
    p1, p2 = c["brown_p1"], c["brown_p2"]
    return x * radial + p1 * (r2 + 2 * x2) + p2 * xy2, y * radial + p2 * (r2 + 2 * y2) + p1 * xy2


def _nuke_undistort(x, y, c, scale):
    """Nuke's model maps distorted to undistorted positions, in units of half
    the larger image side; scale is that half side over the focal."""
    xd, yd = x / scale, y / scale
    rd2 = xd * xd + yd * yd
    radial = 1 + c["nuke_k1"] * rd2 + c["nuke_k2"] * rd2 * rd2
    return scale * xd / (radial + c["nuke_p1"] * yd * yd), scale * yd / (
        radial + c["nuke_p2"] * xd * xd
    )


def _solve(function, target):
    """Positions z with function(z) == target, by Newton's method from z =
    target, with a numerical Jacobian. A position that does not converge is
    NaN."""
    z = target.copy()
    h = JACOBIAN_STEP
    for _ in range(NEWTON_STEPS):
        f = function(z)
        miss = f - target
        if np.nanmax(np.abs(miss), initial=0.0) < NEWTON_TOLERANCE:
            break
        jx = (function(z + [h, 0.0]) - f) / h
        jy = (function(z + [0.0, h]) - f) / h
        det = jx[:, 0] * jy[:, 1] - jy[:, 0] * jx[:, 1]
        with np.errstate(divide="ignore", invalid="ignore"):
            dx = (jy[:, 1] * miss[:, 0] - jy[:, 0] * miss[:, 1]) / det
            dy = (jx[:, 0] * miss[:, 1] - jx[:, 1] * miss[:, 0]) / det
        z = z - np.c_[dx, dy]
    miss = np.abs(function(z) - target).max(axis=1)
    z[~(miss < 1e-9)] = np.nan
    return z


def _in_camera(camera, points):
    """X and Y of world points in camera's frame, and their depths."""
    world = np.c_[np.asarray(points, float).reshape(-1, 3), np.ones(len(points))]
    local = world @ np.linalg.inv(np.asarray(camera, float)).T
    return local[:, :2], -local[:, 2]


@dataclass(frozen=True)
class Lens:
    """A camera's intrinsics on an image of size pixels: the distortion
    model, its coefficients by Blender's property names, the focal length
    and the principal point in pixels."""

    model: str
    focal_px: float
    principal_px: tuple
    size: tuple
    coefficients: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.model not in COEFFICIENTS:
            raise ValueError(f"unknown distortion model {self.model!r}")
        filled = {
            name: float(self.coefficients.get(name, 0.0)) for name in COEFFICIENTS[self.model]
        }
        object.__setattr__(self, "coefficients", filled)

    @property
    def _nuke_scale(self):
        return max(self.size) / 2 / self.focal_px

    def _forward(self, n):
        """Normalised undistorted to normalised distorted positions."""
        c = self.coefficients
        x, y = n[:, 0], n[:, 1]
        if self.model == "POLYNOMIAL":
            return np.c_[_polynomial(x, y, c)]
        if self.model == "DIVISION":
            return np.c_[_division(x, y, c)]
        if self.model == "BROWN":
            return np.c_[_brown(x, y, c)]
        return _solve(lambda d: np.c_[_nuke_undistort(d[:, 0], d[:, 1], c, self._nuke_scale)], n)

    def _backward(self, d):
        """Normalised distorted to normalised undistorted positions."""
        if self.model == "NUKE":
            c = self.coefficients
            return np.c_[_nuke_undistort(d[:, 0], d[:, 1], c, self._nuke_scale)]
        return _solve(self._forward, d)

    def to_pixels(self, normalised):
        """Distorted pixel positions of normalised positions (N x 2)."""
        n = np.asarray(normalised, float).reshape(-1, 2)
        return self._forward(n) * self.focal_px + self.principal_px

    def to_normalised(self, pixels):
        """Normalised positions of distorted pixel positions (N x 2)."""
        p = np.asarray(pixels, float).reshape(-1, 2)
        return self._backward((p - self.principal_px) / self.focal_px)

    def distort(self, pixels):
        """Where undistorted pixel positions land in the distorted image."""
        p = np.asarray(pixels, float).reshape(-1, 2)
        return self.to_pixels((p - self.principal_px) / self.focal_px)

    def undistort(self, pixels):
        """Where distorted pixel positions land in the undistorted image."""
        return self.to_normalised(pixels) * self.focal_px + self.principal_px

    def project(self, camera, points):
        """Distorted pixel positions of world points (N x 3) seen by camera,
        a 4x4 world matrix looking down -Z with +Y up, and their depths."""
        local, depth = _in_camera(camera, points)
        return self.to_pixels(local / depth[:, None]), depth

    def shown(self, camera, points):
        """Distorted pixel positions of world points seen by camera, and a
        mask of the points the image shows there: in front of the camera,
        and not folded back into the frame by the distortion past the
        lens's edge."""
        local, depth = _in_camera(camera, points)
        ahead = depth > SHOWN_DEPTH
        flat = local / np.where(ahead, depth, 1.0)[:, None]
        pixels = self.to_pixels(flat)
        with np.errstate(invalid="ignore"):
            back = np.abs(self.to_normalised(pixels) - flat).max(axis=1) < SHOWN_ROUND_TRIP
        return pixels, ahead & back

    def report(self, sensor_width_mm):
        return {
            "model": self.model,
            "coefficients": self.coefficients,
            "focal_px": round(self.focal_px, 4),
            "focal_mm": round(self.focal_px * sensor_width_mm / self.size[0], 4),
            "sensor_width_mm": sensor_width_mm,
            "principal_point_px": [round(v, 4) for v in self.principal_px],
            "size": list(self.size),
        }


@dataclass(frozen=True)
class Canvas:
    """The undistorted image: the source's size plus pad pixels on each
    side, the same on the left and right and on the bottom and top, so its
    centre stays the source's centre."""

    pad: tuple
    source: tuple

    @property
    def size(self):
        return (self.source[0] + 2 * self.pad[0], self.source[1] + 2 * self.pad[1])

    def report(self):
        width, height = self.size
        return {
            "size": [width, height],
            "pad_px": list(self.pad),
            "factor": [round(width / self.source[0], 6), round(height / self.source[1], 6)],
        }


def _border(width, height):
    xs = np.arange(width + 1, dtype=float)
    ys = np.arange(height + 1, dtype=float)
    return np.concatenate(
        [
            np.c_[xs, np.zeros_like(xs)],
            np.c_[xs, np.full_like(xs, height)],
            np.c_[np.zeros_like(ys), ys],
            np.c_[np.full_like(ys, width), ys],
        ]
    )


def canvas(lens):
    """The smallest canvas that holds every source pixel once undistorted,
    and never smaller than the source."""
    width, height = lens.size
    edge = lens.undistort(_border(width, height))
    if np.isnan(edge).any():
        raise ValueError("the distortion cannot be inverted at the edge of the frame")
    reach_x = max(-edge[:, 0].min(), edge[:, 0].max() - width)
    reach_y = max(-edge[:, 1].min(), edge[:, 1].max() - height)
    pad = (max(0, math.ceil(reach_x - 1e-6)), max(0, math.ceil(reach_y - 1e-6)))
    return Canvas(pad, tuple(lens.size))


def _centres(width, height):
    """Pixel centres of an image, in Blender's pixel order: row by row from
    the bottom, as an (height, width, 2) array."""
    xs, ys = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    return np.stack([xs, ys], axis=-1)


def undistort_map(lens, area):
    """The ST-map that undistorts the source onto area, a Canvas: for each
    canvas pixel, where to read the source, normalised to the source's size
    with 0, 0 at its bottom left corner, as Nuke's STMap node reads it.
    An (height, width, 2) float32 array, rows from the bottom."""
    width, height = area.size
    centres = _centres(width, height).reshape(-1, 2) - area.pad
    st = lens.distort(centres) / lens.size
    return st.reshape(height, width, 2).astype(np.float32)


def redistort_map(lens, area):
    """The ST-map that distorts the undistorted canvas back onto the source:
    for each source pixel, where to read the canvas, normalised to the
    canvas's size."""
    width, height = lens.size
    centres = _centres(width, height).reshape(-1, 2)
    st = (lens.undistort(centres) + area.pad) / area.size
    return st.reshape(height, width, 2).astype(np.float32)


def sample(image, st):
    """Read image (height, width, channels), rows from the bottom, at st, an
    ST-map (h, w, 2), with bilinear filtering, as Nuke's STMap node does. A
    position outside the image reads 0."""
    height, width = image.shape[:2]
    x = st[..., 0].astype(np.float64) * width - 0.5
    y = st[..., 1].astype(np.float64) * height - 0.5
    inside = (x > -1) & (x < width) & (y > -1) & (y < height)
    x0, y0 = np.floor(x), np.floor(y)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    x0, y0 = x0.astype(np.int64), y0.astype(np.int64)
    out = np.zeros(st.shape[:2] + image.shape[2:], dtype=np.float64)
    for dy, wy in ((0, 1 - fy), (1, fy)):
        for dx, wx in ((0, 1 - fx), (1, fx)):
            xi, yi = x0 + dx, y0 + dy
            ok = inside & (xi >= 0) & (xi < width) & (yi >= 0) & (yi < height)
            values = image[np.clip(yi, 0, height - 1), np.clip(xi, 0, width - 1)]
            out += np.where(ok[..., None], values * wx * wy, 0.0)
    return out


def round_trip(undistort, redistort, source_size, step=8):
    """Pixel distances, over a grid of source pixels step apart, between each
    pixel and where it lands when the redistort map reads the canvas that
    the undistort map made. Both maps as undistort_map and redistort_map
    return them."""
    width, height = source_size
    grid = _centres(width, height)[step // 2 :: step, step // 2 :: step]
    at_canvas = redistort[step // 2 :: step, step // 2 :: step]
    back = sample(undistort, at_canvas) * (width, height)
    return np.linalg.norm(back - grid, axis=-1).ravel()
