import bpy

from .core import panel
from .core.scene import DRAPE_KEY, stored
from .simulate.drape import DEFAULTS, add_drape, clear_drape, drape_refusal
from .simulate.presets import DRAPE
from .simulate.summary import drape_lines


def _refusal(context):
    return panel.solved_refusal(context) or drape_refusal(context.scene, panel.clip(context))


def _bake(context, at=None, over=None):
    s = context.scene.tracksolve_drape
    report = add_drape(
        context.scene,
        panel.clip(context),
        at,
        over,
        s.size,
        s.above,
        s.cell,
        s.bend,
        s.friction,
    )
    return drape_lines(report)


class DRAPE_OT_click_drop(panel.ClickPoint, bpy.types.Operator):
    """Click a point on the surface; a sheet of cloth falls onto it and over the proxies"""

    bl_idname = "drape.click_drop"
    bl_label = "Click Drop"
    prompt = "Drape: click where the cloth falls onto the surface"
    busy = "Drape: baking"

    @classmethod
    def poll(cls, context):
        return panel.allowed(cls, _refusal(context))

    def execute(self, context):
        return panel.run(self, context, lambda: _bake(context, at=self.at()))


class DRAPE_OT_over_object(bpy.types.Operator):
    """Drop a sheet of cloth over the chosen mesh, which the cloth rests on"""

    bl_idname = "drape.over_object"
    bl_label = "Drape Object"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = _refusal(context)
        if reason is None and not context.scene.tracksolve_drape.over:
            reason = "Choose the object to drape"
        return panel.allowed(cls, reason)

    def execute(self, context):
        over = context.scene.tracksolve_drape.over
        return panel.run(self, context, lambda: _bake(context, over=over))


class DRAPE_OT_clear(bpy.types.Operator):
    """Remove the cloth, its floor and its bake, and take the colliders off the set"""

    bl_idname = "drape.clear"
    bl_label = "Clear Drape"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        reason = None if stored(context.scene, DRAPE_KEY) else "There is no cloth"
        return panel.allowed(cls, reason)

    def execute(self, context):
        clear_drape(context.scene)
        self.report({"INFO"}, "Drape cleared")
        return {"FINISHED"}


class DRAPE_settings(bpy.types.PropertyGroup):
    over: bpy.props.StringProperty(name="Object", description="The mesh the cloth falls over")
    size: bpy.props.FloatProperty(
        name="Size",
        description="The sheet's side, in the scene's units",
        default=DEFAULTS["size"],
        min=0.001,
    )
    above: bpy.props.FloatProperty(
        name="Above",
        description="How high above the surface or the object's top the sheet starts",
        default=DEFAULTS["above"],
        min=0.001,
    )
    cell: bpy.props.FloatProperty(
        name="Cell",
        description="The sheet's cell size, in the scene's units; smaller is finer and slower",
        default=DEFAULTS["cell"],
        min=0.001,
    )
    bend: bpy.props.FloatProperty(
        name="Bend",
        description="How easily the cloth folds, from 0 to 1",
        default=DEFAULTS["bend"],
        min=0.0,
        max=1.0,
    )
    friction: bpy.props.FloatProperty(
        name="Friction",
        description="How firmly the cloth holds what it lands on",
        default=DEFAULTS["friction"],
        min=0.0,
    )


class DRAPE_OT_preset(panel.PresetOperator, bpy.types.Operator):
    """Set the cloth's settings to a preset"""

    bl_idname = "drape.preset"
    bl_label = "Drape Preset"
    settings = "tracksolve_drape"
    presets = DRAPE

    name: bpy.props.EnumProperty(name="Preset", items=panel.preset_items(DRAPE))


class DRAPE_PT_drape(bpy.types.Panel):
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Drape"
    bl_label = "Drape"

    def draw_header_preset(self, context):
        self.layout.operator_menu_enum(DRAPE_OT_preset.bl_idname, "name", text="", icon="PRESET")

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve_drape
        col = layout.column(align=True)
        col.prop(s, "size")
        col.prop(s, "above")
        col.prop(s, "cell")
        col = layout.column(align=True)
        col.prop(s, "bend")
        col.prop(s, "friction")
        layout.operator(DRAPE_OT_click_drop.bl_idname, icon="RESTRICT_SELECT_OFF")
        col = layout.column(align=True)
        col.prop_search(s, "over", bpy.data, "objects")
        col.operator(DRAPE_OT_over_object.bl_idname, icon="MOD_CLOTH")
        layout.operator(DRAPE_OT_clear.bl_idname, icon="TRASH")
        report = stored(context.scene, DRAPE_KEY)
        if report:
            panel.result(layout, context, drape_lines(report))


classes = (
    DRAPE_settings,
    DRAPE_OT_click_drop,
    DRAPE_OT_over_object,
    DRAPE_OT_clear,
    DRAPE_OT_preset,
    DRAPE_PT_drape,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tracksolve_drape = bpy.props.PointerProperty(type=DRAPE_settings)


def unregister():
    del bpy.types.Scene.tracksolve_drape
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
