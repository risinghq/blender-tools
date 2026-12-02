"""Build a demo of each extension into dist/demos/: a zip of a .blend and the
footage it opens, set up as far as the extension's first button.

uv run python tools/demos.py [ADDON ...] [--out DIR] [--clips DIR]

The footage is a synthetic clip that blender_tools.core.fixtures renders, as
the tests use. --clips keeps the rendered sets as solve/, lit/ and planar/
between runs and renders only those missing.
"""

import argparse
import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from blender_tools.core.lens import Lens  # noqa: E402
from blender_tools.core.runner import binary, run_local  # noqa: E402

# Each extension's fixture set, clip, and the stage its demo reaches: "open"
# is the clip untracked, "solved" is after bin/track, and "set" is after
# bin/surface and bin/scale as well.
DEMOS = {
    "track_solve": ("solve", "ground", "open"),
    "set_from_footage": ("solve", "ground", "solved"),
    "light_match": ("lit", "lit_sun", "set"),
    "drop": ("solve", "ground", "set"),
    "planar_insert": ("planar", "planar", "open"),
    "smoke": ("solve", "ground", "set"),
    "sand": ("solve", "ground", "set"),
    "liquid": ("solve", "ground", "set"),
    "drape": ("solve", "ground", "set"),
}
# Two of the truth's boxes that frame 1 shows. The floor under their centres
# gives the scale's two points.
SCALE_BOXES = (0, 2)


def rendered(clips, kind):
    """The folder of the fixture set kind under clips, rendered when absent."""
    folder = clips / kind
    if not folder.is_dir():
        partial = clips / f"{kind}.partial"
        shutil.rmtree(partial, ignore_errors=True)
        code, tail = run_local(
            binary(), module="blender_tools.core.fixtures", args=[partial, kind], show=print
        )
        if code:
            sys.exit("".join(tail))
        partial.rename(folder)
    return folder


def run(command):
    done = subprocess.run([str(part) for part in command], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"{' '.join(map(str, command))} failed:\n{done.stdout}{done.stderr}")


def shell(name, *args):
    run([sys.executable, ROOT / "bin" / name, *args])


def png_size(path):
    return struct.unpack(">II", path.read_bytes()[16:24])


def scale_points(truth, size):
    """The floor under SCALE_BOXES' centres in pixels from frame 1's top left,
    and their distance in metres."""
    width, height = size
    focal = truth["lens"] / truth["sensor"] * width
    lens = Lens("POLYNOMIAL", focal, (width / 2, height / 2), size)
    floor = np.array([[*truth["boxes"][i]["centre"], 0.0] for i in SCALE_BOXES])
    pixels, _ = lens.project(np.array(truth["frames"]["1"]), floor)
    points = [f"{x:.2f},{height - y:.2f}" for x, y in pixels]
    return points, float(np.linalg.norm(floor[0] - floor[1]))


def demo(addon, clips, scratch, out):
    """Build addon's demo folder in scratch and zip it into out."""
    kind, name, stage = DEMOS[addon]
    source = rendered(clips, kind) / name
    folder = scratch / addon
    footage = folder / "footage"
    shutil.copytree(source, footage, ignore=shutil.ignore_patterns("*.json"))
    first = sorted(footage.glob("*.png"))[0]
    blend = folder / f"{addon}.blend"
    if stage == "open":
        script = ROOT / "tools/open_clip.py"
        run(
            [binary(), "-b", "--factory-startup", "--python-exit-code", 1, "-P", script, "--"]
            + [first, blend]
        )
    else:
        shell("track", first, "--out", folder)
        (folder / f"{first.stem}.blend").rename(blend)
    if stage == "set":
        shell("surface", blend, "--find")
        truth = json.loads((source / "truth.json").read_text())
        points, length = scale_points(truth, png_size(first))
        shell("scale", blend, "--frame", 1, "--points", *points, "--length", f"{length:.4f}")
    for path in folder.iterdir():
        if path not in (footage, blend):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    return Path(shutil.make_archive(str(out / addon), "zip", scratch, addon))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("addons", nargs="*", help=f"of {', '.join(DEMOS)}; default: every one")
    parser.add_argument("--out", type=Path, default=ROOT / "dist/demos", help="default: dist/demos")
    parser.add_argument("--clips", type=Path, help="where the rendered clips stay between runs")
    args = parser.parse_args()
    unknown = [a for a in args.addons if a not in DEMOS]
    if unknown:
        parser.error(f"no demo for {', '.join(unknown)}")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        clips = (args.clips or scratch / "clips").resolve()
        clips.mkdir(parents=True, exist_ok=True)
        for addon in args.addons or DEMOS:
            print(demo(addon, clips, scratch, out).relative_to(out.parent))


if __name__ == "__main__":
    main()
