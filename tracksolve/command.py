"""bin/track, and the Blender runner every command shares. Plain Python,
no bpy."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .options import DEFAULTS, parse

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "track: "
REFUSED = 2
LINUX_BLENDER = Path.home() / ".cache/cap/blender/blender-5.3.0-linux-x64/blender"
WINDOWS_BLENDER = Path(r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe")


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="track",
        description="Track a clip, solve its camera, and write a .blend, "
        "a JSON report and a contact sheet PNG.",
    )
    parser.add_argument("clip", type=Path, help="a video file, or the first image of a sequence")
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
    return args.clip.resolve(), args.out, options


def blender_binary():
    """$BLENDER, else Blender 5.3 where the install script or the Windows
    installer puts it, else blender on PATH."""
    if os.environ.get("BLENDER"):
        return os.environ["BLENDER"]
    for path in (LINUX_BLENDER, WINDOWS_BLENDER):
        if path.is_file():
            return str(path)
    found = shutil.which("blender")
    if not found:
        sys.exit("track: no Blender found. Set BLENDER to the blender binary.")
    return found


def host_path(path, blender):
    """path as the Blender binary sees it: Windows Blender run from WSL
    takes C:\\ paths."""
    if sys.platform == "linux" and blender.lower().endswith(".exe"):
        out = subprocess.run(
            ["wslpath", "-w", str(path)], capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    return str(path)


def job(clip, out, options, blender):
    out = (out or clip.with_name(clip.stem + "-track")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    files = {
        kind: out / (clip.stem + ext)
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


def command(blender, spec, blend=None):
    """The Blender command line that runs spec, on the .blend blend if given."""
    root = host_path(ROOT, blender)
    code = f"import sys; sys.path.insert(0, {root!r}); import tracksolve.headless as h; h.main()"
    opened = [host_path(blend, blender)] if blend else []
    return [
        blender,
        "-b",
        "--factory-startup",
        *opened,
        "--python-exit-code",
        "1",
        "--python-expr",
        code,
        "--",
        json.dumps(spec),
    ]


def run(blender, spec, blend=None, prog="track"):
    """Run spec in Blender, showing the lines meant for the user.

    Exits with REFUSED when Blender refused the step, and with a message
    and Blender's last lines when it failed.
    """
    proc = subprocess.Popen(
        command(blender, spec, blend),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    tail = []
    for line in proc.stdout:
        if line.startswith(PREFIX):
            print(line[len(PREFIX) :], end="", flush=True)
        tail = (tail + [line])[-40:]
    code = proc.wait()
    if code == REFUSED:
        sys.exit(REFUSED)
    if code != 0:
        sys.stderr.write("".join(tail))
        sys.exit(f"{prog}: Blender exited with {code}")


def summary(report, files):
    lines = [
        f"verdict: {report['verdict']}",
        f"frames solved: {report['frames']['solved']} of {report['frames']['total']}",
        f"average error: {report['error_px']['average']} px",
    ]
    lines += [f"  - {reason}" for reason in report["reasons"]]
    lines += [f"{kind}: {path}" for kind, path in files.items()]
    return "\n".join(lines)


def main(argv=None):
    clip, out, options = arguments(argv)
    blender = blender_binary()
    spec, files = job(clip, out, options, blender)
    run(blender, spec)
    print(summary(json.loads(files["report"].read_text(encoding="utf-8")), files))
