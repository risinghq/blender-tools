"""Scene, tracking settings, the solved camera, and what the steps store."""

import json

import bpy
import numpy as np

from .placement import Lens

ROLE_KEY = "tracksolve_role"
SURFACE_KEY = "tracksolve_surface"
FOUND_KEY = "tracksolve_found"
SCALE_KEY = "tracksolve_scale"
POINTS_KEY = "tracksolve_points"
DROP_KEY = "tracksolve_drop"
ORIGIN = "origin"
SURFACE = "surface"
CUBE = "cube"
RENDER = "render"


def load_clip(path):
    clip = bpy.data.movieclips.load(str(path), check_existing=True)
    if clip.size[0] == 0:
        raise ValueError(f"Blender cannot read {path}")
    return clip


def match_scene(scene, clip, rate=None):
    """Set the frame range, frame rate and resolution of scene from clip,
    and the frame rate from rate, a plate's, when given."""
    first = clip.frame_start
    last = clip.frame_start + clip.frame_duration - 1
    scene.frame_start, scene.frame_end = first, last
    rate = rate or clip.fps
    # An image sequence has no frame rate and reads as 0: keep the scene's.
    if rate > 0:
        scene.render.fps = round(rate)
        scene.render.fps_base = float(round(rate) / rate)
    scene.render.resolution_x, scene.render.resolution_y = clip.size
    scene.render.resolution_percentage = 100
    scene.active_clip = clip
    return first, last


def configure_tracking(clip, o):
    """Clear the clip's tracks and set the camera and tracker defaults."""
    tracking = clip.tracking
    for track in list(tracking.tracks):
        tracking.tracks.remove(track)
    cam = tracking.camera
    cam.sensor_width = o["sensor_width"]
    cam.focal_length = o["focal_length"]
    cam.k1 = cam.k2 = cam.k3 = 0.0
    settings = tracking.settings
    settings.default_motion_model = o["motion_model"]
    settings.default_pattern_match = o["pattern_match"]
    settings.default_pattern_size = o["pattern_size"]
    settings.default_search_size = o["search_size"]
    settings.default_correlation_min = o["correlation_min"]
    settings.use_default_brute = True
    settings.use_default_normalization = True


def solver_camera(scene, clip):
    """The scene's camera that follows the solve of clip, or None."""
    for obj in scene.objects:
        for con in getattr(obj, "constraints", ()):
            if con.type == "CAMERA_SOLVER" and con.clip == clip:
                return obj
    return None


def camera_refusal(scene, clip):
    """Why the steps after the solve cannot run for want of a camera, or None."""
    if solver_camera(scene, clip) is None:
        return "the scene has no camera that follows the solve"
    return None


def solved_camera(scene, clip):
    """The scene camera, driven by the solve, with the clip behind it.

    Reuses a camera that already follows this clip.
    """
    cam = solver_camera(scene, clip)
    if cam is None:
        cam = bpy.data.objects.new("SolvedCamera", bpy.data.cameras.new("SolvedCamera"))
        scene.collection.objects.link(cam)
        con = cam.constraints.new("CAMERA_SOLVER")
        con.use_active_clip = False
        con.clip = clip
        cam.data.show_background_images = True
        bg = cam.data.background_images.new()
        bg.source = "MOVIE_CLIP"
        bg.clip = clip
    tc = clip.tracking.camera
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.sensor_width = tc.sensor_width
    cam.data.lens = tc.focal_length
    scene.camera = cam
    return cam


def stored(scene, key):
    """The JSON a step stored on scene under key, or None."""
    raw = scene.get(key)
    return json.loads(raw) if raw else None


def store(scene, key, value):
    if value is None:
        scene.pop(key, None)
    else:
        scene[key] = json.dumps(value)


def tagged(role, blocks=None):
    """The data blocks, objects unless blocks is given, a step made for role."""
    return [b for b in (bpy.data.objects if blocks is None else blocks) if b.get(ROLE_KEY) == role]


def tag(block, role):
    block[ROLE_KEY] = role
    return block


def reconstructed_cameras(clip):
    """{frame: 4x4 matrix in the solve's space} of each solved frame."""
    rec = clip.tracking.objects.active.reconstruction
    return {c.frame: np.array(c.matrix) for c in rec.cameras}


def camera_matrices(cam, clip):
    """{frame: 4x4 world matrix} of cam on each solved frame.

    The camera solver constraint multiplies the camera's own world matrix,
    parent included, by the solved matrix of the frame.
    """
    own = np.array(cam.matrix_parent_inverse) @ np.array(cam.matrix_basis)
    parent = np.array(cam.parent.matrix_world) if cam.parent else np.eye(4)
    return {f: parent @ own @ m for f, m in reconstructed_cameras(clip).items()}


def lens(clip):
    """The clip camera's focal length and principal point in pixels."""
    tc = clip.tracking.camera
    return Lens(tc.focal_length_pixels, tuple(tc.principal_point_pixels), tuple(clip.size))


def solved_points(scene, clip):
    """{track name: point in the solve's space} of every track the solve
    gave a bundle and every track Densify placed."""
    tracks = clip.tracking.tracks
    points = {t.name: np.array(t.bundle) for t in tracks if t.has_bundle}
    added = stored(scene, POINTS_KEY) or {}
    points.update({n: np.array(p) for n, p in added.items() if n in tracks})
    return points


def marker_pixels(clip, name):
    """{frame: pixel, origin bottom left} of each live marker of the track."""
    size = np.array(clip.size, float)
    track = clip.tracking.tracks[name]
    return {m.frame: np.array(m.co) * size for m in track.markers if not m.mute}


def sightings(clip, names, every=2):
    """(eyes, index): the solved camera's position on every every-th frame
    that sees each track named, and that track's index in names."""
    cameras = reconstructed_cameras(clip)
    eyes, index = [], []
    for i, name in enumerate(names):
        frames = sorted(f for f in marker_pixels(clip, name) if f in cameras)
        for frame in frames[::every]:
            eyes.append(cameras[frame][:3, 3])
            index.append(i)
    return np.array(eyes, float).reshape(-1, 3), np.array(index, int)
