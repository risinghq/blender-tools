import textwrap

import bpy

from .tracksolve.scene import SMOKE_KEY, stored
from .tracksolve.smoke import DEFAULTS, KINDS, add_smoke, clear_smoke, smoke_refusal
from .tracksolve.summary import smoke_lines


def _clip(context):
    return getattr(context.space_data, "clip", None)


def _refusal(context):
    clip = _clip(context)
    if clip is None:
        return "Open a clip in this editor"
    if not clip.tracking.objects.active.reconstruction.is_valid:
        return "Track and solve the clip first, in the Track tab"
    return smoke_refusal(context.scene, clip)


def _allowed(cls, reason):
    if reason:
        cls.poll_message_set(reason)
        return False
    return True


def _run(operator, context, step):
    """Run step and report its lines, or its refusal as an error."""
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


def _bake(context, at=None, source=None):
    s = context.scene.tracksolve_smoke
    report = add_smoke(
        context.scene,
        _clip(context),
        at,
        source,
        s.kind,
        s.radius,
        s.voxel,
        s.around,
        s.above,
        s.density,
        s.noise,
    )
    return smoke_lines(report)


class SMOKE_OT_click_emitter(bpy.types.Operator):
    """Click a point on the surface; smoke rises from it, baked around the proxies and holdouts"""

    bl_idname = "smoke.click_emitter"
    bl_label = "Click Emitter"
    bl_options = {"REGISTER", "UNDO"}

    frame: bpy.props.IntProperty(
        name="Frame", description="The clip frame the click is on", options={"SKIP_SAVE"}
    )
    point: bpy.props.FloatVectorProperty(
        name="Point",
        description="The click in pixels from the bottom left",
        size=2,
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        return _allowed(cls, _refusal(context))

    def invoke(self, context, event):
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == "WINDOW")
        self.space = context.space_data
        self.pivot = self.space.pivot_point
        self.space.pivot_point = "CURSOR"
        context.window_manager.modal_handler_add(self)
        self.area.header_text_set("Smoke: click where it rises from the surface. Esc cancels")
        return {"RUNNING_MODAL"}

    def _over_footage(self, event):
        r = self.region
        return r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height

    def _end(self, result):
        self.space.pivot_point = self.pivot
        self.area.header_text_set(None)
        self.area.tag_redraw()
        return result

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            return self._end({"CANCELLED"})
        if event.type != "LEFTMOUSE" or event.value != "PRESS" or not self._over_footage(event):
            return {"PASS_THROUGH"}
        with context.temp_override(area=self.area, region=self.region):
            bpy.ops.clip.cursor_set("INVOKE_DEFAULT")
        u, v = self.space.cursor_location
        width, height = self.space.clip.size
        self.frame = self.space.clip_user.frame_current
        self.point = (u * width, v * height)
        self.area.header_text_set("Smoke: baking")
        return self._end(self.execute(context))

    def execute(self, context):
        return _run(self, context, lambda: _bake(context, at=(self.frame, tuple(self.point))))


class SMOKE_OT_from_object(bpy.types.Operator):
    """Emit smoke from the chosen object, moving with it, baked around the proxies and holdouts"""

    bl_idname = "smoke.from_object"
    bl_label = "Emit from Object"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = _refusal(context)
        if reason is None and not context.scene.tracksolve_smoke.source:
            reason = "Choose the object to emit from"
        return _allowed(cls, reason)

    def execute(self, context):
        source = context.scene.tracksolve_smoke.source
        return _run(self, context, lambda: _bake(context, source=source))


class SMOKE_OT_clear(bpy.types.Operator):
    """Remove the smoke's emitter, domain and cache"""

    bl_idname = "smoke.clear"
    bl_label = "Clear Smoke"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _allowed(cls, None if stored(context.scene, SMOKE_KEY) else "There is no smoke")

    def execute(self, context):
        clear_smoke(context.scene)
        self.report({"INFO"}, "Smoke cleared")
        return {"FINISHED"}


class SMOKE_settings(bpy.types.PropertyGroup):
    kind: bpy.props.EnumProperty(
        name="Kind",
        items=[(k, k.capitalize(), f"Emit {k}") for k in KINDS],
        default=DEFAULTS["kind"],
    )
    source: bpy.props.StringProperty(
        name="Object", description="The mesh to emit from; it may move, as a dropped body does"
    )
    radius: bpy.props.FloatProperty(
        name="Radius",
        description="The clicked emitter's radius, in the scene's units",
        default=DEFAULTS["radius"],
        min=0.001,
    )
    voxel: bpy.props.FloatProperty(
        name="Voxel",
        description="The simulation's cell size, in the scene's units; smaller is finer and slower",
        default=DEFAULTS["voxel"],
        min=0.001,
    )
    around: bpy.props.FloatProperty(
        name="Around",
        description="How far the domain reaches beyond the emitter's path at the sides",
        default=DEFAULTS["around"],
        min=0.0,
    )
    above: bpy.props.FloatProperty(
        name="Above",
        description="How far the domain reaches above the emitter's path",
        default=DEFAULTS["above"],
        min=0.01,
    )
    density: bpy.props.FloatProperty(
        name="Density",
        description="The smoke material's density",
        default=DEFAULTS["density"],
        min=0.01,
    )
    noise: bpy.props.BoolProperty(
        name="Noise",
        description="Add detail at twice the resolution after the bake",
        default=DEFAULTS["noise"],
    )


def _width(context):
    pixels_per_char = 7 * context.preferences.system.ui_scale
    return max(20, int(context.region.width / pixels_per_char) - 4)


def _result(layout, context, lines):
    box = layout.box()
    for line in lines:
        col = box.column(align=True)
        col.scale_y = 0.7
        for i, part in enumerate(textwrap.wrap(line, _width(context))):
            col.label(text=part, icon="DOT" if i == 0 else "BLANK1")


class SMOKE_PT_smoke(bpy.types.Panel):
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Smoke"
    bl_label = "Smoke"

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve_smoke
        layout.row().prop(s, "kind", expand=True)
        col = layout.column(align=True)
        col.prop(s, "voxel")
        col.prop(s, "around")
        col.prop(s, "above")
        col.prop(s, "density")
        col.prop(s, "noise")
        col = layout.column(align=True)
        col.prop(s, "radius")
        col.operator(SMOKE_OT_click_emitter.bl_idname, icon="RESTRICT_SELECT_OFF")
        col = layout.column(align=True)
        col.prop_search(s, "source", bpy.data, "objects")
        col.operator(SMOKE_OT_from_object.bl_idname, icon="MOD_FLUIDSIM")
        layout.operator(SMOKE_OT_clear.bl_idname, icon="TRASH")
        report = stored(context.scene, SMOKE_KEY)
        if report:
            _result(layout, context, smoke_lines(report))


classes = (
    SMOKE_settings,
    SMOKE_OT_click_emitter,
    SMOKE_OT_from_object,
    SMOKE_OT_clear,
    SMOKE_PT_smoke,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tracksolve_smoke = bpy.props.PointerProperty(type=SMOKE_settings)


def unregister():
    del bpy.types.Scene.tracksolve_smoke
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
