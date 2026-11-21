"""Planar tracking: a quad given on one frame, carried over the clip by
the features inside it, stored as a Blender plane track with an image on
it, and placed in 3D when the clip has a solved camera.

The features live in a tracking object of their own, named after the plane
track, so the camera solve never sees them. Blender tracks them.
quad.track_plane places the quad on every frame. Blender's own plane
solver, which chains each frame's fit to the frame before, runs on the same
features; the plane track keeps its path only when it stays within
drift_limit of the fit on every frame. With a solved camera, the quad
placed in 3D and refined to that path gives the corners on the frames the
path misses.
"""

import json
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

import bpy
import numpy as np
from mathutils import Matrix

from blender_tools.lens_maps import clip_lens

from . import quad as quads
from . import quad3d
from .editor import ClipEditor
from .insert import play
from .options import PLANAR_DEFAULTS, PLANAR_SCALED, resolve
from .plane import fit_surface
from .scene import camera_matrices, solver_camera, tag, tagged
from .surface import units
from .tracks import live_at
from .verdict import frame_ranges

PLANAR_KEY = "tracksolve_planar"
PLANE = "planar plane"
DEFAULT_NAME = "Planar"
SETTINGS = (
    ("pattern_size", "default_pattern_size"),
    ("search_size", "default_search_size"),
    ("motion_model", "default_motion_model"),
    ("pattern_match", "default_pattern_match"),
    ("correlation_min", "default_correlation_min"),
)
CORNER_UVS = ((0, 1), (1, 1), (1, 0), (0, 0))
GOOD_AGREEMENT_PX = 1.0


def _quiet(_message):
    pass


def planar_refusal(clip, frame, corners, name):
    """Why the quad corners, in image pixels from the top left corner,
    cannot be tracked from frame of clip under name, or None."""
    if clip is None:
        return "open a clip first"
    path = os.path.normpath(bpy.path.abspath(clip.filepath, library=clip.library))
    if not os.path.isfile(path):
        return f"the clip's footage is not at {path}: open the clip again where it is"
    first = clip.frame_start
    last = first + clip.frame_duration - 1
    if not first <= frame <= last:
        return f"frame {frame} is outside the clip, which runs from {first} to {last}"
    if not name.strip():
        return "the plane track needs a name"
    camera = _camera_object(clip)
    if name == camera.name:
        return f"{name} is the camera's tracking object: choose another name"
    corners = np.asarray(corners, float)
    if corners.shape != (4, 2):
        return "give 4 corners, each as x,y in pixels"
    return quads.quad_refusal(quads.to_blender(corners, clip.size[1]), clip.size)


def _camera_object(clip):
    return next(o for o in clip.tracking.objects if o.is_camera)


def _lens(clip):
    """The clip's Lens, or None for pixels that are not square."""
    try:
        return clip_lens(clip)
    except ValueError:
        return None


def _distorts(lens):
    return lens is not None and any(lens.coefficients.values())


@contextmanager
def _tracking_object(clip, name):
    """A new tracking object, active while the block runs. The object that
    was active is active again afterwards, and the new object is removed
    when the block raises."""
    tracking = clip.tracking
    previous = tracking.objects.active
    obj = tracking.objects.new(name)
    tracking.objects.active = obj
    try:
        yield obj
    except BaseException:
        tracking.objects.active = obj
        tracking.objects.remove(obj)
        raise
    finally:
        tracking.objects.active = previous


@contextmanager
def _settings(clip, o):
    """The tracker's defaults for new tracks set from o, restored after."""
    settings = clip.tracking.settings
    saved = {attr: getattr(settings, attr) for _, attr in SETTINGS}
    for key, attr in SETTINGS:
        setattr(settings, attr, o[key])
    try:
        yield
    finally:
        for attr, value in saved.items():
            setattr(settings, attr, value)


class _Features:
    """The features of the planar tracking object, as Blender tracks them
    and as the fit reads them: pixel positions with the lens distortion
    taken out, by frame."""

    def __init__(self, editor, obj, lens):
        self.editor = editor
        self.obj = obj
        self.lens = lens if _distorts(lens) else None
        self.size = np.array(editor.clip.size)

    def straight(self, pixels):
        return self.lens.undistort(pixels) if self.lens is not None else np.asarray(pixels)

    def positions(self):
        """{name: {frame: (x, y)}} of every marker that is not muted."""
        out = {}
        for track in self.obj.tracks:
            markers = [m for m in track.markers if not m.mute]
            if not markers:
                continue
            xy = self.straight(np.array([tuple(m.co) for m in markers]) * self.size)
            out[track.name] = dict(zip([m.frame for m in markers], map(tuple, xy), strict=True))
        return out

    def _at(self, tracks, frame):
        return np.array([tuple(t.markers.find_frame(frame, exact=True).co) for t in tracks])

    def detect(self, frame, region, o, spacing):
        """Detect features on frame inside region, a quad in pixels as the
        clip shows them, at least spacing pixels from each other and from
        the features live there. Returns the new tracks."""
        editor = self.editor
        alive = [t for t in editor.tracks if live_at(t, frame)]
        new = editor.detect(frame, o["detect_threshold"], spacing, 0)
        if not new:
            return []
        at = self._at(new, frame) * self.size
        keep = quads.inside(at, region, o["pattern_size"] / 2)
        if alive:
            taken = self._at(alive, frame) * self.size
            gap = np.linalg.norm(at[:, None, :] - taken[None, :, :], axis=-1).min(axis=1)
            keep &= gap >= spacing
        kept = {t.name for t, k in zip(new, keep, strict=True) if k}
        editor.delete([t for t in new if t.name not in kept])
        return [editor.tracks[n] for n in kept]


def _spacing(region, o):
    sides = np.linalg.norm(np.roll(region, -1, axis=0) - region, axis=1)
    return max(o["min_spacing"], round(o["spacing"] * float(sides.min())))


def _fit(features, reference, start, o):
    return quads.track_plane(
        features.positions(), reference, o["fit_threshold"], start, o["max_corner_noise"]
    )


def _frame_quad(features, h, start):
    """The quad in pixels as the clip shows them that the homography h
    carries start, the quad on the reference frame with the distortion
    taken out, to."""
    return quad3d.view_corners(features.lens, features.size, quad3d.unit_homography(h, start))


def _corner_path(fit, start, features):
    """{frame: quad in pixels as the clip shows them} the fit carries start
    to."""
    return {f: _frame_quad(features, h, start) for f, h in fit.homographies.items()}


def _detect_outward(features, fit, reference, start, o, first, last, log):
    """Add features where fewer than target_features move with the plane,
    every detect_every frames out from the reference frame, and track them
    on away from it. Returns the fit with them."""
    step = o["detect_every"]
    editor = features.editor
    for frames, backwards in (
        (range(reference + step, last + 1, step), False),
        (range(reference - step, first - 1, -step), True),
    ):
        for frame in frames:
            if frame not in fit.homographies:
                break
            if len(fit.inliers[frame]) >= o["target_features"]:
                continue
            region = _frame_quad(features, fit.homographies[frame], start)
            new = features.detect(frame, region, o, _spacing(region, o))
            if not new:
                continue
            editor.track(new, frame, (backwards,))
            log(f"frame {frame}: {len(fit.inliers[frame])} on the plane, {len(new)} added")
            fit = _fit(features, reference, start, o)
    return fit


def _mute_outliers(editor, fit):
    """Mute each marker on a frame where its feature did not move with the
    plane, and every marker of a rejected feature, so Blender's own plane
    solver and the clip editor see only the features the fit used."""
    used = {}
    for frame, names in fit.inliers.items():
        for name in names:
            used.setdefault(name, set()).add(frame)
    for track in editor.tracks:
        frames = used.get(track.name, set())
        for marker in track.markers:
            if track.name in fit.rejected or marker.frame not in frames:
                marker.mute = True


def _blender_path(editor, tracks, reference, given):
    """Blender's own plane track through tracks, made on the reference
    frame, and the path it carries given, a quad in pixels as the clip
    shows them, on.

    Blender starts its plane on the tracks' bounding box. The homography
    between that box and the plane on a frame carries given the same way.
    """
    plane = editor.plane_track(tracks, reference)
    size = np.array(editor.clip.size)
    corners = {m.frame: np.array(m.corners) * size for m in plane.markers}
    start = corners[reference]
    path = {f: quads.carry(quads.quad_between(start, c), given) for f, c in corners.items()}
    return plane, path


def _drift(features, fit, start, path):
    """{frame: px} the largest distance from a corner of path to where the
    features seen on the reference frame alone carry it."""
    return {
        f: quads.corner_distance(_frame_quad(features, h, start), path[f])
        for f, h in quads.anchored(features.positions(), fit).items()
        if f in path
    }


def _write_markers(plane, path, frames, size):
    """Set plane's markers to path, a quad in Blender's pixels by frame, in
    Blender's corner order, and mute the markers on frames path misses."""
    order = [3, 2, 1, 0]
    size = np.array(size)
    for frame in frames:
        marker = plane.markers.find_frame(frame, exact=True)
        if frame not in path:
            if marker is not None:
                marker.mute = True
            continue
        if marker is None:
            marker = plane.markers.insert_frame(frame)
        marker.corners = [tuple(c) for c in path[frame][order] / size]
        marker.mute = False


def _summary(values):
    """per_frame, worst and its frame, and RMS of {frame: value}."""
    if not values:
        return {"per_frame": {}, "worst": None, "worst_frame": None, "rms": None}
    frame = max(values, key=values.get)
    return {
        "per_frame": {str(f): round(v, 4) for f, v in sorted(values.items())},
        "worst": round(values[frame], 4),
        "worst_frame": frame,
        "rms": round(float(np.sqrt(np.mean(np.square(list(values.values()))))), 4),
    }


def _replace(clip, obj, name):
    """Remove the tracking object called name, if any, and give obj its
    name and its plane track the same name."""
    objects = clip.tracking.objects
    old = objects.get(name)
    if old is not None and old != obj:
        active = objects.active
        objects.active = old
        objects.remove(old)
        objects.active = active
    obj.name = name
    obj.plane_tracks[0].name = name


def stored(scene):
    """{plane track name: summary} of every planar track made in scene."""
    raw = scene.get(PLANAR_KEY)
    return json.loads(raw) if raw else {}


def _store(scene, name, summary):
    found = stored(scene)
    found[name] = summary
    scene[PLANAR_KEY] = json.dumps(found)


def inserts(clip, scene):
    """(tracking object, plane track, insert frames, failed frames) of each
    planar track made in scene that is still on clip with its image."""
    objects = clip.tracking.objects
    out = []
    for name, summary in stored(scene).items():
        obj = objects.get(name)
        plane = obj.plane_tracks.get(name) if obj is not None else None
        if plane is not None and plane.image is not None:
            out.append((name, name, summary["insert_frames"], summary["frames"]["failed"]))
    return out


def _choose(ours, theirs, o):
    """The path the plane track keeps, which solver made it, why, and the
    drift of Blender's path from ours by frame."""
    drift = {f: quads.corner_distance(ours[f], theirs[f]) for f in ours if f in theirs}
    missed = sorted(set(ours) - set(theirs))
    worst = max(drift.values(), default=0.0)
    if missed:
        why = f"Blender's plane solver stops on frame {missed[0]}, which the fit reaches"
        return ours, "fit", why, drift
    if worst > o["drift_limit"]:
        why = (
            f"Blender's plane solver chains each frame to the one before and drifts "
            f"{worst:.2f} px from the fit, over the {o['drift_limit']:g} px limit"
        )
        return ours, "fit", why, drift
    why = f"Blender's plane solver stays within {o['drift_limit']:g} px of the fit"
    return {f: theirs[f] for f in ours}, "blender", why, drift


def _rays(matrix, pixels, lens):
    """The camera centre and the world directions through pixels, with the
    distortion taken out, of a camera at the 4x4 world matrix."""
    local = np.c_[(np.asarray(pixels) - lens.principal_px) / lens.focal_px, -np.ones(len(pixels))]
    return matrix[:3, 3], local @ matrix[:3, :3].T


def _remove_plane(name):
    for obj in tagged(PLANE):
        if obj.get(PLANAR_KEY) == name:
            mesh, material = obj.data, obj.active_material
            bpy.data.objects.remove(obj)
            bpy.data.meshes.remove(mesh)
            if material is not None and material.users == 0:
                bpy.data.materials.remove(material)


def _plane_object(scene, name, corners, normal, parent, image, frames, first):
    """A mesh quad at corners (4 x 3, world, from the top left clockwise)
    facing along normal, with image on it, parented like the camera."""
    _remove_plane(name)
    centre = corners.mean(axis=0)
    across = corners[1] - corners[0] + corners[2] - corners[3]
    across -= (across @ normal) * normal
    across /= np.linalg.norm(across)
    axes = np.c_[across, np.cross(normal, across), normal]
    world = np.eye(4)
    world[:3, :3], world[:3, 3] = axes, centre
    local = (corners - centre) @ axes
    mesh = bpy.data.meshes.new(f"{name} plane")
    mesh.from_pydata([tuple(v) for v in local], [], [(0, 3, 2, 1)])
    uv = mesh.uv_layers.new(name="UVMap")
    for loop in mesh.loops:
        uv.data[loop.index].uv = CORNER_UVS[loop.vertex_index]
    material = bpy.data.materials.new(f"{name} plane")
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    play(texture.image_user, frames, first)
    emission = nodes.new("ShaderNodeEmission")
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(texture.outputs["Color"], emission.inputs["Color"])
    links.new(emission.outputs["Emission"], out.inputs["Surface"])
    mesh.materials.append(material)
    obj = tag(bpy.data.objects.new(f"{name} plane", mesh), PLANE)
    obj[PLANAR_KEY] = name
    scene.collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
        obj.matrix_parent_inverse.identity()
        world = np.linalg.inv(np.array(parent.matrix_world)) @ world
    obj.matrix_basis = Matrix(world.tolist())
    return obj


@dataclass
class _Solved:
    """The quad placed in 3D from the solved camera: report, what the report
    says of it, and, when placed, the camera, its matrices by frame, the
    refined quad, its corners on every frame it is in front of the camera,
    the frames it is not, and the corner distances from the 2D track after
    refining. fills is whether it agrees with the 2D track well enough to
    give the corners on the frames the track lost."""

    report: dict
    camera: object = None
    matrices: dict = field(default_factory=dict)
    quad: quad3d.Quad3D | None = None
    corners: dict = field(default_factory=dict)
    behind: list = field(default_factory=list)
    after: dict = field(default_factory=dict)
    disagree: list = field(default_factory=list)
    fills: bool = False


def _errors(errors):
    """_summary of the worst corner distance on each frame of errors, {frame:
    4 distances}, with corner_rms, the RMS over every corner."""
    every = np.concatenate(list(errors.values())) if errors else np.array([])
    return {
        **_summary({f: float(e.max()) for f, e in errors.items()}),
        "corner_rms": round(float(np.sqrt(np.mean(every**2))), 4) if errors else None,
    }


def _solved_plane(scene, clip, fit, features, start, path, lens, o):
    """Place the quad in 3D from the solved camera: the features that moved
    with the plane are triangulated, a plane is fitted to them, and each
    corner is where its rays meet that plane, the median over the frames.
    The plane and the corners on it are then refined to the corners of the
    2D fit on the frames the path keeps, through the solved cameras, and
    projected on every solved frame."""
    cam = solver_camera(scene, clip)
    if cam is None or not _camera_object(clip).reconstruction.is_valid:
        return _Solved(
            {"placed": False, "reason": "the clip has no solved camera: run bin/track first"}
        )
    if lens is None:
        return _Solved({"placed": False, "reason": "the clip's pixels are not square"})
    matrices = camera_matrices(cam, clip)
    positions = features.positions()
    points, widest = [], []
    for track in fit.plane:
        seen = [f for f in positions.get(track, {}) if f in matrices]
        if len(seen) < 2:
            continue
        rays = [_rays(matrices[f], [positions[track][f]], lens) for f in seen]
        centres = np.array([c for c, _ in rays])
        directions = np.array([d[0] for _, d in rays])
        point, angle = quads.triangulate(centres, directions)
        widest.append(angle)
        if angle >= o["min_parallax_deg"]:
            points.append(point)
    if not widest:
        return _Solved(
            {"placed": False, "reason": "no feature on the plane is seen on 2 solved frames"}
        )
    try:
        surface = fit_surface(points)
    except ValueError:
        return _Solved(
            {
                "placed": False,
                "reason": (
                    f"{len(points)} features on the plane are seen from directions "
                    f"{o['min_parallax_deg']:g}° or more apart: too few to place it in 3D"
                ),
            }
        )
    centroid, normal = surface["centroid"], surface["axes"][2]
    eyes = np.array([m[:3, 3] for m in matrices.values()])
    if (eyes.mean(axis=0) - centroid) @ normal < 0:
        normal = -normal
    targets = {f: quads.carry(h, start) for f, h in fit.homographies.items() if f in matrices}
    met = [
        quads.on_plane(*_rays(matrices[f], c, lens), centroid, normal) for f, c in targets.items()
    ]
    first = quad3d.Quad3D.from_corners(np.median(met, axis=0), normal)
    tracked = {f: matrices[f] for f in path if f in matrices}
    bend, size = features.lens, features.size
    before = quad3d.corner_errors(path, quad3d.projected(first, tracked, lens, size, bend)[0])
    kept = {f: c for f, c in targets.items() if f in path}
    limit, noise = o["agree_limit"], o["max_corner_noise"]
    quad, used = quad3d.refine(first, matrices, kept, lens, noise)
    projected, behind = quad3d.projected(quad, matrices, lens, size, bend)
    after = quad3d.corner_errors(path, projected)
    bound = quad3d.disagree_bound([after[f].max() for f in used if f in after], limit, noise)
    disagree = sorted(f for f, e in after.items() if e.max() > bound)
    corners = quad.corners()
    width, height = quads.rectangle_size(corners)
    report = {
        "placed": True,
        "object": None,
        "units": units(scene),
        "normal": quad.normal.round(5).tolist(),
        "centre": corners.mean(axis=0).round(5).tolist(),
        "size": [round(width, 5), round(height, 5)],
        "corners": corners.round(5).tolist(),
        "points": {"used": int(surface["used"].sum()), "off_plane": int((~surface["used"]).sum())},
        "reprojection_px": {**_errors(after), "limit": round(bound, 4), "disagree": disagree},
        "reprojection_before_px": _errors(before),
        "refined_on": len(used),
        "behind_camera": behind,
    }
    return _Solved(
        report,
        cam,
        matrices,
        quad,
        projected,
        behind,
        after,
        disagree,
        fills=len(disagree) * 2 <= len(after),
    )


def _combine(path, solved, frames):
    """{frame: corners} on every frame that has them, and {frame: "tracked",
    "solved" or None}. A frame keeps the 2D track's corners unless the 3D
    plane fills the clip and they are over its limit from it; then, and on
    the frames the track lost, the 3D plane's corners go there."""
    filled = solved.corners if solved.fills else {}
    disagree = set(solved.disagree) if solved.fills else set()
    out, kinds = {}, {}
    for f in frames:
        if f in path and f not in disagree:
            out[f], kinds[f] = path[f], "tracked"
        elif f in filled:
            out[f], kinds[f] = filled[f], "solved"
        else:
            kinds[f] = None
    return out, kinds


def planar_track(
    scene, clip, frame, corners, name=DEFAULT_NAME, insert=None, log=_quiet, settings=None
):
    """Track the quad corners, 4 positions in image pixels from the top
    left corner on frame, over the clip, and store it as the plane track
    name, in a tracking object of the same name. A plane track of that name
    made before is replaced. insert, (Blender image, what the report says
    of it), goes on the plane track, and on a mesh plane placed in 3D when
    the clip has a solved camera. settings changes options.PLANAR_DEFAULTS.

    Refuses with ValueError, before it changes anything, when the quad or
    the frame is wrong or fewer than 4 features inside the quad on frame
    move together. Returns the report.
    """
    started = time.monotonic()
    reason = planar_refusal(clip, frame, corners, name)
    if reason:
        raise ValueError(reason)
    width, height = clip.size
    first = clip.frame_start
    last = first + clip.frame_duration - 1
    frames = range(first, last + 1)
    given = quads.ordered(quads.to_blender(corners, height))
    o = resolve(settings, height, PLANAR_DEFAULTS, PLANAR_SCALED)
    lens = _lens(clip)
    editor = ClipEditor(clip)
    frame_was = scene.frame_current
    with _settings(clip, o), _tracking_object(clip, f"{name} (tracking)") as obj:
        features = _Features(editor, obj, lens)
        start = features.straight(given)
        found = features.detect(frame, given, o, _spacing(given, o))
        if len(found) < quads.MIN_FEATURES:
            raise ValueError(
                f"{len(found)} features found inside the quad on frame {frame}: "
                f"it needs {quads.MIN_FEATURES}"
            )
        log(f"frame {frame}: {len(found)} features inside the quad")
        editor.track(found, frame)
        fit = _fit(features, frame, start, o)
        fit = _detect_outward(features, fit, frame, start, o, first, last, log)
        if frame in fit.uncertain:
            raise ValueError(
                f"the features inside the quad on frame {frame} cannot place its corners "
                f"within {o['max_corner_noise']:g} px: give a quad with detail across it"
            )
        if frame not in fit.homographies:
            raise ValueError(
                f"fewer than {quads.MIN_FEATURES} features inside the quad move together "
                f"on frame {frame}"
            )
        detected = len(editor.tracks)
        _mute_outliers(editor, fit)
        ours = _corner_path(fit, start, features)
        usable = [t for t in editor.tracks if t.name not in fit.rejected]
        plane, theirs = _blender_path(editor, usable, frame, given)
        path, solver, why, blender_drift = _choose(ours, theirs, o)
        drift = _drift(features, fit, start, path)
        image, about = insert or (None, None)
        if image is not None:
            plane.image = image
            plane.image_opacity = 1.0
        _replace(clip, obj, name)
    solved = _solved_plane(scene, clip, fit, features, start, path, lens, o)
    corners, kinds = _combine(path, solved, frames)
    _write_markers(plane, corners, frames, clip.size)
    scene.frame_set(frame_was)
    log(f"solver: {solver}: {why}")
    lost = [f for f in frames if f not in path]
    uncertain = [f for f in lost if f in fit.uncertain]
    few = [f for f in lost if f not in fit.uncertain]
    verdict, reasons, frame_report = _verdict(frames, kinds, solved, few, uncertain, o)
    used = {f: len(fit.inliers.get(f, [])) for f in frames}
    low = min(used, key=used.get)
    report = {
        "name": name,
        "clip": {"path": clip.filepath, "size": [width, height], "frames": [first, last]},
        "verdict": verdict,
        "reasons": reasons,
        "reference_frame": frame,
        "corners_given": quads.to_image(given, height).round(3).tolist(),
        "frames": frame_report,
        "solver": solver,
        "solver_reason": why,
        "corners": {
            str(f): quads.to_image(corners[f], height).round(3).tolist() if f in corners else None
            for f in frames
        },
        "features": {
            "detected": detected,
            "rejected": fit.rejected,
            "used": {
                "per_frame": {str(f): n for f, n in used.items()},
                "min": used[low],
                "min_frame": low,
            },
        },
        "fit_error_px": _summary(fit.errors),
        "corner_noise_px": {
            **_summary({f: n for f, n in fit.corner_noise.items() if f in path}),
            "limit": o["max_corner_noise"],
            "feature_noise": round(fit.feature_noise, 4),
        },
        "drift_px": {
            **_summary(drift),
            "unmeasured": [f for f in frames if f in path and f not in drift],
        },
        "blender_drift_px": {**_summary(blender_drift), "limit": o["drift_limit"]},
        "undistorted": features.lens is not None,
        "insert": about,
        "options": o,
    }
    report["plane_3d"] = solved.report
    if image is not None and solved.quad is not None:
        mesh = _plane_object(
            scene,
            name,
            solved.quad.corners(),
            solved.quad.normal,
            solved.camera.parent,
            image,
            about["frames"],
            clip.frame_start,
        )
        solved.report["object"] = mesh.name
    report["seconds"] = round(time.monotonic() - started, 1)
    _store(
        scene,
        name,
        {
            "verdict": report["verdict"],
            "frames": report["frames"],
            "solver": solver,
            "fit_error_px": report["fit_error_px"]["worst"],
            "drift_px": report["drift_px"]["worst"],
            "blender_drift_px": report["blender_drift_px"]["worst"],
            "features_min": used[low],
            "insert_frames": about["frames"] if about else 1,
            "plane_3d": _plane_summary(report.get("plane_3d")),
        },
    )
    return report


def _plane_summary(plane):
    if not plane["placed"]:
        return plane
    return {
        **{k: plane[k] for k in ("placed", "units", "normal", "size")},
        "corner_rms": plane["reprojection_px"]["corner_rms"],
        "corner_rms_before": plane["reprojection_before_px"]["corner_rms"],
    }


def _verdict(frames, kinds, solved, few, uncertain, o):
    """The verdict, its reasons and the report's frames: how each frame got
    its corners, or why it has none. few and uncertain are the frames the
    2D track lost for want of features, or of features spread enough."""
    failed = [f for f in frames if kinds[f] is None]
    filled = [f for f in frames if kinds[f] == "solved"]
    cameras = solved.matrices
    no_camera = [f for f in failed if cameras and f not in cameras]
    behind = [f for f in failed if f in solved.behind]
    bound = solved.report.get("reprojection_px", {}).get("limit")
    reasons = []
    if solved.fills:
        lost = [f for f in filled if f not in solved.disagree]
        if lost:
            reasons.append(
                f"the 2D track lost the plane on {len(lost)} frames, {frame_ranges(lost)}: "
                f"their corners come from the 3D plane through the solved camera"
            )
        if solved.disagree:
            reasons.append(
                f"the 2D track is more than {bound:.3g} px from the 3D plane on "
                f"{len(solved.disagree)} frames, {frame_ranges(solved.disagree)}: their "
                f"corners come from the 3D plane"
            )
        if no_camera:
            reasons.append(
                f"the camera is not solved on {len(no_camera)} frames the 2D track lost, "
                f"{frame_ranges(no_camera)}: the insert is hidden there"
            )
        if behind:
            reasons.append(
                f"part of the quad is behind the camera on {len(behind)} frames the 2D track "
                f"lost, {frame_ranges(behind)}: the insert is hidden there"
            )
    else:
        if solved.quad is not None:
            reasons.append(
                f"the 3D plane is more than {bound:.3g} px from the 2D track on "
                f"{len(solved.disagree)} of {len(solved.after)} frames: it does not fill the "
                f"frames the track lost"
            )
        few_failed = [f for f in few if f in failed]
        uncertain_failed = [f for f in uncertain if f in failed]
        if few_failed:
            reasons.append(
                f"fewer than {quads.MIN_FEATURES} features held on {len(few_failed)} frames, "
                f"{frame_ranges(few_failed)}: the insert does not follow the plane there"
            )
        if uncertain_failed:
            reasons.append(
                f"the features on {len(uncertain_failed)} frames, "
                f"{frame_ranges(uncertain_failed)}, are too few or crowd into too small a part "
                f"of the quad to place its corners within {o['max_corner_noise']:g} px: the "
                f"insert is hidden there"
            )
    rms = solved.report.get("reprojection_px", {}).get("corner_rms")
    if solved.fills and rms is not None and rms > GOOD_AGREEMENT_PX:
        reasons.append(
            f"the 3D plane's corners are {rms:.2f} px RMS from the 2D track's, over "
            f"{GOOD_AGREEMENT_PX:g} px"
        )
    if not solved.fills:
        verdict = "failed" if failed else "good"
    elif len(failed) > len(no_camera):
        verdict = "failed"
    elif failed or solved.disagree or (rms is not None and rms > GOOD_AGREEMENT_PX):
        verdict = "usable"
    else:
        verdict = "good"
    report = {
        "total": len(frames),
        "tracked": sum(1 for f in frames if kinds[f] == "tracked"),
        "solved": len(filled),
        "failed": failed,
        "few_features": few,
        "uncertain": uncertain,
        "no_camera": no_camera,
        "behind_camera": behind,
        "by_frame": {str(f): kinds[f] for f in frames},
    }
    return verdict, reasons, report
