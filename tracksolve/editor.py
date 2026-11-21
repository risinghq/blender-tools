"""The Movie Clip Editor context and every bpy.ops call the tracker makes."""

import bpy


def _clip_area():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "CLIP_EDITOR":
                return window, area
    window = bpy.context.window_manager.windows[0]
    area = window.screen.areas[0]
    area.type = "CLIP_EDITOR"
    return window, area


class ClipEditor:
    """A clip editor showing one clip, with the operators run inside it.

    Uses the first open clip editor, or turns the first area of the first
    window into one, which is what a background session needs.
    """

    def __init__(self, clip):
        self.clip = clip
        window, self.area = _clip_area()
        self.space = self.area.spaces.active
        self.space.clip = clip
        self.space.mode = "TRACKING"
        region = next(r for r in self.area.regions if r.type == "WINDOW")
        self.override = {
            "window": window,
            "screen": window.screen,
            "area": self.area,
            "region": region,
        }

    def snapshot(self):
        """A copy of the clip, its tracks and its solve as they are now."""
        return self.clip.copy()

    def discard(self, copy):
        if copy is not None:
            bpy.data.movieclips.remove(copy)

    def replace_clip(self, clip):
        """Put clip, a copy of this editor's clip, everywhere the clip is
        used, remove the clip, and give the copy its name."""
        old, name = self.clip, self.clip.name
        old.user_remap(clip)
        bpy.data.movieclips.remove(old)
        clip.name = name
        self.clip = self.space.clip = clip

    def goto(self, frame):
        bpy.context.scene.frame_set(frame)
        # In background mode the clip editor does not follow the scene frame.
        self.space.clip_user.frame_current = frame

    def _select(self, chosen):
        names = {t.name for t in chosen}
        for track in self.clip.tracking.tracks:
            track.select = track.name in names

    def detect(self, frame, threshold, min_distance, margin):
        """Add features on frame and return the new tracks."""
        tracks = self.clip.tracking.tracks
        before = {t.name for t in tracks}
        self.goto(frame)
        self._select([])
        with bpy.context.temp_override(**self.override):
            bpy.ops.clip.detect_features(
                placement="FRAME",
                threshold=threshold,
                min_distance=min_distance,
                margin=margin,
            )
        return [t for t in tracks if t.name not in before]

    def track(self, tracks, frame):
        """Track tracks from frame to both ends of the clip."""
        for backwards in (False, True):
            self.goto(frame)
            self._select(tracks)
            with bpy.context.temp_override(**self.override):
                bpy.ops.clip.track_markers(backwards=backwards, sequence=True)

    def delete(self, tracks):
        if not tracks:
            return
        self._select(tracks)
        with bpy.context.temp_override(**self.override):
            bpy.ops.clip.delete_track()

    def solve(self):
        """Solve the camera; returns Blender's message when it cannot, else None."""
        try:
            with bpy.context.temp_override(**self.override):
                bpy.ops.clip.solve_camera()
        except RuntimeError as e:
            return str(e).removeprefix("Error: ").strip()
        return None


def save_blend(path):
    """Write the open file to path with paths relative to it.

    Refuses while a clip does not resolve: a clip that does not load is
    stored as 256x256, which corrupts its focal length in millimetres.
    """
    lost = [c.name for c in bpy.data.movieclips if c.size[0] == 0]
    if lost:
        raise ValueError(f"not saving: Blender cannot read the clip {', '.join(lost)}")
    bpy.ops.wm.save_as_mainfile(filepath=str(path), relative_remap=True)
