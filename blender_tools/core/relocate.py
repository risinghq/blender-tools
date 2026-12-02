"""The files an open .blend reads from outside itself, and the same .blend
pointed at copies of them on another host.

external() runs where the .blend was made and names what to send: a movie
or image file, the folder of an image sequence, a simulation's cache
folder. apply() runs in the copy on the other host, once the sent paths
are there, and points each owner at its copy.
"""

import os
from pathlib import Path

import bpy

SEQUENCES = ("SEQUENCE", "TILED")


def _owners():
    """(id, RNA path from the id, kind) for each external path this module
    can send. kind is "file", "member" for a file whose whole folder goes,
    or "folder"."""
    for clip in bpy.data.movieclips:
        yield clip, "filepath", "member" if clip.source == "SEQUENCE" else "file"
    for image in bpy.data.images:
        if image.packed_file is None and image.source in ("FILE", "MOVIE", *SEQUENCES):
            yield image, "filepath", "member" if image.source in SEQUENCES else "file"
    for obj in bpy.data.objects:
        for modifier in obj.modifiers:
            if modifier.type == "FLUID" and modifier.fluid_type == "DOMAIN":
                path = f'modifiers["{modifier.name}"].domain_settings.cache_directory'
                yield obj, path, "folder"
    for tree in bpy.data.node_groups:
        for node in tree.nodes:
            if node.bl_idname.startswith("GeometryNodeImport"):
                yield from _import_path(tree, node.inputs["Path"])


def _import_path(tree, socket):
    """The owner of a Geometry Nodes import's path: the socket's own value,
    or the Format of a Format String that builds a per-frame name in one
    folder, so the whole folder goes."""
    if not socket.is_linked:
        yield tree, f"{socket.path_from_id()}.default_value", "file"
        return
    source = socket.links[0].from_node
    if source.bl_idname == "FunctionNodeFormatString":
        yield tree, f"{source.inputs['Format'].path_from_id()}.default_value", "member"


def _collection(id_data):
    if isinstance(id_data, bpy.types.NodeTree):
        return "node_groups"
    return {
        bpy.types.MovieClip: "movieclips",
        bpy.types.Image: "images",
        bpy.types.Object: "objects",
    }[type(id_data)]


def _point_caches(obj):
    for system in obj.particle_systems:
        yield system.point_cache
    for modifier in obj.modifiers:
        cache = getattr(modifier, "point_cache", None)
        if cache is not None:
            yield cache


def _unread(id_data):
    """The path file_path_map names for id_data that it never reads: a
    point cache's default disk folder, listed even when every cache of the
    object keeps its frames in the .blend, as a liquid domain's particles
    do."""
    if not isinstance(id_data, bpy.types.Object):
        return set()
    if any(cache.use_disk_cache for cache in _point_caches(id_data)):
        return set()
    return {f"//blendcache_{Path(bpy.data.filepath).stem}/"}


def external():
    """Each external path of the open file as {collection, name, path, send,
    file}: send is the absolute path to copy over, file the name inside it
    the owner reads, "" for the path itself.

    Raises ValueError for a path the file reads that is missing here, or
    that no owner above holds, such as a linked library: the copy would
    render without it."""
    entries, covered = [], set()
    for id_data, path, kind in _owners():
        raw = id_data.path_resolve(path)
        if not raw:
            continue
        covered.add((id_data, raw))
        absolute = Path(os.path.normpath(bpy.path.abspath(raw, library=id_data.library)))
        send, name = (absolute.parent, absolute.name) if kind == "member" else (absolute, "")
        if not send.exists():
            raise ValueError(f"{id_data.name} reads {absolute}, which is missing")
        entries.append(
            {
                "collection": _collection(id_data),
                "name": id_data.name,
                "path": path,
                "send": str(send),
                "file": name,
            }
        )
    for id_data, paths in bpy.data.file_path_map(include_libraries=True).items():
        for raw in paths - _unread(id_data):
            if (id_data, raw) not in covered:
                raise ValueError(f"{id_data.name} reads {raw}, which cannot be sent")
    return entries


def apply(entries, copies):
    """Point each entry's owner at its copy: copies maps an entry's send
    path to where it was copied. Raises ValueError when a path the file
    reads is still missing afterwards."""
    for entry in entries:
        id_data = getattr(bpy.data, entry["collection"])[entry["name"]]
        target = Path(copies[entry["send"]]) / entry["file"]
        holder, _, attribute = entry["path"].rpartition(".")
        owner = id_data.path_resolve(holder) if holder else id_data
        setattr(owner, attribute, str(target))
    for id_data, paths in bpy.data.file_path_map(include_libraries=True).items():
        for raw in paths - _unread(id_data):
            absolute = bpy.path.abspath(raw, library=id_data.library)
            if not os.path.exists(absolute):
                raise ValueError(f"{id_data.name} reads {absolute}, which is missing here")
