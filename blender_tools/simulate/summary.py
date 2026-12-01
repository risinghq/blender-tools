"""Short lines that state a drop's or a smoke bake's result. Plain Python,
no bpy."""

from ..core.lines import number, unit


def _dropped(drop):
    source = drop.get("source")
    if not source or source["kind"] == "cubes":
        return f"cubes of {number(drop['size'])} {unit(drop)}"
    kinds = len(source["prototypes"])
    mixed = f", {kinds} kinds" if kinds > 1 else ""
    return f"copies of {source['kind']} {source['name']}{mixed}"


def drop_lines(drop):
    lines = [
        f"{drop['count']} {_dropped(drop)}, seed {drop['seed']}",
        f"{drop['resting']} of {drop['count']} at rest on frame {drop['frames'][1]}",
    ]
    if drop["warning"]:
        lines.append(f"Warning: {drop['warning']}")
    return lines


def smoke_lines(smoke):
    u = unit(smoke)
    domain = smoke["domain"]
    size = " x ".join(number(v) for v in domain["size"])
    lines = [
        f"{smoke['kind'].capitalize()} from {smoke['emitter']['name']}",
        f"Domain {size} {u}, {domain['resolution']} voxels across, "
        f"baked in {smoke['bake_seconds']:.0f} s",
    ]
    if smoke["plume"]:
        top = number(smoke["plume"]["top"])
        lines.append(f"Top of the plume on frame {smoke['frames'][1]}: {top} {u}")
    if smoke["warning"]:
        lines.append(f"Warning: {smoke['warning']}")
    return lines
