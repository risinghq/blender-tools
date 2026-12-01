"""Install or update the extensions of a built repository in a Blender.

bin/install [--windows] [--repo DIR] [--user DIR]

Adds the repository to Blender once, under the module blender_tools, then
installs the extensions it lacks and replaces the ones of another build.
A blender_tools repository whose file:// path is gone is pointed at this
one; one whose path is there belongs to another checkout. The Windows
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
from urllib.parse import unquote, urlsplit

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
REPOINT_SCRIPT = """
import bpy
prefs = bpy.context.preferences
repo = next(r for r in prefs.extensions.repos if r.module == {module!r})
repo.remote_url = {url!r}
prefs.is_dirty = True
bpy.ops.wm.save_userpref()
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


def url_path(url, blender):
    """The path on this host a file:// URL names for blender, or None for
    another kind of URL."""
    parts = urlsplit(url)
    if parts.scheme != "file":
        return None
    path = unquote(parts.path)
    if is_windows(blender):
        return Path(_wsl("-u", PureWindowsPath(path.lstrip("/"))))
    return Path(path)


def repoint(blender, url, env):
    """Point blender's repository MODULE at url and save the preferences."""
    expr = REPOINT_SCRIPT.format(module=MODULE, url=url)
    _blender(blender, ["--python-exit-code", "1", "--python-expr", expr], env)


def extension(blender, *args, env):
    _blender(blender, ["--command", "extension", *args], env)


def install(blender, repo, env):
    """Add repo to blender when missing, then install each of its extensions
    whose installed version differs. Returns the actions taken.

    The Windows Blender reads a copy of repo under its own temp folder.
    A repository MODULE that reads a file:// path that is gone is pointed
    at repo; one that reads a path that is there is another checkout's, and
    the install is refused. An extension of another version is removed and
    installed again, not updated with Blender's update command, which syncs
    and updates every repository.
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
    stale = None
    if ours is None:
        stale = next((r for r in repos if r["module"] == MODULE), None)
    if stale is not None:
        other = url_path(stale["url"], blender)
        if other is None or other.exists():
            refuse(
                f"Blender's repository {MODULE} reads {stale['url']}, another build than "
                f"{url}: remove it in Preferences > Get Extensions > Repositories, or "
                "install from the checkout it reads"
            )
    if repo != source:
        shutil.rmtree(repo, ignore_errors=True)
        shutil.copytree(source, repo)
    done = []
    if stale is not None:
        repoint(blender, url, env)
        done.append(f"repointed repository {MODULE} from {stale['url']}, gone, to {url}")
        ours = stale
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
    have = ours["packages"]
    changed = [p for p, version in versions.items() if have.get(p) != version]
    done += [
        f"{ours['module']}.{p} {versions[p]} is up to date" for p in versions if p not in changed
    ]
    # Builds before the shared code was vendored installed one blender_tools
    # wheel for all extensions, and Blender keeps an installed extension's
    # copy of it, so every old one goes before any new one is enabled.
    for package in changed:
        if have.get(package) is not None:
            extension(blender, "remove", f"{ours['module']}.{package}", env=env)
    for package in changed:
        name = f"{ours['module']}.{package}"
        extension(blender, "install", "--sync", "--enable", name, env=env)
        over = have.get(package)
        done.append(f"installed {name} {versions[package]}" + (f" over {over}" if over else ""))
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
