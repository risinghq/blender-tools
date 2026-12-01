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


def _collection(id_data):
    return {
        bpy.types.MovieClip: "movieclips",
        bpy.types.Image: "images",
        bpy.types.Object: "objects",
    }[type(id_data)]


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
        for raw in paths:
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
        for raw in paths:
            absolute = bpy.path.abspath(raw, library=id_data.library)
            if not os.path.exists(absolute):
                raise ValueError(f"{id_data.name} reads {absolute}, which is missing here")
