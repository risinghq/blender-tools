import bpy

from .core import panel
from .core.scene import LIGHT_KEY, stored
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
    register_follow,
    set_kind,
    set_mode,
    set_penumbra,
    set_reference,
    unregister_follow,
)
from .lightmatch.references import REFERENCES
from .lightmatch.summary import light_lines


class LIGHTMATCH_point(bpy.types.PropertyGroup):
    co: bpy.props.FloatVectorProperty(size=2)


def _light_kind(settings):
    return None if settings.light_type == "auto" else settings.light_type


def _light_run(operator, context, step):
    scene, clip = context.scene, panel.clip(context)
    return panel.run(operator, context, lambda: light_lines(light_step(scene, clip, step)))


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
    reason = panel.solved_refusal(context) or light_refusal(context.scene, panel.clip(context))
    record = stored(context.scene, LIGHT_KEY) or {}
    if reason is None and pairs and not _has_pairs(context.scene):
        reason = "Click a shadow pair first: the light comes from the shadows"
    if reason is None and environment and not record.get("environment"):
        reason = BAKE_FIRST
    return panel.allowed(cls, reason)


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
        type=LIGHTMATCH_point,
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
            panel.draw_corners, (self.drawn, self.region), "WINDOW", "POST_PIXEL"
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
        kind = _light_kind(context.scene.tracksolve_light)
        return _light_run(
            self,
            context,
            lambda: add_pair(context.scene, panel.clip(context), self.frame, shown, cast, kind),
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
            lambda: set_penumbra(context.scene, panel.clip(context), self.frame, inner, outer),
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
        soft = _soft(context.scene.tracksolve_light)
        return _light_poll(cls, context, pairs=not soft, environment=soft)

    def execute(self, context):
        s = context.scene.tracksolve_light
        pixels = [tuple(p.co) for p in self.points]
        return _light_run(
            self,
            context,
            lambda: set_reference(
                context.scene,
                panel.clip(context),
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
        soft = _soft(context.scene.tracksolve_light)
        return _light_poll(cls, context, pairs=not soft, environment=soft)

    def execute(self, context):
        s = context.scene.tracksolve_light
        return _light_run(
            self, context, lambda: set_mode(context.scene, panel.clip(context), **_light_mode(s))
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
        kind = _light_kind(context.scene.tracksolve_light)
        return _light_run(self, context, lambda: set_kind(context.scene, panel.clip(context), kind))


class TRACKSOLVE_OT_bake_environment(bpy.types.Operator):
    """Bake the footage, seen from the surface, into an environment beside the .blend"""

    bl_idname = "tracksolve.bake_environment"
    bl_label = "Bake Environment"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if not bpy.data.filepath:
            return panel.allowed(cls, "Save the .blend first: the environment is written beside it")
        return _light_poll(cls, context, pairs=False)

    def execute(self, context):
        path = environment_path(bpy.data.filepath)
        mode = _light_mode(context.scene.tracksolve_light)
        return _light_run(
            self,
            context,
            lambda: bake_environment(context.scene, panel.clip(context), path, **mode),
        )


class TRACKSOLVE_OT_clear_light(bpy.types.Operator):
    """Forget the shadow pairs, the penumbra and the reference; a baked environment stays"""

    bl_idname = "tracksolve.clear_light"
    bl_label = "Clear Light"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = panel.solved_refusal(context) or light_refusal(context.scene, panel.clip(context))
        if reason is None and not stored(context.scene, LIGHT_KEY):
            reason = "There is no light to clear: the fixed sun lights the scene"
        return panel.allowed(cls, reason)

    def execute(self, context):
        def step():
            report = clear_pairs(context.scene, panel.clip(context))
            if report and report.get("environment"):
                return ["Light cleared: the environment lights the scene"]
            return ["Light cleared: the fixed sun lights the scene"]

        return panel.run(self, context, step)


class LIGHTMATCH_settings(bpy.types.PropertyGroup):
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


class LIGHTMATCH_OT_preset(panel.PresetOperator, bpy.types.Operator):
    """Set the albedo to a reference surface's"""

    bl_idname = "lightmatch.preset"
    bl_label = "Reference Surface"
    settings = "tracksolve_light"
    presets = REFERENCES
    prefix = "light_"

    name: bpy.props.EnumProperty(name="Surface", items=panel.preset_items(REFERENCES))


class LIGHTMATCH_PT_light(bpy.types.Panel):
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Light"
    bl_label = "Light Match"

    def draw_header_preset(self, context):
        self.layout.operator_menu_enum(
            LIGHTMATCH_OT_preset.bl_idname, "name", text="", icon="PRESET"
        )

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve_light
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
            report = light_report(context.scene, panel.clip(context))
            lines = light_lines(report)
            if lines:
                panel.result(layout, context, lines)


classes = (
    LIGHTMATCH_point,
    LIGHTMATCH_settings,
    TRACKSOLVE_OT_click_shadow_pair,
    TRACKSOLVE_OT_click_penumbra,
    TRACKSOLVE_OT_click_reference,
    TRACKSOLVE_OT_fit_light,
    TRACKSOLVE_OT_set_light_mode,
    TRACKSOLVE_OT_bake_environment,
    TRACKSOLVE_OT_clear_light,
    LIGHTMATCH_OT_preset,
    LIGHTMATCH_PT_light,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tracksolve_light = bpy.props.PointerProperty(type=LIGHTMATCH_settings)
    register_follow()


def unregister():
    unregister_follow()
    del bpy.types.Scene.tracksolve_light
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
