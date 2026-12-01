"""Camera tracking of a movie clip with plain bpy functions.

track_clip is the entry point. It loads bpy on first use, so the pure
modules (verdict, geometry, options) import outside Blender.
"""

__all__ = ["track_clip"]


def __getattr__(name):
    if name == "track_clip":
        from .pipeline import track_clip

        return track_clip
    raise AttributeError(name)
