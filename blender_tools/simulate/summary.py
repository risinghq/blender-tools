"""Short lines that state a drop's, a smoke, sand, liquid or cloth bake's result. Plain
Python, no bpy."""

from ..core.lines import number, unit


def _dropped(drop):
    source = drop.get("source")
    if not source or source["kind"] == "cubes":
        return f"cubes of {number(drop['size'])} {unit(drop)}"
    kinds = len(source["prototypes"])
    mixed = f", {kinds} kinds" if kinds > 1 else ""
    return f"copies of {source['kind']} {source['name']}{mixed}"


def drop_lines(drop):
    last = drop["frames"][1]
    glue = drop.get("glue")
    if glue:
        lines = [
            f"{drop['count']} {_dropped(drop)}, each in {drop['pieces']} glued pieces, "
            f"seed {drop['seed']}",
            f"{glue['broken']} of {glue['joints']} glue joints broken by frame {last}",
            f"{drop['resting']} of {len(drop['cubes'])} pieces at rest on frame {last}",
        ]
    else:
        lines = [
            f"{drop['count']} {_dropped(drop)}, seed {drop['seed']}",
            f"{drop['resting']} of {drop['count']} at rest on frame {last}",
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


def sand_lines(sand):
    u = unit(sand)
    source = sand["source"]
    poured = "a clicked pour" if source["clicked"] else source["name"]
    last = sand["frames"][1]
    lines = [
        f"{sand['grains']} grains from {poured}, cells of {number(sand['voxel'])} {u}, "
        f"{sand['substeps']} steps a frame, baked in {sand['bake_seconds']:.0f} s",
        f"{sand['resting']} of {sand['grains']} at rest on frame {last}, "
        f"top of the pile {number(sand['top'])} {u}",
    ]
    if sand["warning"]:
        lines.append(f"Warning: {sand['warning']}")
    return lines


def liquid_lines(liquid):
    u = unit(liquid)
    source = liquid["source"]
    domain = liquid["domain"]
    poured = "a clicked pour" if source["clicked"] else source["name"]
    size = " x ".join(number(v) for v in domain["size"])
    lines = [
        f"Liquid from {poured}, cells of {number(domain['voxel'])} {u}",
        f"Domain {size} {u}, {domain['resolution']} voxels across, "
        f"baked in {liquid['bake_seconds']:.0f} s",
    ]
    surface = liquid["liquid"]
    if surface:
        spread = " x ".join(number(v) for v in surface["spread"])
        lines.append(
            f"On frame {surface['frame']} it spreads {spread} {u}, "
            f"its top at {number(surface['top'])} {u}"
        )
    puddle = liquid.get("puddle")
    if puddle:
        runs = ", and runs over the set's edge" if puddle["spills"] else ""
        lines.append(
            f"From frame {puddle['frame']} it lies in a puddle "
            f"{number(2 * puddle['radius'])} {u} across{runs}"
        )
    if liquid["warning"]:
        lines.append(f"Warning: {liquid['warning']}")
    return lines


def drape_lines(drape):
    u = unit(drape)
    source = drape["source"]
    cloth = drape["cloth"]
    rest = drape["rest"]
    over = "a clicked point" if source["clicked"] else source["name"]
    spread = " x ".join(number(v) for v in rest["spread"])
    lines = [
        f"Cloth of {number(cloth['size'])} {u} over {over}, cells of "
        f"{number(cloth['cell'])} {u}, {cloth['vertices']} vertices",
        f"{len(drape['colliders'])} colliders besides the surface, "
        f"baked in {drape['bake_seconds']:.0f} s",
        f"On frame {rest['frame']} it spreads {spread} {u}, its top at {number(rest['top'])} {u}",
    ]
    if drape["warning"]:
        lines.append(f"Warning: {drape['warning']}")
    return lines
