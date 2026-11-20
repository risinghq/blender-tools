"""Scene, tracking settings and the solved camera."""

import bpy


def load_clip(path):
    clip = bpy.data.movieclips.load(str(path), check_existing=True)
    if clip.size[0] == 0:
        raise ValueError(f"Blender cannot read {path}")
    return clip


def match_scene(scene, clip):
    """Set the frame range, frame rate and resolution of scene from clip."""
    first = clip.frame_start
    last = clip.frame_start + clip.frame_duration - 1
    scene.frame_start, scene.frame_end = first, last
    # An image sequence has no frame rate and reads as 0: keep the scene's.
    if clip.fps > 0:
        scene.render.fps = round(clip.fps)
        scene.render.fps_base = round(clip.fps) / clip.fps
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


def _solver_camera(scene, clip):
    for obj in scene.objects:
        for con in getattr(obj, "constraints", ()):
            if con.type == "CAMERA_SOLVER" and con.clip == clip:
                return obj
    return None


def solved_camera(scene, clip):
    """The scene camera, driven by the solve, with the clip behind it.

    Reuses a camera that already follows this clip.
    """
    cam = _solver_camera(scene, clip)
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
