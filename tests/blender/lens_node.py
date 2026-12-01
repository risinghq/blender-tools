"""Set a solved clip's distortion, or check bin/lens's maps of it.

blender -b SOLVED.blend -P lens_node.py -- set OUT.blend K1 K2 K3 [DX DY]
blender -b SOLVED.blend -P lens_node.py -- compare REPORT.json SCRATCH

set gives the clip's polynomial lens the coefficients, moves its
principal point by DX and DY pixels, and saves the file to OUT.blend.
compare reads the ST-maps REPORT.json names back from their EXR files
and prints "LENS " and the distance in pixels a grid of points lands
from where it started through the undistort map after the
redistort map, and the distance from the maps to Blender's Movie
Distortion node in each direction: an image whose pixels hold their own
position, through the node, holds the map. The node's output is the
source frame, so the undistort map is compared on the source's part of
the canvas, and points within EDGE pixels of the border are left out,
where the node clamps its samples.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender_tools.core import lens as lenses  # noqa: E402
from blender_tools.core.lens_maps import clip_lens, read_image  # noqa: E402

EDGE = 2


def set_lens(clip, out, k1, k2, k3, dx=0, dy=0):
    camera = clip.tracking.camera
    camera.distortion_model = "POLYNOMIAL"
    camera.k1, camera.k2, camera.k3 = float(k1), float(k2), float(k3)
    x, y = camera.principal_point_pixels
    camera.principal_point_pixels = (x + float(dx), y + float(dy))
    bpy.ops.wm.save_as_mainfile(filepath=out)


def _map(path):
    pixels, image = read_image(path)
    bpy.data.images.remove(image)
    return pixels[..., :2]


def _through_node(scene, clip, kind, scratch):
    width, height = clip.size
    xs, ys = np.meshgrid((np.arange(width) + 0.5) / width, (np.arange(height) + 0.5) / height)
    ramp = bpy.data.images.new("ramp", width, height, float_buffer=True)
    ramp.colorspace_settings.name = "Non-Color"
    ramp.pixels.foreach_set(
        np.stack([xs, ys, np.zeros_like(xs), np.ones_like(xs)], -1).astype(np.float32).ravel()
    )
    tree = bpy.data.node_groups.new(kind, "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    scene.compositing_node_group = tree
    source = tree.nodes.new("CompositorNodeImage")
    source.image = ramp
    node = tree.nodes.new("CompositorNodeMovieDistortion")
    node.clip = clip
    node.inputs["Type"].default_value = kind
    out = tree.nodes.new("NodeGroupOutput")
    tree.links.new(source.outputs["Image"], node.inputs["Image"])
    tree.links.new(node.outputs["Image"], out.inputs[0])
    settings = scene.render.image_settings
    settings.file_format, settings.color_depth, settings.color_mode = "OPEN_EXR", "32", "RGBA"
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.render.filepath = str(Path(scratch) / f"node-{kind}.exr")
    bpy.ops.render.render(write_still=True)
    pixels, image = read_image(scene.render.filepath)
    bpy.data.images.remove(image)
    return pixels


def compare(scene, clip, report_path, scratch):
    report = json.loads(Path(report_path).read_text())
    lens = clip_lens(clip)
    width, height = lens.size
    undistort = _map(report["maps"]["undistort"])
    redistort = _map(report["maps"]["redistort"])
    canvas_width, canvas_height = undistort.shape[1], undistort.shape[0]
    pad = ((canvas_width - width) // 2, (canvas_height - height) // 2)
    trip = lenses.round_trip(undistort, redistort, lens.size)
    ours = {
        "Undistort": undistort[pad[1] : pad[1] + height, pad[0] : pad[0] + width],
        "Distort": (redistort * (canvas_width, canvas_height) - pad) / (width, height),
    }
    node = {}
    for kind, st in ours.items():
        theirs = _through_node(scene, clip, kind, scratch)
        inside = (
            (theirs[..., 3] > 0.999)
            & np.all(st * (width, height) > EDGE, axis=-1)
            & np.all(st * (width, height) < np.array([width, height]) - EDGE, axis=-1)
        )
        distance = np.linalg.norm((theirs[..., :2] - st) * (width, height), axis=-1)[inside]
        node[kind] = {
            "rms": float(np.sqrt(np.mean(distance**2))),
            "worst": float(distance.max()),
            "pixels": int(inside.sum()),
        }
    print(
        "LENS "
        + json.dumps(
            {
                "round_trip": {"rms": float(np.sqrt(np.mean(trip**2))), "worst": float(trip.max())},
                "node": node,
                "sizes": {
                    "undistort": list(undistort.shape[:2]),
                    "redistort": list(redistort.shape[:2]),
                },
            }
        )
    )


def main():
    args = sys.argv[sys.argv.index("--") + 1 :]
    scene = bpy.context.scene
    {"set": set_lens, "compare": lambda clip, *rest: compare(scene, clip, *rest)}[args[0]](
        scene.active_clip, *args[1:]
    )


main()
