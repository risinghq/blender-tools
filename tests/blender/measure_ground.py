"""Measure a solved .blend of the ground clip against the fixture's truth.

blender -b SOLVED.blend -P measure_ground.py -- TRUTH_JSON

Prints "GROUND " and JSON. The solve is aligned to the truth by the
similarity transform that best maps the solved camera positions onto the
true ones, and that alignment places each solved point on the true ground
or above it. When the scene has a surface, it also compares the scene's
camera with the true one on every frame, and when it has dropped cubes,
where each cube is on the last frame.
"""

import json
import sys

import bpy
import numpy as np

ON_GROUND = 0.03
ABOVE_GROUND = 0.08


def similarity(solved, true):
    """(scale, rotation, offset) that maps solved camera matrices onto the
    true ones. The rotation comes from the cameras' orientations, since a
    nearly straight path leaves the turn about it loose; scale and offset
    then come from the positions."""
    turns = sum(t[:3, :3] @ s[:3, :3].T for s, t in zip(solved, true, strict=True))
    u, _, vt = np.linalg.svd(turns)
    rotation = u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt
    p = np.array([s[:3, 3] for s in solved]) @ rotation.T
    q = np.array([t[:3, 3] for t in true])
    pc, qc = p - p.mean(0), q - q.mean(0)
    scale = float((pc * qc).sum() / (pc**2).sum())
    return scale, rotation, q.mean(0) - scale * p.mean(0)


def tracks_by_truth(clip, truth):
    rec = clip.tracking.objects.active.reconstruction
    solved = [np.array(c.matrix) for c in rec.cameras]
    true = [np.array(truth["frames"][str(c.frame)]) for c in rec.cameras]
    scale, rotation, offset = similarity(solved, true)
    tracks = [t for t in clip.tracking.tracks if t.has_bundle]
    points = scale * np.array([tuple(t.bundle) for t in tracks]) @ rotation.T + offset
    return {
        "ground": [t.name for t, p in zip(tracks, points, strict=True) if abs(p[2]) < ON_GROUND],
        "raised": [t.name for t, p in zip(tracks, points, strict=True) if p[2] > ABOVE_GROUND],
        "markers": [marker_track(clip, tracks, truth, x, y) for x, y in truth["markers"]],
    }


def true_pixel(truth, frame, point, size):
    """Where the true camera sees point on frame, origin bottom left."""
    m = np.array(truth["frames"][str(frame)])
    local = m[:3, :3].T @ (np.asarray(point, float) - m[:3, 3])
    focal = truth["lens"] / truth["sensor"] * size[0]
    return focal * local[:2] / -local[2] + np.array(size) / 2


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
    cubes = [o for o in bpy.data.objects if o.get("tracksolve_role") == "cube"]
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
        **tracks_by_truth(scene.active_clip, truth),
        "objects": sorted(o.name for o in bpy.data.objects),
        "units": scene.unit_settings.system,
    }
    if scene.get("tracksolve_surface"):
        result["camera"] = camera_against_truth(scene, truth)
    result["cubes"] = cubes_at_end(scene)
    print("GROUND " + json.dumps(result))


main()
