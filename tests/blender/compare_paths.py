"""Compare the solved camera path in a .blend with the fixture's truth.

blender -b SOLVED.blend -P compare_paths.py -- TRUTH_JSON

Aligns the solved camera positions to the true ones with a similarity
transform, then prints "PATHRESULT " and JSON: the worst rotation error in
degrees over all frames, the position error after alignment, and the clip
size and focal length the reopened file holds.
"""

import json
import sys

import bpy
import numpy as np

with open(sys.argv[sys.argv.index("--") + 1]) as f:
    truth = json.load(f)
scene = bpy.context.scene
cam = scene.camera
frames = sorted(int(f) for f in truth["frames"])
solved, expected = [], []
for frame in frames:
    scene.frame_set(frame)
    solved.append(np.array(cam.matrix_world))
    expected.append(np.array(truth["frames"][str(frame)]))

P = np.array([m[:3, 3] for m in solved])
Q = np.array([m[:3, 3] for m in expected])
Pc, Qc = P - P.mean(0), Q - Q.mean(0)
U, S, Vt = np.linalg.svd(Pc.T @ Qc)
D = np.diag([1, 1, np.sign(np.linalg.det(Vt.T @ U.T))])
R = Vt.T @ D @ U.T
scale = float((S * np.diag(D)).sum() / (Pc**2).sum())
aligned = scale * Pc @ R.T + Q.mean(0)
position = np.linalg.norm(aligned - Q, axis=1)

degrees = []
for s, t in zip(solved, expected, strict=True):
    rs = s[:3, :3] / np.linalg.norm(s[:3, :3], axis=0)
    diff = t[:3, :3].T @ R @ rs
    cos = np.clip((np.trace(diff) - 1) / 2, -1, 1)
    degrees.append(float(np.degrees(np.arccos(cos))))

clip = scene.active_clip
print(
    "PATHRESULT "
    + json.dumps(
        {
            "frames": len(frames),
            "max_rotation_deg": round(max(degrees), 4),
            "max_position_error": round(float(position.max()), 4),
            "path_length": round(float(np.linalg.norm(np.diff(Q, axis=0), axis=1).sum()), 4),
            "clip_size": list(clip.size),
            "focal_mm": round(clip.tracking.camera.focal_length, 4),
            "focal_px": round(clip.tracking.camera.focal_length_pixels, 4),
        }
    )
)
