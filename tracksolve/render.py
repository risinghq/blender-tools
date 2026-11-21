"""The render that lays the dropped cubes and their shadows over the
footage, and its preview."""

from pathlib import Path

import bpy

from blender_tools.sheet import changed, render_sheet, write_video

from .light import apply_light
from .scene import RENDER, tag, tagged

SAMPLES = 64
PREVIEW_SAMPLES = 16
PREVIEW_PERCENTAGE = 50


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


def setup_render(scene, clip):
    """Cycles with a transparent film, the key light and the world the light
    step fitted or the fixed sun, and the compositor that lays the render
    over the clip. The surface plane catches the shadows."""
    scene.render.engine = "CYCLES"
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    apply_light(scene, clip)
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
