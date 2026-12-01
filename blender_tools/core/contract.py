"""What each step leaves in a .blend, and how one step clears another's.

Each extension carries its own copy of core, so the extensions share no
Python state. They share the scene: a step stores its record on the scene
under its keys and tags what it makes with its roles. A step that makes
another's work wrong clears that step by its keys and roles, and a step
that builds on the set (the surface, the scale, the proxies and the
holdouts) watches the set's revision instead of being called.
"""

from dataclasses import dataclass

import bpy

from .scene import (
    DROP_KEY,
    DROPPED,
    DROPPED_BEFORE,
    FOUND_KEY,
    HOLDOUT,
    HOLDOUT_KEY,
    LIGHT,
    LIGHT_KEY,
    LIGHT_SET_KEY,
    ORIGIN,
    POINTS_KEY,
    PROXY,
    PROXY_KEY,
    ROLE_KEY,
    SCALE_KEY,
    SET_KEY,
    SURFACE,
    SURFACE_KEY,
)


@dataclass(frozen=True)
class Step:
    keys: tuple
    roles: tuple


SETUP = Step((SURFACE_KEY, SCALE_KEY, FOUND_KEY, POINTS_KEY), (ORIGIN, SURFACE))
LAYOUT = Step((PROXY_KEY, HOLDOUT_KEY), (PROXY, HOLDOUT))
LIGHT_STEP = Step((LIGHT_KEY, LIGHT_SET_KEY), (LIGHT,))
DROP = Step((DROP_KEY,), (DROPPED, DROPPED_BEFORE))
# A new solve makes every step after it wrong.
AFTER_SOLVE = (SETUP, LAYOUT, LIGHT_STEP, DROP)

# Removed with the step whatever uses them.
OWNED = ("objects", "collections", "worlds", "images")
# Removed with the step once nothing else uses them: a user may have given
# a tagged material or mesh to an object of their own.
SHARED = ("meshes", "lights", "materials")


def _tagged(kinds, roles):
    return [b for kind in kinds for b in getattr(bpy.data, kind) if b.get(ROLE_KEY) in roles]


def _free_bake(scene):
    world = scene.rigidbody_world
    if world is None:
        return
    with bpy.context.temp_override(scene=scene, point_cache=world.point_cache):
        bpy.ops.ptcache.free_bake()


def clear(scene, *steps):
    """Remove what steps stored and made, and say whether there was any.
    A removed rigid body frees the bake, as the bake would replay it, and
    sends the scene to its first frame."""
    keys = [k for s in steps for k in s.keys]
    roles = {r for s in steps for r in s.roles}
    owned = _tagged(OWNED, roles)
    if not owned and not _tagged(SHARED, roles) and not any(k in scene for k in keys):
        return False
    bodies = any(isinstance(b, bpy.types.Object) and b.rigid_body for b in owned)
    if bodies:
        _free_bake(scene)
    bpy.data.batch_remove(owned)
    bpy.data.batch_remove([b for b in _tagged(SHARED, roles) if b.users == 0])
    for key in keys:
        scene.pop(key, None)
    if bodies:
        scene.frame_set(scene.frame_start)
    return True


def set_changed(scene):
    """Mark the set rebuilt, so a step built on it rebuilds at the next
    depsgraph update."""
    scene[SET_KEY] = set_revision(scene) + 1
    scene.update_tag()


def set_revision(scene):
    return scene.get(SET_KEY, 0)
