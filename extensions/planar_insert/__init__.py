import bpy

from .core import panel
from .planar.insert import compositor, insert_refusal, lit_levels, load_insert
from .planar.planar import DEFAULT_NAME, inserts, planar_refusal, planar_track
from .planar.planar import stored as planar_stored
from .planar.summary import planar_lines
from .platecomp.plate_shutter import plate_shutter


class TRACKSOLVE_OT_pick_corners(bpy.types.Operator):
    """Click the 4 corners of a flat thing in the clip, in order around it, on the frame shown"""

    bl_idname = "tracksolve.pick_corners"
    bl_label = "Pick Corners"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        if panel.clip(context) is None:
            return panel.allowed(cls, "Open a clip in this editor")
        return True

    def invoke(self, context, event):
        self.region = next(r for r in context.area.regions if r.type == "WINDOW")
        self.points = []
        self.handler = bpy.types.SpaceClipEditor.draw_handler_add(
            panel.draw_corners, (self.points, self.region), "WINDOW", "POST_PIXEL"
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
        width, height = panel.clip(context).size
        s = context.scene.tracksolve_planar
        s.planar_corners = [c for u, v in self.points for c in (u * width, (1 - v) * height)]
        s.planar_frame = context.scene.frame_current
        self.report({"INFO"}, f"Corners set on frame {s.planar_frame}")
        return {"FINISHED"}


def _corners(settings):
    c = list(settings.planar_corners)
    return [c[i : i + 2] for i in range(0, 8, 2)]


def _planar_refusal(context):
    s = context.scene.tracksolve_planar
    if s.planar_frame == 0:
        return "Pick the 4 corners first"
    if s.planar_image and (reason := insert_refusal(bpy.path.abspath(s.planar_image))):
        return reason
    return planar_refusal(panel.clip(context), s.planar_frame, _corners(s), s.planar_name)


class TRACKSOLVE_OT_planar_track(bpy.types.Operator):
    """Track the picked corners over the clip as a plane track and pin the image to it"""

    bl_idname = "tracksolve.planar_track"
    bl_label = "Planar Track"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if panel.clip(context) is None:
            return panel.allowed(cls, "Open a clip in this editor")
        return panel.allowed(cls, _planar_refusal(context))

    def execute(self, context):
        s = context.scene.tracksolve_planar
        scene, clip = context.scene, panel.clip(context)

        def step():
            image = bpy.path.abspath(s.planar_image) if s.planar_image else None
            insert = load_insert(image)
            planar_track(scene, clip, s.planar_frame, _corners(s), s.planar_name, insert)
            planes = inserts(clip, scene)
            shutter = plate_shutter(scene, clip)["shutter"]
            compositor(clip, planes, lit_levels(scene, clip, planes), shutter)
            return planar_lines(s.planar_name, planar_stored(scene)[s.planar_name])

        return panel.run(self, context, step)


class PLANAR_settings(bpy.types.PropertyGroup):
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


class PLANAR_PT_planar(bpy.types.Panel):
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Planar"
    bl_label = "Planar Insert"

    def draw(self, context):
        layout = self.layout
        s = context.scene.tracksolve_planar
        col = layout.column(align=True)
        col.prop(s, "planar_name")
        col.prop(s, "planar_image")
        layout.operator(TRACKSOLVE_OT_pick_corners.bl_idname, icon="MOD_LATTICE")
        if s.planar_frame:
            corners = "  ".join(f"{x:.0f},{y:.0f}" for x, y in _corners(s))
            panel.result(layout, context, [f"Corners on frame {s.planar_frame}: {corners}"])
        layout.operator(TRACKSOLVE_OT_planar_track.bl_idname, icon="TRACKING")
        summary = planar_stored(context.scene).get(s.planar_name)
        if summary:
            panel.result(layout, context, planar_lines(s.planar_name, summary))


classes = (
    PLANAR_settings,
    TRACKSOLVE_OT_pick_corners,
    TRACKSOLVE_OT_planar_track,
    PLANAR_PT_planar,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tracksolve_planar = bpy.props.PointerProperty(type=PLANAR_settings)


def unregister():
    del bpy.types.Scene.tracksolve_planar
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
