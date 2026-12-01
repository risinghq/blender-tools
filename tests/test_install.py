import os
import subprocess
import sys

import pytest
from conftest import ROOT, blender_binary

from blender_tools.core.install import MODULE, file_url, state
from blender_tools.core.job import REFUSED


@pytest.mark.parametrize(
    ("other", "code", "printed"),
    [
        pytest.param("gone", 0, "repointed repository blender_tools", id="path gone"),
        pytest.param("there", REFUSED, "another build", id="other checkout there"),
    ],
)
def test_install_repoints_a_repository_whose_path_is_gone(
    repository, tmp_path, other, code, printed
):
    blender = blender_binary()
    user = tmp_path / "user"
    user.mkdir()
    env = {**os.environ, "BLENDER": blender, "BLENDER_USER_RESOURCES": str(user)}
    index = tmp_path / other / "index.json"
    if other == "there":
        index.parent.mkdir()
        index.write_text((repository / "index.json").read_text())
    stale = file_url(index, blender)
    subprocess.run(
        [blender, "-b", "--command", "extension", "repo-add", "--url", stale, MODULE],
        check=True,
        capture_output=True,
        env=env,
    )

    done = subprocess.run(
        [sys.executable, str(ROOT / "bin/install"), "--repo", str(repository)],
        capture_output=True,
        text=True,
        env=env,
    )

    assert done.returncode == code, done.stdout + done.stderr
    assert printed in done.stdout + done.stderr
    urls = {r["module"]: r["url"] for r in state(blender, env)["repos"]}
    if code:
        assert stale in done.stderr
        assert urls[MODULE] == stale
    else:
        assert urls[MODULE] == file_url(repository / "index.json", blender)
