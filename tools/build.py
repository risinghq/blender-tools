"""Build every extension and a static extension repository into dist/.

uv run python tools/build.py [--out DIR]

The version is 1.<commits>.0, from git, so each commit builds a version
Blender offers as an update. blender_tools goes into each extension as a
wheel at that version; each extension's own packages are copied in.
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from blender_tools.runner import binary  # noqa: E402

ADDONS = {"track_solve": ["tracksolve"]}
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


def version():
    count = subprocess.run(
        ["git", "rev-list", "--count", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return f"1.{count}.0"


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
    subprocess.run(
        [binary(), "-b", "--factory-startup", "--command", "extension", *args],
        check=True,
        stdout=subprocess.DEVNULL,
    )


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
