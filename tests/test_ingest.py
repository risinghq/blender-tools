import shutil
import subprocess
import sys

import pytest
from conftest import ROOT

from blender_tools.core import ingest
from blender_tools.core.plate import focal_from_35mm

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg and ffprobe"
)

SOURCE = ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate={rate}"]
H264 = ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
TAGGED = ["-movflags", "use_metadata_tags"]
APPLE = {
    "com.apple.quicktime.make": "Apple",
    "com.apple.quicktime.model": "iPhone 15",
    "com.apple.quicktime.camera.focal_length.35mm_equivalent": "34",
}


def metadata(tags):
    return [arg for key, value in tags.items() for arg in ("-metadata", f"{key}={value}")]


CASES = {
    "constant 24 fps": {
        "name": "cfr.mp4",
        "make": [*SOURCE, "-frames:v", "48", *H264],
        "rate": 24,
        "expect": {
            ("source", "frame_rate", "variable"): False,
            ("source", "frame_rate", "varied_frames"): 0,
            ("plate", "frames"): 48,
            ("plate", "rate"): "24",
            ("plate", "format"): "png",
            ("plate", "colour_space"): "sRGB",
            ("device", "phone"): None,
            ("lens", "start_focal_mm"): None,
            ("warnings",): [],
        },
    },
    "30 fps that drops to 15 fps for a second": {
        "name": "vfr.mp4",
        "make": [
            *SOURCE,
            "-frames:v",
            "75",
            "-vf",
            "setpts='if(lt(N,30),N/30,if(lt(N,45),1+(N-30)/15,2+(N-45)/30))/TB'",
            "-fps_mode",
            "vfr",
            *H264,
        ],
        "rate": 30,
        "expect": {
            ("source", "frame_rate", "variable"): True,
            ("source", "frame_rate", "varied_frames"): 75,
            ("plate", "rate"): "30",
            ("plate", "frames"): 90,
            ("plate", "duplicated"): 15,
            ("plate", "dropped"): 0,
        },
        "warns": "the frame rate varied",
    },
    "Android phone held upright": {
        "name": "rotated.mp4",
        "make": [*SOURCE, "-frames:v", "12", *H264, *TAGGED, "-metadata", "com.android.version=13"],
        "rotate": 90,
        "rate": 24,
        "expect": {
            ("source", "rotation"): 90,
            ("plate", "width"): 360,
            ("plate", "height"): 640,
            ("plate", "frames"): 12,
            ("device", "phone"): True,
            ("device", "software"): "Android 13",
        },
        "warns": "the footage is from a phone",
    },
    "10-bit footage": {
        "name": "deep.mkv",
        "make": [*SOURCE, "-frames:v", "6", "-c:v", "ffv1", "-pix_fmt", "yuv420p10le"],
        "rate": 24,
        "expect": {
            ("source", "bit_depth"): 10,
            ("plate", "format"): "exr",
            ("plate", "colour_space"): "Linear Rec.709",
            ("plate", "frames"): 6,
        },
    },
    "iPhone that names its 35 mm focal": {
        "name": "iphone.mov",
        "make": [*SOURCE, "-frames:v", "6", *H264, *TAGGED, *metadata(APPLE)],
        "rate": 24,
        "expect": {
            ("device", "model"): "iPhone 15",
            ("device", "phone"): True,
            ("lens", "focal_35mm_mm"): 34.0,
            ("lens", "start_focal_mm"): round(focal_from_35mm(34, 640, 360), 2),
        },
        "warns": "the footage is from a phone",
    },
}


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def make_clip(case, folder):
    path = folder / case["name"]
    args = [a.format(rate=case["rate"]) for a in case["make"]]
    if "rotate" not in case:
        ffmpeg(*args, str(path))
        return path
    flat = folder / f"flat-{case['name']}"
    ffmpeg(*args, str(flat))
    ffmpeg(
        "-display_rotation:v:0",
        str(case["rotate"]),
        "-i",
        str(flat),
        "-c",
        "copy",
        *TAGGED,
        str(path),
    )
    return path


def dig(report, keys):
    for key in keys:
        report = report[key]
    return report


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_footage_becomes_a_constant_rate_plate(case, tmp_path):
    footage = make_clip(case, tmp_path)
    out = tmp_path / "plate"

    report = ingest.ingest(footage, out)

    got = {keys: dig(report, keys) for keys in case["expect"]}
    assert got == case["expect"]
    frames = sorted(out.glob(report["plate"]["pattern"].replace("#" * ingest.DIGITS, "*")))
    assert len(frames) == report["plate"]["frames"]
    assert frames[0].name == report["plate"]["first"]
    assert (out / "plate.json").is_file()
    if "warns" in case:
        assert any(w.startswith(case["warns"]) for w in report["warnings"]), report["warnings"]


def contents(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


@pytest.mark.parametrize("earlier_plate", [False, True], ids=["other files", "plate and a file"])
def test_ingest_refuses_a_folder_of_other_files_and_leaves_it(earlier_plate, tmp_path):
    footage = make_clip(CASES["constant 24 fps"], tmp_path)
    out = tmp_path / "busy"
    if earlier_plate:
        ingest.ingest(footage, out)
    else:
        out.mkdir()
    (out / "notes.txt").write_text("keep")
    before = contents(out)

    proc = subprocess.run(
        [sys.executable, str(ROOT / "bin/ingest"), str(footage), "--out", str(out)],
        capture_output=True,
        text=True,
    )

    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "refused" in proc.stdout
    assert contents(out) == before
