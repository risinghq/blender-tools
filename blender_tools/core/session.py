"""The Blender side of every run that runner starts.

start() reads the spec after "--", runs its script or module as __main__
with sys.argv set to [name, "--", *args], the same arguments a script gets
from `blender -P SCRIPT -- ARGS`, and then quits Blender.

In the background Blender quits when the script returns, with the exit
code the script left. With a window the script runs once the window is up,
and a script that must let the window draw passes a generator to steps():
each value it yields is the seconds to wait before it resumes. Blender quits
when the script and its steps end, when either raises, and after the spec's
timeout whatever happens.

A spec with "relocate" first points the open .blend at the sent copies of
the files it reads, as core.relocate lists them.

When the spec names an output folder, run.json there records how the run
ended: "ok", "refused", "error" with the traceback, or "timeout".
"""

import base64
import json
import os
import runpy
import sys
import time
import traceback
from pathlib import Path

import bpy

from . import relocate as relocation
from .job import REFUSED

WINDOW_READY = 1.0
_run = {"spec": None, "steps": None, "started": 0.0}


def out_dir():
    """The folder the run's outputs go to: what bin/blender returns."""
    out = _run["spec"]["out"]
    if out is None:
        raise RuntimeError("this run has no output folder")
    return Path(out)


def sent():
    """The paths sent with the run, in the order given, as Blender sees them."""
    return [Path(p) for p in _run["spec"]["sent"]]


def steps(generator):
    """Run generator after the script returns. In the background its waits
    are skipped."""
    _run["steps"] = generator


def _absolute(spec):
    spec = dict(spec)
    for key in ("script", "out"):
        if spec[key] is not None:
            spec[key] = os.path.abspath(spec[key])
    spec["sent"] = [os.path.abspath(p) for p in spec["sent"]]
    return spec


def _record(status, error=None):
    out = _run["spec"]["out"]
    if out is None:
        return
    with open(os.path.join(out, "run.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "status": status,
                "error": error,
                "seconds": round(time.monotonic() - _run["started"], 1),
                "blender": bpy.app.version_string,
                "background": bpy.app.background,
            },
            f,
            indent=2,
        )
        f.write("\n")


def _relocate(relocate):
    """Point the open .blend at the sent copies of what it reads:
    relocate["from"] names, in the order sent, the path each sent path
    was copied from."""
    copies = dict(zip(relocate["from"], map(str, sent()), strict=True))
    relocation.apply(relocate["entries"], copies)


def _execute():
    spec = _run["spec"]
    if spec.get("relocate"):
        _relocate(spec["relocate"])
    name = spec["script"] or spec["module"]
    sys.argv = [name, "--", *spec["args"]]
    if spec["module"]:
        runpy.run_module(spec["module"], run_name="__main__", alter_sys=True)
    else:
        runpy.run_path(spec["script"], run_name="__main__")


def _exit_status(code):
    if code in (0, None):
        return "ok"
    return "refused" if code == REFUSED else "error"


def _background():
    try:
        _execute()
        for _ in _run["steps"] or ():
            pass
    except SystemExit as e:
        _record(_exit_status(e.code))
        raise
    except BaseException:
        _record("error", traceback.format_exc())
        raise
    _record("ok")


def _quit(code, status, error=None):
    _record(status, error)
    if error:
        sys.stderr.write(error)
    sys.stdout.flush()
    sys.stderr.flush()
    if code:
        os._exit(code)
    window = bpy.context.window_manager.windows[0]
    with bpy.context.temp_override(window=window):
        bpy.ops.wm.quit_blender()


def _guarded(step):
    try:
        return step()
    except SystemExit as e:
        code = 0 if e.code is None else int(e.code)
        _quit(code, _exit_status(code))
    except Exception:
        _quit(1, "error", traceback.format_exc())
    return None


def _advance():
    def step():
        try:
            wait = next(_run["steps"])
        except StopIteration:
            _quit(0, "ok")
            return None
        return float(wait or 0.0)

    return _guarded(step)


def _window_start():
    def step():
        _execute()
        if _run["steps"] is None:
            _quit(0, "ok")
        else:
            bpy.app.timers.register(_advance, first_interval=0.0)

    _guarded(step)


def _timeout():
    timeout = _run["spec"]["timeout"]
    _quit(1, "timeout", f"the run took longer than {timeout:g} s\n")


def start():
    encoded = sys.argv[sys.argv.index("--") + 1]
    _run["spec"] = _absolute(json.loads(base64.urlsafe_b64decode(encoded)))
    _run["started"] = time.monotonic()
    if _run["spec"]["out"] is not None:
        os.makedirs(_run["spec"]["out"], exist_ok=True)
    if bpy.app.background:
        _background()
        return
    bpy.app.timers.register(_timeout, first_interval=_run["spec"]["timeout"])
    bpy.app.timers.register(_window_start, first_interval=WINDOW_READY)
