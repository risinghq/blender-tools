"""The image pinned to a plane track: loading it, the light on each plane
over the clip, the compositor that lays every plane track's image over the
clip in that light, and the preview of that."""

import re
import tempfile
from pathlib import Path

import bpy
import numpy as np

from ..core.grid import numbered_grid
from ..core.scene import tag, tagged
from ..core.sheet import (
    changed,
    clip_render,
    render_sheet,
    render_tile,
    sheet_frames,
    write_video,
)

INSERTS = "planar inserts"
PREVIEW_PERCENTAGE = 50
# The plate shrunk to this many pixels across and blurred by LIGHT_BLUR of
# them keeps the light on a surface, a shadow or a falloff, and loses its
# print, at any render size.
LIGHT_WIDTH = 96
LIGHT_BLUR = 4
# The light on a plane at this percentile of its pixels over the clip is
# the light the insert shows its own colours in: the plane where it is lit.
LIT_PERCENTILE = 95
LIT_PERCENTAGE = 25
STILLS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".bmp", ".webp", ".tga"}


def _numbered(path):
    """The files of the image sequence path starts, or [path]."""
    match = re.fullmatch(r"(.*?)(\d+)", path.stem)
    if match is None:
        return [path]
    head, digits = match.groups()
    files = []
    number = int(digits)
    while (step := path.with_name(f"{head}{number:0{len(digits)}d}{path.suffix}")).is_file():
        files.append(step)
        number += 1
    return files or [path]


def insert_refusal(path):
    """Why path cannot be an insert, or None."""
    path = Path(path)
    if path.is_dir():
        if not any(p.suffix.lower() in STILLS for p in path.iterdir()):
            return f"{path} holds no images"
        return None
    if not path.is_file():
        return f"{path} does not exist"
    return None


def load_insert(path):
    """The Blender image at path, a still, a video, the first image of a
    numbered sequence or a folder of one, and what the report says of it.
    Without a path, a numbered grid packed into the file."""
    if path is None:
        image = numbered_grid()
        return image, {"kind": "grid", "frames": 1, "size": list(image.size)}
    path = Path(path)
    files = [path]
    if path.is_dir():
        files = sorted(p for p in path.iterdir() if p.suffix.lower() in STILLS)
        files = _numbered(files[0])
    elif path.suffix.lower() in STILLS:
        files = _numbered(path)
    image = bpy.data.images.load(str(files[0]), check_existing=False)
    size = list(image.size)
    if size[0] == 0:
        bpy.data.images.remove(image)
        raise ValueError(f"Blender cannot read {path}")
    if image.source == "MOVIE":
        kind, frames = "video", image.frame_duration
    elif len(files) > 1:
        image.source = "SEQUENCE"
        kind, frames = "sequence", len(files)
    else:
        kind, frames = "still", 1
    return image, {"kind": kind, "path": str(path), "frames": frames, "size": size}


def play(user, frames, first):
    """Set an image user to play frames images from the scene frame first."""
    user.frame_duration = frames
    user.frame_start = first
    user.frame_offset = 0
    user.use_auto_refresh = frames > 1


def _hide(socket, failed, first, last):
    """Key socket, an Alpha Over factor, to 0 on the failed frames and to 1
    on the others. Every frame next to a change gets a key, so the curve is
    flat between keys and exact on each frame."""
    failed = set(failed)
    keyed = {f + d for f in failed for d in (-1, 0, 1)}
    for frame in sorted(f for f in keyed if first <= f <= last):
        socket.default_value = 0.0 if frame in failed else 1.0
        socket.keyframe_insert("default_value", frame=frame)


def _sized(tree, socket):
    """socket scaled to the render size."""
    node = tree.nodes.new("CompositorNodeScale")
    node.inputs["Type"].default_value = "Render Size"
    tree.links.new(socket, node.inputs["Image"])
    return node.outputs["Image"]


def _light(tree, clip, plate):
    """The luminance of plate, clip's frames, at the render size with its
    print blurred away: the light on each surface."""
    nodes, links = tree.nodes, tree.links
    small = nodes.new("CompositorNodeScale")
    small.inputs["Type"].default_value = "Absolute"
    small.inputs["X"].default_value = LIGHT_WIDTH
    small.inputs["Y"].default_value = round(LIGHT_WIDTH * clip.size[1] / clip.size[0])
    blur = nodes.new("CompositorNodeBlur")
    blur.inputs["Size"].default_value = (LIGHT_BLUR, LIGHT_BLUR)
    grey = nodes.new("CompositorNodeRGBToBW")
    links.new(plate, small.inputs["Image"])
    links.new(small.outputs["Image"], blur.inputs["Image"])
    links.new(_sized(tree, blur.outputs["Image"]), grey.inputs["Image"])
    return grey.outputs["Val"]


def _deform(tree, clip, obj, plane, shutter=0.0):
    """The plane track's deform, blurred over shutter, a fraction of a
    frame, as the camera blurred the plate."""
    node = tree.nodes.new("CompositorNodePlaneTrackDeform")
    node.clip = clip
    node.tracking_object = obj
    node.plane_track_name = plane
    node.inputs["Motion Blur"].default_value = shutter > 0
    if shutter > 0:
        node.inputs["Shutter"].default_value = shutter
    return node


def _lit(tree, image, light, level):
    """image, premultiplied, darkened where light falls under level."""
    nodes, links = tree.nodes, tree.links
    ratio = nodes.new("ShaderNodeMath")
    ratio.operation = "DIVIDE"
    ratio.inputs[1].default_value = level
    ratio.use_clamp = True
    shade = nodes.new("ShaderNodeMix")
    shade.data_type = "RGBA"
    shade.blend_type = "MULTIPLY"
    shade.inputs["Factor"].default_value = 1.0
    links.new(light, ratio.inputs[0])
    links.new(image, shade.inputs["A"])
    links.new(ratio.outputs[0], shade.inputs["B"])
    return shade.outputs["Result"]


def _linear(srgb):
    return np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)


def lit_levels(scene, clip, planes):
    """The light on each plane track in planes, as compositor takes them,
    where it is lit: LIT_PERCENTILE of its pixels over the frames it holds
    on, or None for a plane on no frame's screen."""
    levels = []
    first, last = clip.frame_start, clip.frame_start + clip.frame_duration - 1
    width = round(scene.render.resolution_x * LIT_PERCENTAGE / 100)
    for obj, plane, _, failed in planes:
        tree = bpy.data.node_groups.new("blender-tools plane light", "CompositorNodeTree")
        tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        movie = tree.nodes.new("CompositorNodeMovieClip")
        movie.clip = clip
        mask = _deform(tree, clip, obj, plane)
        both = tree.nodes.new("CompositorNodeCombineColor")
        tree.links.new(_light(tree, clip, movie.outputs["Image"]), both.inputs["Red"])
        tree.links.new(_sized(tree, mask.outputs["Plane"]), both.inputs["Green"])
        tree.links.new(both.outputs["Image"], tree.nodes.new("NodeGroupOutput").inputs[0])
        frames = [f for f in sheet_frames(first, last) if f not in set(failed)]
        lit = []
        try:
            with (
                clip_render(scene, clip, tree),
                changed([(scene.render, "resolution_percentage", LIT_PERCENTAGE)]),
                tempfile.TemporaryDirectory() as folder,
            ):
                for frame in frames:
                    tile = render_tile(scene, frame, folder, width)
                    lit.append(tile[..., 0][tile[..., 1] > 0.5])
        finally:
            bpy.data.node_groups.remove(tree)
        lit = np.concatenate(lit) if lit else np.empty(0)
        levels.append(float(np.percentile(_linear(lit), LIT_PERCENTILE)) if lit.size else None)
    return levels


def compositor(clip, planes, levels, shutter):
    """The node group that lays the image of each plane track in planes,
    (tracking object name, plane track name, insert frames, failed frames),
    over the clip, both scaled to the render size, and hides it on its failed
    frames. Where the light on the plane falls under its level in levels, as
    lit_levels measures them, a shadow or a falloff, it darkens the image
    as much. The image moves blurred over shutter, the plate's, as
    plate_shutter measures it. It replaces the one made before, and keeps a fake user so the
    file keeps it while no scene uses it."""
    for old in tagged(INSERTS, bpy.data.node_groups):
        bpy.data.node_groups.remove(old)
    tree = tag(bpy.data.node_groups.new("Planar inserts", "CompositorNodeTree"), INSERTS)
    tree.use_fake_user = True
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    nodes, links = tree.nodes, tree.links
    movie = nodes.new("CompositorNodeMovieClip")
    movie.clip = clip
    below = _sized(tree, movie.outputs["Image"])
    light = _light(tree, clip, movie.outputs["Image"])
    last = clip.frame_start + clip.frame_duration - 1
    for (obj, plane, frames, failed), level in zip(planes, levels, strict=True):
        track = clip.tracking.objects[obj].plane_tracks[plane]
        image = nodes.new("CompositorNodeImage")
        image.image = track.image
        play(image, frames, clip.frame_start)
        deform = _deform(tree, clip, obj, plane, shutter)
        links.new(image.outputs["Image"], deform.inputs["Image"])
        insert = _sized(tree, deform.outputs["Image"])
        if level:
            insert = _lit(tree, insert, light, level)
        over = nodes.new("CompositorNodeAlphaOver")
        links.new(below, over.inputs["Background"])
        links.new(insert, over.inputs["Foreground"])
        _hide(over.inputs["Factor"], failed, clip.frame_start, last)
        below = over.outputs["Image"]
    links.new(below, nodes.new("NodeGroupOutput").inputs[0])
    return tree


def preview(scene, clip, tree, video_path, sheet_path, percentage=PREVIEW_PERCENTAGE):
    """Render the clip through tree as a video at percentage of its size and
    as a contact sheet. Returns the frames the sheet shows."""
    with clip_render(scene, clip, tree):
        write_video(scene, video_path, percentage)
        return render_sheet(scene, sheet_path)
