"""Build every extension and a static extension repository into dist/.

uv run python tools/build.py [--out DIR] [--platform NAME ...]

The version is 1.<commits>.0+<hash>: the commit count from git, so each
commit builds a version Blender offers as an update, and a hash of the
files built, so a build of other files is another version even without a
commit. Each extension gets its own copy of core and of its feature
packages as sub-modules: Blender's extension platform forbids one extension
depending on another, and keeps one copy of a wheel name for every installed
extension, so a shared wheel would let one extension run another's code.

An extension listed in WHEELS bundles the wheels uv.lock pins for those
packages, checked against the lock's hashes, and builds one archive per
platform, since each platform needs its own compiled wheel.
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from blender_tools.core.runner import binary  # noqa: E402

CODE = ROOT / "blender_tools"
ADDONS = {
    "track_solve": ["core", "autotrack"],
    "set_from_footage": ["core", "setbuild"],
    "light_match": ["core", "lightmatch"],
    "drop": ["core", "simulate", "platecomp"],
    "planar_insert": ["core", "planar", "platecomp"],
    "smoke": ["core", "simulate", "platecomp"],
    "sand": ["core", "simulate", "platecomp"],
    "liquid": ["core", "simulate", "platecomp"],
    "drape": ["core", "simulate", "platecomp"],
}
WHEELS = {"sand": ["warp-lang", "newton"], "set_from_footage": ["onnxruntime"]}
# Blender's platform names, keyed by the operating system a wheel's
# platform tag starts with and the architecture it ends with. warp-lang has
# no wheel for Intel Macs, so macos-x64 is not built.
PLATFORMS = {
    ("manylinux", "x86_64"): "linux-x64",
    ("manylinux", "aarch64"): "linux-arm64",
    ("win", "amd64"): "windows-x64",
    ("win", "arm64"): "windows-arm64",
    ("macosx", "arm64"): "macos-arm64",
}
WHEEL_CACHE = Path.home() / ".cache" / "blender-tools" / "wheels"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc")


def sources():
    """The folders whose files go into a build."""
    folders = []
    for addon, packages in ADDONS.items():
        folders += [ROOT / "extensions" / addon, *(CODE / p for p in packages)]
    return list(dict.fromkeys(folders))


def content_hash(folders):
    """The first 10 hex digits of the SHA-256 of every file under folders,
    path and bytes, in path order, without bytecode."""
    digest = hashlib.sha256()
    for folder in folders:
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            digest.update(str(path.relative_to(ROOT)).encode() + b"\0")
            digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()[:10]


def version():
    count = subprocess.run(
        ["git", "rev-list", "--count", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return f"1.{count}.0+{content_hash(sources())}"


def wheel_platform(name):
    """The platform a wheel file builds for, or None for every platform."""
    tag = name.removesuffix(".whl").rsplit("-", 1)[1]
    if tag == "any":
        return None
    for (system, arch), platform in PLATFORMS.items():
        if tag.startswith(system) and tag.endswith(arch):
            return platform
    sys.exit(f"{name} builds for no platform tools/build.py knows")


def free_threaded(name):
    """Whether a wheel file is for a free-threaded Python, ABI tag cp313t,
    which Blender's Python is not."""
    return name.removesuffix(".whl").rsplit("-", 2)[1].endswith("t")


def locked_wheels(names, platforms):
    """[(url, sha256)] of the wheels uv.lock pins for names on platforms."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    found = []
    for package in lock["package"]:
        if package["name"] not in names:
            continue
        for wheel in package["wheels"]:
            name = wheel["url"].rsplit("/", 1)[1]
            if free_threaded(name):
                continue
            platform = wheel_platform(name)
            if platform is None or platform in platforms:
                found.append((wheel["url"], wheel["hash"].removeprefix("sha256:")))
    return found


def fetch(url, sha256):
    """The cached file of the wheel at url, downloaded once and checked."""
    path = WHEEL_CACHE / url.rsplit("/", 1)[1]
    if not path.exists():
        WHEEL_CACHE.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        with urllib.request.urlopen(url) as response, partial.open("wb") as f:
            shutil.copyfileobj(response, f)
        partial.rename(path)
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != sha256:
        path.unlink()
        sys.exit(f"{path.name} does not match the hash uv.lock pins")
    return path


def add_wheels(stage, names, platforms):
    """Copy the wheels into stage and name them and platforms in its
    manifest lines."""
    folder = stage / "wheels"
    folder.mkdir()
    wheels = locked_wheels(names, platforms)
    files = [shutil.copy(fetch(url, sha256), folder) for url, sha256 in wheels]
    listed = ", ".join(f'"./wheels/{Path(f).name}"' for f in sorted(files))
    named = ", ".join(f'"{p}"' for p in platforms)
    return f"wheels = [{listed}]\nplatforms = [{named}]\n"


def stage_addon(addon, packages, stamp, scratch, platforms):
    """The extension folder of addon, ready for Blender to build."""
    stage = scratch / addon
    shutil.copytree(ROOT / "extensions" / addon, stage, ignore=IGNORE)
    for package in packages:
        shutil.copytree(CODE / package, stage / package, ignore=IGNORE)
    manifest = stage / "blender_manifest.toml"
    stamped = f'version = "{stamp}"\n'
    if addon in WHEELS:
        stamped += add_wheels(stage, WHEELS[addon], platforms)
    manifest.write_text(stamped + manifest.read_text(encoding="utf-8"), encoding="utf-8")
    return stage


def blender(*args):
    command = [binary(), "-b", "--factory-startup", "--command", "extension", *args]
    run = subprocess.run(command, capture_output=True, text=True)
    if run.returncode:
        # Blender prints a manifest error to stdout, not stderr.
        sys.exit(f"{' '.join(command)} failed:\n{run.stdout}{run.stderr}")


def build(out, platforms):
    stamp = version()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        for addon, packages in ADDONS.items():
            stage = stage_addon(addon, packages, stamp, scratch, platforms)
            split = ["--split-platforms"] if addon in WHEELS else []
            blender("build", "--source-dir", str(stage), "--output-dir", str(out), *split)
    blender("server-generate", "--repo-dir", str(out), "--html")
    return stamp


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="default: dist/")
    parser.add_argument(
        "--platform",
        action="append",
        choices=PLATFORMS.values(),
        help="build the extensions with wheels for this platform only; repeat for more "
        "(default: every platform)",
    )
    args = parser.parse_args()
    out = args.out.resolve()
    stamp = build(out, args.platform or list(PLATFORMS.values()))
    for path in sorted(out.iterdir()):
        print(f"{path.relative_to(out)}")
    print(f"version {stamp} in {out}")


if __name__ == "__main__":
    main()
