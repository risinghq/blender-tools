"""Build every extension and a static extension repository into dist/.

uv run python tools/build.py [--out DIR]

The version is 1.<commits>.0+<hash>: the commit count from git, so each
commit builds a version Blender offers as an update, and a hash of the
files built, so a build of other files is another version even without a
commit. Each extension gets its own copy of core and of its feature
packages as sub-modules: Blender's extension platform forbids one extension
depending on another, and keeps one copy of a wheel name for every installed
extension, so a shared wheel would let one extension run another's code.
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from blender_tools.core.runner import binary  # noqa: E402

CODE = ROOT / "blender_tools"
ADDONS = {
    "track_solve": ["core", "autotrack", "setbuild", "lightmatch", "simulate", "platecomp"],
    "set_from_footage": ["core", "setbuild", "lightmatch", "simulate", "platecomp"],
    "light_match": ["core", "lightmatch"],
    "drop": ["core", "simulate", "platecomp", "lightmatch"],
    "planar_insert": ["core", "planar"],
    "smoke": ["core", "simulate", "platecomp", "lightmatch"],
}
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


def stage_addon(addon, packages, stamp, scratch):
    """The extension folder of addon, ready for Blender to build."""
    stage = scratch / addon
    shutil.copytree(ROOT / "extensions" / addon, stage, ignore=IGNORE)
    for package in packages:
        shutil.copytree(CODE / package, stage / package, ignore=IGNORE)
    manifest = stage / "blender_manifest.toml"
    stamped = f'version = "{stamp}"\n'
    manifest.write_text(stamped + manifest.read_text(encoding="utf-8"), encoding="utf-8")
    return stage


def blender(*args):
    command = [binary(), "-b", "--factory-startup", "--command", "extension", *args]
    run = subprocess.run(command, capture_output=True, text=True)
    if run.returncode:
        # Blender prints a manifest error to stdout, not stderr.
        sys.exit(f"{' '.join(command)} failed:\n{run.stdout}{run.stderr}")


def build(out):
    stamp = version()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        for addon, packages in ADDONS.items():
            stage = stage_addon(addon, packages, stamp, scratch)
            blender("build", "--source-dir", str(stage), "--output-dir", str(out))
    blender("server-generate", "--repo-dir", str(out), "--html")
    return stamp


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="default: dist/")
    out = parser.parse_args().out.resolve()
    stamp = build(out)
    for path in sorted(out.iterdir()):
        print(f"{path.relative_to(out)}")
    print(f"version {stamp} in {out}")


if __name__ == "__main__":
    main()
