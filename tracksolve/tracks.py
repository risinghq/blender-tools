"""Feature detection, tracking and the set of tracks the solver may use."""

from functools import partial

import numpy as np


def live_at(track, frame):
    marker = track.markers.find_frame(frame, exact=True)
    return marker is not None and not marker.mute


def pixel(track, frame, size):
    co = track.markers.find_frame(frame, exact=True).co
    return co[0] * size[0], co[1] * size[1]


def live_frames(track):
    return [m.frame for m in track.markers if not m.mute]


def live_counts(tracks, first, last):
    counts = [0] * (last - first + 1)
    for track in tracks:
        for frame in live_frames(track):
            if first <= frame <= last:
                counts[frame - first] += 1
    return counts


def clear_of(pixels, alive, frame, size, min_distance):
    """Mask of pixels, an (N, 2) array, at least min_distance from every
    track in alive on frame."""
    if not alive:
        return np.ones(len(pixels), bool)
    taken = np.array([pixel(t, frame, size) for t in alive])
    return np.linalg.norm(pixels[:, None] - taken[None], axis=-1).min(axis=1) >= min_distance


def detect_and_track(editor, first, last, o, log):
    """Detect features every detect_every frames and track each batch.

    Features within min_distance of a track already live on the frame are
    discarded, so later batches fill only the parts of the view that lost
    their tracks. Returns one entry per batch.
    """
    clip = editor.clip
    batches = []
    for frame in range(first, last + 1, o["detect_every"]):
        alive = [t for t in clip.tracking.tracks if live_at(t, frame)]
        new = editor.detect(
            frame,
            o["detect_threshold"],
            o["min_distance"],
            o["margin"],
            keep=partial(
                clear_of, alive=alive, frame=frame, size=clip.size, min_distance=o["min_distance"]
            ),
        )
        editor.track(new, frame)
        batches.append({"frame": frame, "live": len(alive), "added": len(new)})
        log(f"frame {frame}: {len(alive)} live, {len(new)} added")
    return batches


def drop_short(editor, min_length):
    short = [t for t in editor.clip.tracking.tracks if len(live_frames(t)) < min_length]
    editor.delete(short)
    return len(short)


class Exclusions:
    """Tracks kept out of the solve by muting all their markers.

    Muting keeps a track's markers so a later round can put it back.
    """

    def __init__(self, tracks):
        self.tracks = tracks
        self.saved = {}

    @property
    def names(self):
        return set(self.saved)

    def used(self):
        return [t for t in self.tracks if t.name not in self.saved]

    def exclude(self, tracks):
        for track in tracks:
            self.saved[track.name] = [m.mute for m in track.markers]
            for marker in track.markers:
                marker.mute = True

    def restore(self, keep):
        """Put back every excluded track whose name is not in keep."""
        for name in self.names - set(keep):
            track = self.tracks[name]
            for marker, mute in zip(track.markers, self.saved.pop(name), strict=True):
                marker.mute = mute
