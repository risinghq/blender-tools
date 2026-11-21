"""Install or update the extensions of a built repository in a Blender.

bin/install [--windows] [--repo DIR] [--user DIR]

Adds the repository to Blender once, under the module blender_tools, then
installs the extensions it lacks and updates the ones it has. The Windows
Blender reads the repository from a copy under its own temp folder, at a
C:\\ path. An extension with the same id installed from another
repository, such as an earlier install from disk, is removed first: two
copies register the same operators. Plain Python, no bpy.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path, PureWindowsPath

from .job import REFUSED
from .runner import ROOT, binary, is_windows

MODULE = "blender_tools"
NAME = "blender-tools"
STATE = "blender-tools-state "
STATE_SCRIPT = """
import bpy, json, os, tempfile, tomllib
def packages(folder):
    found = {}
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            manifest = os.path.join(folder, name, "blender_manifest.toml")
            if os.path.isfile(manifest):
                with open(manifest, "rb") as f:
                    found[name] = tomllib.load(f).get("version")
    return found
repos = bpy.context.preferences.extensions.repos
print(MARKER + json.dumps({
    "temp": tempfile.gettempdir(),
    "repos": [
        {"module": r.module, "url": r.remote_url, "packages": packages(r.directory)}
        for r in repos
    ],
}))
"""


def refuse(message):
    print(f"install: refused: {message}", file=sys.stderr)
    sys.exit(REFUSED)


def _wsl(flag, path):
    out = subprocess.run(["wslpath", flag, str(path)], capture_output=True, text=True, check=True)
    return out.stdout.strip()


def file_url(path, blender):
    """The file:// URL of path as blender reads it."""
    if is_windows(blender):
        return PureWindowsPath(_wsl("-w", path)).as_uri()
    return Path(path).as_uri()


def _blender(blender, args, env):
    done = subprocess.run(
        [blender, "-b", "--online-mode", *args],
        capture_output=True,
        text=True,
        env=env,
        cwd="/mnt/c" if is_windows(blender) else None,
    )
    if done.returncode:
        sys.stderr.write(done.stdout + done.stderr)
        sys.exit(f"install: Blender exited with {done.returncode}: {' '.join(args)}")
    return done.stdout


def state(blender, env):
    """{temp: blender's temp folder, repos: [{module, url, packages: {id: version}}]}."""
    expr = f"MARKER = {STATE!r}\nexec({STATE_SCRIPT!r})"
    out = _blender(blender, ["--python-expr", expr], env)
    line = next(x for x in out.splitlines() if x.startswith(STATE))
    return json.loads(line[len(STATE) :])


def extension(blender, *args, env):
    _blender(blender, ["--command", "extension", *args], env)


def install(blender, repo, env):
    """Add repo to blender when missing, then install each of its extensions
    that is missing or older. Returns the actions taken.

    The Windows Blender reads a copy of repo under its own temp folder.
    An older extension is removed and installed again, not updated with
    Blender's update command, which syncs and updates every repository.
    """
    index = json.loads((repo / "index.json").read_text())["data"]
    versions = {p["id"]: p["version"] for p in index}
    current = state(blender, env)
    repos = current["repos"]
    source = repo
    if is_windows(blender):
        repo = Path(_wsl("-u", current["temp"])) / "blender-tools" / "repository"
    url = file_url(repo / "index.json", blender)
    ours = next((r for r in repos if r["url"] == url), None)
    if ours is None and any(r["module"] == MODULE for r in repos):
        refuse(f"Blender has a repository {MODULE} with another URL than {url}")
    if repo != source:
        shutil.rmtree(repo, ignore_errors=True)
        shutil.copytree(source, repo)
    done = []
    if ours is None:
        extension(blender, "repo-add", "--name", NAME, "--url", url, MODULE, env=env)
        done.append(f"added repository {MODULE} at {url}")
        ours = {"module": MODULE, "packages": {}}
    for other in repos:
        if other["module"] == ours["module"]:
            continue
        for package in sorted(set(versions) & set(other["packages"])):
            extension(blender, "remove", f"{other['module']}.{package}", env=env)
            done.append(f"removed {other['module']}.{package} {other['packages'][package]}")
    for package, version in versions.items():
        name = f"{ours['module']}.{package}"
        have = ours["packages"].get(package)
        if have == version:
            done.append(f"{name} {version} is up to date")
            continue
        if have is not None:
            extension(blender, "remove", name, env=env)
        extension(blender, "install", "--sync", "--enable", name, env=env)
        done.append(f"installed {name} {version}" + (f" over {have}" if have else ""))
    return done


def arguments(argv):
    parser = argparse.ArgumentParser(prog="install", description=__doc__.splitlines()[0])
    parser.add_argument("--windows", action="store_true", help="the Windows Blender from WSL")
    parser.add_argument(
        "--repo", type=Path, default=ROOT / "dist", help="the built repository (default: dist/)"
    )
    parser.add_argument("--user", type=Path, help="Blender user folder (BLENDER_USER_RESOURCES)")
    args = parser.parse_args(argv)
    if args.windows and args.user:
        parser.error("--user is for this host's Blender")
    return args


def main(argv=None):
    args = arguments(sys.argv[1:] if argv is None else argv)
    repo = args.repo.resolve()
    if not (repo / "index.json").is_file():
        refuse(f"{repo} holds no index.json: run mise run build")
    blender = binary(args.windows)
    env = dict(os.environ)
    if args.user:
        args.user.mkdir(parents=True, exist_ok=True)
        env["BLENDER_USER_RESOURCES"] = str(args.user.resolve())
    for line in install(blender, repo, env):
        print(f"install: {line}")
