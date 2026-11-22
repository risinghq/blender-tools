"""Build every extension and a static extension repository into dist/.

uv run python tools/build.py [--out DIR]

The version is 1.<commits>.0+<hash>: the commit count from git, so each
commit builds a version Blender offers as an update, and a hash of the
files built, so a build of other files is another version even without a
commit. blender_tools goes into each extension as a wheel at that
version; each extension's own packages are copied in.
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

from blender_tools.runner import binary  # noqa: E402

ADDONS = {"track_solve": ["tracksolve"], "smoke": ["tracksolve"]}
SHARED = "blender_tools"
WHEEL_PROJECT = """\
[project]
name = "{name}"
version = "{version}"
requires-python = ">=3.11"

[build-system]
requires = ["uv_build>=0.9,<0.14"]
build-backend = "uv_build"

[tool.uv.build-backend]
module-root = ""
"""
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc")


def sources():
    """The folders whose files go into a build."""
    folders = [ROOT / SHARED]
    for addon, packages in ADDONS.items():
        folders += [ROOT / "extensions" / addon, *(ROOT / p for p in packages)]
    return folders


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


def wheel(stamp, scratch):
    """Build the blender_tools wheel at version stamp and return its path."""
    stage = scratch / "wheel"
    shutil.copytree(ROOT / SHARED, stage / SHARED, ignore=IGNORE)
    (stage / "pyproject.toml").write_text(WHEEL_PROJECT.format(name=SHARED, version=stamp))
    subprocess.run(
        ["uv", "build", "--wheel", "--quiet", "--out-dir", str(scratch / "wheels"), str(stage)],
        check=True,
    )
    return next((scratch / "wheels").glob(f"{SHARED}-{stamp}-*.whl"))


def stage_addon(addon, packages, stamp, built, scratch):
    """The extension folder of addon, ready for Blender to build."""
    stage = scratch / addon
    shutil.copytree(ROOT / "extensions" / addon, stage, ignore=IGNORE)
    for package in packages:
        shutil.copytree(ROOT / package, stage / package, ignore=IGNORE)
    (stage / "wheels").mkdir()
    shutil.copy(built, stage / "wheels")
    manifest = stage / "blender_manifest.toml"
    stamped = f'version = "{stamp}"\nwheels = ["./wheels/{built.name}"]\n'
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
        built = wheel(stamp, scratch)
        for addon, packages in ADDONS.items():
            stage = stage_addon(addon, packages, stamp, built, scratch)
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
