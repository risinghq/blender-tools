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
        s.above,
        s.speed,
        s.seconds,
        s.voxel,
        s.friction,
    )
    return sand_lines(report)


class SAND_OT_click_pour(panel.ClickPoint, bpy.types.Operator):
    """Click a point on the surface; sand pours from above it onto the surface and the proxies"""

    bl_idname = "sand.click_pour"
    bl_label = "Click Pour"
    prompt = "Sand: click where it lands on the surface"
    busy = "Sand: baking"

    @classmethod
    def poll(cls, context):
        return panel.allowed(cls, _refusal(context))

    def execute(self, context):
        return panel.run(self, context, lambda: _bake(context, at=self.at()))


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
    above: bpy.props.FloatProperty(
        name="Above",
        description="How high above the surface the clicked pour leaves its nozzle",
        default=DEFAULTS["above"],
        min=0.0,
    )
    speed: bpy.props.FloatProperty(
        name="Speed",
        description="The clicked pour's downward speed as it leaves the nozzle, per second",
        default=DEFAULTS["speed"],
        min=0.001,
    )
    seconds: bpy.props.FloatProperty(
        name="Seconds",
        description="How long the clicked pour runs",
        default=DEFAULTS["seconds"],
        min=0.001,
    )
    voxel: bpy.props.FloatProperty(
        name="Voxel",
        description="The simulation's cell size, in the scene's units; each holds 27 particles",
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
        col.prop(s, "above")
        col.prop(s, "speed")
        col.prop(s, "seconds")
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
