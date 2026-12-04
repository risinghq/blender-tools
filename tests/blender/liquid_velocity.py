"""Drop a ball of water at 30 fps in a liquid domain half as tall as it is
wide, and print how fast the velocity its mesh stores grows.

blender -b --factory-startup -P liquid_velocity.py -- OUT.blend

Prints "VELOCITY " and {"fall": metres a second squared}: the change in the
mesh's mean stored velocity along the world's z from frame 2 to 4, over that
time. Gravity sets it, so it holds for any shape the falling water takes.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender_tools.simulate import fluid, liquid  # noqa: E402

FIRST, LAST = 2, 4

scene = bpy.context.scene
scene.render.fps = 30
scene.frame_start, scene.frame_end = 1, LAST + 1
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
domain = liquid._domain(scene, np.array([-0.2, -0.2, -0.15]), np.array([0.2, 0.2, 0.05]), 48)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.03)
flow = bpy.context.object.modifiers.new("Flow", "FLUID")
flow.fluid_type = "FLOW"
flow.flow_settings.flow_type = "LIQUID"
flow.flow_settings.flow_behavior = "GEOMETRY"
fluid.bake(domain)


def _falling(frame):
    """The mean velocity the mesh stores along the world's z on frame."""
    scene.frame_set(frame)
    evaluated = domain.evaluated_get(bpy.context.evaluated_depsgraph_get())
    stored = evaluated.data.attributes["velocity"].data
    velocity = np.empty(len(stored) * 3)
    stored.foreach_get("vector", velocity)
    return (np.array(evaluated.matrix_world)[:3, :3] @ velocity.reshape(-1, 3).mean(axis=0))[2]


fall = (_falling(LAST) - _falling(FIRST)) * scene.render.fps / (LAST - FIRST)
print("VELOCITY " + json.dumps({"fall": fall}))
