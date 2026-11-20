"""Feature detection, tracking and the set of tracks the solver may use."""

import math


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


def _crowded(new, alive, frame, size, min_distance):
    taken = [pixel(t, frame, size) for t in alive]
    crowded = []
    for track in new:
        x, y = pixel(track, frame, size)
        if any(math.hypot(x - u, y - v) < min_distance for u, v in taken):
            crowded.append(track)
    return crowded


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
        new = editor.detect(frame, o["detect_threshold"], o["min_distance"], o["margin"])
        crowded = _crowded(new, alive, frame, clip.size, o["min_distance"])
        # A deleted track's Python object dangles, so filter before deleting.
        names = {t.name for t in crowded}
        new = [t for t in new if t.name not in names]
        editor.delete(crowded)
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
