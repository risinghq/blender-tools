import json
import textwrap
from pathlib import Path

import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from .autotrack import track_clip
from .autotrack.pipeline import REPORT_KEY
from .core import plate as plates
from .core.plane import MAX_PLANES
from .core.scene import (
    DROP_KEY,
    FOUND_KEY,
    LIGHT_KEY,
    PROXY_KEY,
    SCALE_KEY,
    SURFACE_KEY,
    stored,
)
from .lightmatch.light import (
    ALBEDO,
    AMBIENT_SHARE,
    BAKE_FIRST,
    SOFT_KEY,
    add_pair,
    bake_environment,
    clear_pairs,
    environment_path,
    light_refusal,
    light_report,
    light_step,
    set_kind,
    set_mode,
    set_penumbra,
    set_reference,
)
from .lightmatch.summary import light_lines
from .planar.insert import compositor, insert_refusal, load_insert
from .planar.planar import DEFAULT_NAME, inserts, planar_refusal, planar_track
from .planar.planar import stored as planar_stored
from .planar.summary import planar_lines
from .setbuild.densify import densify, densify_refusal, densify_wall
from .setbuild.layout import (
    add_holdout,
    clear_proxies,
    holdout_names,
    holdout_refusal,
    holdout_report,
    proxy_refusal,
    proxy_report,
    remove_holdout,
    set_proxies,
)
from .setbuild.lengths import PRESETS, RECTANGLES
from .setbuild.summary import (
    densify_lines,
    found_lines,
    holdout_lines,
    plane_line,
    proxy_lines,
    scale_lines,
    surface_lines,
)
from .setbuild.surface import (
    clicked_refusal,
    clicked_scale,
    find_refusal,
    find_surface,
    pick_surface,
    rectangle_clicks,
    rectangle_refusal,
    rectangle_surface,
    scale_refusal,
    selected_tracks,
    set_scale,
    set_surface,
    surface_refusal,
    units,
)
from .simulate.drop import drop_objects, drop_refusal
from .simulate.summary import drop_lines

CUSTOM = "custom"
RECTANGLE = "rectangle"

VERDICT_ICONS = {"good": "CHECKMARK", "usable": "INFO", "failed": "ERROR"}
CORNER_COLOUR = (1.0, 0.75, 0.1, 1.0)


def stored_report(scene):
    raw = scene.get(REPORT_KEY)
    return json.loads(raw) if raw else None


def _clip(context):
    return getattr(context.space_data, "clip", None)


def _solved_refusal(context):
    clip = _clip(context)
    if clip is None:
        return "Open a clip in this editor"
    if not clip.tracking.objects.active.reconstruction.is_valid:
        return "Track and solve the clip first"
    return None


def _allowed(cls, reason):
    if reason:
        cls.poll_message_set(reason)
        return False
    return True


def _run(operator, context, step):
    """Run step, report a refusal as an error, and leave the scene as it was
    when step refuses before changing it."""
    context.window.cursor_set("WAIT")
    try:
        lines = step()
    except (RuntimeError, ValueError) as e:
        operator.report({"ERROR"}, str(e))
        return {"CANCELLED"}
    finally:
        context.window.cursor_set("DEFAULT")
    operator.report({"WARNING" if lines[-1].startswith("Warning") else "INFO"}, "; ".join(lines))
    return {"FINISHED"}


class TRACKSOLVE_OT_track(bpy.types.Operator):
    """Detect, track and solve the camera of the open clip, then report how good the solve is"""

    bl_idname = "tracksolve.track"
    bl_label = "Track and Solve"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        clip = getattr(context.space_data, "clip", None)
        return clip is not None and clip.source in {"MOVIE", "SEQUENCE"}

    def invoke(self, context, event):
        if not context.space_data.clip.tracking.objects.active.reconstruction.is_valid:
            return self.execute(context)
        return context.window_manager.invoke_confirm(
            self,
            event,
            title="Solve the clip again?",
            message="The clip is solved. A new solve replaces its tracks, camera, surface, "
            "scale and cubes",
            confirm_text="Track and Solve Again",
            icon="WARNING",
        )

    def execute(self, context):
        clip = context.space_data.clip
        context.window.cursor_set("WAIT")
        try:
            report = track_clip(bpy.path.abspath(clip.filepath, library=clip.library))
        except (RuntimeError, ValueError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        finally:
            context.window.cursor_set("DEFAULT")
        level = {"good": "INFO", "usable": "WARNING", "failed": "ERROR"}[report["verdict"]]
        self.report(
            {level},
            f"{report['verdict']}: {report['frames']['solved']} of "
            f"{report['frames']['total']} frames, {report['error_px']['average']} px",
        )
        return {"FINISHED"}


class TRACKSOLVE_OT_open_plate(bpy.types.Operator):
    """Open a plate bin/ingest wrote: its plate.json, or the folder that holds it"""

    bl_idname = "tracksolve.open_plate"
    bl_label = "Open Plate"
    bl_options = {"REGISTER"}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return context.space_data is not None and context.space_data.type == "CLIP_EDITOR"

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        path = Path(bpy.path.abspath(self.filepath))
        if not plates.is_plate(path):
            self.report({"ERROR"}, f"{path} is not a plate folder or its plate.json")
            return {"CANCELLED"}
        frame = plates.first_frame(path)
        clip = bpy.data.movieclips.load(str(frame), check_existing=True)
        context.space_data.clip = clip
        plate = plates.read(frame)
        self.report({"INFO"}, f"{plate['plate']['frames']} frames at {plate['plate']['fps']} fps")
        return {"FINISHED"}


class TRACKSOLVE_OT_find_surface(bpy.types.Operator):
    """Rank the planes in the solve and select the largest floor's tracks, to check them"""

    bl_idname = "tracksolve.find_surface"
    bl_label = "Find Surface"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _allowed(cls, _solved_refusal(context) or find_refusal(_clip(context)))

    def execute(self, context):
        def step():
            find_surface(context.scene, _clip(context))
            return found_lines(stored(context.scene, FOUND_KEY))

        return _run(self, context, step)


class TRACKSOLVE_OT_pick_surface(bpy.types.Operator):
    """Select the tracks of this plane, to check before Set Surface"""

    bl_idname = "tracksolve.pick_surface"
    bl_label = "Pick Plane"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(min=0, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _allowed(cls, _solved_refusal(context))

    def execute(self, context):
        def step():
            pick_surface(context.scene, _clip(context), self.index)
            return found_lines(stored(context.scene, FOUND_KEY))

        return _run(self, context, step)


class TRACKSOLVE_OT_densify(bpy.types.Operator):
    """Track more features inside the surface's outline and add those that lie on its plane"""

    bl_idname = "tracksolve.densify"
    bl_label = "Densify"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _allowed(
            cls, _solved_refusal(context) or densify_refusal(context.scene, _clip(context))
        )

    def execute(self, context):
        def step():
            result, _ = densify(context.scene, _clip(context), log=lambda line: None)
            return [densify_lines(result)]

        return _run(self, context, step)


class TRACKSOLVE_OT_set_surface(bpy.types.Operator):
    """Fit the surface to the selected tracks and put it at Z = 0, +Z toward the camera"""

    bl_idname = "tracksolve.set_surface"
    bl_label = "Set Surface"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = _solved_refusal(context)
        if reason is None:
            clip = _clip(context)
            reason = surface_refusal(context.scene, clip, selected_tracks(clip))
        return _allowed(cls, reason)

    def execute(self, context):
        clip = _clip(context)
        return _run(
            self,
            context,
            lambda: surface_lines(set_surface(context.scene, clip, selected_tracks(clip))),
        )


class TRACKSOLVE_OT_set_scale(bpy.types.Operator):
    """Scale the scene so the 2 selected tracks are the length entered apart, in metres"""

    bl_idname = "tracksolve.set_scale"
    bl_label = "Set Scale"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = _solved_refusal(context)
        if reason is None:
            clip = _clip(context)
            length = context.scene.tracksolve.scale_length
            reason = scale_refusal(context.scene, clip, selected_tracks(clip), length)
        return _allowed(cls, reason)

    def execute(self, context):
        clip = _clip(context)
        length = context.scene.tracksolve.scale_length
        return _run(
            self,
            context,
            lambda: scale_lines(set_scale(context.scene, clip, selected_tracks(clip), length)),
        )


class TRACKSOLVE_point(bpy.types.PropertyGroup):
    co: bpy.props.FloatVectorProperty(size=2)


def _preset(settings):
    return None if settings.scale_preset == CUSTOM else settings.scale_preset


def _sheet_check(settings):
    preset = _preset(settings)
    return settings.sheet_check and preset is not None and PRESETS[preset][2] is not None


def _rect_size(settings):
    if settings.rect_preset == CUSTOM:
        return tuple(settings.rect_size)
    return RECTANGLES[settings.rect_preset][1:]


def _rectangle_lines(context, frame, pixels):
    s = context.scene.tracksolve
    size = _rect_size(s)
    preset = None if s.rect_preset == CUSTOM else s.rect_preset
    clicks = rectangle_clicks(context.scene, frame, pixels, size)
    done = rectangle_surface(context.scene, _clip(context), clicks, size, preset)
    return [*scale_lines(done["scale"]), *surface_lines(done["surface"])]


class TRACKSOLVE_OT_click_scale(bpy.types.Operator):
    """Click 2 points on the surface in the footage; the scene is scaled so they are Length apart"""

    bl_idname = "tracksolve.click_scale"
    bl_label = "Click 2 Points"
    bl_options = {"REGISTER", "UNDO"}

    frame: bpy.props.IntProperty(
        name="Frame", description="The clip frame the points are on", options={"SKIP_SAVE"}
    )
    points: bpy.props.CollectionProperty(
        type=TRACKSOLVE_point,
        name="Points",
        description="The 2 points, then the sheet's other 2 corners, in pixels from the "
        "bottom left",
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        reason = _solved_refusal(context)
        if reason is None:
            s = context.scene.tracksolve
            if s.click_shape == RECTANGLE:
                reason = rectangle_refusal(context.scene, _clip(context), None, _rect_size(s))
            else:
                reason = clicked_refusal(context.scene, _clip(context), s.scale_length)
        return _allowed(cls, reason)

    @classmethod
    def description(cls, context, properties):
        if context.scene.tracksolve.click_shape == RECTANGLE:
            return (
                "Click the 4 corners of the rectangle in order around it; the surface's tilt "
                "and the scale are fitted to it, with the corners clicked before on other frames"
            )
        return cls.__doc__

    def invoke(self, context, event):
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == "WINDOW")
        self.space = context.space_data
        self.pivot = self.space.pivot_point
        self.space.pivot_point = "CURSOR"
        s = context.scene.tracksolve
        self.needed = 4 if s.click_shape == RECTANGLE or _sheet_check(s) else 2
        self.points.clear()
        context.window_manager.modal_handler_add(self)
        self._prompt(context)
        return {"RUNNING_MODAL"}

    def _prompt(self, context):
        n = len(self.points) + 1
        if context.scene.tracksolve.click_shape == RECTANGLE:
            text = f"Rectangle: click corner {n} of 4, in order around it"
        else:
            what = "point" if n <= 2 else "other sheet corner"
            text = f"Scale: click {what} {n} of {self.needed} on the surface"
        self.area.header_text_set(f"{text}. Esc cancels")

    def _over_footage(self, event):
        r = self.region
        return r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height

    def _clicked(self, context):
        with context.temp_override(area=self.area, region=self.region):
            bpy.ops.clip.cursor_set("INVOKE_DEFAULT")
        x, y = self.space.cursor_location
        width, height = self.space.clip.size
        frame = self.space.clip_user.frame_current
        if not self.points or frame != self.frame:
            self.frame = frame
            self.points.clear()
        self.points.add().co = (x * width, y * height)

    def _end(self, context, result):
        self.space.pivot_point = self.pivot
        self.area.header_text_set(None)
        return result

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            return self._end(context, {"CANCELLED"})
        if event.type != "LEFTMOUSE" or event.value != "PRESS" or not self._over_footage(event):
            return {"PASS_THROUGH"}
        self._clicked(context)
        if len(self.points) < self.needed:
            self._prompt(context)
            return {"RUNNING_MODAL"}
        return self._end(context, self.execute(context))

    def execute(self, context):
        s = context.scene.tracksolve
        pixels = [tuple(p.co) for p in self.points]
        if s.click_shape == RECTANGLE:
            return _run(self, context, lambda: _rectangle_lines(context, self.frame, pixels))
        return _run(
            self,
            context,
            lambda: scale_lines(
                clicked_scale(
                    context.scene,
                    _clip(context),
                    self.frame,
                    pixels[:2],
                    s.scale_length,
                    _preset(s),
                    pixels[2:],
                )
            ),
        )


def _drop_source(settings):
    if settings.drop_source == "cubes":
        return None
    path = bpy.path.abspath(settings.drop_file) if settings.drop_file else None
    return {settings.drop_source: settings.drop_name, "from": path}


class TRACKSOLVE_OT_drop_cubes(bpy.types.Operator):
    """Drop rigid bodies onto the surface, bake their fall among the proxies and holdouts"""

    bl_idname = "tracksolve.drop_cubes"
    bl_label = "Drop Cubes"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _allowed(
            cls, _solved_refusal(context) or drop_refusal(context.scene, _clip(context))
        )

    def execute(self, context):
        s = context.scene.tracksolve
        return _run(
            self,
            context,
            lambda: drop_lines(
                drop_objects(
                    context.scene,
                    _clip(context),
                    s.drop_count,
                    s.drop_size,
                    s.drop_height,
                    s.drop_seed,
                    _drop_source(s),
                    s.drop_tilt,
                    s.drop_spin,
                    tuple(s.drop_scale),
                )
            ),
        )


def _kept_planes(context):
    s = context.scene.tracksolve
    found = stored(context.scene, FOUND_KEY) or {}
    count = len(found.get("planes", []))
    return [i + 1 for i in range(count) if s.layout_keep[i] and i != found.get("pick")]


def _wall_tracks(context):
    if not context.scene.tracksolve.layout_selected:
        return []
    return [selected_tracks(_clip(context))]


class TRACKSOLVE_OT_set_proxies(bpy.types.Operator):
    """Cut the surface plane to its outline and add the kept planes as walls that catch shadows"""

    bl_idname = "tracksolve.set_proxies"
    bl_label = "Set Proxies"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = _solved_refusal(context)
        if reason is None:
            reason = proxy_refusal(context.scene, _clip(context), *_proxy_args(context))
        return _allowed(cls, reason)

    def execute(self, context):
        return _run(
            self,
            context,
            lambda: proxy_lines(set_proxies(context.scene, _clip(context), *_proxy_args(context))),
        )


def _proxy_args(context, typed=True):
    """The panel's proxy set: kept planes, margin, wall tracks and, when
    typed, the room floor's depth, None for 0."""
    s = context.scene.tracksolve
    depth = s.layout_floor_depth if typed and s.layout_floor_depth > 0 else None
    return _kept_planes(context), s.layout_margin, _wall_tracks(context), depth


class TRACKSOLVE_OT_clear_proxies(bpy.types.Operator):
    """Remove the walls and give the surface plane back the rectangle around the surface"""

    bl_idname = "tracksolve.clear_proxies"
    bl_label = "Clear Proxies"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = _solved_refusal(context)
        if reason is None and not stored(context.scene, PROXY_KEY):
            reason = "There is no proxy set"
        return _allowed(cls, reason)

    def execute(self, context):
        return _run(
            self, context, lambda: proxy_lines(clear_proxies(context.scene, _clip(context)))
        )


HOLDOUT_CLICKS = {"rectangle": 3, "quad": 4, "cylinder": 2}


def _footprint_prompt(kind, n):
    if kind == "cylinder":
        return "the centre of its footprint" if n == 1 else "a point on its footprint's rim"
    return f"corner {n} of {HOLDOUT_CLICKS[kind]} of its footprint, in order around it"


def _holdout_shape(settings):
    return "cylinder" if settings.holdout_footprint == "cylinder" else "box"


def _typed_height(settings):
    return settings.holdout_height if settings.holdout_height > 0 else None


class TRACKSOLVE_OT_add_holdout(bpy.types.Operator):
    """Click a real object's footprint, then its top edge; CG behind it is hidden"""

    bl_idname = "tracksolve.add_holdout"
    bl_label = "Add Holdout"
    bl_options = {"REGISTER", "UNDO"}

    frame: bpy.props.IntProperty(
        name="Frame", description="The clip frame the footprint is on", options={"SKIP_SAVE"}
    )
    points: bpy.props.CollectionProperty(
        type=TRACKSOLVE_point,
        name="Footprint",
        description="The footprint clicks, in pixels from the bottom left",
        options={"SKIP_SAVE"},
    )
    top_frame: bpy.props.IntProperty(
        name="Top Frame", description="The frame the top edge is clicked on", options={"SKIP_SAVE"}
    )
    top: bpy.props.FloatVectorProperty(
        name="Top",
        description="The top edge click in pixels from the bottom left",
        size=2,
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        reason = _solved_refusal(context)
        if reason is None:
            s = context.scene.tracksolve
            frame = context.scene.frame_current
            height = _typed_height(s)
            reason = holdout_refusal(
                context.scene,
                _clip(context),
                frame,
                None,
                _holdout_shape(s),
                height,
                None if height else (frame, None),
            )
        return _allowed(cls, reason)

    def invoke(self, context, event):
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == "WINDOW")
        self.space = context.space_data
        self.pivot = self.space.pivot_point
        self.space.pivot_point = "CURSOR"
        self.needed = HOLDOUT_CLICKS[context.scene.tracksolve.holdout_footprint]
        self.points.clear()
        self.top_frame = 0
        self.drawn = []
        self.handler = bpy.types.SpaceClipEditor.draw_handler_add(
            _draw_corners, (self.drawn, self.region), "WINDOW", "POST_PIXEL"
        )
        context.window_manager.modal_handler_add(self)
        self._prompt(context)
        return {"RUNNING_MODAL"}

    def _prompt(self, context):
        s = context.scene.tracksolve
        n = len(self.points) + 1
        if n <= self.needed:
            text = f"Holdout: click {_footprint_prompt(s.holdout_footprint, n)}"
        else:
            text = (
                f"Holdout: go to another frame and click the object's near top edge "
                f"(footprint on frame {self.frame})"
            )
        self.area.header_text_set(f"{text}. Esc cancels")
        self.area.tag_redraw()

    def _over_footage(self, event):
        r = self.region
        return r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height

    def _click(self, context):
        with context.temp_override(area=self.area, region=self.region):
            bpy.ops.clip.cursor_set("INVOKE_DEFAULT")
        u, v = self.space.cursor_location
        width, height = self.space.clip.size
        return (u, v), (u * width, v * height)

    def _end(self, context, result):
        self.space.pivot_point = self.pivot
        bpy.types.SpaceClipEditor.draw_handler_remove(self.handler, "WINDOW")
        self.area.header_text_set(None)
        self.area.tag_redraw()
        return result

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            return self._end(context, {"CANCELLED"})
        if event.type != "LEFTMOUSE" or event.value != "PRESS" or not self._over_footage(event):
            return {"PASS_THROUGH"}
        view, pixel = self._click(context)
        frame = self.space.clip_user.frame_current
        if len(self.points) < self.needed:
            if self.points and frame != self.frame:
                self.points.clear()
                self.drawn.clear()
            self.frame = frame
            self.points.add().co = pixel
            self.drawn.append(view)
            if len(self.points) < self.needed or _typed_height(context.scene.tracksolve) is None:
                self._prompt(context)
                return {"RUNNING_MODAL"}
        else:
            self.top_frame = frame
            self.top = pixel
        return self._end(context, self.execute(context))

    def execute(self, context):
        s = context.scene.tracksolve
        pixels = [tuple(p.co) for p in self.points]
        height = _typed_height(s)
        top = None if height else (self.top_frame, tuple(self.top))
        return _run(
            self,
            context,
            lambda: holdout_lines(
                add_holdout(
                    context.scene,
                    _clip(context),
                    self.frame,
                    pixels,
                    _holdout_shape(s),
                    height,
                    top,
                    s.holdout_name or None,
                )
            ),
        )


class TRACKSOLVE_OT_click_room_floor(bpy.types.Operator):
    """Click a point on the surface's edge, then the room's floor straight below it, and
    set the proxies with the room floor that deep"""

    bl_idname = "tracksolve.click_room_floor"
    bl_label = "Click Room Floor"
    bl_options = {"REGISTER", "UNDO"}

    frame: bpy.props.IntProperty(
        name="Frame", description="The clip frame both clicks are on", options={"SKIP_SAVE"}
    )
    points: bpy.props.CollectionProperty(
        type=TRACKSOLVE_point,
        name="Clicks",
        description="The edge and floor clicks, in pixels from the bottom left",
        options={"SKIP_SAVE"},
    )

    _over_footage = TRACKSOLVE_OT_add_holdout._over_footage
    _click = TRACKSOLVE_OT_add_holdout._click
    _end = TRACKSOLVE_OT_add_holdout._end
    clicks = 2

    @classmethod
    def poll(cls, context):
        reason = _solved_refusal(context)
        if reason is None:
            reason = proxy_refusal(context.scene, _clip(context), *_proxy_args(context, False))
        return _allowed(cls, reason)

    def invoke(self, context, event):
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == "WINDOW")
        self.space = context.space_data
        self.pivot = self.space.pivot_point
        self.space.pivot_point = "CURSOR"
        self.points.clear()
        self.drawn = []
        self.handler = bpy.types.SpaceClipEditor.draw_handler_add(
            _draw_corners, (self.drawn, self.region), "WINDOW", "POST_PIXEL"
        )
        context.window_manager.modal_handler_add(self)
        self._prompt()
        return {"RUNNING_MODAL"}

    def _prompt(self):
        text = (
            "Room floor: click a point on the surface's edge"
            if not self.points
            else "Room floor: click the floor straight below that point"
        )
        self.area.header_text_set(f"{text}. Esc cancels")
        self.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            return self._end(context, {"CANCELLED"})
        if event.type != "LEFTMOUSE" or event.value != "PRESS" or not self._over_footage(event):
            return {"PASS_THROUGH"}
        view, pixel = self._click(context)
        frame = self.space.clip_user.frame_current
        if self.points and frame != self.frame:
            self.points.clear()
            self.drawn.clear()
        self.frame = frame
        self.points.add().co = pixel
        self.drawn.append(view)
        if len(self.points) < self.clicks:
            self._prompt()
            return {"RUNNING_MODAL"}
        return self._end(context, self.execute(context))

    def execute(self, context):
        edge, below = (tuple(p.co) for p in self.points)
        planes, margin, tracks, _ = _proxy_args(context, False)

        def step():
            report = set_proxies(
                context.scene,
                _clip(context),
                planes,
                margin,
                tracks,
                floor_clicks=(self.frame, edge, below),
            )
            context.scene.tracksolve.layout_floor_depth = report["room_floor"]["depth"]
            return proxy_lines(report)

        return _run(self, context, step)


class TRACKSOLVE_OT_outline_wall(bpy.types.Operator):
    """Click the 4 corners of a wall the planes miss: points are found inside, fitted as a
    wall, selected, and the proxies set with them"""

    bl_idname = "tracksolve.outline_wall"
    bl_label = "Outline Wall"
    bl_options = {"REGISTER", "UNDO"}

    frame: bpy.props.IntProperty(
        name="Frame", description="The clip frame the corners are on", options={"SKIP_SAVE"}
    )
    points: bpy.props.CollectionProperty(
        type=TRACKSOLVE_point,
        name="Corners",
        description="The wall's corners, in pixels from the bottom left",
        options={"SKIP_SAVE"},
    )

    _over_footage = TRACKSOLVE_OT_add_holdout._over_footage
    _click = TRACKSOLVE_OT_add_holdout._click
    _end = TRACKSOLVE_OT_add_holdout._end
    invoke = TRACKSOLVE_OT_click_room_floor.invoke
    modal = TRACKSOLVE_OT_click_room_floor.modal
    clicks = 4

    @classmethod
    def poll(cls, context):
        reason = _solved_refusal(context)
        if reason is None:
            planes, margin, _, _ = _proxy_args(context, False)
            reason = proxy_refusal(context.scene, _clip(context), planes, margin, [])
        return _allowed(cls, reason)

    def _prompt(self):
        text = f"Outline wall: click corner {len(self.points) + 1} of 4 around it"
        self.area.header_text_set(f"{text}. Esc cancels")
        self.area.tag_redraw()

    def execute(self, context):
        clip = _clip(context)
        corners = [tuple(p.co) for p in self.points]

        def step():
            wall = densify_wall(context.scene, clip, self.frame, corners)
            for track in clip.tracking.tracks:
                track.select = track.name in wall["tracks"]
            context.scene.tracksolve.layout_selected = True
            planes, margin, tracks, depth = _proxy_args(context)
            report = set_proxies(context.scene, clip, planes, margin, tracks, floor_depth=depth)
            return proxy_lines({**report, "outlined": [wall]})

        return _run(self, context, step)


class TRACKSOLVE_OT_remove_holdout(bpy.types.Operator):
    """Remove this holdout"""

    bl_idname = "tracksolve.remove_holdout"
    bl_label = "Remove Holdout"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _allowed(cls, _solved_refusal(context))

    def execute(self, context):
        def step():
            remove_holdout(context.scene, _clip(context), self.name)
            return [f"Removed {self.name}"]

        return _run(self, context, step)


def _light_kind(settings):
    return None if settings.light_type == "auto" else settings.light_type


def _light_run(operator, context, step):
    scene, clip = context.scene, _clip(context)
    return _run(operator, context, lambda: light_lines(light_step(scene, clip, step)))


def _has_pairs(scene):
    return bool((stored(scene, LIGHT_KEY) or {}).get("pairs"))


def _soft(settings):
    return settings.light_mode == "soft"


def _light_mode(settings):
    """The mode and soft key share the panel's choice passes to a step."""
    if _soft(settings):
        return {"mode": "soft", "soft_key": settings.light_soft_key}
    return {"mode": "shadows"}


def _light_poll(cls, context, pairs=True, environment=False):
    reason = _solved_refusal(context) or light_refusal(context.scene, _clip(context))
    record = stored(context.scene, LIGHT_KEY) or {}
    if reason is None and pairs and not _has_pairs(context.scene):
        reason = "Click a shadow pair first: the light comes from the shadows"
    if reason is None and environment and not record.get("environment"):
        reason = BAKE_FIRST
    return _allowed(cls, reason)


class _LightClicks:
    """Clicks on one frame of the footage, origin bottom left, then step."""

    bl_options = {"REGISTER", "UNDO"}
    needed = 2
    enter_ends = False
    prompts = ()
    label = ""

    frame: bpy.props.IntProperty(
        name="Frame", description="The clip frame the clicks are on", options={"SKIP_SAVE"}
    )
    points: bpy.props.CollectionProperty(
        type=TRACKSOLVE_point,
        name="Clicks",
        description="The clicks in pixels from the bottom left",
        options={"SKIP_SAVE"},
    )

    def invoke(self, context, event):
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == "WINDOW")
        self.space = context.space_data
        self.pivot = self.space.pivot_point
        self.space.pivot_point = "CURSOR"
        self.points.clear()
        self.drawn = []
        self.handler = bpy.types.SpaceClipEditor.draw_handler_add(
            _draw_corners, (self.drawn, self.region), "WINDOW", "POST_PIXEL"
        )
        context.window_manager.modal_handler_add(self)
        self._prompt(context)
        return {"RUNNING_MODAL"}

    def _prompt(self, context):
        n = len(self.points)
        text = self.prompts[min(n, len(self.prompts) - 1)]
        self.area.header_text_set(f"{self.label}: {text}. Esc cancels")
        self.area.tag_redraw()

    def _over_footage(self, event):
        r = self.region
        return r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height

    def _end(self, context, result):
        self.space.pivot_point = self.pivot
        bpy.types.SpaceClipEditor.draw_handler_remove(self.handler, "WINDOW")
        self.area.header_text_set(None)
        self.area.tag_redraw()
        return result

    def _done(self):
        return len(self.points) >= self.needed

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            return self._end(context, {"CANCELLED"})
        if event.type in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS" and self._done():
            return self._end(context, self.execute(context))
        if event.type != "LEFTMOUSE" or event.value != "PRESS" or not self._over_footage(event):
            return {"PASS_THROUGH"}
        with context.temp_override(area=self.area, region=self.region):
            bpy.ops.clip.cursor_set("INVOKE_DEFAULT")
        u, v = self.space.cursor_location
        width, height = self.space.clip.size
        frame = self.space.clip_user.frame_current
        if self.points and frame != self.frame:
            self.points.clear()
            self.drawn.clear()
        self.frame = frame
        self.points.add().co = (u * width, v * height)
        self.drawn.append((u, v))
        if len(self.points) < self.needed or self.enter_ends:
            self._prompt(context)
            return {"RUNNING_MODAL"}
        return self._end(context, self.execute(context))


class TRACKSOLVE_OT_click_shadow_pair(_LightClicks, bpy.types.Operator):
    """Click a point on a real object, then its shadow on the surface; the light fits every pair"""

    bl_idname = "tracksolve.click_shadow_pair"
    bl_label = "Click Shadow Pair"
    label = "Shadow pair"
    prompts = (
        "click a point on a real object: a holdout's top edge or a solved track",
        "click the same point of its shadow on the surface",
    )

    @classmethod
    def poll(cls, context):
        return _light_poll(cls, context, pairs=False)

    def execute(self, context):
        shown, cast = (tuple(p.co) for p in self.points)
        kind = _light_kind(context.scene.tracksolve)
        return _light_run(
            self,
            context,
            lambda: add_pair(context.scene, _clip(context), self.frame, shown, cast, kind),
        )


class TRACKSOLVE_OT_click_penumbra(_LightClicks, bpy.types.Operator):
    """Click the inner, then the outer edge of a shadow's soft edge; the light is sized from it"""

    bl_idname = "tracksolve.click_penumbra"
    bl_label = "Click Penumbra"
    label = "Penumbra"
    prompts = (
        "click where the shadow's soft edge starts, at full shadow",
        "click where it ends, in full light",
    )

    @classmethod
    def poll(cls, context):
        return _light_poll(cls, context)

    def execute(self, context):
        inner, outer = (tuple(p.co) for p in self.points)
        return _light_run(
            self,
            context,
            lambda: set_penumbra(context.scene, _clip(context), self.frame, inner, outer),
        )


class TRACKSOLVE_OT_click_reference(_LightClicks, bpy.types.Operator):
    """Click around a white or grey region; the light is set so a CG card there matches it"""

    bl_idname = "tracksolve.click_reference"
    bl_label = "Click Reference"
    label = "Reference"
    needed = 3
    enter_ends = True
    prompts = (
        "click around a region of the white or grey surface",
        "click its next corner",
        "click its next corner",
        "click another corner, or press Enter to finish",
    )

    @classmethod
    def poll(cls, context):
        soft = _soft(context.scene.tracksolve)
        return _light_poll(cls, context, pairs=not soft, environment=soft)

    def execute(self, context):
        s = context.scene.tracksolve
        pixels = [tuple(p.co) for p in self.points]
        return _light_run(
            self,
            context,
            lambda: set_reference(
                context.scene,
                _clip(context),
                self.frame,
                pixels,
                s.light_albedo,
                s.light_ambient,
                **_light_mode(s),
            ),
        )


class TRACKSOLVE_OT_set_light_mode(bpy.types.Operator):
    """Light the scene in the chosen mode: soft from the environment, or from the shadow pairs"""

    bl_idname = "tracksolve.set_light_mode"
    bl_label = "Set Light Mode"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        soft = _soft(context.scene.tracksolve)
        return _light_poll(cls, context, pairs=not soft, environment=soft)

    def execute(self, context):
        s = context.scene.tracksolve
        return _light_run(
            self, context, lambda: set_mode(context.scene, _clip(context), **_light_mode(s))
        )


class TRACKSOLVE_OT_fit_light(bpy.types.Operator):
    """Fit the light to the clicked pairs again as the chosen type"""

    bl_idname = "tracksolve.fit_light"
    bl_label = "Fit Light"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _light_poll(cls, context)

    def execute(self, context):
        kind = _light_kind(context.scene.tracksolve)
        return _light_run(self, context, lambda: set_kind(context.scene, _clip(context), kind))


class TRACKSOLVE_OT_bake_environment(bpy.types.Operator):
    """Bake the footage, seen from the surface, into an environment beside the .blend"""

    bl_idname = "tracksolve.bake_environment"
    bl_label = "Bake Environment"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if not bpy.data.filepath:
            return _allowed(cls, "Save the .blend first: the environment is written beside it")
        return _light_poll(cls, context, pairs=False)

    def execute(self, context):
        path = environment_path(bpy.data.filepath)
        mode = _light_mode(context.scene.tracksolve)
        return _light_run(
            self, context, lambda: bake_environment(context.scene, _clip(context), path, **mode)
        )


class TRACKSOLVE_OT_clear_light(bpy.types.Operator):
    """Forget the shadow pairs, the penumbra and the reference; a baked environment stays"""

    bl_idname = "tracksolve.clear_light"
    bl_label = "Clear Light"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = _solved_refusal(context) or light_refusal(context.scene, _clip(context))
        if reason is None and not stored(context.scene, LIGHT_KEY):
            reason = "There is no light to clear: the fixed sun lights the scene"
        return _allowed(cls, reason)

    def execute(self, context):
        def step():
            report = clear_pairs(context.scene, _clip(context))
            if report and report.get("environment"):
                return ["Light cleared: the environment lights the scene"]
            return ["Light cleared: the fixed sun lights the scene"]

        return _run(self, context, step)


def _draw_corners(points, region):
    view = region.view2d
    pixels = [view.view_to_region(u, v, clip=False) for u, v in points]
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    shader.uniform_float("color", CORNER_COLOUR)
    gpu.state.line_width_set(2.0)
    gpu.state.point_size_set(8.0)
    loop = pixels + pixels[:1] if len(pixels) == 4 else pixels
    if len(loop) > 1:
        batch_for_shader(shader, "LINE_STRIP", {"pos": loop}).draw(shader)
    batch_for_shader(shader, "POINTS", {"pos": pixels}).draw(shader)
    gpu.state.line_width_set(1.0)
    gpu.state.point_size_set(1.0)


class TRACKSOLVE_OT_pick_corners(bpy.types.Operator):
    """Click the 4 corners of a flat thing in the clip, in order around it, on the frame shown"""

    bl_idname = "tracksolve.pick_corners"
    bl_label = "Pick Corners"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        if _clip(context) is None:
            return _allowed(cls, "Open a clip in this editor")
        return True

    def invoke(self, context, event):
        self.region = next(r for r in context.area.regions if r.type == "WINDOW")
        self.points = []
        self.handler = bpy.types.SpaceClipEditor.draw_handler_add(
            _draw_corners, (self.points, self.region), "WINDOW", "POST_PIXEL"
        )
        context.window_manager.modal_handler_add(self)
        self._status(context)
        return {"RUNNING_MODAL"}

    def _status(self, context):
        context.area.header_text_set(
            f"Click corner {len(self.points) + 1} of 4 in order around the flat thing. "
            "Right-click or Esc cancels"
        )
        context.area.tag_redraw()

    def _end(self, context):
        bpy.types.SpaceClipEditor.draw_handler_remove(self.handler, "WINDOW")
        context.area.header_text_set(None)
        context.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            self._end(context)
            return {"CANCELLED"}
        if event.type != "LEFTMOUSE" or event.value != "PRESS":
            return {"PASS_THROUGH"}
        x, y = event.mouse_x - self.region.x, event.mouse_y - self.region.y
        if not (0 <= x < self.region.width and 0 <= y < self.region.height):
            return {"PASS_THROUGH"}
        self.points.append(self.region.view2d.region_to_view(x, y))
        if len(self.points) < 4:
            self._status(context)
            return {"RUNNING_MODAL"}
        self._end(context)
        width, height = _clip(context).size
        s = context.scene.tracksolve
        s.planar_corners = [c for u, v in self.points for c in (u * width, (1 - v) * height)]
        s.planar_frame = context.scene.frame_current
        self.report({"INFO"}, f"Corners set on frame {s.planar_frame}")
        return {"FINISHED"}


def _corners(settings):
    c = list(settings.planar_corners)
    return [c[i : i + 2] for i in range(0, 8, 2)]


def _planar_refusal(context):
    s = context.scene.tracksolve
    if s.planar_frame == 0:
        return "Pick the 4 corners first"
    if s.planar_image and (reason := insert_refusal(bpy.path.abspath(s.planar_image))):
        return reason
    return planar_refusal(_clip(context), s.planar_frame, _corners(s), s.planar_name)


class TRACKSOLVE_OT_planar_track(bpy.types.Operator):
    """Track the picked corners over the clip as a plane track and pin the image to it"""

    bl_idname = "tracksolve.planar_track"
    bl_label = "Planar Track"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if _clip(context) is None:
            return _allowed(cls, "Open a clip in this editor")
        return _allowed(cls, _planar_refusal(context))

    def execute(self, context):
        s = context.scene.tracksolve
        scene, clip = context.scene, _clip(context)

        def step():
            image = bpy.path.abspath(s.planar_image) if s.planar_image else None
            insert = load_insert(image)
            planar_track(scene, clip, s.planar_frame, _corners(s), s.planar_name, insert)
            compositor(clip, inserts(clip, scene))
            return planar_lines(s.planar_name, planar_stored(scene)[s.planar_name])

        return _run(self, context, step)


def _off_preset(settings):
    preset = _preset(settings)
    return preset is not None and abs(settings.scale_length - PRESETS[preset][1]) > 1e-6


def _preset_changed(settings, context):
    if _off_preset(settings):
        settings.scale_length = PRESETS[settings.scale_preset][1]


def _length_changed(settings, context):
    if _off_preset(settings):
        settings.scale_preset = CUSTOM


class TRACKSOLVE_settings(bpy.types.PropertyGroup):
    scale_preset: bpy.props.EnumProperty(
        name="Known Length",
        description="A length to scale by: a sheet's or a card's side, or a custom length",
        items=[(CUSTOM, "Custom", "Type the length")]
        + [(key, label, f"{length} m") for key, (label, length, _) in PRESETS.items()],
        default=CUSTOM,
        update=_preset_changed,
    )
    scale_length: bpy.props.FloatProperty(
        name="Length",
        description="The real distance between the 2 selected tracks or the 2 clicked points, "
        "in metres",
        default=1.0,
        min=0.0,
        precision=4,
        update=_length_changed,
    )
    click_shape: bpy.props.EnumProperty(
        name="Click",
        description="What Click takes on a frame of the footage",
        items=[
            ("points", "2 Points", "2 points a known length apart scale the scene"),
            (
                RECTANGLE,
                "Rectangle",
                "The 4 corners of a rectangle of known size on the surface fit the surface's "
                "tilt and the scale together",
            ),
        ],
        default="points",
    )
    rect_preset: bpy.props.EnumProperty(
        name="Rectangle",
        description="The rectangle's size: a sheet's, a card's, or custom sides",
        items=[(key, label, f"{w} x {h} m") for key, (label, w, h) in RECTANGLES.items()]
        + [(CUSTOM, "Custom", "Type its sides")],
        default="a4",
    )
    rect_size: bpy.props.FloatVectorProperty(
        name="Sides",
        description="The custom rectangle's sides, in metres",
        size=2,
        default=(0.297, 0.21),
        min=0.0,
        precision=4,
    )
    sheet_check: bpy.props.BoolProperty(
        name="Sheet Check",
        description="After the 2 points, click the sheet's other 2 corners to measure its sides "
        "against the preset's sheet",
        default=False,
    )
    drop_count: bpy.props.IntProperty(
        name="Count", description="How many bodies to drop", default=12, min=1, max=200
    )
    drop_size: bpy.props.FloatProperty(
        name="Cube Size", description="The cubes' edge length", default=0.1, min=0.001, precision=3
    )
    drop_height: bpy.props.FloatProperty(
        name="Drop Height",
        description="The least height above the surface the bodies start from. "
        "They start higher when needed to be above the top of the frame",
        default=0.5,
        min=0.0,
        precision=3,
    )
    drop_seed: bpy.props.IntProperty(
        name="Seed", description="Changes where the bodies land and how they turn", default=1, min=0
    )
    drop_source: bpy.props.EnumProperty(
        name="Drop",
        description="What to drop",
        items=[
            ("cubes", "Cubes", "Cubes of the cube size"),
            ("object", "Object", "Copies of one object"),
            ("collection", "Collection", "Copies of a collection's objects, mixed"),
        ],
        default="cubes",
    )
    drop_name: bpy.props.StringProperty(
        name="Name", description="The object or collection to drop copies of"
    )
    drop_file: bpy.props.StringProperty(
        name="From File",
        description="A .blend to take the object or collection from. Empty takes it from this file",
        subtype="FILE_PATH",
    )
    drop_tilt: bpy.props.FloatProperty(
        name="Tilt",
        description="Tilt each body up to this many degrees from upright",
        default=180.0,
        min=0.0,
        max=180.0,
    )
    drop_spin: bpy.props.FloatProperty(
        name="Spin",
        description="Turn each body up to this many degrees about its own up axis",
        default=360.0,
        min=0.0,
        max=360.0,
    )
    drop_scale: bpy.props.FloatVectorProperty(
        name="Scale",
        description="Scale each body by a random factor from the first to the second",
        size=2,
        default=(1.0, 1.0),
        min=0.001,
        precision=2,
    )
    layout_keep: bpy.props.BoolVectorProperty(
        name="Keep",
        description="Keep this found plane as a wall proxy",
        size=MAX_PLANES,
    )
    layout_selected: bpy.props.BoolProperty(
        name="Selected Tracks as a Wall",
        description="Also build a wall through the selected tracks, for a wall Find did not rank",
        default=False,
    )
    layout_margin: bpy.props.FloatProperty(
        name="Margin",
        description="Grow each proxy's outline this far",
        default=0.05,
        min=0.0,
        precision=3,
    )
    layout_floor_depth: bpy.props.FloatProperty(
        name="Room Floor",
        description="Add the room's floor this far below the surface, so bodies that fall "
        "off the edge land. 0 adds none",
        default=0.0,
        min=0.0,
        precision=3,
    )
    holdout_footprint: bpy.props.EnumProperty(
        name="Footprint",
        description="How the object's footprint on the surface is clicked",
        items=[
            ("rectangle", "Rectangle", "3 corners; the 4th completes a rectangle"),
            ("quad", "Quad", "4 corners of any 4-sided footprint"),
            ("cylinder", "Cylinder", "The centre and a point on the rim"),
        ],
        default="rectangle",
    )
    holdout_height: bpy.props.FloatProperty(
        name="Height",
        description="The object's height. 0 asks for a click on its top edge on another frame",
        default=0.0,
        min=0.0,
        precision=3,
    )
    holdout_name: bpy.props.StringProperty(
        name="Name",
        description="The holdout's name. A holdout of the same name is replaced. "
        "Empty names it Holdout N",
    )
    light_type: bpy.props.EnumProperty(
        name="Type",
        description="The kind of light the shadow pairs are fitted to",
        items=[
            ("auto", "Auto", "A sun when the pairs agree on a direction, else a point light"),
            ("sun", "Sun", "Parallel light from one direction"),
            ("point", "Point", "Light from one place"),
            ("area", "Area", "A disc of light facing the shadows"),
        ],
        default="auto",
    )
    light_mode: bpy.props.EnumProperty(
        name="Mode",
        description="Where the light comes from",
        items=[
            (
                "soft",
                "Soft",
                "Soft room light from the baked environment, for a clip with no hard shadow",
            ),
            ("shadows", "Shadow Pairs", "A light fitted to clicked shadow pairs, for hard light"),
        ],
        default="soft",
    )
    light_soft_key: bpy.props.FloatProperty(
        name="Soft Key",
        description="The share of the reference's light that comes from a large soft key "
        "where the environment is brightest. 0 lights from the environment alone",
        default=SOFT_KEY,
        min=0.0,
        max=0.95,
        precision=2,
    )
    light_albedo: bpy.props.FloatProperty(
        name="Albedo",
        description="How much light the reference surface reflects: white paper is about 0.8",
        default=ALBEDO,
        min=0.01,
        max=1.0,
        precision=2,
    )
    light_ambient: bpy.props.FloatProperty(
        name="Ambient",
        description="The share of the reference's light that comes from the room, "
        "not the key light",
        default=AMBIENT_SHARE,
        min=0.0,
        max=0.95,
        precision=2,
    )
    planar_name: bpy.props.StringProperty(
        name="Name",
        description="The plane track's name. A planar track of the same name is replaced",
        default=DEFAULT_NAME,
    )
    planar_image: bpy.props.StringProperty(
        name="Image",
        description="The still, video or first image of a sequence to pin to the plane. "
        "Empty pins a numbered grid",
        subtype="FILE_PATH",
    )
    planar_corners: bpy.props.FloatVectorProperty(
        name="Corners",
        description="The picked corners in image pixels from the top left corner",
        size=8,
    )
    planar_frame: bpy.props.IntProperty(
        name="Frame", description="The frame the corners were picked on; 0 before a pick"
    )


def _number(value, unit, digits=3):
    return "none" if value is None else f"{value:.{digits}f} {unit}"


def _row(layout, name, value):
    split = layout.split(factor=0.45)
    split.label(text=name)
    split.label(text=value)


def _wrapped(layout, text, width):
    col = layout.column(align=True)
    col.scale_y = 0.7
    for i, line in enumerate(textwrap.wrap(text, width)):
        col.label(text=line, icon="DOT" if i == 0 else "BLANK1")


def _width(context):
    pixels_per_char = 7 * context.preferences.system.ui_scale
    return max(20, int(context.region.width / pixels_per_char) - 4)


def _result(layout, context, lines):
    box = layout.box()
    for line in lines:
        _wrapped(box, line, _width(context))


class TRACKSOLVE_PT_auto_track(bpy.types.Panel):
    # The toolbar's Track tab, beside Blender's own Detect, Track and Solve
    # buttons, is the tab the Movie Clip Editor opens on.
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Track"
    bl_label = "Auto Track"

    def draw(self, context):
        pass


class _Section:
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Track"
    bl_parent_id = "TRACKSOLVE_PT_auto_track"


class TRACKSOLVE_PT_track(_Section, bpy.types.Panel):
    bl_label = "Track"

    def draw(self, context):
        layout = self.layout
        row = layout.row(align=True)
        row.operator(TRACKSOLVE_OT_open_plate.bl_idname, icon="FILE_FOLDER")
        row.operator(TRACKSOLVE_OT_track.bl_idname, icon="CAMERA_DATA")
        report = stored_report(context.scene)
        if report is None:
            return

        box = layout.box()
        box.label(
            text=f"Verdict: {report['verdict']}",
            icon=VERDICT_ICONS[report["verdict"]],
        )
        for reason in report["reasons"]:
            _wrapped(box, reason, _width(context))

        col = layout.column(align=True)
        frames = report["frames"]
        error = report["error_px"]
        live = report["live_tracks"]
        focal = report["focal_length_mm"]
        _row(col, "Frames solved", f"{frames['solved']} of {frames['total']}")
        _row(col, "Average error", _number(error["average"], "px"))
        _row(col, "Median error", _number(error["median"], "px"))
        _row(col, "Worst error", _number(error["worst"], "px"))
        _row(col, "Fewest tracks", f"{live['min']} on frame {live['min_frame']}")
        _row(col, "Focal length", f"{focal['start']:g} to {_number(focal['solved'], 'mm', 2)}")
        _row(col, "Keyframes", f"{report['keyframes'][0]} and {report['keyframes'][1]}")
        _row(col, "Solver", report["solver"])
        _row(col, "Parallax", _number(report["parallax_px"], "px", 2))
        rolling = report.get("rolling_shutter")
        if rolling:
            _row(
                col,
                "Rolling shutter",
                f"{rolling['readout_ms']:g} ms, {rolling['drop'] * 100:.0f}% of error",
            )
        found = report.get("focal_curve")
        if found:
            low, high = found["range_mm"]
            ends = {
                (True, True): ", open both ends",
                (True, False): ", open below",
                (False, True): ", open above",
            }.get(tuple(found["open"]), "")
            _row(col, "Focal range", f"{low:.1f} to {high:.1f} mm{ends}")
        plate = report.get("plate")
        if plate is None:
            return
        col = layout.column(align=True)
        lens = plate["lens"]
        device = " ".join(x for x in (plate["device"]["make"], plate["device"]["model"]) if x) or (
            plate["device"]["software"] or "not named"
        )
        _row(col, "Plate rate", f"{report['clip']['fps']:g} fps")
        _row(col, "Device", device)
        _row(col, "Metadata focal", _number(lens["start_focal_mm"], "mm", 2))
        _row(col, "Start focal from", focal.get("source", "default"))
        if plate["warnings"]:
            _result(layout, context, plate["warnings"])


class TRACKSOLVE_PT_surface(_Section, bpy.types.Panel):
    bl_label = "Surface"

    def draw(self, context):
        layout = self.layout
        clip = _clip(context)
        selected = len(selected_tracks(clip)) if clip else 0
        layout.label(text=f"{selected} tracks selected")
        row = layout.row(align=True)
        row.operator(TRACKSOLVE_OT_find_surface.bl_idname, icon="VIEWZOOM")
        row.operator(TRACKSOLVE_OT_set_surface.bl_idname, icon="MESH_PLANE")
        layout.operator(TRACKSOLVE_OT_densify.bl_idname, icon="PARTICLE_POINT")
        found = stored(context.scene, FOUND_KEY)
        if found and "planes" in found:
            col = layout.column(align=True)
            for i, plane in enumerate(found["planes"]):
                op = col.operator(
                    TRACKSOLVE_OT_pick_surface.bl_idname,
                    text=plane_line(i, plane).strip(),
                    depress=i == found["pick"],
                )
                op.index = i
        surface = stored(context.scene, SURFACE_KEY)
        if surface:
            densified = surface.get("densify")
            lines = surface_lines(surface)
            _result(layout, context, [densify_lines(densified), *lines] if densified else lines)
        elif found:
            _result(layout, context, found_lines(found)[:1] + found_lines(found)[-1:])


class TRACKSOLVE_PT_scale(_Section, bpy.types.Panel):
    bl_label = "Scale"

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve
        layout.row().prop(s, "click_shape", expand=True)
        if s.click_shape == RECTANGLE:
            col = layout.column(align=True)
            col.prop(s, "rect_preset", text="")
            if s.rect_preset == CUSTOM:
                col.prop(s, "rect_size", text="")
            layout.operator(
                TRACKSOLVE_OT_click_scale.bl_idname,
                text="Click 4 Corners",
                icon="RESTRICT_SELECT_OFF",
            )
        else:
            col = layout.column(align=True)
            col.prop(s, "scale_preset", text="")
            col.prop(s, "scale_length", text="Length (m)")
            if _preset(s) and PRESETS[_preset(s)][2]:
                layout.prop(s, "sheet_check")
            row = layout.row(align=True)
            row.operator(TRACKSOLVE_OT_set_scale.bl_idname, icon="DRIVER_DISTANCE")
            row.operator(TRACKSOLVE_OT_click_scale.bl_idname, icon="RESTRICT_SELECT_OFF")
        scale = stored(context.scene, SCALE_KEY)
        if scale:
            _result(layout, context, scale_lines(scale))
        else:
            _result(layout, context, ["Distances are in solve units until the scale is set"])


def _unit(scene):
    return "m" if units(scene) == "metres" else "solve units"


class TRACKSOLVE_PT_layout(_Section, bpy.types.Panel):
    bl_label = "Layout"

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve
        unit = _unit(context.scene)
        found = stored(context.scene, FOUND_KEY)
        if found and "planes" in found:
            layout.label(text="Keep as walls")
            col = layout.column(align=True)
            for i, plane in enumerate(found["planes"]):
                row = col.row()
                row.enabled = i != found["pick"]
                row.prop(s, "layout_keep", index=i, text=plane_line(i, plane).strip())
        layout.prop(s, "layout_selected")
        layout.prop(s, "layout_margin", text=f"Margin ({unit})")
        row = layout.row(align=True)
        row.prop(s, "layout_floor_depth", text=f"Room Floor ({unit})")
        row.operator(TRACKSOLVE_OT_click_room_floor.bl_idname, text="", icon="RESTRICT_SELECT_OFF")
        layout.operator(TRACKSOLVE_OT_outline_wall.bl_idname, icon="MESH_PLANE")
        row = layout.row(align=True)
        row.operator(TRACKSOLVE_OT_set_proxies.bl_idname, icon="MOD_SOLIDIFY")
        row.operator(TRACKSOLVE_OT_clear_proxies.bl_idname, icon="X")
        proxies = proxy_report(context.scene) if stored(context.scene, PROXY_KEY) else None
        if proxies:
            _result(layout, context, proxy_lines(proxies))
        layout.separator()
        layout.row().prop(s, "holdout_footprint", expand=True)
        col = layout.column(align=True)
        col.prop(s, "holdout_height", text=f"Height ({unit})")
        col.prop(s, "holdout_name")
        layout.operator(TRACKSOLVE_OT_add_holdout.bl_idname, icon="MOD_MASK")
        names = holdout_names(context.scene)
        if names:
            box = layout.box()
            for name in names:
                row = box.row()
                row.label(text=holdout_lines(holdout_report(context.scene, name))[0])
                op = row.operator(TRACKSOLVE_OT_remove_holdout.bl_idname, text="", icon="X")
                op.name = name


class TRACKSOLVE_PT_light(_Section, bpy.types.Panel):
    bl_label = "Light"

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve
        layout.row().prop(s, "light_mode", expand=True)
        if _soft(s):
            layout.operator(TRACKSOLVE_OT_bake_environment.bl_idname, icon="WORLD")
            row = layout.row(align=True)
            row.prop(s, "light_soft_key")
            row.operator(TRACKSOLVE_OT_set_light_mode.bl_idname, text="", icon="FILE_REFRESH")
            layout.prop(s, "light_albedo")
            row = layout.row(align=True)
            row.operator(TRACKSOLVE_OT_click_reference.bl_idname, icon="EYEDROPPER")
            row.operator(TRACKSOLVE_OT_clear_light.bl_idname, text="", icon="X")
        else:
            layout.row().prop(s, "light_type", expand=True)
            row = layout.row(align=True)
            row.operator(TRACKSOLVE_OT_click_shadow_pair.bl_idname, icon="LIGHT_SUN")
            row.operator(TRACKSOLVE_OT_fit_light.bl_idname, text="", icon="FILE_REFRESH")
            layout.operator(TRACKSOLVE_OT_click_penumbra.bl_idname, icon="MOD_SMOOTH")
            col = layout.column(align=True)
            col.prop(s, "light_albedo")
            col.prop(s, "light_ambient")
            layout.operator(TRACKSOLVE_OT_click_reference.bl_idname, icon="EYEDROPPER")
            row = layout.row(align=True)
            row.operator(TRACKSOLVE_OT_bake_environment.bl_idname, icon="WORLD")
            row.operator(TRACKSOLVE_OT_set_light_mode.bl_idname, text="", icon="FILE_REFRESH")
            row.operator(TRACKSOLVE_OT_clear_light.bl_idname, text="", icon="X")
        if stored(context.scene, LIGHT_KEY):
            report = light_report(context.scene, _clip(context))
            lines = light_lines(report)
            if lines:
                _result(layout, context, lines)


class TRACKSOLVE_PT_drop(_Section, bpy.types.Panel):
    bl_label = "Drop"

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve
        unit = _unit(context.scene)
        layout.row().prop(s, "drop_source", expand=True)
        if s.drop_source != "cubes":
            col = layout.column(align=True)
            col.prop(s, "drop_file")
            if s.drop_file:
                col.prop(s, "drop_name")
            else:
                data = "objects" if s.drop_source == "object" else "collections"
                col.prop_search(s, "drop_name", bpy.data, data)
        col = layout.column(align=True)
        col.prop(s, "drop_count")
        col.prop(s, "drop_size", text=f"Cube Size ({unit})")
        col.prop(s, "drop_height", text=f"Drop Height ({unit})")
        col.prop(s, "drop_seed")
        col = layout.column(align=True)
        col.prop(s, "drop_tilt", text="Tilt (deg)")
        col.prop(s, "drop_spin", text="Spin (deg)")
        col.prop(s, "drop_scale", text="Scale")
        layout.operator(
            TRACKSOLVE_OT_drop_cubes.bl_idname,
            text="Drop Cubes" if s.drop_source == "cubes" else "Drop",
            icon="RIGID_BODY",
        )
        drop = stored(context.scene, DROP_KEY)
        if drop:
            _result(layout, context, drop_lines(drop))


class TRACKSOLVE_PT_planar(_Section, bpy.types.Panel):
    bl_label = "Planar"

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve
        col = layout.column(align=True)
        col.prop(s, "planar_name")
        col.prop(s, "planar_image")
        layout.operator(TRACKSOLVE_OT_pick_corners.bl_idname, icon="MOD_LATTICE")
        if s.planar_frame:
            corners = "  ".join(f"{x:.0f},{y:.0f}" for x, y in _corners(s))
            _result(layout, context, [f"Corners on frame {s.planar_frame}: {corners}"])
        layout.operator(TRACKSOLVE_OT_planar_track.bl_idname, icon="TRACKING")
        summary = planar_stored(context.scene).get(s.planar_name)
        if summary:
            _result(layout, context, planar_lines(s.planar_name, summary))


classes = (
    TRACKSOLVE_point,
    TRACKSOLVE_settings,
    TRACKSOLVE_OT_open_plate,
    TRACKSOLVE_OT_track,
    TRACKSOLVE_OT_find_surface,
    TRACKSOLVE_OT_pick_surface,
    TRACKSOLVE_OT_densify,
    TRACKSOLVE_OT_set_surface,
    TRACKSOLVE_OT_set_scale,
    TRACKSOLVE_OT_click_scale,
    TRACKSOLVE_OT_drop_cubes,
    TRACKSOLVE_OT_set_proxies,
    TRACKSOLVE_OT_clear_proxies,
    TRACKSOLVE_OT_click_room_floor,
    TRACKSOLVE_OT_outline_wall,
    TRACKSOLVE_OT_add_holdout,
    TRACKSOLVE_OT_remove_holdout,
    TRACKSOLVE_OT_click_shadow_pair,
    TRACKSOLVE_OT_click_penumbra,
    TRACKSOLVE_OT_click_reference,
    TRACKSOLVE_OT_fit_light,
    TRACKSOLVE_OT_set_light_mode,
    TRACKSOLVE_OT_bake_environment,
    TRACKSOLVE_OT_clear_light,
    TRACKSOLVE_OT_pick_corners,
    TRACKSOLVE_OT_planar_track,
    TRACKSOLVE_PT_auto_track,
    TRACKSOLVE_PT_track,
    TRACKSOLVE_PT_surface,
    TRACKSOLVE_PT_scale,
    TRACKSOLVE_PT_layout,
    TRACKSOLVE_PT_light,
    TRACKSOLVE_PT_drop,
    TRACKSOLVE_PT_planar,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tracksolve = bpy.props.PointerProperty(type=TRACKSOLVE_settings)


def unregister():
    del bpy.types.Scene.tracksolve
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
