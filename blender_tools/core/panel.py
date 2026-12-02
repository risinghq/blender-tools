"""What every extension's Movie Clip Editor panel shares: the open clip, poll
refusals, running a step from an operator, presets, a click on the footage,
result rows and boxes, and the clicked corners drawn over the footage."""

import textwrap

import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from .scene import METRES, units

CORNER_COLOUR = (1.0, 0.75, 0.1, 1.0)


def clip(context):
    return getattr(context.space_data, "clip", None)


def solved_refusal(context):
    """Why a step that needs the editor's clip solved cannot run, or None."""
    shown = clip(context)
    if shown is None:
        return "Open a clip in this editor"
    if not shown.tracking.objects.active.reconstruction.is_valid:
        return "Track and solve the clip first, in the Track tab"
    return None


def allowed(cls, reason):
    """An operator's poll: True without a reason, else False with the reason
    shown on the greyed button."""
    if reason:
        cls.poll_message_set(reason)
        return False
    return True


def run(operator, context, step):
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


def preset_items(presets):
    return [(key, label, text) for key, (label, text, _) in presets.items()]


class PresetOperator:
    """Set the scene's settings group named by `settings` to one of `presets`.
    A preset's keys are the shell flags; `prefix` turns them into property
    names. A subclass adds the `name` enum of preset_items(presets)."""

    bl_options = {"REGISTER", "UNDO"}
    settings = ""
    presets = {}
    prefix = ""

    def execute(self, context):
        group = getattr(context.scene, self.settings)
        label, _, values = self.presets[self.name]
        for key, value in values.items():
            setattr(group, self.prefix + key, value)
        self.report({"INFO"}, f"{label} preset set")
        return {"FINISHED"}


class ClickPoint:
    """A modal operator that takes one click on the footage as its `frame`
    and `point`, then runs execute. A subclass sets `prompt` and `busy`,
    the editor header's text while it waits for the click and while
    execute runs, and reads the click from `at()`."""

    bl_options = {"REGISTER", "UNDO"}
    prompt = ""
    busy = ""

    frame: bpy.props.IntProperty(
        name="Frame", description="The clip frame the click is on", options={"SKIP_SAVE"}
    )
    point: bpy.props.FloatVectorProperty(
        name="Point",
        description="The click in pixels from the bottom left",
        size=2,
        options={"SKIP_SAVE"},
    )

    def at(self):
        return self.frame, tuple(self.point)

    def invoke(self, context, event):
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == "WINDOW")
        self.space = context.space_data
        self.pivot = self.space.pivot_point
        self.space.pivot_point = "CURSOR"
        context.window_manager.modal_handler_add(self)
        self.area.header_text_set(f"{self.prompt}. Esc cancels")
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
        self.area.header_text_set(self.busy)
        return self._end(self.execute(context))


def unit_label(scene):
    return "m" if units(scene) == METRES else "solve units"


def number(value, unit, digits=3):
    return "none" if value is None else f"{value:.{digits}f} {unit}"


def row(layout, name, value):
    split = layout.split(factor=0.45)
    split.label(text=name)
    split.label(text=value)


def wrapped(layout, text, width):
    col = layout.column(align=True)
    col.scale_y = 0.7
    for i, line in enumerate(textwrap.wrap(text, width)):
        col.label(text=line, icon="DOT" if i == 0 else "BLANK1")


def width(context):
    """The characters a line of the panel's region holds."""
    pixels_per_char = 7 * context.preferences.system.ui_scale
    return max(20, int(context.region.width / pixels_per_char) - 4)


def result(layout, context, lines):
    box = layout.box()
    for line in lines:
        wrapped(box, line, width(context))


def draw_corners(points, region):
    """Draw points, in the clip's view space, joined in order and closed at 4."""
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
