import bpy

from .core import panel
from .core.plane import MAX_PLANES
from .core.scene import FOUND_KEY, PROXY_KEY, SCALE_KEY, SURFACE_KEY, stored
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
from .setbuild.matte import matte
from .setbuild.summary import (
    densify_lines,
    found_lines,
    holdout_lines,
    matte_lines,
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
)

CUSTOM = "custom"
RECTANGLE = "rectangle"


class TRACKSOLVE_OT_find_surface(bpy.types.Operator):
    """Rank the planes in the solve and select the largest floor's tracks, to check them"""

    bl_idname = "tracksolve.find_surface"
    bl_label = "Find Surface"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return panel.allowed(
            cls, panel.solved_refusal(context) or find_refusal(panel.clip(context))
        )

    def execute(self, context):
        def step():
            find_surface(context.scene, panel.clip(context))
            return found_lines(stored(context.scene, FOUND_KEY))

        return panel.run(self, context, step)


class TRACKSOLVE_OT_pick_surface(bpy.types.Operator):
    """Select the tracks of this plane, to check before Set Surface"""

    bl_idname = "tracksolve.pick_surface"
    bl_label = "Pick Plane"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(min=0, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return panel.allowed(cls, panel.solved_refusal(context))

    def execute(self, context):
        def step():
            pick_surface(context.scene, panel.clip(context), self.index)
            return found_lines(stored(context.scene, FOUND_KEY))

        return panel.run(self, context, step)


class TRACKSOLVE_OT_densify(bpy.types.Operator):
    """Track more features inside the surface's outline and add those that lie on its plane"""

    bl_idname = "tracksolve.densify"
    bl_label = "Densify"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return panel.allowed(
            cls,
            panel.solved_refusal(context) or densify_refusal(context.scene, panel.clip(context)),
        )

    def execute(self, context):
        def step():
            result, _ = densify(context.scene, panel.clip(context), log=lambda line: None)
            return [densify_lines(result)]

        return panel.run(self, context, step)


class TRACKSOLVE_OT_set_surface(bpy.types.Operator):
    """Fit the surface to the selected tracks and put it at Z = 0, +Z toward the camera"""

    bl_idname = "tracksolve.set_surface"
    bl_label = "Set Surface"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = panel.solved_refusal(context)
        if reason is None:
            clip = panel.clip(context)
            reason = surface_refusal(context.scene, clip, selected_tracks(clip))
        return panel.allowed(cls, reason)

    def execute(self, context):
        clip = panel.clip(context)
        return panel.run(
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
        reason = panel.solved_refusal(context)
        if reason is None:
            clip = panel.clip(context)
            length = context.scene.tracksolve.scale_length
            reason = scale_refusal(context.scene, clip, selected_tracks(clip), length)
        return panel.allowed(cls, reason)

    def execute(self, context):
        clip = panel.clip(context)
        length = context.scene.tracksolve.scale_length
        return panel.run(
            self,
            context,
            lambda: scale_lines(set_scale(context.scene, clip, selected_tracks(clip), length)),
        )


class SETBUILD_point(bpy.types.PropertyGroup):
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
    done = rectangle_surface(context.scene, panel.clip(context), clicks, size, preset)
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
        type=SETBUILD_point,
        name="Points",
        description="The 2 points, then the sheet's other 2 corners, in pixels from the "
        "bottom left",
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        reason = panel.solved_refusal(context)
        if reason is None:
            s = context.scene.tracksolve
            if s.click_shape == RECTANGLE:
                reason = rectangle_refusal(context.scene, panel.clip(context), None, _rect_size(s))
            else:
                reason = clicked_refusal(context.scene, panel.clip(context), s.scale_length)
        return panel.allowed(cls, reason)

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
            return panel.run(self, context, lambda: _rectangle_lines(context, self.frame, pixels))
        return panel.run(
            self,
            context,
            lambda: scale_lines(
                clicked_scale(
                    context.scene,
                    panel.clip(context),
                    self.frame,
                    pixels[:2],
                    s.scale_length,
                    _preset(s),
                    pixels[2:],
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
    return [selected_tracks(panel.clip(context))]


class TRACKSOLVE_OT_set_proxies(bpy.types.Operator):
    """Cut the surface plane to its outline and add the kept planes as walls that catch shadows"""

    bl_idname = "tracksolve.set_proxies"
    bl_label = "Set Proxies"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = panel.solved_refusal(context)
        if reason is None:
            reason = proxy_refusal(context.scene, panel.clip(context), *_proxy_args(context))
        return panel.allowed(cls, reason)

    def execute(self, context):
        return panel.run(
            self,
            context,
            lambda: proxy_lines(
                set_proxies(context.scene, panel.clip(context), *_proxy_args(context))
            ),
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
        reason = panel.solved_refusal(context)
        if reason is None and not stored(context.scene, PROXY_KEY):
            reason = "There is no proxy set"
        return panel.allowed(cls, reason)

    def execute(self, context):
        return panel.run(
            self, context, lambda: proxy_lines(clear_proxies(context.scene, panel.clip(context)))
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
        type=SETBUILD_point,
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
        reason = panel.solved_refusal(context)
        if reason is None:
            s = context.scene.tracksolve
            frame = context.scene.frame_current
            height = _typed_height(s)
            reason = holdout_refusal(
                context.scene,
                panel.clip(context),
                frame,
                None,
                _holdout_shape(s),
                height,
                None if height else (frame, None),
                s.holdout_on or None,
                s.holdout_name or None,
            )
        return panel.allowed(cls, reason)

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
            panel.draw_corners, (self.drawn, self.region), "WINDOW", "POST_PIXEL"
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
        return panel.run(
            self,
            context,
            lambda: holdout_lines(
                add_holdout(
                    context.scene,
                    panel.clip(context),
                    self.frame,
                    pixels,
                    _holdout_shape(s),
                    height,
                    top,
                    s.holdout_name or None,
                    s.holdout_on or None,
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
        type=SETBUILD_point,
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
        reason = panel.solved_refusal(context)
        if reason is None:
            reason = proxy_refusal(context.scene, panel.clip(context), *_proxy_args(context, False))
        return panel.allowed(cls, reason)

    def invoke(self, context, event):
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == "WINDOW")
        self.space = context.space_data
        self.pivot = self.space.pivot_point
        self.space.pivot_point = "CURSOR"
        self.points.clear()
        self.drawn = []
        self.handler = bpy.types.SpaceClipEditor.draw_handler_add(
            panel.draw_corners, (self.drawn, self.region), "WINDOW", "POST_PIXEL"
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
                panel.clip(context),
                planes,
                margin,
                tracks,
                floor_clicks=(self.frame, edge, below),
            )
            context.scene.tracksolve.layout_floor_depth = report["room_floor"]["depth"]
            return proxy_lines(report)

        return panel.run(self, context, step)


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
        type=SETBUILD_point,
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
        reason = panel.solved_refusal(context)
        if reason is None:
            planes, margin, _, _ = _proxy_args(context, False)
            reason = proxy_refusal(context.scene, panel.clip(context), planes, margin, [])
        return panel.allowed(cls, reason)

    def _prompt(self):
        text = f"Outline wall: click corner {len(self.points) + 1} of 4 around it"
        self.area.header_text_set(f"{text}. Esc cancels")
        self.area.tag_redraw()

    def execute(self, context):
        clip = panel.clip(context)
        corners = [tuple(p.co) for p in self.points]

        def step():
            wall = densify_wall(context.scene, clip, self.frame, corners)
            for track in clip.tracking.tracks:
                track.select = track.name in wall["tracks"]
            context.scene.tracksolve.layout_selected = True
            planes, margin, tracks, depth = _proxy_args(context)
            report = set_proxies(context.scene, clip, planes, margin, tracks, floor_depth=depth)
            return proxy_lines({**report, "outlined": [wall]})

        return panel.run(self, context, step)


class TRACKSOLVE_OT_remove_holdout(bpy.types.Operator):
    """Remove this holdout"""

    bl_idname = "tracksolve.remove_holdout"
    bl_label = "Remove Holdout"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return panel.allowed(cls, panel.solved_refusal(context))

    def execute(self, context):
        def step():
            remove_holdout(context.scene, panel.clip(context), self.name)
            return [f"Removed {self.name}"]

        return panel.run(self, context, step)


class TRACKSOLVE_OT_matte_holdout(bpy.types.Operator):
    """Follow the real object through the footage with SAM 2.1, so the CG
    behind this holdout shows around the object's outline and not only its
    box. A matted holdout catches no shadows. Downloads the model, 182 MB,
    the first time"""

    bl_idname = "tracksolve.matte_holdout"
    bl_label = "Matte Holdout"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return panel.allowed(cls, panel.solved_refusal(context))

    def execute(self, context):
        def step():
            models = bpy.utils.extension_path_user(__package__, path="models", create=True)
            report = matte(context.scene, panel.clip(context), self.name, None, models, show=print)
            return matte_lines(report)

        return panel.run(self, context, step)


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
    holdout_on: bpy.props.StringProperty(
        name="On",
        description="The holdout this one stands on: its footprint is clicked on that "
        "holdout's top. Empty stands it on the surface",
    )


class SETBUILD_PT_set(bpy.types.Panel):
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Set"
    bl_label = "Set from Footage"

    def draw(self, context):
        pass


class _Section:
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Set"
    bl_parent_id = "SETBUILD_PT_set"


class SETBUILD_PT_surface(_Section, bpy.types.Panel):
    bl_label = "Surface"

    def draw(self, context):
        layout = self.layout
        clip = panel.clip(context)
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
            panel.result(
                layout, context, [densify_lines(densified), *lines] if densified else lines
            )
        elif found:
            panel.result(layout, context, found_lines(found)[:1] + found_lines(found)[-1:])


class SETBUILD_PT_scale(_Section, bpy.types.Panel):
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
            panel.result(layout, context, scale_lines(scale))
        else:
            panel.result(layout, context, ["Distances are in solve units until the scale is set"])


class SETBUILD_PT_layout(_Section, bpy.types.Panel):
    bl_label = "Layout"

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve
        unit = panel.unit_label(context.scene)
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
            panel.result(layout, context, proxy_lines(proxies))
        layout.separator()
        layout.row().prop(s, "holdout_footprint", expand=True)
        col = layout.column(align=True)
        col.prop(s, "holdout_height", text=f"Height ({unit})")
        col.prop(s, "holdout_name")
        col.prop(s, "holdout_on")
        layout.operator(TRACKSOLVE_OT_add_holdout.bl_idname, icon="MOD_MASK")
        names = holdout_names(context.scene)
        if names:
            box = layout.box()
            for name in names:
                row = box.row()
                row.label(text=holdout_lines(holdout_report(context.scene, name))[0])
                matte_id = TRACKSOLVE_OT_matte_holdout.bl_idname
                op = row.operator(matte_id, text="", icon="IMAGE_ALPHA")
                op.name = name
                op = row.operator(TRACKSOLVE_OT_remove_holdout.bl_idname, text="", icon="X")
                op.name = name


classes = (
    SETBUILD_point,
    TRACKSOLVE_settings,
    TRACKSOLVE_OT_find_surface,
    TRACKSOLVE_OT_pick_surface,
    TRACKSOLVE_OT_densify,
    TRACKSOLVE_OT_set_surface,
    TRACKSOLVE_OT_set_scale,
    TRACKSOLVE_OT_click_scale,
    TRACKSOLVE_OT_set_proxies,
    TRACKSOLVE_OT_clear_proxies,
    TRACKSOLVE_OT_click_room_floor,
    TRACKSOLVE_OT_outline_wall,
    TRACKSOLVE_OT_add_holdout,
    TRACKSOLVE_OT_matte_holdout,
    TRACKSOLVE_OT_remove_holdout,
    SETBUILD_PT_set,
    SETBUILD_PT_surface,
    SETBUILD_PT_scale,
    SETBUILD_PT_layout,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    # The pointer keeps the name the single Auto Track extension gave it, so
    # files saved before the split keep their scale and layout settings.
    bpy.types.Scene.tracksolve = bpy.props.PointerProperty(type=TRACKSOLVE_settings)


def unregister():
    del bpy.types.Scene.tracksolve
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
