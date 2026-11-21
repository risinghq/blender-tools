"""bin/track. Plain Python, no bpy."""

import argparse
import json
from pathlib import Path

from blender_tools import job as jobs
from blender_tools import plate
from blender_tools.runner import binary, host_path

from .options import DEFAULTS, parse


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="track",
        description="Track a clip, solve its camera, and write a .blend, "
        "a JSON report and a contact sheet PNG.",
    )
    parser.add_argument(
        "clip",
        type=Path,
        help="a video file, the first image of a sequence, or a plate folder "
        "or plate.json that bin/ingest wrote",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="output folder (default: CLIP-track next to the clip)",
    )
    parser.add_argument(
        "--set",
        dest="options",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="change a tracking option; repeatable. Options and defaults: "
        + ", ".join(f"{k}={v}" for k, v in DEFAULTS.items()),
    )
    args = parser.parse_args(argv)
    options = {}
    for pair in args.options:
        key, sep, value = pair.partition("=")
        if not sep:
            parser.error(f"--set takes KEY=VALUE, not {pair!r}")
        try:
            options[key] = parse(key, value)
        except ValueError as e:
            parser.error(str(e))
    clip = args.clip.resolve()
    if not plate.is_plate(clip):
        return clip, args.out, options, clip.stem
    folder = plate.folder(clip)
    out = args.out or folder.with_name(folder.name + "-track")
    return plate.first_frame(folder), out, options, folder.name


def job(clip, out, options, blender, name=None):
    """The job spec and the files it writes, named name, else after clip."""
    name = name or clip.stem
    out = (out or clip.with_name(clip.stem + "-track")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    files = {
        kind: out / (name + ext)
        for kind, ext in (
            ("blend", ".blend"),
            ("report", ".json"),
            ("sheet", ".png"),
            ("labels", "-tracks.png"),
        )
    }
    spec = {"command": "track", "clip": host_path(clip, blender), "options": options}
    spec.update({kind: host_path(path, blender) for kind, path in files.items()})
    return spec, files


def summary(report, files):
    lines = [
        f"verdict: {report['verdict']}",
        f"frames solved: {report['frames']['solved']} of {report['frames']['total']}",
        f"average error: {report['error_px']['average']} px",
    ]
    check = report.get("focal_check")
    if check:
        lines.append(
            f"focal: solved {check['solved_mm']} mm, metadata {check['metadata_mm']} mm, "
            + ("agrees" if check["agrees"] else "disagrees")
            + f" within {check['tolerance'] * 100:g}%"
        )
    lines += [f"  - {reason}" for reason in report["reasons"]]
    lines += [f"{kind}: {path}" for kind, path in files.items()]
    return "\n".join(lines)


def main(argv=None):
    clip, out, options, name = arguments(argv)
    blender = binary()
    spec, files = job(clip, out, options, blender, name)
    jobs.run("track", "tracksolve.headless", spec, blender=blender)
    print(summary(json.loads(files["report"].read_text(encoding="utf-8")), files))
