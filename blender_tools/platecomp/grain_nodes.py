"""The plate's grain measured from its frames and stored on the scene, and
the compositor nodes that give the CG the same grain."""

import bpy
import numpy as np

from ..core.footage import footage_key, plate_frames, to_srgb
from ..core.scene import GRAIN_KEY, store, stored
from .grain import EXPONENT, SLOPE, TOE, fit, statistics

FRAMES = 9


def measure(clip):
    """The grain of clip, an image sequence: the median spread and lag-1
    over up to FRAMES frames spread over the clip, in display units, and
    the Blur size and amplitude that match them."""
    files, reader, _ = plate_frames(clip)
    picks = sorted({int(round(i)) for i in np.linspace(0, len(files) - 1, FRAMES)})
    measured = [statistics(to_srgb(reader.read(files[i])).mean(axis=2)) for i in picks]
    spread, lag = np.median(measured, axis=0)
    size, amplitude = fit(spread, lag)
    return {
        "frames": [clip.frame_start + i for i in picks],
        "spread": round(float(spread), 6),
        "lag": round(float(lag), 3),
        "size": size,
        "amplitude": round(float(amplitude), 6),
    }


def plate_grain(scene, clip):
    """The grain stored on scene for clip's footage, measured and stored
    when none is or the footage changed. None for a movie clip, which
    bin/ingest has not made a plate."""
    if clip.source != "SEQUENCE":
        store(scene, GRAIN_KEY, None)
        return None
    footage = footage_key(clip)
    grain = stored(scene, GRAIN_KEY)
    if grain is None or grain.get("footage") != footage:
        grain = {"footage": footage, **measure(clip)}
        store(scene, GRAIN_KEY, grain)
    return grain


def _math(tree, operation, a, b):
    node = tree.nodes.new("ShaderNodeMath")
    node.operation = operation
    for socket, value in zip(node.inputs, (a, b), strict=False):
        if isinstance(value, bpy.types.NodeSocket):
            tree.links.new(value, socket)
        else:
            socket.default_value = value
    return node.outputs[0]


def add_grain(tree, image, grain):
    """image, a premultiplied RGBA socket, with grain added where it is
    opaque: the plate's grain in display units, carried to linear through
    the sRGB slope at each channel's level. Returns the grained socket."""
    coordinates = tree.nodes.new("CompositorNodeImageCoordinates")
    tree.links.new(image, coordinates.inputs["Image"])
    noise = tree.nodes.new("ShaderNodeTexWhiteNoise")
    noise.noise_dimensions = "4D"
    time = tree.nodes.new("CompositorNodeSceneTime")
    tree.links.new(coordinates.outputs["Uniform"], noise.inputs["Vector"])
    tree.links.new(time.outputs["Frame"], noise.inputs["W"])
    blur = tree.nodes.new("CompositorNodeBlur")
    blur.inputs["Size"].default_value = (grain["size"], grain["size"])
    tree.links.new(noise.outputs["Value"], blur.inputs["Image"])
    centred = _math(tree, "SUBTRACT", blur.outputs["Image"], 0.5)
    display = _math(tree, "MULTIPLY", centred, grain["amplitude"])

    channels = tree.nodes.new("CompositorNodeSeparateColor")
    tree.links.new(image, channels.inputs["Image"])
    alpha = channels.outputs["Alpha"]
    opacity = _math(tree, "MAXIMUM", alpha, 1e-4)
    scaled = _math(tree, "MULTIPLY", display, alpha)
    combine = tree.nodes.new("CompositorNodeCombineColor")
    for name in ("Red", "Green", "Blue"):
        # Each channel moves by the same display amount, as the plate's
        # grain does; a dark channel's steeper curve needs less linear.
        channel = channels.outputs[name]
        # An emitter, a flame, is bright where it is nearly clear, and its
        # unpremultiplied level runs far past white. Display stops at 1, and
        # so does the slope it gets.
        level = _math(tree, "DIVIDE", channel, opacity)
        level = _math(tree, "MINIMUM", _math(tree, "MAXIMUM", level, 0.0), 1.0)
        curve = _math(tree, "POWER", level, EXPONENT)
        slope = _math(tree, "MAXIMUM", _math(tree, "MULTIPLY", curve, SLOPE), TOE)
        delta = _math(tree, "MULTIPLY", scaled, slope)
        tree.links.new(_math(tree, "ADD", channel, delta), combine.inputs[name])
    tree.links.new(alpha, combine.inputs["Alpha"])
    return combine.outputs["Image"]
