"""The hand-off: the solved camera and the layout as FBX, Alembic and USD,
for a comp or a game engine to line up with the undistorted plate."""

from contextlib import contextmanager

import bpy

from blender_tools import lens as lenses
from blender_tools.lens_maps import clip_lens

from .scene import DROPPED, HOLDOUT, PROXY, SURFACE, solver_camera, tagged

ROLES = (SURFACE, PROXY, HOLDOUT, DROPPED)
FORMATS = ("fbx", "abc", "usd")


def canvas_camera(solved, lens, area):
    """The camera data of the undistorted canvas: solved's focal, the
    sensor widened by the overscan, and the principal point as a shift, in
    sensor widths, as the camera sees the canvas the undistort map makes."""
    data = bpy.data.cameras.new(solved.name)
    data.sensor_fit = "HORIZONTAL"
    data.lens = solved.data.lens
    data.sensor_width = solved.data.sensor_width * area.size[0] / lens.size[0]
    width, height = lens.size
    # A positive shift moves the view, so the optical axis lands opposite.
    data.shift_x = -(lens.principal_px[0] - width / 2) / area.size[0]
    data.shift_y = -(lens.principal_px[1] - height / 2) / area.size[0]
    return data


def _keyed(scene, camera, solved):
    """Key camera to solved's place on every frame of the scene: the
    solver constraint is Blender's own, and no exporter reads it."""
    camera.rotation_mode = "XYZ"
    previous = None
    for frame in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(frame)
        location, rotation, _ = solved.matrix_world.decompose()
        camera.location = location
        euler = rotation.to_euler("XYZ", previous) if previous else rotation.to_euler("XYZ")
        camera.rotation_euler = previous = euler
        camera.keyframe_insert("location", frame=frame)
        camera.keyframe_insert("rotation_euler", frame=frame)


@contextmanager
def _canvas_size(scene, area):
    """The scene's render size set to the canvas while exporters read it:
    Alembic and USD take the vertical aperture from its aspect."""
    render = scene.render
    saved = (render.resolution_x, render.resolution_y, render.resolution_percentage)
    render.resolution_x, render.resolution_y = area.size
    render.resolution_percentage = 100
    try:
        yield
    finally:
        render.resolution_x, render.resolution_y, render.resolution_percentage = saved


def _select(objects):
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj in objects)


def _write(files, scene):
    # The FBX exporter thins baked keys by default, which bends a handheld
    # camera's path by pixels between the keys it keeps.
    bpy.ops.export_scene.fbx(
        filepath=str(files["fbx"]),
        use_selection=True,
        bake_anim=True,
        bake_anim_simplify_factor=0.0,
    )
    bpy.ops.wm.alembic_export(
        filepath=str(files["abc"]),
        selected=True,
        start=scene.frame_start,
        end=scene.frame_end,
    )
    bpy.ops.wm.usd_export(
        filepath=str(files["usd"]),
        selected_objects_only=True,
        export_animation=True,
        export_materials=False,
        convert_orientation=True,
    )


def export_scene(scene, clip, files):
    """Write the solved camera, keyed on every frame, and the surface,
    proxies, holdouts and dropped bodies to files["fbx"], files["abc"] and
    files["usd"]. Leaves the scene as it was. Returns the export report."""
    solved = solver_camera(scene, clip)
    lens = clip_lens(clip)
    area = lenses.canvas(lens)
    data = canvas_camera(solved, lens, area)
    camera = bpy.data.objects.new(f"{clip.name} camera", data)
    scene.collection.objects.link(camera)
    layout = [obj for role in ROLES for obj in tagged(role) if obj.name in scene.objects]
    frame = scene.frame_current
    try:
        _keyed(scene, camera, solved)
        _select([camera, *layout])
        with _canvas_size(scene, area):
            _write(files, scene)
        report = {
            "camera": {
                "name": camera.name,
                "focal_mm": round(data.lens, 4),
                "sensor_width_mm": round(data.sensor_width, 4),
                "shift": [round(data.shift_x, 6), round(data.shift_y, 6)],
                "resolution": list(area.size),
            },
            "frames": [scene.frame_start, scene.frame_end],
            "fps": round(scene.render.fps / scene.render.fps_base, 4),
            "objects": sorted(obj.name for obj in layout),
            "up": "Y",
            "files": {kind: str(files[kind]) for kind in FORMATS},
        }
    finally:
        bpy.data.objects.remove(camera)
        bpy.data.cameras.remove(data)
        scene.frame_set(frame)
    return report
