import bpy

from .core import panel
from .core.scene import SAND_KEY, stored
from .simulate.presets import SAND
from .simulate.sand import DEFAULTS, add_sand, clear_sand, sand_refusal
from .simulate.summary import sand_lines


def _refusal(context):
    return panel.solved_refusal(context) or sand_refusal(context.scene, panel.clip(context))


def _bake(context, at=None, source=None):
    s = context.scene.tracksolve_sand
    report = add_sand(
        context.scene,
        panel.clip(context),
        at,
        source,
        s.radius,
        s.height,
        s.above,
        s.voxel,
        s.friction,
    )
    return sand_lines(report)


class SAND_OT_click_pour(bpy.types.Operator):
    """Click a point on the surface; sand pours from above it onto the surface and the proxies"""

    bl_idname = "sand.click_pour"
    bl_label = "Click Pour"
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
        return panel.allowed(cls, _refusal(context))

    def invoke(self, context, event):
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == "WINDOW")
        self.space = context.space_data
        self.pivot = self.space.pivot_point
        self.space.pivot_point = "CURSOR"
        context.window_manager.modal_handler_add(self)
        self.area.header_text_set("Sand: click where it lands on the surface. Esc cancels")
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
        self.area.header_text_set("Sand: baking")
        return self._end(self.execute(context))

    def execute(self, context):
        return panel.run(self, context, lambda: _bake(context, at=(self.frame, tuple(self.point))))


class SAND_OT_fill_object(bpy.types.Operator):
    """Fill the chosen closed mesh with sand and let it fall; the mesh hides from the render"""

    bl_idname = "sand.fill_object"
    bl_label = "Fill Object"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = _refusal(context)
        if reason is None and not context.scene.tracksolve_sand.source:
            reason = "Choose the object to fill"
        return panel.allowed(cls, reason)

    def execute(self, context):
        source = context.scene.tracksolve_sand.source
        return panel.run(self, context, lambda: _bake(context, source=source))


class SAND_OT_clear(bpy.types.Operator):
    """Remove the sand and show the object it filled again; the cache stays on disk"""

    bl_idname = "sand.clear"
    bl_label = "Clear Sand"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return panel.allowed(cls, None if stored(context.scene, SAND_KEY) else "There is no sand")

    def execute(self, context):
        clear_sand(context.scene)
        self.report({"INFO"}, "Sand cleared")
        return {"FINISHED"}


class SAND_settings(bpy.types.PropertyGroup):
    source: bpy.props.StringProperty(name="Object", description="The closed mesh to fill with sand")
    radius: bpy.props.FloatProperty(
        name="Radius",
        description="The clicked pour's radius, in the scene's units",
        default=DEFAULTS["radius"],
        min=0.001,
    )
    height: bpy.props.FloatProperty(
        name="Height",
        description="The clicked pour's height, in the scene's units",
        default=DEFAULTS["height"],
        min=0.001,
    )
    above: bpy.props.FloatProperty(
        name="Above",
        description="How high above the surface the clicked pour starts",
        default=DEFAULTS["above"],
        min=0.0,
    )
    voxel: bpy.props.FloatProperty(
        name="Voxel",
        description="The simulation's cell size, in the scene's units; each holds 27 grains",
        default=DEFAULTS["voxel"],
        min=0.001,
    )
    friction: bpy.props.FloatProperty(
        name="Friction",
        description="The grains' friction: the tangent of the steepest slope a pile keeps",
        default=DEFAULTS["friction"],
        min=0.0,
    )


class SAND_OT_preset(panel.PresetOperator, bpy.types.Operator):
    """Set the sand's settings to a preset"""

    bl_idname = "sand.preset"
    bl_label = "Sand Preset"
    settings = "tracksolve_sand"
    presets = SAND

    name: bpy.props.EnumProperty(name="Preset", items=panel.preset_items(SAND))


class SAND_PT_sand(bpy.types.Panel):
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Sand"
    bl_label = "Sand"

    def draw_header_preset(self, context):
        self.layout.operator_menu_enum(SAND_OT_preset.bl_idname, "name", text="", icon="PRESET")

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve_sand
        col = layout.column(align=True)
        col.prop(s, "voxel")
        col.prop(s, "friction")
        col = layout.column(align=True)
        col.prop(s, "radius")
        col.prop(s, "height")
        col.prop(s, "above")
        col.operator(SAND_OT_click_pour.bl_idname, icon="RESTRICT_SELECT_OFF")
        col = layout.column(align=True)
        col.prop_search(s, "source", bpy.data, "objects")
        col.operator(SAND_OT_fill_object.bl_idname, icon="MOD_PARTICLES")
        layout.operator(SAND_OT_clear.bl_idname, icon="TRASH")
        report = stored(context.scene, SAND_KEY)
        if report:
            panel.result(layout, context, sand_lines(report))


classes = (
    SAND_settings,
    SAND_OT_click_pour,
    SAND_OT_fill_object,
    SAND_OT_clear,
    SAND_OT_preset,
    SAND_PT_sand,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tracksolve_sand = bpy.props.PointerProperty(type=SAND_settings)


def unregister():
    del bpy.types.Scene.tracksolve_sand
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
