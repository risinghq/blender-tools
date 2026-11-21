"""A quad on a flat thing placed in 3D and seen through solved cameras: the
homography that carries the insert onto each frame, its plane and corners
refined to land on the corners the 2D track found, and the corners a
plane track needs when part of the quad is out of the frame. Plain numpy,
no bpy.

Pixel positions are Blender's: x right and y up from the bottom left
corner. Camera matrices are 4x4 world matrices looking down -Z with +Y up,
as blender_tools.lens.Lens.project takes them. The insert's own positions
run over the unit square from its bottom left corner, and its corners are
in the quad's order: top left, top right, bottom right, bottom left.
"""

from dataclasses import dataclass

import numpy as np

from .quad import carry, quad_between

UNIT = np.array([[0, 1], [1, 1], [1, 0], [0, 0]], float)
GRID = 25
EDGE_PX = 1.0
NEAR_SPAN = 1.0
ROUND_TRIP_PX = 1e-3
STEPS = 100
JACOBIAN_STEP = 1e-6
DAMPING = 1e-3
CONVERGED = 1e-12
MAX_DAMPING = 1e12
MAX_REFITS = 6
OUTLIER_SPREAD = 3.0
POSE = 3


def _rotation(vector):
    """The rotation matrix of a rotation vector, by Rodrigues' formula."""
    angle = float(np.linalg.norm(vector))
    if angle == 0.0:
        return np.eye(3)
    x, y, z = np.asarray(vector, float) / angle
    cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + np.sin(angle) * cross + (1 - np.cos(angle)) * cross @ cross


@dataclass(frozen=True)
class Quad3D:
    """A planar quad: its plane through centre with axes, the rows across,
    up and the normal, and its corners at shape (4 x 2) along across and
    up."""

    centre: np.ndarray
    axes: np.ndarray
    shape: np.ndarray

    @classmethod
    def from_corners(cls, corners, normal):
        """The quad nearest corners (4 x 3, in the quad's order) on the
        plane through their centre with normal."""
        corners = np.asarray(corners, float)
        normal = np.asarray(normal, float) / np.linalg.norm(normal)
        centre = corners.mean(axis=0)
        across = corners[1] - corners[0] + corners[2] - corners[3]
        across -= (across @ normal) * normal
        across /= np.linalg.norm(across)
        axes = np.array([across, np.cross(normal, across), normal])
        return cls(centre, axes, (corners - centre) @ axes[:2].T)

    @property
    def normal(self):
        return self.axes[2]

    def corners(self):
        return self.centre + self.shape @ self.axes[:2]

    def moved(self, step, scale):
        """The quad tilted by step[0] and step[1] radians about its across
        and up axes, moved step[2] * scale along its normal, and its corners
        moved step[3:] * scale (4 x 2) across its plane."""
        step = np.asarray(step, float)
        turn = _rotation(step[0] * self.axes[0] + step[1] * self.axes[1])
        return Quad3D(
            self.centre + step[2] * scale * self.axes[2],
            self.axes @ turn.T,
            self.shape + step[POSE:].reshape(4, 2) * scale,
        )

    def homography(self, camera, lens):
        """The homography from the insert's unit square to undistorted
        pixels of a camera at the 4x4 world matrix with lens, a
        blender_tools.lens.Lens, scaled so its third row gives a positive
        weight where the plane is in front of the camera."""
        to_plane = quad_between(UNIT, self.shape)
        to_plane = to_plane / (np.array([0.5, 0.5, 1.0]) @ to_plane[2])
        world = np.c_[self.axes[0], self.axes[1], self.centre]
        inverse = np.linalg.inv(np.asarray(camera, float))
        local = inverse[:3, :3] @ world + np.c_[np.zeros((3, 2)), inverse[:3, 3]]
        fx = lens.focal_px
        cx, cy = lens.principal_px
        intrinsic = np.array([[fx, 0, -cx], [0, fx, -cy], [0, 0, -1.0]])
        return intrinsic @ local @ to_plane


def in_front(h):
    """Whether every corner of the unit square has a positive weight under
    h, a homography scaled as Quad3D.homography scales it."""
    return bool((np.c_[UNIT, np.ones(4)] @ np.asarray(h)[2] > 0).all())


def unit_homography(h, start):
    """The homography from the insert's unit square to where the frame
    homography h carries start, the quad on the reference frame, scaled so
    its weight is positive on the square."""
    to_start = quad_between(UNIT, start)
    out = np.asarray(h, float) @ to_start
    return out / (np.array([0.5, 0.5, 1.0]) @ out[2])


def _in_frame(points, size, edge=EDGE_PX):
    x, y = np.asarray(points, float).T
    return (x >= -edge) & (x <= size[0] + edge) & (y >= -edge) & (y <= size[1] + edge)


def _bent(lens, size, straight, edge=EDGE_PX):
    """Where the lens puts undistorted pixels (N x 2), NaN where that is
    not in the frame, and the mask of those that are. The model folds
    points far past the frame's edge back into it, so a point only counts
    when its distorted position undistorts back to it."""
    straight = np.asarray(straight, float)
    out = np.full_like(straight, np.nan)
    near = np.flatnonzero(_in_frame(straight, size, NEAR_SPAN * max(size)))
    with np.errstate(all="ignore"):
        bent = lens.distort(straight[near])
        inside = _in_frame(bent, size, edge)
        back = lens.undistort(bent[inside])
    returns = np.linalg.norm(back - straight[near[inside]], axis=1) < ROUND_TRIP_PX
    kept = near[inside][returns]
    out[kept] = bent[inside][returns]
    seen = np.zeros(len(straight), bool)
    seen[kept] = True
    return out, seen


def view_corners(lens, size, h):
    """The quad's corners in pixels as the clip shows them, for the
    homography h from the insert's unit square to undistorted pixels, on an
    image of size. lens, a blender_tools.lens.Lens, puts the distortion
    back; None when the clip has none.

    A plane track draws the insert by the homography through its 4 corners.
    With every corner in the frame they are where the lens bends them to.
    A corner out of the frame is not: the distortion model means nothing
    far past the frame's edge. There the corners are those of the
    homography that the affine fit, over the part of the quad in view,
    from undistorted to distorted pixels makes of h, so the part in view is
    in place and the frame's edge cuts it. A quad with no part in view
    keeps its undistorted corners.
    """
    corners = carry(h, UNIT)
    if lens is None:
        return corners
    bent, seen = _bent(lens, size, corners)
    if seen.all():
        return bent
    u, v = np.meshgrid(np.linspace(0, 1, GRID), np.linspace(0, 1, GRID))
    straight = carry(h, np.c_[u.ravel(), v.ravel()])
    bent, seen = _bent(lens, size, straight, 0.0)
    source = np.c_[straight[seen], np.ones(seen.sum())]
    if len(source) < 3 or np.linalg.matrix_rank(source[:, :2] - source[:, :2].mean(axis=0)) < 2:
        return corners
    affine, *_ = np.linalg.lstsq(source, bent[seen], rcond=None)
    return np.c_[corners, np.ones(4)] @ affine


def _pixels(local, lens):
    """Undistorted pixels of camera space points, NaN for a point that is
    not in front of the camera."""
    depth = -local[..., 2:3]
    with np.errstate(divide="ignore", invalid="ignore"):
        out = lens.focal_px * local[..., :2] / depth + np.asarray(lens.principal_px)
    return np.where(depth > 0, out, np.nan)


def _straight(cameras, quad, lens):
    """Undistorted pixels (F x 4 x 2) of the quad's corners through each of
    cameras, the inverses of their world matrices (F x 4 x 4), NaN where a
    corner is behind the camera."""
    world = quad.corners()
    local = np.einsum("fij,cj->fci", cameras[:, :3, :3], world) + cameras[:, None, :3, 3]
    return _pixels(local, lens)


def _solve(quad, cameras, targets, lens):
    """The quad that least squares puts through cameras on targets
    (F x 4 x 2), its plane's tilt and offset and its corners on it, by
    Levenberg-Marquardt from quad."""
    scale = float(np.linalg.norm(quad.shape, axis=1).mean())
    size = POSE + quad.shape.size

    def residual(q):
        r = (_straight(cameras, q, lens) - targets).ravel()
        return np.where(np.isfinite(r), r, 1e9)

    r = residual(quad)
    cost = r @ r
    damping = DAMPING
    for _ in range(STEPS):
        jac = np.zeros((len(r), size))
        for k in range(size):
            step = np.zeros(size)
            step[k] = JACOBIAN_STEP
            jac[:, k] = (residual(quad.moved(step, scale)) - r) / JACOBIAN_STEP
        normal, gradient = jac.T @ jac, jac.T @ r
        while damping < MAX_DAMPING:
            lhs = normal + damping * np.diag(np.diag(normal) + 1e-12)
            trial = quad.moved(np.linalg.solve(lhs, -gradient), scale)
            rm = residual(trial)
            if rm @ rm < cost:
                break
            damping *= 10
        else:
            return quad
        drop = cost - rm @ rm
        quad, r, cost, damping = trial, rm, rm @ rm, max(damping / 10, 1e-15)
        if drop <= CONVERGED * max(cost, 1.0):
            break
    return quad


def outlier_bound(worst, noise):
    """The error over which a frame stands out from the others, from each
    frame's worst corner error: the median and OUTLIER_SPREAD robust
    standard deviations, by the median absolute deviation, but not under
    noise, the error the 2D track's own corners may carry."""
    worst = np.asarray(worst, float)
    middle = float(np.median(worst))
    spread = 1.4826 * float(np.median(np.abs(worst - middle)))
    return max(noise, middle + OUTLIER_SPREAD * spread)


def disagree_bound(worst, limit, noise):
    """The error over which a tracked frame disagrees with the plane:
    outlier_bound, but never over limit. A plane that misses every frame by
    the same many pixels disagrees with them all."""
    return min(limit, outlier_bound(worst, noise))


def refine(quad, cameras, targets, lens, noise):
    """The quad with its plane tilted and moved and its corners moved on
    it so that, through the solved cameras, they land on targets, and the
    frames it was fitted to.

    cameras maps a frame to its camera's 4x4 world matrix and targets a
    frame to the quad's 4 corners in undistorted pixels there. The cameras
    stay as the solve put them. The quad is fitted on every target frame
    with a camera. A frame whose worst corner then lands over
    outlier_bound from its target is left out and the fit runs again, until
    the frames left stop changing; at least half the frames always stay in.
    """
    frames = sorted(f for f in targets if f in cameras)
    if not frames:
        return quad, []
    inverses = np.array([np.linalg.inv(np.asarray(cameras[f], float)) for f in frames])
    wanted = np.array([targets[f] for f in frames], float)
    used = np.ones(len(frames), bool)
    for _ in range(MAX_REFITS):
        quad = _solve(quad, inverses[used], wanted[used], lens)
        worst = np.linalg.norm(_straight(inverses, quad, lens) - wanted, axis=-1).max(axis=1)
        keep = worst <= outlier_bound(worst[used], noise)
        if keep.sum() * 2 < len(frames) or np.array_equal(keep, used):
            break
        used = keep
    return quad, [f for f, u in zip(frames, used, strict=True) if u]


def projected(quad, cameras, lens, size, bend):
    """{frame: corners} in pixels as the clip shows them, by view_corners,
    on each frame of cameras where the whole quad is in front of the
    camera, and the frames where it is not. bend is the lens view_corners
    takes."""
    out, behind = {}, []
    for frame, camera in sorted(cameras.items()):
        h = quad.homography(camera, lens)
        if in_front(h):
            out[frame] = view_corners(bend, size, h)
        else:
            behind.append(frame)
    return out, behind


def corner_errors(path, corners):
    """{frame: 4 distances} from each corner of path to the same corner of
    corners, quads by frame, on the frames both have."""
    return {
        f: np.linalg.norm(np.asarray(path[f]) - corners[f], axis=1) for f in path if f in corners
    }
