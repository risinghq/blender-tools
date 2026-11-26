"""bin/render --hosts: the render split into frame batches over fleet hosts.
Plain Python, no bpy.

Blender on this host checks the render and measures the plate's grain and
shutter, and saves a copy of the .blend holding them, so no host measures
them again. Each host is sent the copy and the files it reads once, renders
batches into its own folder and sends each back, and the frames land in the
same folders a render on this host fills.
"""

import json
import shutil
import tempfile
from pathlib import Path

from blender_tools import farm
from blender_tools import job as jobs
from blender_tools import report as reports
from blender_tools.runner import Remote, RemoteError, host_path

from . import render_frames as frame_files

MODULE = "tracksolve.headless"


def _plan(blend, args, staging, blender):
    """The render_plan report for blend, with its copy saved in staging."""
    report = staging / "plan.json"
    spec = {
        "command": "render_plan",
        "frames": args["frames"],
        "samples": args["samples"],
        "percentage": args["percentage"],
        "blend": host_path(staging / blend.name, blender),
        "report": host_path(report, blender),
    }
    jobs.run("render", MODULE, spec, blend=blend, blender=blender)
    return reports.read(report)


def _batch_spec(name, batch, args):
    return {
        "command": "render",
        "frames": list(batch),
        "samples": args["samples"],
        "percentage": args["percentage"],
        "passes": f"{name}/passes",
        "comp": f"{name}/comp",
        "report": f"{name}/report.json",
    }


def _worker(args, relocate, files, scratch):
    """work() for farm.run: render a batch on a host's Remote and move its
    frames into the final folders."""

    def work(remote, batch):
        name = f"b{batch[0]:04d}"
        code, tail = remote.run(
            module=MODULE,
            args=[json.dumps(_batch_spec(name, batch, args))],
            out=name,
            blend=remote.sent[0],
            relocate=relocate,
            show=lambda line: None,
        )
        if code:
            raise RemoteError(
                f"Blender exited with {code} on {remote.host}:\n{''.join(tail[-10:])}"
            )
        into = scratch / name
        remote.fetch(name, into)
        for kind in ("passes", "comp"):
            for frame in sorted((into / kind).iterdir()):
                shutil.move(frame, files[kind] / frame.name)
        shutil.rmtree(into)

    return work


def render(blend, args, files, blender):
    """Render blend's frames over args["hosts"] into files["passes"] and
    files["comp"], and write the render report, with each host's share, to
    files["report"]. Exits with the hosts' failures when the frames cannot
    all be rendered."""
    with tempfile.TemporaryDirectory(prefix="fleet-render-") as scratch:
        scratch = Path(scratch)
        plan = _plan(blend, args, scratch, blender)
        for kind, suffix in frame_files.KINDS:
            frame_files.clear(files[kind], suffix, *plan["frames"])
        external = plan.pop("external")
        sends = list(dict.fromkeys(entry["send"] for entry in external))
        sent = [scratch / blend.name, *sends]
        relocate = {"entries": external, "from": [str(p) for p in sent]}
        hosts = args["hosts"]
        batches = farm.split(*plan["frames"], len(hosts), args["batch"])
        print(
            f"{len(batches)} batches of frames {plan['frames'][0]}-{plan['frames'][1]} "
            f"over {', '.join(hosts)}",
            flush=True,
        )
        try:
            stats = farm.run(
                hosts,
                batches,
                lambda host: Remote(host, sent),
                _worker(args, relocate, files, scratch),
            )
        except RemoteError as e:
            raise SystemExit(f"render: {e}") from None
    folders = {
        kind: {
            "folder": str(files[kind]),
            "count": len(frame_files.files(files[kind], suffix, *plan["frames"])),
        }
        for kind, suffix in frame_files.KINDS
    }
    reports.write(files["report"], {**folders, **plan, "hosts": stats})
