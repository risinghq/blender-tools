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
    DRAPE,
    DRAPE_COLLIDER,
    DRAPE_KEY,
    DROP_KEY,
    DROPPED,
    DROPPED_BEFORE,
    FLUID_COLLIDER,
    FOUND_KEY,
    HOLDOUT,
    HOLDOUT_KEY,
    LIGHT,
    LIGHT_KEY,
    LIGHT_SET_KEY,
    LIQUID_DOMAIN,
    LIQUID_EMITTER,
    LIQUID_FLOW,
    LIQUID_KEY,
    LIQUID_SOURCE,
    ORIGIN,
    POINTS_KEY,
    PROXY,
    PROXY_KEY,
    ROLE_KEY,
    SAND,
    SAND_KEY,
    SAND_SOURCE,
    SCALE_KEY,
    SET_KEY,
    SMOKE_DOMAIN,
    SMOKE_EMITTER,
    SMOKE_FLOW,
    SMOKE_KEY,
    SURFACE,
    SURFACE_KEY,
)


@dataclass(frozen=True)
class Step:
    keys: tuple
    roles: tuple
    # Names of the modifiers the step puts on objects it did not make.
    modifiers: tuple = ()
    # Marks on objects the step hid from the render.
    hidden: tuple = ()


SETUP = Step((SURFACE_KEY, SCALE_KEY, FOUND_KEY, POINTS_KEY), (ORIGIN, SURFACE))
LAYOUT = Step((PROXY_KEY, HOLDOUT_KEY), (PROXY, HOLDOUT))
LIGHT_STEP = Step((LIGHT_KEY, LIGHT_SET_KEY), (LIGHT,))
DROP = Step((DROP_KEY,), (DROPPED, DROPPED_BEFORE))
SMOKE = Step((SMOKE_KEY,), (SMOKE_DOMAIN, SMOKE_EMITTER), modifiers=(SMOKE_FLOW,))
SAND_STEP = Step((SAND_KEY,), (SAND,), hidden=(SAND_SOURCE,))
LIQUID = Step(
    (LIQUID_KEY,),
    (LIQUID_DOMAIN, LIQUID_EMITTER),
    modifiers=(LIQUID_FLOW,),
    hidden=(LIQUID_SOURCE,),
)
DRAPE_STEP = Step((DRAPE_KEY,), (DRAPE,), modifiers=(DRAPE_COLLIDER,))
# A new solve makes every step after it wrong.
AFTER_SOLVE = (SETUP, LAYOUT, LIGHT_STEP, DROP, SMOKE, SAND_STEP, LIQUID, DRAPE_STEP)

# Removed with the step whatever uses them.
OWNED = ("objects", "collections", "worlds", "images", "actions", "node_groups")
# Removed with the step once nothing else uses them: a user may have given
# a tagged material or mesh to an object of their own.
SHARED = ("meshes", "lights", "materials", "textures")


def _tagged(kinds, roles):
    return [b for kind in kinds for b in getattr(bpy.data, kind) if b.get(ROLE_KEY) in roles]


def _added(obj, names):
    return [m for m in obj.modifiers if m.name in names]


def _free_bake(scene):
    world = scene.rigidbody_world
    if world is None:
        return
    with bpy.context.temp_override(scene=scene, point_cache=world.point_cache):
        bpy.ops.ptcache.free_bake()


def _free_domains(objects):
    """Delete the cache files of the fluid domains among objects."""
    for obj in objects:
        if any(m.type == "FLUID" and m.fluid_type == "DOMAIN" for m in obj.modifiers):
            with bpy.context.temp_override(object=obj, active_object=obj):
                bpy.ops.fluid.free_all()


def _drop_colliders():
    """Take the shared fluid colliders off once no domain is left."""
    objects = bpy.data.objects
    if any(m.type == "FLUID" and m.fluid_type == "DOMAIN" for o in objects for m in o.modifiers):
        return
    for obj in objects:
        for modifier in _added(obj, (FLUID_COLLIDER,)):
            obj.modifiers.remove(modifier)


def clear(scene, *steps):
    """Remove what steps stored and made, and say whether there was any.
    A removed rigid body frees the bake, as the bake would replay it, and
    sends the scene to its first frame. A removed fluid domain frees its
    cache. An object of the user's loses the modifiers the steps put on it and
    shows in the render again."""
    keys = [k for s in steps for k in s.keys]
    roles = {r for s in steps for r in s.roles}
    modifiers = [m for s in steps for m in s.modifiers]
    marks = [m for s in steps for m in s.hidden]
    owned = _tagged(OWNED, roles)
    flowing = [o for o in bpy.data.objects if _added(o, modifiers)]
    hidden = [o for o in bpy.data.objects if any(m in o for m in marks)]
    if not (owned or flowing or hidden or _tagged(SHARED, roles) or any(k in scene for k in keys)):
        return False
    bodies = any(isinstance(b, bpy.types.Object) and b.rigid_body for b in owned)
    if bodies:
        _free_bake(scene)
    _free_domains(b for b in owned if isinstance(b, bpy.types.Object))
    for obj in flowing:
        for modifier in _added(obj, modifiers):
            obj.modifiers.remove(modifier)
    for obj in hidden:
        obj.hide_render = False
        for mark in marks:
            obj.pop(mark, None)
    bpy.data.batch_remove(owned)
    # In SHARED's order, so a material frees once its mesh is gone.
    for kind in SHARED:
        bpy.data.batch_remove([b for b in _tagged((kind,), roles) if b.users == 0])
    _drop_colliders()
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
