import json
from pathlib import Path

import bpy

from .autotrack import track_clip
from .autotrack.pipeline import REPORT_KEY
from .core import panel
from .core import plate as plates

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
        clip = panel.clip(context)
        return clip is not None and clip.source in {"MOVIE", "SEQUENCE"}

    def invoke(self, context, event):
        if not context.space_data.clip.tracking.objects.active.reconstruction.is_valid:
            return self.execute(context)
        return context.window_manager.invoke_confirm(
            self,
            event,
            title="Solve the clip again?",
            message="The clip is solved. A new solve replaces its tracks and camera and "
            "clears the surface, scale, set, light and simulations built on them",
            confirm_text="Track and Solve Again",
            icon="WARNING",
        )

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


class TRACKSOLVE_OT_open_plate(bpy.types.Operator):
    """Open a plate bin/ingest wrote: its plate.json, or the folder that holds it"""

    bl_idname = "tracksolve.open_plate"
    bl_label = "Open Plate"
    bl_options = {"REGISTER"}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return context.space_data is not None and context.space_data.type == "CLIP_EDITOR"

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        path = Path(bpy.path.abspath(self.filepath))
        if not plates.is_plate(path):
            self.report({"ERROR"}, f"{path} is not a plate folder or its plate.json")
            return {"CANCELLED"}
        frame = plates.first_frame(path)
        clip = bpy.data.movieclips.load(str(frame), check_existing=True)
        context.space_data.clip = clip
        plate = plates.read(frame)
        self.report({"INFO"}, f"{plate['plate']['frames']} frames at {plate['plate']['fps']} fps")
        return {"FINISHED"}


class TRACKSOLVE_PT_auto_track(bpy.types.Panel):
    # The toolbar's Track tab, beside Blender's own Detect, Track and Solve
    # buttons, is the tab the Movie Clip Editor opens on.
    bl_space_type = "CLIP_EDITOR"
    bl_region_type = "TOOLS"
    bl_category = "Track"
    bl_label = "Auto Track"

    def draw(self, context):
        layout = self.layout
        row = layout.row(align=True)
        row.operator(TRACKSOLVE_OT_open_plate.bl_idname, icon="FILE_FOLDER")
        row.operator(TRACKSOLVE_OT_track.bl_idname, icon="CAMERA_DATA")
        report = stored_report(context.scene)
        if report is None:
            return

        box = layout.box()
        box.label(
            text=f"Verdict: {report['verdict']}",
            icon=VERDICT_ICONS[report["verdict"]],
        )
        for reason in report["reasons"]:
            panel.wrapped(box, reason, panel.width(context))

        col = layout.column(align=True)
        frames = report["frames"]
        error = report["error_px"]
        live = report["live_tracks"]
        focal = report["focal_length_mm"]
        panel.row(col, "Frames solved", f"{frames['solved']} of {frames['total']}")
        panel.row(col, "Average error", panel.number(error["average"], "px"))
        panel.row(col, "Median error", panel.number(error["median"], "px"))
        panel.row(col, "Worst error", panel.number(error["worst"], "px"))
        panel.row(col, "Fewest tracks", f"{live['min']} on frame {live['min_frame']}")
        panel.row(
            col, "Focal length", f"{focal['start']:g} to {panel.number(focal['solved'], 'mm', 2)}"
        )
        panel.row(col, "Keyframes", f"{report['keyframes'][0]} and {report['keyframes'][1]}")
        panel.row(col, "Solver", report["solver"])
        panel.row(col, "Parallax", panel.number(report["parallax_px"], "px", 2))
        rolling = report.get("rolling_shutter")
        if rolling:
            panel.row(
                col,
                "Rolling shutter",
                f"{rolling['readout_ms']:g} ms, {rolling['drop'] * 100:.0f}% of error",
            )
        found = report.get("focal_curve")
        if found:
            low, high = found["range_mm"]
            ends = {
                (True, True): ", open both ends",
                (True, False): ", open below",
                (False, True): ", open above",
            }.get(tuple(found["open"]), "")
            panel.row(col, "Focal range", f"{low:.1f} to {high:.1f} mm{ends}")
        plate = report.get("plate")
        if plate is None:
            return
        col = layout.column(align=True)
        lens = plate["lens"]
        device = " ".join(x for x in (plate["device"]["make"], plate["device"]["model"]) if x) or (
            plate["device"]["software"] or "not named"
        )
        panel.row(col, "Plate rate", f"{report['clip']['fps']:g} fps")
        panel.row(col, "Device", device)
        panel.row(col, "Metadata focal", panel.number(lens["start_focal_mm"], "mm", 2))
        panel.row(col, "Start focal from", focal.get("source", "default"))
        if plate["warnings"]:
            panel.result(layout, context, plate["warnings"])


classes = (TRACKSOLVE_OT_open_plate, TRACKSOLVE_OT_track, TRACKSOLVE_PT_auto_track)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
