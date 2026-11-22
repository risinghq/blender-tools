"""The plate's shutter measured from its frames and the tracks' motion, and
stored on the scene for the render's motion blur."""

import numpy as np

from blender_tools.footage import plate_frames, to_srgb
from blender_tools.lens_maps import sequence_files

from .motion_blur import MOVING, STILL, blur_length, shutter
from .scene import SHUTTER_KEY, store, stored

FRAMES = 12
# Blender's default and film's half-open shutter, for a clip that gives
# nothing to measure.
ASSUMED = 0.5


def motion(clip):
    """{frame: (dx, dy)}, the median motion of the live markers in pixels
    per frame, y up, on each frame with a marker on both neighbours."""
    size = np.array(clip.size, float)
    steps = {}
    for track in clip.tracking.tracks:
        at = {m.frame: np.array(m.co) * size for m in track.markers if not m.mute}
        for frame in at:
            if frame - 1 in at and frame + 1 in at:
                steps.setdefault(frame, []).append((at[frame + 1] - at[frame - 1]) / 2)
    return {frame: np.median(moves, axis=0) for frame, moves in steps.items()}


def _centre(image):
    """The middle half of image each way, where the lens is sharpest and
    the frame edge is far."""
    height, width = image.shape
    return image[height // 4 : -height // 4, width // 4 : -width // 4]


def measure(clip):
    """The shutter of clip, an image sequence: each of up to FRAMES moving
    frames spread over the clip against the nearest still frame. None when
    the clip has no moving or no still frame, or no blur it can read."""
    moves = motion(clip)
    speed = {frame: float(np.hypot(*v)) for frame, v in moves.items()}
    still = [f for f, s in speed.items() if s < STILL]
    moving = sorted(f for f, s in speed.items() if s > MOVING)
    if not still or not moving:
        return None
    picks = sorted({moving[int(round(i))] for i in np.linspace(0, len(moving) - 1, FRAMES)})
    files, reader, _ = plate_frames(clip)

    def display(frame):
        pixels = reader.read(files[frame - clip.frame_start])
        return _centre(to_srgb(pixels).mean(axis=2))

    samples = []
    for frame in picks:
        reference = min(still, key=lambda f: abs(f - frame))
        dx, dy = moves[frame]
        length = blur_length(display(frame), display(reference), np.arctan2(dy, dx))
        if length is not None:
            samples.append((length, speed[frame]))
    found = shutter(samples)
    if found is None:
        return None
    median, quartiles = found
    return {
        "frames": picks,
        "shutter": round(median, 3),
        "quartiles": [round(q, 3) for q in quartiles],
    }


def plate_shutter(scene, clip):
    """The shutter stored on scene for clip's footage, measured and stored
    when none is or the footage changed. Its shutter is ASSUMED, and
    measured false, for a movie clip or one that gives nothing to
    measure."""
    footage = str(sequence_files(clip)[0].resolve()) if clip.source == "SEQUENCE" else None
    found = stored(scene, SHUTTER_KEY)
    if found is None or found.get("footage") != footage:
        measured = measure(clip) if footage else None
        found = {"footage": footage, "measured": measured is not None}
        found.update(measured or {"shutter": ASSUMED})
        store(scene, SHUTTER_KEY, found)
    return found


def apply_shutter(scene, clip):
    """Motion blur at the plate's shutter, off for a plate that reads as
    sharp. Returns the stored shutter."""
    found = plate_shutter(scene, clip)
    scene.render.use_motion_blur = found["shutter"] > 0
    if found["shutter"] > 0:
        scene.render.motion_blur_shutter = found["shutter"]
    return found
