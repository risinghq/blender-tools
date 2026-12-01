"""Measure a solved .blend of the ground clip against the fixture's truth.

blender -b SOLVED.blend -P measure_ground.py -- TRUTH_JSON

Prints "GROUND " and JSON. Each track the solve or Densify placed is
placed again by triangulating its markers through the true cameras, which
puts it on the true ground or above it whatever the solve did. When the
scene has a surface, it also compares the scene's camera with the true one
on every frame, and when it has dropped cubes, where each cube is on the
last frame.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender_tools.core.fixtures import MARKER_PAD  # noqa: E402
from blender_tools.core.lens import Lens  # noqa: E402
from blender_tools.tracksolve import rays  # noqa: E402
from blender_tools.tracksolve.scene import marker_pixels, solved_points  # noqa: E402

ON_GROUND = 0.03
ABOVE_GROUND = 0.08


def true_lens(truth, size):
    focal = truth["lens"] / truth["sensor"] * size[0]
    return Lens("POLYNOMIAL", focal, (size[0] / 2, size[1] / 2), tuple(size))


def true_point(clip, truth, name):
    """The track's point triangulated through the true cameras, or None."""
    seen = {f: p for f, p in marker_pixels(clip, name).items() if str(f) in truth["frames"]}
    frames = sorted(seen)
    found = rays.triangulate(
        [np.array(truth["frames"][str(f)]) for f in frames],
        true_lens(truth, clip.size),
        [seen[f] for f in frames],
    )
    return None if found is None else found[0]


def tracks_by_truth(scene, clip, truth):
    heights = {}
    for name in solved_points(scene, clip):
        point = true_point(clip, truth, name)
        if point is not None:
            heights[name] = point[2]
    tracks = [t for t in clip.tracking.tracks if t.has_bundle]
    return {
        "ground": sorted(n for n, z in heights.items() if abs(z) < ON_GROUND),
        "raised": sorted(n for n, z in heights.items() if z > ABOVE_GROUND),
        "markers": [marker_track(clip, tracks, truth, x, y) for x, y in truth["markers"]],
        "marker_pixels": marker_pixels_on(scene, clip, truth),
        "pad_corners": pad_corners_on(scene, clip, truth),
        "pad_size": MARKER_PAD,
    }


def pad_corners_on(scene, clip, truth):
    """{frame: [[x, y], ...]}: where the true camera sees the 4 corners of
    the first marker's pad, in order around it, in pixels from the top
    left, on every frame that holds all 4."""
    size = clip.size
    x, y = truth["markers"][0]
    half = MARKER_PAD / 2
    ring = [(x - half, y - half), (x + half, y - half), (x + half, y + half), (x - half, y + half)]
    out = {}
    for frame in range(scene.frame_start, scene.frame_end + 1):
        pixels = [true_pixel(truth, frame, (u, v, 0.002), size) for u, v in ring]
        if all(0 <= p[0] < size[0] and 0 <= p[1] < size[1] for p in pixels):
            out[str(frame)] = [[float(p[0]), float(size[1] - p[1])] for p in pixels]
    return out


def true_pixel(truth, frame, point, size):
    """Where the true camera sees point on frame, origin bottom left."""
    m = np.array(truth["frames"][str(frame)])
    return true_lens(truth, size).project(m, [point])[0][0]


def marker_pixels_on(scene, clip, truth):
    """{frame: [[x, y], ...]}: where the true camera sees each marker on the
    first and middle frames, in pixels from the top left."""
    size = clip.size
    frames = (scene.frame_start, (scene.frame_start + scene.frame_end) // 2)
    out = {}
    for frame in frames:
        pixels = [true_pixel(truth, frame, (x, y, 0), size) for x, y in truth["markers"]]
        out[str(frame)] = [[float(p[0]), float(size[1] - p[1])] for p in pixels]
    return out


def marker_track(clip, tracks, truth, x, y):
    """The solved track that follows the marker centre at (x, y, 0), and its
    median distance in pixels from the true image of that centre."""
    size = tuple(clip.size)
    best = None
    for track in tracks:
        gaps = [
            np.linalg.norm(np.array(m.co) * size - true_pixel(truth, m.frame, (x, y, 0), size))
            for m in track.markers
            if not m.mute and str(m.frame) in truth["frames"]
        ]
        gap = float(np.median(gaps))
        if best is None or gap < best["gap_px"]:
            best = {"track": track.name, "gap_px": gap}
    return best


def up_angle(scene_matrix, true_matrix):
    """Degrees between the scene's +Z and the true +Z, both seen from the
    camera, so the test does not depend on the solve's heading."""
    ups = []
    for m in (scene_matrix, true_matrix):
        rotation = m[:3, :3] / np.linalg.norm(m[:3, :3], axis=0)
        ups.append(rotation.T @ [0, 0, 1])
    return float(np.degrees(np.arccos(np.clip(ups[0] @ ups[1], -1, 1))))


def camera_against_truth(scene, truth):
    rows = []
    for frame in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(frame)
        m = np.array(scene.camera.matrix_world)
        t = np.array(truth["frames"][str(frame)])
        rows.append(
            {"frame": frame, "height": float(m[2, 3]), "true": t[2, 3], "up_deg": up_angle(m, t)}
        )
    return rows


def cubes_at_end(scene):
    cubes = [o for o in bpy.data.objects if o.get("tracksolve_role") == "dropped"]
    scene.frame_set(scene.frame_end)
    rows = []
    for obj in cubes:
        m = np.array(obj.matrix_world)
        corners = np.array([v.co for v in obj.data.vertices]) @ m[:3, :3].T + m[:3, 3]
        size = float(np.ptp(np.array([v.co for v in obj.data.vertices])[:, 0]))
        rows.append({"name": obj.name, "lowest": float(corners[:, 2].min()), "size": size})
    return rows


def main():
    with open(sys.argv[sys.argv.index("--") + 1]) as f:
        truth = json.load(f)
    scene = bpy.context.scene
    result = {
        **tracks_by_truth(scene, scene.active_clip, truth),
        "objects": sorted(o.name for o in bpy.data.objects),
        "units": scene.unit_settings.system,
    }
    if scene.get("tracksolve_surface"):
        result["camera"] = camera_against_truth(scene, truth)
    result["cubes"] = cubes_at_end(scene)
    print("GROUND " + json.dumps(result))


main()
