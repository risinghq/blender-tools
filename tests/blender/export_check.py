"""Check bin/export's files against the solve they came from.

blender -b SOLVED.blend -P export_check.py -- REPORT.json

Imports each file the export report names into a scene of its own, at the
canvas size and the clip's frame rate, and prints "EXPORT " and, for each
format, how far the solved bundles land through the imported camera from
where the undistorted canvas shows them: the pinhole projection through
the solved camera, moved by the overscan pad.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender_tools.core import lens as lenses  # noqa: E402
from blender_tools.core.lens_maps import clip_lens  # noqa: E402
from blender_tools.tracksolve.scene import solver_camera  # noqa: E402

IMPORT = {
    "fbx": lambda path: bpy.ops.import_scene.fbx(filepath=path),
    "abc": lambda path: bpy.ops.wm.alembic_import(filepath=path),
    "usd": lambda path: bpy.ops.wm.usd_import(filepath=path),
}


def _bundles(scene, clip):
    """The solved bundles in world space."""
    solved = solver_camera(scene, clip)
    scene.frame_set(scene.frame_start)
    reconstruction = clip.tracking.objects.active.reconstruction
    camera = next(c.matrix for c in reconstruction.cameras if c.frame == scene.frame_start)
    to_world = np.array(solved.matrix_world @ camera.inverted())
    points = np.array([t.bundle for t in clip.tracking.tracks if t.has_bundle])
    return points @ to_world[:3, :3].T + to_world[:3, 3]


def _expected(scene, clip, points, frames):
    """Where the undistorted canvas shows points on each frame."""
    lens = clip_lens(clip)
    pinhole = lenses.Lens(lens.model, lens.focal_px, lens.principal_px, lens.size)
    pad = np.array(lenses.canvas(lens).pad)
    solved = solver_camera(scene, clip)
    seen = {}
    for frame in frames:
        scene.frame_set(frame)
        pixels, _ = pinhole.project(np.array(solved.matrix_world), points)
        seen[frame] = pixels + pad
    return seen


def _true_rate(camera, fps_base):
    """Blender's FBX importer turns key times into frames at the whole
    frame rate, dropping fps_base: put the keys back on their frames."""
    for layer in camera.animation_data.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for curve in bag.fcurves:
                    for key in curve.keyframe_points:
                        frame = 1 + (key.co[0] - 1) / fps_base
                        shift = frame - key.co[0]
                        key.co[0] = frame
                        key.handle_left[0] += shift
                        key.handle_right[0] += shift


def _imported(kind, path, source, size):
    scene = bpy.data.scenes.new(kind)
    bpy.context.window.scene = scene
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.fps, scene.render.fps_base = source.render.fps, source.render.fps_base
    IMPORT[kind](str(path))
    camera = next(o for o in scene.objects if o.type == "CAMERA")
    if kind == "fbx" and scene.render.fps_base != 1:
        _true_rate(camera, scene.render.fps_base)
    meshes = sorted(o.name for o in scene.objects if o.type == "MESH")
    return scene, camera, meshes


def _measured(scene, camera, points, seen, size):
    errors = []
    for frame, expected in seen.items():
        scene.frame_set(frame)
        for point, want in zip(points, expected, strict=True):
            view = world_to_camera_view(scene, camera, Vector(point))
            errors.append(np.hypot(view.x * size[0] - want[0], view.y * size[1] - want[1]))
    return np.array(errors)


def main():
    report = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text())
    source = bpy.context.scene
    clip = source.active_clip
    size = report["scene"]["camera"]["resolution"]
    first, last = report["scene"]["frames"]
    frames = sorted({first, (first + last) // 2, last})
    points = _bundles(source, clip)
    seen = _expected(source, clip, points, frames)
    result = {}
    for kind, path in report["scene"]["files"].items():
        scene, camera, meshes = _imported(kind, path, source, size)
        errors = _measured(scene, camera, points, seen, size)
        result[kind] = {
            "rms": float(np.sqrt((errors**2).mean())),
            "worst": float(errors.max()),
            "points": len(errors),
            "meshes": len(meshes),
        }
    print("EXPORT " + json.dumps(result))


main()
