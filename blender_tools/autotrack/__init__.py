"""Camera tracking of a movie clip with plain bpy functions: the solve, its
verdict, the rolling shutter and the export. Each tool package states its
results in its own summary module.

track_clip is the entry point. It loads bpy on first use, so the pure
modules (verdict, shutter) import outside Blender.
"""

__all__ = ["track_clip"]


def __getattr__(name):
    if name == "track_clip":
        from .pipeline import track_clip

        return track_clip
    raise AttributeError(name)
