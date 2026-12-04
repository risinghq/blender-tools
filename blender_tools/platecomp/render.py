"""The render that lays the dropped cubes and their shadows over the
footage, its preview, and the full render with the passes a comp needs."""

from pathlib import Path

import bpy

from ..core import lighting
from ..core.scene import LIGHT_KEY, RENDER, stored, tag, tagged
from ..core.sheet import changed, render_sheet, write_video
from . import render_frames as frame_files
from .grain_nodes import add_grain, plate_grain
from .plate_rays import plate_rays
from .plate_shutter import apply_shutter

SAMPLES = 64
PREVIEW_SAMPLES = 16
PREVIEW_PERCENTAGE = 50
PASSES_NODE = "Passes"
# Each pass bin/render writes: its EXR layer, its item type and the Render
# Layers output it comes from.
PASSES = (
    ("CG", "RGBA", "Image"),
    ("Shadow Catcher", "RGBA", "Shadow Catcher"),
    ("AO", "RGBA", "Ambient Occlusion"),
    ("Depth", "FLOAT", "Depth"),
    ("Vector", "VECTOR", "Vector"),
)


def _compositor(scene, clip, grain):
    """render over clip: the render and its caught shadows get the clip's
    lens distortion and the render the plate's grain, the clip is scaled
    to the render size and darkened by the shadows, and the render goes on
    top. The scene's shadow catcher pass must be on. grain is what
    plate_grain measured, or None for none."""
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
    shadow_distort = nodes.new("CompositorNodeMovieDistortion")
    shadow_distort.clip = clip
    shadow_distort.inputs["Type"].default_value = "Distort"
    shadowed = nodes.new("ShaderNodeMix")
    shadowed.data_type = "RGBA"
    shadowed.blend_type = "MULTIPLY"
    _socket(shadowed.inputs, "Factor_Float").default_value = 1.0
    over = nodes.new("CompositorNodeAlphaOver")
    out = nodes.new("NodeGroupOutput")
    links.new(layers.outputs["Image"], distort.inputs["Image"])
    # With the shadow catcher pass on, Cycles leaves the caught shadows out
    # of the image and puts them in that pass, the factor that darkens the
    # plate.
    links.new(layers.outputs["Shadow Catcher"], shadow_distort.inputs["Image"])
    links.new(movie.outputs["Image"], fit.inputs["Image"])
    links.new(fit.outputs["Image"], _socket(shadowed.inputs, "A_Color"))
    links.new(shadow_distort.outputs["Image"], _socket(shadowed.inputs, "B_Color"))
    links.new(_socket(shadowed.outputs, "Result_Color"), over.inputs["Background"])
    foreground = distort.outputs["Image"]
    if grain:
        foreground = add_grain(tree, foreground, grain)
    links.new(foreground, over.inputs["Foreground"])
    links.new(over.outputs["Image"], out.inputs[0])
    for i, node in enumerate((movie, layers, fit, distort, shadowed, shadow_distort, over, out)):
        node.location = (220 * (i // 2), -200 * (i % 2))
    _passes_output(tree, layers, over)
    scene.compositing_node_group = tree
    # Blender 5.3's GPU compositor overwrites the plate with garbage when a
    # Blur node reads the grain's noise, a shader node field.
    scene.render.compositor_device = "CPU"
    return tree


def _socket(sockets, identifier):
    """The socket with that identifier. A key looks sockets up by name, and
    the Mix node has a Factor, A, B and Result socket for each data type."""
    return next(s for s in sockets if s.identifier == identifier)


def _folders(stem):
    """The passes and comp folders a render of the .blend named stem writes,
    relative to the .blend."""
    return f"//{stem}-render/{stem}-passes/", f"//{stem}-render/{stem}-comp/"


def _passes_output(tree, layers, over):
    """A File Output node that writes each frame's passes as one multilayer
    half-float EXR: the CG undistorted, as a comp redistorts it with the lens
    maps, and the composite. Scene output cannot do it: with a compositor,
    Blender's multilayer output holds the composite alone."""
    node = tree.nodes.new("CompositorNodeOutputFile")
    node.name = node.label = PASSES_NODE
    node.directory = _folders(Path(bpy.data.filepath).stem or "clip")[0]
    node.file_name = ""
    node.format.media_type = "MULTI_LAYER_IMAGE"
    node.format.file_format = "OPEN_EXR_MULTILAYER"
    node.format.color_depth = "16"
    node.location = (660, -400)
    for name, socket_type, source in PASSES:
        item = node.file_output_items.new(socket_type, name)
        if socket_type == "VECTOR":
            # Blender's vector pass holds the motion to the previous and to
            # the next frame, two 2D vectors.
            item.vector_socket_dimensions = 4
        tree.links.new(layers.outputs[source], node.inputs[name])
    node.file_output_items.new("RGBA", "Composite")
    tree.links.new(over.outputs["Image"], node.inputs["Composite"])


def _passes(scene):
    """The passes a comp needs beside the beauty: the shadow the surface
    catches, ambient occlusion, depth for defocus and vectors for motion
    blur. The beauty's alpha is the holdout matte."""
    layer = scene.view_layers[0]
    layer.use_pass_ambient_occlusion = True
    layer.use_pass_z = True
    layer.use_pass_vector = True
    layer.cycles.use_pass_shadow_catcher = True


def _output(scene):
    """The composite as 16-bit PNG frames, so Render Animation in Blender
    writes what bin/render writes."""
    settings = scene.render.image_settings
    settings.media_type = "IMAGE"
    settings.file_format = "PNG"
    settings.color_mode = "RGB"
    settings.color_depth = "16"
    scene.render.use_file_extension = True
    scene.render.filepath = _folders(Path(bpy.data.filepath).stem or "clip")[1]


def setup_render(scene, clip):
    """Cycles with a transparent film, the key light and the world the light
    step fitted or the fixed sun, motion blur at the plate's shutter, the
    passes a comp needs, and the compositor that lays the render over the
    clip. The surface plane catches the shadows, and the stand-ins show the
    plate to reflected and refracted rays."""
    scene.render.engine = "CYCLES"
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    _passes(scene)
    _output(scene)
    # A stored light belongs to the light step, which keeps it on the set.
    if stored(scene, LIGHT_KEY) is None:
        lighting.fixed_light(scene, clip)
    apply_shutter(scene, clip)
    plate_rays(scene, clip)
    _compositor(scene, clip, plate_grain(scene, clip))


def _ready(scene):
    """Raises ValueError before cubes are dropped, or when the clip's
    footage is missing, as the render would show the cubes over black."""
    if scene.render.engine != "CYCLES" or not tagged(RENDER, bpy.data.node_groups):
        raise ValueError("drop cubes first, which sets the render up")
    clip = scene.active_clip
    footage = Path(bpy.path.abspath(clip.filepath)) if clip else None
    if footage is None or not footage.exists():
        raise ValueError(
            f"the clip's footage is missing at {footage}: the render would show no plate"
        )


def check_render(scene, first, last):
    """Raises ValueError as _ready does, or for a range outside the clip's."""
    _ready(scene)
    if not scene.frame_start <= first <= last <= scene.frame_end:
        raise ValueError(
            f"frames {first} to {last} are outside the clip's "
            f"{scene.frame_start} to {scene.frame_end}"
        )


def render(scene, passes, comp, first, last, samples, percentage):
    """Render frames first to last: the passes as one multilayer EXR per
    frame in the folder passes, and the composite as PNG frames in comp.
    Each folder's files for those frames are removed first; its other frames
    stay. The passes, the shutter, the plate rays and the compositor are set up again
    first, so a .blend set up before they existed renders them too. The scene's
    settings are restored afterwards.

    Returns the EXR and PNG paths. Raises ValueError as check_render does."""
    check_render(scene, first, last)
    passes, comp = Path(passes).resolve(), Path(comp).resolve()
    _passes(scene)
    apply_shutter(scene, scene.active_clip)
    plate_rays(scene, scene.active_clip)
    tree = _compositor(scene, scene.active_clip, plate_grain(scene, scene.active_clip))
    for folder, (_, suffix) in zip((passes, comp), frame_files.KINDS, strict=True):
        frame_files.clear(folder, suffix, first, last)
    _output(scene)
    changes = [
        (scene, "frame_start", first),
        (scene, "frame_end", last),
        (scene.cycles, "samples", samples),
        (scene.render, "resolution_percentage", percentage),
        (scene.render, "filepath", str(comp) + "/"),
        (tree.nodes[PASSES_NODE], "directory", str(passes) + "/"),
    ]
    frame = scene.frame_current
    try:
        with changed(changes):
            bpy.ops.render.render(animation=True)
    finally:
        scene.frame_set(frame)
    return tuple(
        frame_files.files(folder, suffix, first, last)
        for folder, (_, suffix) in zip((passes, comp), frame_files.KINDS, strict=True)
    )


def preview(scene, video_path, sheet_path, samples=PREVIEW_SAMPLES, percentage=PREVIEW_PERCENTAGE):
    """Render the composite as a video and a 3 x 3 contact sheet, at low
    samples and percentage of the render size.

    Returns the frames the sheet shows. Raises ValueError as _ready does.
    """
    _ready(scene)
    Path(video_path).parent.mkdir(parents=True, exist_ok=True)
    frame = scene.frame_current
    changes = [
        (scene.cycles, "samples", samples),
        (scene.render, "resolution_percentage", percentage),
    ]
    # A preview frame written as passes would replace a full render's.
    passes = scene.compositing_node_group.nodes.get(PASSES_NODE)
    if passes:
        changes.append((passes, "mute", True))
    try:
        with changed(changes):
            write_video(scene, video_path, percentage)
            return render_sheet(scene, sheet_path)
    finally:
        scene.frame_set(frame)
