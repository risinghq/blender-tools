"""The Movie Clip Editor context and every bpy.ops call the tracker makes."""

from contextlib import contextmanager

import bpy
import numpy as np
from mathutils.geometry import convex_hull_2d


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

    @property
    def tracks(self):
        """The point tracks of the active tracking object, which every
        operator here works on."""
        return self.clip.tracking.objects.active.tracks

    def _select(self, chosen):
        names = {t.name for t in chosen}
        for track in self.tracks:
            track.select = track.name in names
        for plane in self.clip.tracking.objects.active.plane_tracks:
            plane.select = False

    def detect(self, frame, threshold, min_distance, margin, inside=None, keep=None):
        """Add the features found on frame and return their tracks.

        inside, a polygon in pixels from the bottom left, limits them to its
        convex outline. keep, given their pixels as an (N, 2) array, returns
        the mask of those to add.

        Blender names each track it adds by trying Track.001, Track.002 and
        on against every track of the object, so adding n tracks to N costs
        about n(N + n)^2: 1266 features of a 640x360 frame take 2.1 s on an
        empty object and 4.8 s on one with 412 tracks. So the features are
        found on an empty scratch object, inside the outline only, and only
        the kept ones are added."""
        self.goto(frame)
        found = self._find(frame, threshold, min_distance, margin, inside)
        if keep is not None and len(found):
            found = found[np.asarray(keep(found), bool)]
        return self._add(frame, found)

    def _find(self, frame, threshold, min_distance, margin, inside):
        tracking = self.clip.tracking
        active = tracking.objects.active
        scratch = tracking.objects.new("detect")
        tracking.objects.active = scratch
        try:
            with self._outline(frame, inside), bpy.context.temp_override(**self.override):
                bpy.ops.clip.detect_features(
                    placement="FRAME" if inside is None else "INSIDE_GPENCIL",
                    threshold=threshold,
                    min_distance=min_distance,
                    margin=margin,
                )
            co = [tuple(t.markers.find_frame(frame, exact=True).co) for t in scratch.tracks]
        finally:
            tracking.objects.active = active
            tracking.objects.remove(scratch)
        return np.array(co, float).reshape(-1, 2) * self.clip.size

    def _add(self, frame, pixels):
        added = []
        for x, y in pixels:
            track = self.tracks.new(frame=frame)
            track.markers.find_frame(frame, exact=True).co = (
                x / self.clip.size[0],
                y / self.clip.size[1],
            )
            added.append(track)
        return added

    @contextmanager
    def _outline(self, frame, polygon):
        """The clip's annotation replaced by one stroke around polygon's
        convex outline while the block runs. Annotation points are in 0..1
        of the frame."""
        if polygon is None:
            yield
            return
        polygon = [tuple(p) for p in polygon]
        polygon = [polygon[i] for i in convex_hull_2d(polygon)]
        kept = self.clip.annotation
        outline = bpy.data.annotations.new("detect outline")
        stroke = outline.layers.new("outline", set_active=True).frames.new(frame).strokes.new()
        stroke.points.add(len(polygon))
        for point, (x, y) in zip(stroke.points, polygon, strict=True):
            point.co = (x / self.clip.size[0], y / self.clip.size[1], 0.0)
        self.clip.annotation = outline
        try:
            yield
        finally:
            self.clip.annotation = kept
            bpy.data.annotations.remove(outline)

    def track(self, tracks, frame, directions=(False, True)):
        """Track tracks from frame to both ends of the clip, or to the ends
        directions names: False forwards, True backwards."""
        for backwards in directions:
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

    def plane_track(self, tracks, frame):
        """Blender's plane track through tracks, made on frame, which
        Blender then carries over the clip by the tracks' motion."""
        planes = self.clip.tracking.objects.active.plane_tracks
        before = {p.name for p in planes}
        self.goto(frame)
        self._select(tracks)
        with bpy.context.temp_override(**self.override):
            bpy.ops.clip.create_plane_track()
        return next(p for p in planes if p.name not in before)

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
