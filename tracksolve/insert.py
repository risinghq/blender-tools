"""The image pinned to a plane track: loading it, the compositor that lays
every plane track's image over the clip, and the preview of that."""

import re
from pathlib import Path

import bpy

from blender_tools.grid import numbered_grid
from blender_tools.sheet import clip_render, render_sheet, write_video

from .scene import tag, tagged

INSERTS = "planar inserts"
PREVIEW_PERCENTAGE = 50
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


def compositor(clip, planes):
    """The node group that lays the image of each plane track in planes,
    (tracking object name, plane track name, insert frames, failed frames),
    over the clip, both scaled to the render size, and hides it on its failed
    frames. It replaces the one made before, and keeps a fake user so the
    file keeps it while no scene uses it."""
    for old in tagged(INSERTS, bpy.data.node_groups):
        bpy.data.node_groups.remove(old)
    tree = tag(bpy.data.node_groups.new("Planar inserts", "CompositorNodeTree"), INSERTS)
    tree.use_fake_user = True
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    nodes, links = tree.nodes, tree.links
    movie = nodes.new("CompositorNodeMovieClip")
    movie.clip = clip
    fit = nodes.new("CompositorNodeScale")
    fit.inputs["Type"].default_value = "Render Size"
    links.new(movie.outputs["Image"], fit.inputs["Image"])
    below = fit.outputs["Image"]
    last = clip.frame_start + clip.frame_duration - 1
    for i, (obj, plane, frames, failed) in enumerate(planes, start=1):
        track = clip.tracking.objects[obj].plane_tracks[plane]
        image = nodes.new("CompositorNodeImage")
        image.image = track.image
        play(image, frames, clip.frame_start)
        deform = nodes.new("CompositorNodePlaneTrackDeform")
        deform.clip = clip
        deform.tracking_object = obj
        deform.plane_track_name = plane
        sized = nodes.new("CompositorNodeScale")
        sized.inputs["Type"].default_value = "Render Size"
        over = nodes.new("CompositorNodeAlphaOver")
        links.new(image.outputs["Image"], deform.inputs["Image"])
        links.new(deform.outputs["Image"], sized.inputs["Image"])
        links.new(below, over.inputs["Background"])
        links.new(sized.outputs["Image"], over.inputs["Foreground"])
        _hide(over.inputs["Factor"], failed, clip.frame_start, last)
        below = over.outputs["Image"]
        for row, node in enumerate((image, deform, sized, over)):
            node.location = (260 * i, -220 * row)
    out = nodes.new("NodeGroupOutput")
    links.new(below, out.inputs[0])
    movie.location, fit.location = (0, 0), (0, -220)
    out.location = (260 * (len(planes) + 1), 0)
    return tree


def preview(scene, clip, tree, video_path, sheet_path, percentage=PREVIEW_PERCENTAGE):
    """Render the clip through tree as a video at percentage of its size and
    as a contact sheet. Returns the frames the sheet shows."""
    with clip_render(scene, clip, tree):
        write_video(scene, video_path, percentage)
        return render_sheet(scene, sheet_path)
