import bpy

from .core import panel
from .core.scene import DROP_KEY, stored
from .simulate.drop import drop_objects, drop_refusal
from .simulate.presets import DROP
from .simulate.summary import drop_lines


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
        return panel.allowed(
            cls, panel.solved_refusal(context) or drop_refusal(context.scene, panel.clip(context))
        )

    def execute(self, context):
        s = context.scene.tracksolve_drop
        return panel.run(
            self,
            context,
            lambda: drop_lines(
                drop_objects(
                    context.scene,
                    panel.clip(context),
                    s.drop_count,
                    s.drop_size,
                    s.drop_height,
                    s.drop_seed,
                    _drop_source(s),
                    s.drop_tilt,
                    s.drop_spin,
                    tuple(s.drop_scale),
                    s.drop_pieces,
                    s.drop_strength,
                )
            ),
        )


class DROP_settings(bpy.types.PropertyGroup):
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
    drop_pieces: bpy.props.IntProperty(
        name="Pieces",
        description="Break each body into this many pieces glued together that come apart "
        "on impact. 1 drops it whole. The body must be a closed mesh",
        default=1,
        min=1,
        max=200,
    )
    drop_strength: bpy.props.FloatProperty(
        name="Strength",
        description="How hard the glue holds. 1 breaks under the body's own weight",
        default=300.0,
        min=0.0,
    )


class DROP_OT_preset(panel.PresetOperator, bpy.types.Operator):
    """Set the drop's settings to a preset"""

    bl_idname = "drop.preset"
    bl_label = "Drop Preset"
    settings = "tracksolve_drop"
    presets = DROP
    prefix = "drop_"

    name: bpy.props.EnumProperty(name="Preset", items=panel.preset_items(DROP))


class DROP_PT_drop(bpy.types.Panel):
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Drop"
    bl_label = "Drop Bodies"

    def draw_header_preset(self, context):
        self.layout.operator_menu_enum(DROP_OT_preset.bl_idname, "name", text="", icon="PRESET")

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve_drop
        unit = panel.unit_label(context.scene)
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
        col = layout.column(align=True)
        col.prop(s, "drop_pieces")
        sub = col.row(align=True)
        sub.active = s.drop_pieces > 1
        sub.prop(s, "drop_strength")
        layout.operator(
            TRACKSOLVE_OT_drop_cubes.bl_idname,
            text="Drop Cubes" if s.drop_source == "cubes" else "Drop",
            icon="RIGID_BODY",
        )
        drop = stored(context.scene, DROP_KEY)
        if drop:
            panel.result(layout, context, drop_lines(drop))


classes = (DROP_settings, TRACKSOLVE_OT_drop_cubes, DROP_OT_preset, DROP_PT_drop)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tracksolve_drop = bpy.props.PointerProperty(type=DROP_settings)


def unregister():
    del bpy.types.Scene.tracksolve_drop
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
