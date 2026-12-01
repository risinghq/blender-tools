"""Give a rendered clip the camera solve of the cameras its truth.json holds.

blender -b --factory-startup -P truth_solve.py -- CLIP_DIR OUT.blend

Loads CLIP_DIR/f_0001.png, adds a track for each run of frames on which
the truth cameras see a point of a fixed spread over the scene, at the
pixels they see it, solves those tracks on fixed keyframes with the lens
the clip was rendered with, and saves OUT.blend with the solved camera.
The tracks agree exactly, so the solve is the truth up to its gauge, the
same on every run, where a solve of tracked features is not.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender_tools.core.lens_maps import clip_lens  # noqa: E402
from blender_tools.tracksolve import options  # noqa: E402
from blender_tools.tracksolve.editor import ClipEditor, save_blend  # noqa: E402
from blender_tools.tracksolve.scene import configure_tracking, load_clip, match_scene, solved_camera  # noqa: E402

POINTS = 4000
SEED = 3
SPREAD = ((-14.0, 14.0), (-4.0, 30.0), (-2.0, 9.0))
NEAREST = 0.5
MARGIN_PX = 4.0
SHORTEST = 6
KEYFRAMES = (1, 15)

args = sys.argv[sys.argv.index("--") + 1 :]
folder, out = Path(args[0]).resolve(), Path(args[1]).resolve()
truth = json.loads((folder / "truth.json").read_text())
scene = bpy.context.scene
clip = load_clip(folder / "f_0001.png")
match_scene(scene, clip)
lens_options = {"sensor_width": truth["sensor"], "focal_length": truth["lens"]}
configure_tracking(clip, options.resolve(lens_options, clip.size[1]))
camera = clip.tracking.camera
camera.distortion_model = "POLYNOMIAL"
camera.k1 = camera.k2 = camera.k3 = 0.0
camera.principal_point = (0.0, 0.0)
lens = clip_lens(clip)
size = np.array(clip.size, float)

rng = np.random.default_rng(SEED)
points = np.column_stack([rng.uniform(lo, hi, POINTS) for lo, hi in SPREAD])
frames = sorted(int(f) for f in truth["frames"])
seen = np.zeros((len(frames), POINTS), bool)
pixels = np.zeros((len(frames), POINTS, 2))
for i, f in enumerate(frames):
    pixels[i], depth = lens.project(np.array(truth["frames"][str(f)]), points)
    inside = ((pixels[i] >= MARGIN_PX) & (pixels[i] <= size - MARGIN_PX)).all(axis=1)
    seen[i] = (depth > NEAREST) & inside

tracks = clip.tracking.objects.active.tracks
for p in range(POINTS):
    runs = np.split(np.arange(len(frames)), np.flatnonzero(np.diff(seen[:, p].astype(int))) + 1)
    for run in runs:
        if not seen[run[0], p] or len(run) < SHORTEST:
            continue
        track = tracks.new(name=f"p{p}_{frames[run[0]]}", frame=frames[run[0]])
        for i in run:
            track.markers.insert_frame(frames[i], co=tuple(pixels[i, p] / size))
        for end, near in ((run[0] - 1, run[0]), (run[-1] + 1, run[-1])):
            if 0 <= end < len(frames):
                marker = track.markers.insert_frame(frames[end], co=tuple(pixels[near, p] / size))
                marker.mute = True

settings = clip.tracking.settings
settings.use_tripod_solver = False
settings.use_keyframe_selection = False
settings.refine_intrinsics_focal_length = False
settings.refine_intrinsics_radial_distortion = False
settings.refine_intrinsics_principal_point = False
settings.refine_intrinsics_tangential_distortion = False
obj = clip.tracking.objects.active
obj.keyframe_a, obj.keyframe_b = KEYFRAMES
failed = ClipEditor(clip).solve()
if failed:
    raise RuntimeError(failed)
solved_camera(scene, clip)
save_blend(out)
