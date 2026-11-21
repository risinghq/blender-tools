"""The render that lays the dropped cubes and their shadows over the
footage, and its preview."""

from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix

from blender_tools.sheet import changed, render_sheet, write_video

from .scene import RENDER, tag, tagged

SAMPLES = 64
PREVIEW_SAMPLES = 16
PREVIEW_PERCENTAGE = 50
SUN_STRENGTH = 3.0
SUN_ANGLE = 0.02
AMBIENT = (0.55, 0.55, 0.55, 1.0)
AMBIENT_STRENGTH = 0.6


def sun_rotation(camera_matrices):
    """3x3 rotation of a sun that shines down and away from the cameras, so
    the shadows fall behind the cubes where the camera sees them."""
    forward = np.mean([-np.asarray(m)[:3, 2] for m in camera_matrices], axis=0)
    right = np.mean([np.asarray(m)[:3, 0] for m in camera_matrices], axis=0)
    flat = np.array([forward[0], forward[1], 0.0])
    side = np.array([right[0], right[1], 0.0])
    flat /= max(np.linalg.norm(flat), 1e-9)
    side /= max(np.linalg.norm(side), 1e-9)
    shine = 0.6 * flat + 0.35 * side + np.array([0.0, 0.0, -1.0])
    z = -shine / np.linalg.norm(shine)
    x = np.cross([0.0, 0.0, 1.0], z)
    if np.linalg.norm(x) < 1e-6:
        x = np.array([1.0, 0.0, 0.0])
    x /= np.linalg.norm(x)
    return np.c_[x, np.cross(z, x), z]


def _sun(scene, camera_matrices):
    found = tagged(RENDER)
    if found:
        sun = found[0]
    else:
        sun = tag(bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN")), RENDER)
        scene.collection.objects.link(sun)
    sun.data.energy = SUN_STRENGTH
    sun.data.angle = SUN_ANGLE
    m = np.eye(4)
    m[:3, :3] = sun_rotation(camera_matrices)
    m[2, 3] = 10.0
    sun.matrix_world = Matrix(m.tolist())
    return sun


def _world(scene):
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    background = world.node_tree.nodes.get("Background")
    if background is not None:
        background.inputs["Color"].default_value = AMBIENT
        background.inputs["Strength"].default_value = AMBIENT_STRENGTH


def _compositor(scene, clip):
    """render over clip: the render gets the clip's lens distortion, the
    clip is scaled to the render size, and the render goes on top."""
    found = tagged(RENDER, bpy.data.node_groups)
    for tree in found:
        bpy.data.node_groups.remove(tree)
    tree = tag(bpy.data.node_groups.new("Cubes over footage", "CompositorNodeTree"), RENDER)
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    nodes, links = tree.nodes, tree.links
    layers = nodes.new("CompositorNodeRLayers")
    layers.scene = scene
    distort = nodes.new("CompositorNodeMovieDistortion")
    distort.clip = clip
    distort.inputs["Type"].default_value = "Distort"
    movie = nodes.new("CompositorNodeMovieClip")
    movie.clip = clip
    fit = nodes.new("CompositorNodeScale")
    fit.inputs["Type"].default_value = "Render Size"
    over = nodes.new("CompositorNodeAlphaOver")
    out = nodes.new("NodeGroupOutput")
    links.new(layers.outputs["Image"], distort.inputs["Image"])
    links.new(movie.outputs["Image"], fit.inputs["Image"])
    links.new(fit.outputs["Image"], over.inputs["Background"])
    links.new(distort.outputs["Image"], over.inputs["Foreground"])
    links.new(over.outputs["Image"], out.inputs[0])
    for i, node in enumerate((movie, layers, fit, distort, over, out)):
        node.location = (220 * (i // 2), -200 * (i % 2))
    scene.compositing_node_group = tree
    return tree


def setup_render(scene, clip, camera_matrices):
    """Cycles with a transparent film, one sun, and the compositor that lays
    the render over the clip. The surface plane catches the shadows."""
    scene.render.engine = "CYCLES"
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    _world(scene)
    _sun(scene, list(camera_matrices.values()))
    _compositor(scene, clip)


def preview(scene, video_path, sheet_path, samples=PREVIEW_SAMPLES, percentage=PREVIEW_PERCENTAGE):
    """Render the composite as a video and a 3 x 3 contact sheet, at low
    samples and percentage of the render size.

    Returns the frames the sheet shows. Raises ValueError before cubes are
    dropped, or when the clip's footage is missing, as the render would show
    the cubes over black.
    """
    if scene.render.engine != "CYCLES" or not tagged(RENDER, bpy.data.node_groups):
        raise ValueError("drop cubes first, which sets the render up")
    clip = scene.active_clip
    footage = Path(bpy.path.abspath(clip.filepath)) if clip else None
    if footage is None or not footage.exists():
        raise ValueError(
            f"the clip's footage is missing at {footage}: the render would show no plate"
        )
    Path(video_path).parent.mkdir(parents=True, exist_ok=True)
    frame = scene.frame_current
    changes = [
        (scene.cycles, "samples", samples),
        (scene.render, "resolution_percentage", percentage),
    ]
    try:
        with changed(changes):
            write_video(scene, video_path, percentage)
            return render_sheet(scene, sheet_path)
    finally:
        scene.frame_set(frame)
