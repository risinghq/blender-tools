"""A quad on a flat thing in footage: its corners, the homographies that
carry it from the frame it was given on to every frame, and its place in
3D. Plain numpy, no bpy.

Pixel positions are Blender's: x right and y up from the bottom left
corner. The corners of a quad run from the insert's top left corner
clockwise as the footage shows it: top left, top right, bottom right,
bottom left.
"""

from dataclasses import dataclass, field

import numpy as np

from ..core.geometry import fit_homography

MIN_FEATURES = 4
SAMPLES = 300
MAX_REFITS = 8
REFINE_PASSES = 3
OUTLIER_SHARE = 0.4
MIN_AREA_PX = 64.0
ANCHORS = 8
POOLED_FREE = 16


def to_blender(points, height):
    """Image pixels from the top left corner, y down, to Blender's."""
    p = np.asarray(points, float).reshape(-1, 2)
    return np.c_[p[:, 0], height - p[:, 1]]


def to_image(points, height):
    return to_blender(points, height)


def _turns(quad):
    edges = np.roll(quad, -1, axis=0) - quad
    following = np.roll(edges, -1, axis=0)
    return edges[:, 0] * following[:, 1] - edges[:, 1] * following[:, 0]


def keeps_shape(h, quad):
    """Whether the homography h carries the convex quad to a convex quad
    turning the same way, all of it in front of the camera, as a plane seen
    on two frames does."""
    quad = np.asarray(quad, float)
    w = np.c_[quad, np.ones(len(quad))] @ np.asarray(h, float)[2]
    if not ((w > 0).all() or (w < 0).all()):
        return False
    turns = _turns(carry(h, quad)) * np.sign(area(quad))
    return bool((turns > 0).all())


def area(quad):
    x, y = np.asarray(quad, float).T
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def ordered(corners):
    """The corners, in Blender's pixels, from the first one clockwise as the
    footage shows it. The first corner stays first."""
    quad = np.asarray(corners, float).reshape(4, 2)
    if area(quad) > 0:
        quad = quad[[0, 3, 2, 1]]
    return quad


def quad_refusal(corners, size):
    """Why corners, four positions in Blender's pixels on an image of size,
    do not make a quad to track, or None."""
    quad = np.asarray(corners, float)
    if quad.shape != (4, 2) or not np.isfinite(quad).all():
        return "give 4 corners, each as x,y in pixels"
    turns = _turns(quad)
    if not ((turns > 0).all() or (turns < 0).all()):
        return "the corners do not make a convex quad: give them in order around it"
    if abs(area(quad)) < MIN_AREA_PX:
        return f"the corners enclose less than {MIN_AREA_PX:g} square pixels"
    x, y = quad.mean(axis=0)
    if not (0 <= x <= size[0] and 0 <= y <= size[1]):
        return "the middle of the quad is outside the frame"
    return None


def inside(points, quad, inset=0.0):
    """Mask of points at least inset pixels inside the convex quad."""
    quad = np.asarray(quad, float)
    edges = np.roll(quad, -1, axis=0) - quad
    inward = np.c_[-edges[:, 1], edges[:, 0]] * np.sign(area(quad))
    inward /= np.linalg.norm(edges, axis=1)[:, None]
    offsets = np.asarray(points, float).reshape(-1, 2)[:, None, :] - quad[None, :, :]
    return np.all((offsets * inward[None]).sum(axis=-1) >= inset, axis=1)


def carry(h, points):
    """points (N x 2) mapped by the homography h."""
    p = np.c_[np.asarray(points, float).reshape(-1, 2), np.ones(len(points))] @ np.asarray(h).T
    return p[:, :2] / p[:, 2:3]


def _normaliser(points):
    centre = points.mean(axis=0)
    spread = np.sqrt(((points - centre) ** 2).sum(axis=1)).mean() or 1.0
    s = np.sqrt(2.0) / spread
    return np.array([[s, 0, -s * centre[0]], [0, s, -s * centre[1]], [0, 0, 1]])


def _jacobian(h, points):
    """d(carry(h, points)) / d(h's first 8 entries), N x 2 x 8, for h with
    h[2, 2] = 1."""
    p = np.c_[np.asarray(points, float).reshape(-1, 2), np.ones(len(points))]
    w = p @ h[2]
    mapped = (p @ h[:2].T) / w[:, None]
    jac = np.zeros((len(p), 2, 8))
    jac[:, 0, 0:3] = p / w[:, None]
    jac[:, 1, 3:6] = p / w[:, None]
    jac[:, :, 6:8] = -mapped[:, :, None] * p[:, None, :2] / w[:, None, None]
    return jac


def corner_sigma(h, src, corners):
    """The largest standard deviation, in pixels, of a corner carried by the
    homography fitted to src (N x 2) when each feature lands with 1 px of
    noise along each axis. It grows as the features crowd into one part of
    the quad."""
    ts, td = _normaliser(np.asarray(src, float)), _normaliser(carry(h, src))
    hn = td @ h @ np.linalg.inv(ts)
    hn = hn / hn[2, 2]
    jac = _jacobian(hn, carry(ts, src)).reshape(-1, 8)
    normal = jac.T @ jac
    if np.linalg.cond(normal) > 1e12:
        return np.inf
    at = _jacobian(hn, carry(ts, corners))
    cov = at @ np.linalg.inv(normal) @ at.transpose(0, 2, 1)
    return float(np.sqrt(np.trace(cov, axis1=1, axis2=2)).max())


def axis_noise(h, src, dst):
    """The noise along each axis of features at src (N x 2, N > 4) that
    land at dst, from their distances to the homography h fitted to them,
    over the 2N - 8 equations its 8 unknowns leave free."""
    error = np.linalg.norm(carry(h, src) - np.asarray(dst, float), axis=1)
    return float(np.sqrt(np.sum(error**2) / (2 * len(src) - 8)))


def _four_point(src, dst):
    """The homographies (K x 3 x 3) through K sets of 4 point pairs."""
    x, y, u, v = src[..., 0], src[..., 1], dst[..., 0], dst[..., 1]
    o, i = np.zeros_like(x), np.ones_like(x)
    first = np.stack([-x, -y, -i, o, o, o, u * x, u * y, u], axis=-1)
    second = np.stack([o, o, o, -x, -y, -i, v * x, v * y, v], axis=-1)
    _, _, vt = np.linalg.svd(np.concatenate([first, second], axis=1))
    return vt[:, -1].reshape(-1, 3, 3)


def _errors(models, src, dst):
    """Transfer error (K x N) of each model on each pair."""
    mapped = np.einsum("kij,nj->kni", models, np.c_[src, np.ones(len(src))])
    with np.errstate(divide="ignore", invalid="ignore"):
        error = np.linalg.norm(mapped[..., :2] / mapped[..., 2:3] - dst, axis=-1)
    return np.where(np.isfinite(error), error, np.inf)


def robust_homography(src, dst, threshold, rng, guesses=()):
    """The homography that carries src onto dst (N x 2 each) for the most
    pairs within threshold pixels, refitted to those pairs by least
    squares, and the mask of those pairs. (None, mask) when fewer than
    MIN_FEATURES pairs agree.

    Candidates are the guesses and the homographies through random sets
    of 4 pairs. The best is the one with the least summed error, each
    pair's error capped at threshold.
    """
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    n = len(src)
    if n < MIN_FEATURES:
        return None, np.zeros(n, bool)
    models = [np.asarray(g, float) for g in guesses]
    if n == MIN_FEATURES:
        models.append(fit_homography(src, dst))
    else:
        ta, tb = _normaliser(src), _normaliser(dst)
        picks = np.argsort(rng.random((SAMPLES, n)), axis=1)[:, :MIN_FEATURES]
        a = carry(ta, src)[picks]
        b = carry(tb, dst)[picks]
        models.extend(np.linalg.inv(tb) @ _four_point(a, b) @ ta)
    errors = _errors(np.asarray(models), src, dst)
    score = np.minimum(errors, threshold).sum(axis=1)
    inliers = errors[int(np.argmin(score))] <= threshold
    h = None
    for _ in range(MAX_REFITS):
        if inliers.sum() < MIN_FEATURES:
            return None, inliers
        h = fit_homography(src[inliers], dst[inliers])
        refit = _errors(h[None], src, dst)[0] <= threshold
        if np.array_equal(refit, inliers):
            break
        inliers = refit
    if inliers.sum() < MIN_FEATURES:
        return None, inliers
    return h, inliers


@dataclass
class PlaneTrack:
    """What track_plane finds.

    homographies maps each tracked frame to the homography from the
    reference frame's pixels to the frame's. inliers maps each frame to the
    names of the features that moved with the plane on it, and errors to
    their RMS distance from where the homography puts them. With a quad,
    corner_noise maps each frame fitted to how far its corners may be off,
    in pixels, uncertain lists the frames left out because that was over
    the limit, and feature_noise is the features' noise along each axis
    over the clip. rejected names the features that left the plane too
    often to be used at all, and plane holds where every other feature is
    on the reference frame.
    """

    reference: int
    homographies: dict = field(default_factory=dict)
    inliers: dict = field(default_factory=dict)
    errors: dict = field(default_factory=dict)
    corner_noise: dict = field(default_factory=dict)
    uncertain: list = field(default_factory=list)
    feature_noise: float | None = None
    rejected: list = field(default_factory=list)
    plane: dict = field(default_factory=dict)


@dataclass
class _Fit:
    """One frame's homography h, the features used for it, their RMS
    error, the corner_sigma of the quad through it and their axis_noise.
    sigma is infinite when the fit cannot be checked: 4 features, or a
    homography that does not keep the quad's shape."""

    h: np.ndarray | None = None
    used: list = field(default_factory=list)
    error: float | None = None
    sigma: float = np.inf
    noise: float | None = None


@dataclass
class _Gate:
    """Lets a frame's fit through when its quad's corners may be at most
    limit pixels off: its corner_sigma times the larger of its own noise
    and the noise pooled over the fits."""

    corners: np.ndarray | None
    limit: float

    def corner_noise(self, fit, pooled):
        if not np.isfinite(fit.sigma):
            return np.inf
        return fit.sigma * max(fit.noise, pooled)

    def passes(self, fit, pooled):
        return self.corners is None or self.corner_noise(fit, pooled) <= self.limit


def _pooled(fits):
    """The median axis_noise of the fits that leave at least POOLED_FREE
    equations free, so a frame with few features and a small error by
    chance is judged by the clip's noise. 0 without any."""
    noise = [f.noise for f in fits if f.h is not None and 2 * len(f.used) - 8 >= POOLED_FREE]
    return float(np.median(noise)) if noise else 0.0


def _fit_frame(tracks, plane, frame, threshold, guesses, corners, skip=()):
    """The frame's _Fit, without a homography when fewer than MIN_FEATURES
    move together."""
    names = [n for n in plane if frame in tracks[n] and n not in skip]
    if len(names) < MIN_FEATURES:
        return _Fit()
    src = np.array([plane[n] for n in names])
    dst = np.array([tracks[n][frame] for n in names])
    rng = np.random.default_rng(frame)
    h, mask = robust_homography(src, dst, threshold, rng, guesses)
    if h is None:
        return _Fit()
    src, dst = src[mask], dst[mask]
    error = np.linalg.norm(carry(h, src) - dst, axis=1)
    fit = _Fit(h, [n for n, m in zip(names, mask, strict=True) if m])
    fit.error = float(np.sqrt(np.mean(error**2)))
    if len(src) > MIN_FEATURES:
        fit.noise = axis_noise(h, src, dst)
        if corners is not None and keeps_shape(h, corners):
            fit.sigma = corner_sigma(h, src, corners)
    return fit


def _outward(frames, reference):
    """The frames after reference in order, then those before it backwards,
    each with the frame it is reached from."""
    after = [f for f in frames if f > reference]
    before = [f for f in reversed(frames) if f < reference]
    for run in (after, before):
        previous = reference
        for frame in run:
            yield frame, previous
            previous = frame


def track_plane(tracks, reference, threshold, corners=None, noise_limit=np.inf):
    """Fit a homography from the reference frame to every frame the tracks
    reach, rejecting features that do not move with the plane. With corners,
    the quad on the reference frame, a frame whose corners may be more than
    noise_limit pixels off gets no homography: its features crowd into too
    small a part of the plane, or are too few, to place the quad.

    tracks maps a feature's name to {frame: (x, y)}. Every feature on the
    reference frame starts at its position there. Going out from the
    reference frame one frame at a time, each frame's homography is fitted
    to the features placed so far, and a feature met for the first time is
    placed where that homography takes it back to. Each pass after that
    places every feature at the mean of where its frames take it back to,
    drops the features that miss on more than OUTLIER_SHARE of their
    frames, and fits every frame again. No frame's fit depends on the frame
    before it, so errors do not add up along the clip.
    """
    frames = sorted({f for obs in tracks.values() for f in obs})
    result = PlaneTrack(reference)
    plane = {n: np.asarray(obs[reference], float) for n, obs in tracks.items() if reference in obs}
    if len(plane) < MIN_FEATURES:
        return result
    gate = _Gate(None if corners is None else np.asarray(corners, float), noise_limit)
    homographies = {reference: np.eye(3)}
    fitted = []
    for frame, previous in _outward(frames, reference):
        guesses = [homographies[previous]] if previous in homographies else []
        fit = _fit_frame(tracks, plane, frame, threshold, guesses, gate.corners)
        if fit.h is None:
            continue
        fitted.append(fit)
        if not gate.passes(fit, _pooled(fitted)):
            continue
        homographies[frame] = fit.h
        back = np.linalg.inv(fit.h)
        for name, obs in tracks.items():
            if name not in plane and frame in obs:
                plane[name] = carry(back, [obs[frame]])[0]
    rejected = set()
    for _ in range(REFINE_PASSES):
        fits, pooled = _fit_frames(tracks, plane, frames, threshold, homographies, gate, rejected)
        homographies = {f: fit.h for f, fit in fits.items() if gate.passes(fit, pooled)}
        inliers = {f: fits[f].used for f in homographies}
        rejected |= _rejected(tracks, homographies, inliers, rejected)
        plane = _placed(tracks, homographies, inliers, plane)
    fits, pooled = _fit_frames(tracks, plane, frames, threshold, homographies, gate, rejected)
    homographies = {f: fit.h for f, fit in fits.items() if gate.passes(fit, pooled)}
    if reference in homographies:
        gauge = homographies[reference]
        back = np.linalg.inv(gauge)
        homographies = {f: h @ back for f, h in homographies.items()}
        plane = {n: carry(gauge, [p])[0] for n, p in plane.items()}
    result.homographies = homographies
    result.inliers = {f: fits[f].used for f in homographies}
    result.errors = {f: fits[f].error for f in homographies}
    if gate.corners is not None:
        result.corner_noise = {f: gate.corner_noise(fits[f], pooled) for f in homographies}
        result.uncertain = sorted(set(fits) - set(homographies))
        result.feature_noise = pooled
    result.rejected = sorted(rejected)
    result.plane = {n: p for n, p in plane.items() if n not in rejected}
    return result


def anchored(tracks, fit, least=ANCHORS):
    """{frame: homography} fitted by least squares to the features that
    moved with the plane on the frame and were seen on the reference frame,
    from where they were there, on the frames where at least least of them
    did. Features found later reach fit only through the plane positions
    fit gave them, so the distance between a quad carried by both is how
    far those positions have drifted."""
    out = {}
    for frame, names in fit.inliers.items():
        seen = [n for n in names if fit.reference in tracks[n]]
        if len(seen) >= least:
            src = np.array([tracks[n][fit.reference] for n in seen])
            dst = np.array([tracks[n][frame] for n in seen])
            out[frame] = fit_homography(src, dst)
    return out


def _fit_frames(tracks, plane, frames, threshold, homographies, gate, rejected):
    """{frame: _Fit} of the frames with a homography, from the features not
    rejected, starting from homographies, and their pooled noise."""
    fits = {}
    for frame in frames:
        guesses = [homographies[frame]] if frame in homographies else []
        fit = _fit_frame(tracks, plane, frame, threshold, guesses, gate.corners, rejected)
        if fit.h is not None:
            fits[frame] = fit
    return fits, _pooled(fits.values())


def _rejected(tracks, homographies, inliers, rejected):
    used = {}
    for names in inliers.values():
        for name in names:
            used[name] = used.get(name, 0) + 1
    out = set()
    for name, obs in tracks.items():
        if name in rejected:
            continue
        seen = sum(1 for f in obs if f in homographies)
        if seen and 1 - used.get(name, 0) / seen > OUTLIER_SHARE:
            out.add(name)
    return out


def _placed(tracks, homographies, inliers, plane):
    """Each feature at the mean of where the frames it moved with the plane
    on take it back to."""
    back = {f: np.linalg.inv(h) for f, h in homographies.items()}
    sums = {}
    for frame, names in inliers.items():
        for name in names:
            sums.setdefault(name, []).append(carry(back[frame], [tracks[name][frame]])[0])
    return {n: np.mean(sums[n], axis=0) if n in sums else p for n, p in plane.items()}


def triangulate(centres, directions):
    """The point nearest, by least squares, to the rays from centres along
    directions (N x 3 each), and the widest angle in degrees between two of
    the rays."""
    d = np.asarray(directions, float)
    d = d / np.linalg.norm(d, axis=1)[:, None]
    away = np.eye(3) - d[:, :, None] * d[:, None, :]
    point = np.linalg.solve(away.sum(axis=0), (away @ np.asarray(centres, float)[..., None]).sum(0))
    cosines = np.clip(d @ d.T, -1.0, 1.0)
    return point[:, 0], float(np.degrees(np.arccos(cosines.min())))


def on_plane(centres, directions, centroid, normal):
    """Where the rays from centres along directions (N x 3 each) meet the
    plane through centroid with normal."""
    centres, directions = np.asarray(centres, float), np.asarray(directions, float)
    t = ((np.asarray(centroid) - centres) @ normal) / (directions @ normal)
    return centres + t[:, None] * directions


def rectangle_size(corners):
    """The width and height of a quad in 3D, its corners from the top left
    clockwise: the mean of its top and bottom edges, and of its sides."""
    tl, tr, br, bl = np.asarray(corners, float)
    width = (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2
    height = (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2
    return float(width), float(height)


def quad_between(a, b):
    """The homography that carries the four points a onto the four points b."""
    return fit_homography(np.asarray(a, float), np.asarray(b, float))


def corner_distance(a, b):
    """The largest distance between matching corners of two quads."""
    return float(np.linalg.norm(np.asarray(a, float) - np.asarray(b, float), axis=1).max())
