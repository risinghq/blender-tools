"""The light that casts the shadows the user clicked: a sun, a point or an
area light, and its size from a shadow's penumbra. Plain numpy, no bpy.

Positions are in the scene, where the surface is Z = 0 with +Z toward the
cameras. A pair is a point on a real object and the point of its shadow
on the surface. Each pair gives a ray from the shadow through the object
toward the light.
"""

import numpy as np

KINDS = ("sun", "point", "area")
AGREE_DEG = 3.0
SOFT_DEG = 10.0
MIN_HEIGHT = 1e-6


def toward_light(objects, shadows):
    """Unit rays from each shadow point through its object point."""
    rays = np.asarray(objects, float) - np.asarray(shadows, float)
    return rays / np.linalg.norm(rays, axis=1, keepdims=True)


def fit_sun(objects, shadows):
    """The unit direction toward a sun that best fits every pair: the one
    with the largest sum of cosines to the pairs' rays."""
    summed = toward_light(objects, shadows).sum(axis=0)
    return summed / np.linalg.norm(summed)


def fit_point(objects, shadows):
    """The point nearest every pair's ray in the least squares sense, or
    None when the rays are parallel and meet nowhere."""
    rays = toward_light(objects, shadows)
    across = np.eye(3)[None] - rays[:, :, None] * rays[:, None, :]
    lhs = across.sum(axis=0)
    if np.linalg.cond(lhs) > 1e10:
        return None
    rhs = (across @ np.asarray(shadows, float)[:, :, None]).sum(axis=0)[:, 0]
    return np.linalg.solve(lhs, rhs)


def rays_from(light, objects):
    """The unit direction toward the light from each object point. light is
    {"kind", "direction"} for a sun or {"kind", "position"}."""
    objects = np.asarray(objects, float)
    if light["kind"] == "sun":
        return np.repeat(np.asarray(light["direction"], float)[None], len(objects), axis=0)
    rays = np.asarray(light["position"], float) - objects
    return rays / np.linalg.norm(rays, axis=1, keepdims=True)


def shadow_of(light, objects):
    """Where the light casts each object point onto Z = 0, NaN where the
    light is not above the point."""
    objects = np.asarray(objects, float)
    rays = rays_from(light, objects)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(rays[:, 2] > 0, objects[:, 2] / rays[:, 2], np.nan)
    return objects - t[:, None] * rays


def _point_valid(position, objects, shadows):
    """True when position is above every object and on the light's side of
    each, as a light that casts those shadows must be."""
    if position is None:
        return False
    objects = np.asarray(objects, float)
    ahead = (position - objects) * toward_light(objects, shadows)
    return bool(position[2] > objects[:, 2].max() and (ahead.sum(axis=1) > 0).all())


def angles(light, objects, shadows):
    """The angle in degrees between each pair's ray and the light's ray
    through its object point."""
    cos = (toward_light(objects, shadows) * rays_from(light, objects)).sum(axis=1)
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def fit(objects, shadows, kind=None):
    """The light that casts shadows from objects, both (N x 3).

    kind None picks it: a sun when there is one pair or the pairs' rays
    agree within AGREE_DEG, else a point light at the rays' meet. "area"
    puts an area light at the meet. Raises ValueError for a point or area
    light when the rays do not meet above the objects.
    """
    objects = np.asarray(objects, float)
    shadows = np.asarray(shadows, float)
    if len(objects) == 0:
        raise ValueError("click at least 1 shadow pair")
    if (objects[:, 2] - shadows[:, 2] <= MIN_HEIGHT).any():
        raise ValueError("an object point lies on the surface, so it casts no shadow there")
    sun = {"kind": "sun", "direction": fit_sun(objects, shadows)}
    spread = float(angles(sun, objects, shadows).max())
    position = fit_point(objects, shadows) if len(objects) > 1 else None
    meets = _point_valid(position, objects, shadows)
    chosen = kind is not None
    if kind is None:
        kind = "point" if meets and spread > AGREE_DEG else "sun"
    if kind == "sun":
        return {**sun, "chosen": chosen, "spread_deg": spread}
    if len(objects) < 2:
        raise ValueError(f"a {kind} light takes 2 or more shadow pairs to place it")
    if not meets:
        raise ValueError(
            f"the pairs' rays do not meet above the objects, so no {kind} light casts them: "
            "they agree on a sun"
        )
    return {"kind": kind, "position": position, "chosen": chosen, "spread_deg": spread}


def aim(shadows):
    """Where an area light points: the middle of the shadows."""
    return np.asarray(shadows, float).mean(axis=0)


def penumbra_size(light, obj, inner, outer):
    """The light's size from one penumbra: inner and outer are its edges on
    the surface, and obj the object point that casts that edge.

    A sun's angular diameter in radians is the penumbra's width across the
    light's rays over its distance from the object. A point or area light's
    diameter is that width times the light's distance from the object over
    the shadow's."""
    inner, outer, obj = (np.asarray(v, float) for v in (inner, outer, obj))
    middle = (inner + outer) / 2
    if light["kind"] == "sun":
        ray = np.asarray(light["direction"], float)
    else:
        ray = middle - np.asarray(light["position"], float)
        ray /= np.linalg.norm(ray)
    span = outer - inner
    width = float(np.linalg.norm(span - (span @ ray) * ray))
    behind = float(np.linalg.norm(middle - obj))
    if behind <= MIN_HEIGHT:
        raise ValueError("the penumbra lies on the object that casts it")
    if light["kind"] == "sun":
        return width / behind
    return width * float(np.linalg.norm(np.asarray(light["position"], float) - obj)) / behind


def soft_size(light, centre):
    """The size of a soft indoor light, as seen from centre: a source
    SOFT_DEG across. A sun's angle in radians, or a diameter."""
    angle = np.radians(SOFT_DEG)
    if light["kind"] == "sun":
        return float(angle)
    distance = float(np.linalg.norm(np.asarray(light["position"], float) - centre))
    return 2 * distance * float(np.tan(angle / 2))
