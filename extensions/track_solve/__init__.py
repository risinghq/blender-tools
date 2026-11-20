import json
import textwrap

import bpy

from .tracksolve import track_clip
from .tracksolve.pipeline import REPORT_KEY

VERDICT_ICONS = {"good": "CHECKMARK", "usable": "INFO", "failed": "ERROR"}


def stored_report(scene):
    raw = scene.get(REPORT_KEY)
    return json.loads(raw) if raw else None


class TRACKSOLVE_OT_track(bpy.types.Operator):
    """Detect, track and solve the camera of the open clip, then report how good the solve is"""

    bl_idname = "tracksolve.track"
    bl_label = "Track and Solve"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        clip = getattr(context.space_data, "clip", None)
        return clip is not None and clip.source in {"MOVIE", "SEQUENCE"}

    def execute(self, context):
        clip = context.space_data.clip
        context.window.cursor_set("WAIT")
        try:
            report = track_clip(bpy.path.abspath(clip.filepath, library=clip.library))
        except (RuntimeError, ValueError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        finally:
            context.window.cursor_set("DEFAULT")
        level = {"good": "INFO", "usable": "WARNING", "failed": "ERROR"}[report["verdict"]]
        self.report(
            {level},
            f"{report['verdict']}: {report['frames']['solved']} of "
            f"{report['frames']['total']} frames, {report['error_px']['average']} px",
        )
        return {"FINISHED"}


def _number(value, unit, digits=3):
    return "none" if value is None else f"{value:.{digits}f} {unit}"


def _row(layout, name, value):
    split = layout.split(factor=0.45)
    split.label(text=name)
    split.label(text=value)


def _wrapped(layout, text, width):
    col = layout.column(align=True)
    col.scale_y = 0.7
    for i, line in enumerate(textwrap.wrap(text, width)):
        col.label(text=line, icon="DOT" if i == 0 else "BLANK1")


class TRACKSOLVE_PT_track(bpy.types.Panel):
    # The toolbar's Track tab, beside Blender's own Detect, Track and Solve
    # buttons, is the tab the Movie Clip Editor opens on.
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Track"
    bl_label = "Auto Track"

    def draw(self, context):
        layout = self.layout
        layout.operator(TRACKSOLVE_OT_track.bl_idname, icon="CAMERA_DATA")
        report = stored_report(context.scene)
        if report is None:
            return

        box = layout.box()
        box.label(
            text=f"Verdict: {report['verdict']}",
            icon=VERDICT_ICONS[report["verdict"]],
        )
        if report["reasons"]:
            pixels_per_char = 7 * context.preferences.system.ui_scale
            width = max(20, int(context.region.width / pixels_per_char) - 4)
            for reason in report["reasons"]:
                _wrapped(box, reason, width)

        col = layout.column(align=True)
        frames = report["frames"]
        error = report["error_px"]
        live = report["live_tracks"]
        focal = report["focal_length_mm"]
        _row(col, "Frames solved", f"{frames['solved']} of {frames['total']}")
        _row(col, "Average error", _number(error["average"], "px"))
        _row(col, "Median error", _number(error["median"], "px"))
        _row(col, "Worst error", _number(error["worst"], "px"))
        _row(col, "Fewest tracks", f"{live['min']} on frame {live['min_frame']}")
        _row(col, "Focal length", f"{focal['start']:g} to {_number(focal['solved'], 'mm', 2)}")
        _row(col, "Keyframes", f"{report['keyframes'][0]} and {report['keyframes'][1]}")
        _row(col, "Solver", report["solver"])
        _row(col, "Parallax", _number(report["parallax_px"], "px", 2))


classes = (TRACKSOLVE_OT_track, TRACKSOLVE_PT_track)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
