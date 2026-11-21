"""bin/ingest: footage to a plate. Plain Python, no bpy; needs ffprobe and
ffmpeg.

ffprobe gives the video stream, its tags and every packet's time stamp.
The time stamps give each frame's duration, so a variable rate shows as
frames whose duration differs from the mean. ffmpeg's fps filter then
writes a constant-rate numbered sequence, rotated upright, duplicating or
dropping frames where the source rate varied: PNG for 8-bit footage, and
half-float linear EXR for footage of more bits. plate.json records what
was found and what was written.
"""

import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

from . import plate as plates
from . import report as reports
from .job import REFUSED

APPLE = "com.apple.quicktime."
ANDROID = "com.android."
VARIATION = 0.01
DIGITS = 6
FPS_LOG = re.compile(
    r"(\d+) frames in, (\d+) frames out; (\d+) frames dropped, (\d+) frames duplicated"
)
NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?")
LINEAR_SPACES = {"bt2020": "Linear Rec.2020", "smpte432": "Linear DCI-P3 D65"}
RGB_SCALE = "scale=flags=bilinear+full_chroma_int+accurate_rnd,format=rgb24"


def refuse(message):
    print(f"refused: {message}", flush=True)
    sys.exit(REFUSED)


def _tool(name):
    found = shutil.which(name)
    if not found:
        sys.exit(f"ingest: {name} not found; install ffmpeg, which ships it")
    return found


def _ffprobe(*args):
    proc = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-of", "json", *args],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if proc.returncode:
        refuse(f"ffprobe cannot read it: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def probe(path):
    """{"format", "stream", "packets", "depth"} of the first video stream."""
    info = _ffprobe("-show_format", "-show_streams", "-select_streams", "v:0", str(path))
    if not info.get("streams"):
        refuse(f"{path} has no video stream")
    stream = info["streams"][0]
    packets = _ffprobe("-select_streams", "v:0", "-show_entries", "packet=pts,duration", str(path))[
        "packets"
    ]
    formats = _ffprobe("-show_pixel_formats")["pixel_formats"]
    depth = next(
        (
            max(c["bit_depth"] for c in f.get("components", []))
            for f in formats
            if f["name"] == stream.get("pix_fmt")
        ),
        8,
    )
    return {"format": info["format"], "stream": stream, "packets": packets, "depth": depth}


def durations(packets):
    """Each frame's duration in time base ticks, in presentation order: the
    gap to the next time stamp, and the last packet's own duration."""
    stamps = sorted(int(p["pts"]) for p in packets if p.get("pts") not in (None, "N/A"))
    gaps = [b - a for a, b in zip(stamps, stamps[1:], strict=False)]
    last = next(
        (int(p["duration"]) for p in packets if p.get("pts") and int(p["pts"]) == stamps[-1]),
        0,
    )
    return gaps + [last or (statistics.median(gaps) if gaps else 0)]


def frame_rate(stream, ticks, rate=None):
    """The source rate, how far it varied, and the constant output rate.

    A frame varies when its duration differs from the mean by more than 1%
    and more than one tick: a constant rate stored in a coarse time base
    rounds some durations by a tick. The output rate is rate when given,
    else the stream's nominal rate when its frame duration is the median
    duration within that tolerance, else one over the median duration: the
    rate the camera ran at between its drops.
    """
    tick = Fraction(stream["time_base"])
    mean = sum(ticks) / len(ticks)
    tolerance = max(1.0, VARIATION * mean)
    varied = sum(abs(d - mean) > tolerance for d in ticks)
    nominal = Fraction(stream["r_frame_rate"])
    median = statistics.median(ticks)
    if rate is not None:
        out = Fraction(rate)
    elif nominal and abs(1 / (nominal * tick) - median) <= max(1.0, VARIATION * median):
        out = nominal
    else:
        out = 1 / (Fraction(median) * tick)
    return {
        "nominal": str(nominal),
        "nominal_fps": round(float(nominal), 4),
        "average_fps": round(float(Fraction(stream["avg_frame_rate"])), 4),
        "mean_frame_s": round(float(mean * tick), 6),
        "shortest_frame_s": round(float(min(ticks) * tick), 6),
        "longest_frame_s": round(float(max(ticks) * tick), 6),
        "tolerance_s": round(float(tolerance * tick), 6),
        "varied_frames": varied,
        "variable": varied > 0,
    }, out


def _tags(info):
    tags = {**info["format"].get("tags", {}), **info["stream"].get("tags", {})}
    return {k.lower(): v for k, v in tags.items()}


def device(tags):
    """Make, model and software the footage names, and whether it is a phone:
    True for Android or an iPhone, None when nothing says."""
    make = tags.get(APPLE + "make") or tags.get(ANDROID + "manufacturer") or tags.get("make")
    model = tags.get(APPLE + "model") or tags.get(ANDROID + "model") or tags.get("model")
    software = tags.get(APPLE + "software") or tags.get("software")
    if not software and tags.get(ANDROID + "version"):
        software = f"Android {tags[ANDROID + 'version']}"
    android = any(k.startswith(ANDROID) for k in tags)
    iphone = "iphone" in (model or "").lower()
    return {
        "make": make,
        "model": model,
        "software": software,
        "phone": True if android or iphone else None,
    }


def lens(tags, width, height):
    """The focal length and 35 mm equivalent the tags give, and the focal
    that track starts from on its 36 mm wide sensor."""
    focal = equivalent = None
    found = {}
    for key, value in tags.items():
        number = NUMBER.search(str(value))
        if "focal" not in key or number is None:
            continue
        found[key] = value
        if "35" in key:
            equivalent = float(number.group())
        else:
            focal = float(number.group())
    start = None
    if equivalent:
        start = round(plates.focal_from_35mm(equivalent, width, height), 2)
    return {
        "focal_length_mm": focal,
        "focal_35mm_mm": equivalent,
        "start_focal_mm": start,
        "sensor_width_mm": plates.SENSOR_WIDTH,
        "tags": found,
    }


def _rotation(stream):
    for side in stream.get("side_data_list", []):
        if "rotation" in side:
            return int(side["rotation"])
    return 0


def colour(stream):
    return {
        "space": stream.get("color_space"),
        "transfer": stream.get("color_transfer"),
        "primaries": stream.get("color_primaries"),
        "range": stream.get("color_range"),
    }


def _exr_filter(c):
    space = c["space"] if c["space"] not in (None, "unknown", "gbr") else "bt709"
    transfer = c["transfer"] if c["transfer"] not in (None, "unknown") else "bt709"
    primaries = c["primaries"] if c["primaries"] not in (None, "unknown") else "bt709"
    rng = {"pc": "full", "tv": "limited"}.get(c["range"], "limited")
    out = primaries if primaries in LINEAR_SPACES else "bt709"
    return (
        f"zscale=min={space}:tin={transfer}:pin={primaries}:rin={rng}"
        f":t=linear:p={out}:npl=100,format=gbrpf32le"
    )


def output(depth, c):
    """(image format, Blender colour space, filters, encoder arguments) of
    the frames. 8-bit frames keep the footage's encoded values and are sRGB,
    the space Blender gives the same footage when it opens the movie. Their
    chroma is interpolated to every pixel and rounded accurately, as
    Blender's movie reader does: ffmpeg's default repeats chroma across
    neighbouring pixels, which moves the tracker's features. Deeper
    frames are linear, in Rec.2020 or DCI-P3 primaries when the footage has
    them and converted to Rec.709 primaries otherwise."""
    if depth > 8:
        space = LINEAR_SPACES.get(c["primaries"], "Linear Rec.709")
        return (
            "exr",
            space,
            [_exr_filter(c)],
            ["-c:v", "exr", "-compression", "zip16", "-format", "half"],
        )
    return "png", "sRGB", [RGB_SCALE], []


def warnings(dev, rate, info, out, made):
    found = []
    if dev["phone"]:
        name = " ".join(x for x in (dev["make"], dev["model"], dev["software"]) if x)
        found.append(
            f"the footage is from a phone ({name or 'no model named'}) and nothing in it "
            "rules out digital stabilisation, which crops and warps each frame: the solved "
            "focal and distortion may not be the lens's. Film with stabilisation off"
        )
    if rate["variable"]:
        found.append(
            f"the frame rate varied: {rate['varied_frames']} of {len(info['packets'])} frames "
            f"last from {rate['shortest_frame_s']} s to {rate['longest_frame_s']} s; "
            f"the plate holds a constant {float(out):.4g} fps, with {made['duplicated']} "
            f"frames duplicated and {made['dropped']} dropped to keep time"
        )
    sar = info["stream"].get("sample_aspect_ratio", "1:1")
    if sar not in ("1:1", "0:1", "N/A"):
        found.append(f"the pixels are not square ({sar}): the plate keeps the stored pixels")
    return found


def _plate_files(out):
    """The plate.json in out and the frames it names, or an empty set when
    out holds no plate.json. Refuses a plate.json that is not a plate's."""
    old = out / plates.REPORT
    if not old.is_file():
        return set()
    try:
        pattern = reports.read(old)["plate"]["pattern"]
    except (ValueError, KeyError, TypeError):
        refuse(f"{old} is not a plate report; name an empty or new folder")
    frames = out.glob(pattern.replace("#" * DIGITS, "[0-9]" * DIGITS))
    return {old, *(f for f in frames if f.is_file())}


def _clear(out):
    """Make out an empty folder. An earlier plate in it is deleted, but only
    after every entry is checked: a folder that holds anything else is
    refused and left as it was."""
    if not out.exists():
        out.mkdir(parents=True)
        return
    if not out.is_dir():
        refuse(f"{out} is not a folder; name an empty or new folder")
    old = _plate_files(out)
    if any(p not in old for p in out.iterdir()):
        refuse(f"{out} holds files that are not a plate; name an empty or new folder")
    for path in old:
        path.unlink()


def convert(footage, out, stem, rate, fmt, filters, encoder):
    """Run ffmpeg and return the frames written, duplicated and dropped."""
    target = out / f"{stem}_%0{DIGITS}d.{fmt}"
    cmd = [
        _tool("ffmpeg"),
        "-hide_banner",
        "-v",
        "verbose",
        "-nostdin",
        "-i",
        str(footage),
        "-map",
        "0:v:0",
        "-fps_mode",
        "passthrough",
        "-vf",
        ",".join([f"fps={rate}", *filters]),
        *encoder,
        "-start_number",
        "1",
        str(target),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode:
        sys.stderr.write(proc.stderr[-4000:])
        sys.exit(f"ingest: ffmpeg exited with {proc.returncode}")
    counts = FPS_LOG.findall(proc.stderr)
    _, written, dropped, duplicated = map(int, counts[-1]) if counts else (0, 0, 0, 0)
    frames = sorted(out.glob(f"{stem}_{'[0-9]' * DIGITS}.{fmt}"))
    return {
        "frames": len(frames),
        "fps_filter_frames": written,
        "duplicated": duplicated,
        "dropped": dropped,
        "first": frames[0].name if frames else None,
        "pattern": f"{stem}_{'#' * DIGITS}.{fmt}",
    }


def ingest(footage, out, rate=None):
    """Write the plate of footage into out and return its report."""
    info = probe(footage)
    stream = info["stream"]
    ticks = durations(info["packets"])
    if not ticks:
        refuse(f"{footage} has no video frames")
    rates, out_rate = frame_rate(stream, ticks, rate)
    rotation = _rotation(stream)
    width, height = stream["width"], stream["height"]
    if abs(rotation) % 180 == 90:
        width, height = height, width
    c = colour(stream)
    fmt, space, filters, encoder = output(info["depth"], c)
    tags = _tags(info)
    dev = device(tags)
    stem = footage.stem
    _clear(out)
    made = convert(footage, out, stem, out_rate, fmt, filters, encoder)
    report = {
        "source": {
            "path": str(footage),
            "container": info["format"].get("format_name"),
            "codec": stream.get("codec_name"),
            "profile": stream.get("profile"),
            "width": stream["width"],
            "height": stream["height"],
            "rotation": rotation,
            "pixel_format": stream.get("pix_fmt"),
            "bit_depth": info["depth"],
            "frames": len(info["packets"]),
            "duration_s": round(float(info["format"].get("duration", 0)), 4),
            "time_base": stream["time_base"],
            "frame_rate": rates,
        },
        "colour": c,
        "device": dev,
        "lens": lens(tags, width, height),
        "plate": {
            "pattern": made["pattern"],
            "first": made["first"],
            "frames": made["frames"],
            "rate": str(out_rate),
            "fps": round(float(out_rate), 4),
            "width": width,
            "height": height,
            "format": fmt,
            "colour_space": space,
            "duplicated": made["duplicated"],
            "dropped": made["dropped"],
        },
        "tags": tags,
    }
    report["warnings"] = warnings(dev, rates, info, out_rate, made)
    reports.write(out / plates.REPORT, report)
    return report


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="ingest",
        description="Turn footage into a plate: a constant-rate numbered image "
        "sequence, rotated upright, and plate.json, the report of what the "
        "footage says about its rate, colour, device and lens.",
    )
    parser.add_argument("footage", type=Path, help="a video file ffmpeg reads")
    parser.add_argument(
        "--out", type=Path, help="plate folder (default: FOOTAGE-plate next to the footage)"
    )
    parser.add_argument(
        "--rate",
        type=Fraction,
        help="output frame rate, such as 30 or 30000/1001 (default: the source's own)",
    )
    args = parser.parse_args(argv)
    footage = args.footage.resolve()
    if not footage.is_file():
        parser.error(f"no file at {footage}")
    out = (args.out or footage.with_name(footage.stem + "-plate")).resolve()
    return footage, out, args.rate


def summary(report, out):
    s, p = report["source"], report["plate"]
    rate = s["frame_rate"]
    lens = report["lens"]
    lines = [
        f"source: {s['frames']} frames at {rate['nominal_fps']} fps, "
        + (f"{rate['varied_frames']} varied" if rate["variable"] else "constant rate"),
        f"plate: {p['frames']} {p['format']} frames at {p['fps']} fps, "
        f"{p['width']}x{p['height']}, {p['colour_space']}",
        "device: "
        + (
            " ".join(x for x in (report["device"]["make"], report["device"]["model"]) if x)
            or "unnamed"
        ),
        "focal: "
        + (
            f"{lens['focal_35mm_mm']} mm 35 mm equivalent, start {lens['start_focal_mm']} mm"
            if lens["start_focal_mm"]
            else "the footage names no 35 mm equivalent"
        ),
    ]
    lines += [f"  - warning: {w}" for w in report["warnings"]]
    lines.append(f"plate: {out / plates.REPORT}")
    return "\n".join(lines)


def main(argv=None):
    footage, out, rate = arguments(argv)
    print(summary(ingest(footage, out, rate), out))
