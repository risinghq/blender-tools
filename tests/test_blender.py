import json
import os
import subprocess
import sys

import pytest
from conftest import BLENDER_TIMEOUT, ROOT, blender_binary

SCRIPTS = {
    "a script that writes its outputs": (
        "import json, sys, bpy\n"
        "from blender_tools.core import session\n"
        "out = session.out_dir()\n"
        "args = sys.argv[sys.argv.index('--') + 1 :]\n"
        "(out / 'result.json').write_text(json.dumps({'args': args, "
        "'sent': [p.name for p in session.sent()], 'version': bpy.app.version_string}))\n"
        "bpy.context.scene.render.resolution_x, bpy.context.scene.render.resolution_y = 32, 18\n"
        "bpy.context.scene.render.filepath = str(out / 'frame.png')\n"
        "bpy.ops.render.render(write_still=True)\n",
        0,
        "ok",
    ),
    "a script that refuses": (
        "from blender_tools.core.job import refuse\nrefuse('nothing to do')\n",
        2,
        "refused",
    ),
    "a script that raises": ("raise RuntimeError('broken')\n", 1, "error"),
}


@pytest.mark.parametrize("case", SCRIPTS.values(), ids=SCRIPTS.keys())
def test_bin_blender_returns_the_outputs_and_how_the_run_ended(case, tmp_path):
    source, code, status = case
    script = tmp_path / "job.py"
    script.write_text(source)
    sent = tmp_path / "input.txt"
    sent.write_text("x")
    out = tmp_path / "out"

    proc = subprocess.run(
        [sys.executable, str(ROOT / "bin/blender"), str(script), "--out", str(out)]
        + ["--send", str(sent), "--", "first", "second"],
        capture_output=True,
        text=True,
        timeout=BLENDER_TIMEOUT,
        env={**os.environ, "BLENDER": blender_binary()},
    )

    assert proc.returncode == code, proc.stdout[-3000:] + proc.stderr[-3000:]
    run = json.loads((out / "run.json").read_text())
    assert run["status"] == status
    assert run["background"] is True
    if status == "ok":
        result = json.loads((out / "result.json").read_text())
        assert result == {"args": ["first", "second"], "sent": ["input.txt"], "version": "5.3.0"}
        assert (out / "frame.png").stat().st_size > 0
    if status == "error":
        assert "RuntimeError: broken" in run["error"]
