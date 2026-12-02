import bpy

from .core import panel
from .core.scene import LIQUID_KEY, stored
from .simulate.liquid import DEFAULTS, add_liquid, clear_liquid, liquid_refusal
from .simulate.presets import LIQUID
from .simulate.summary import liquid_lines


def _refusal(context):
    return panel.solved_refusal(context) or liquid_refusal(context.scene, panel.clip(context))


def _bake(context, at=None, source=None):
    s = context.scene.tracksolve_liquid
    report = add_liquid(
        context.scene,
        panel.clip(context),
        at,
        source,
        s.radius,
        s.above,
        s.speed,
        s.seconds,
        s.voxel,
        s.around,
    )
    return liquid_lines(report)


class LIQUID_OT_click_pour(panel.ClickPoint, bpy.types.Operator):
    """Click a point on the surface; water pours down onto it and around the proxies"""

    bl_idname = "liquid.click_pour"
    bl_label = "Click Pour"
    prompt = "Liquid: click where it pours onto the surface"
    busy = "Liquid: baking"

    @classmethod
    def poll(cls, context):
        return panel.allowed(cls, _refusal(context))

    def execute(self, context):
        return panel.run(self, context, lambda: _bake(context, at=self.at()))


class LIQUID_OT_fill_object(bpy.types.Operator):
    """Fill the chosen closed mesh with water and let it fall; the mesh hides from the render"""

    bl_idname = "liquid.fill_object"
    bl_label = "Fill Object"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = _refusal(context)
        if reason is None and not context.scene.tracksolve_liquid.source:
            reason = "Choose the object to fill"
        return panel.allowed(cls, reason)

    def execute(self, context):
        source = context.scene.tracksolve_liquid.source
        return panel.run(self, context, lambda: _bake(context, source=source))


class LIQUID_OT_clear(bpy.types.Operator):
    """Remove the liquid's pour, domain and cache, and show the object it filled again"""

    bl_idname = "liquid.clear"
    bl_label = "Clear Liquid"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = None if stored(context.scene, LIQUID_KEY) else "There is no liquid"
        return panel.allowed(cls, reason)

    def execute(self, context):
        clear_liquid(context.scene)
        self.report({"INFO"}, "Liquid cleared")
        return {"FINISHED"}


class LIQUID_settings(bpy.types.PropertyGroup):
    source: bpy.props.StringProperty(
        name="Object", description="The closed mesh to fill with water"
    )
    radius: bpy.props.FloatProperty(
        name="Radius",
        description="The clicked pour's radius, in the scene's units",
        default=DEFAULTS["radius"],
        min=0.001,
    )
    above: bpy.props.FloatProperty(
        name="Above",
        description="How high above the surface the clicked pour starts",
        default=DEFAULTS["above"],
        min=0.001,
    )
    speed: bpy.props.FloatProperty(
        name="Speed",
        description="How fast the clicked pour leaves its nozzle, in the scene's units a second",
        default=DEFAULTS["speed"],
        min=0.0,
    )
    seconds: bpy.props.FloatProperty(
        name="Seconds",
        description="How long the clicked pour runs from the first frame",
        default=DEFAULTS["seconds"],
        min=0.01,
    )
    voxel: bpy.props.FloatProperty(
        name="Voxel",
        description="The simulation's cell size, in the scene's units; smaller is finer and slower",
        default=DEFAULTS["voxel"],
        min=0.001,
    )
    around: bpy.props.FloatProperty(
        name="Around",
        description="How far the domain reaches beyond the source's path at the sides",
        default=DEFAULTS["around"],
        min=0.0,
    )


class LIQUID_OT_preset(panel.PresetOperator, bpy.types.Operator):
    """Set the liquid's settings to a preset"""

    bl_idname = "liquid.preset"
    bl_label = "Liquid Preset"
    settings = "tracksolve_liquid"
    presets = LIQUID

    name: bpy.props.EnumProperty(name="Preset", items=panel.preset_items(LIQUID))


class LIQUID_PT_liquid(bpy.types.Panel):
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Liquid"
    bl_label = "Liquid"

    def draw_header_preset(self, context):
        self.layout.operator_menu_enum(LIQUID_OT_preset.bl_idname, "name", text="", icon="PRESET")

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve_liquid
        col = layout.column(align=True)
        col.prop(s, "voxel")
        col.prop(s, "around")
        col = layout.column(align=True)
        col.prop(s, "radius")
        col.prop(s, "above")
        col.prop(s, "speed")
        col.prop(s, "seconds")
        col.operator(LIQUID_OT_click_pour.bl_idname, icon="RESTRICT_SELECT_OFF")
        col = layout.column(align=True)
        col.prop_search(s, "source", bpy.data, "objects")
        col.operator(LIQUID_OT_fill_object.bl_idname, icon="MOD_FLUIDSIM")
        layout.operator(LIQUID_OT_clear.bl_idname, icon="TRASH")
        report = stored(context.scene, LIQUID_KEY)
        if report:
            panel.result(layout, context, liquid_lines(report))


classes = (
    LIQUID_settings,
    LIQUID_OT_click_pour,
    LIQUID_OT_fill_object,
    LIQUID_OT_clear,
    LIQUID_OT_preset,
    LIQUID_PT_liquid,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tracksolve_liquid = bpy.props.PointerProperty(type=LIQUID_settings)


def unregister():
    del bpy.types.Scene.tracksolve_liquid
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
