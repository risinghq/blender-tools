"""Short lines that state the matched light. Plain Python, no bpy."""

from ..core.lines import number, unit


def _rgb(values):
    return ", ".join(f"{v:.4f}" for v in values)


def _light_where(light, u):
    if light["kind"] == "sun":
        return f"elevation {light['elevation_deg']:.1f} deg, azimuth {light['azimuth_deg']:.1f} deg"
    x, y, z = light["position"]
    return f"at {number(x)}, {number(y)}, {number(z)} {u}, {number(light['distance'])} {u} away"


def light_lines(light):
    """The fitted light, each pair's residual, the reference and the
    environment."""
    u = unit(light)
    lines = []
    soft = light.get("soft")
    if soft:
        lines.append(
            f"Soft light ({light['mode_from']}): seen environment times {_rgb(soft['seen'])}, "
            f"unseen times {_rgb(soft['fill'])}, set from the {soft['from']}"
        )
        key = soft.get("key")
        if key:
            lines.append(
                f"Soft key {key['angle_deg']:g} deg across, {soft['key_share']:.0%} of the light, "
                f"from elevation {key['elevation_deg']:.1f} deg, azimuth "
                f"{key['azimuth_deg']:.1f} deg, strength {number(key['strength'])} "
                f"{key['strength_unit']}, colour {_rgb(key['colour'])}"
            )
        else:
            lines.append("No key light: the environment lights the scene alone")
    if light["fitted"]:
        if light["chosen"]:
            how = "chosen"
        elif len(light["pairs"]) == 1:
            how = "one pair"
        else:
            how = f"pairs agree within {light['spread_deg']:.2f} deg"
        lines.append(f"{light['kind'].capitalize()} light ({how}): {_light_where(light, u)}")
        size = light["size"]
        if light["kind"] == "sun":
            soft = f"{size['angle_deg']:.2f} deg across"
        else:
            soft = f"{number(size['diameter'])} {u} across"
        lines.append(
            f"Size {soft} ({size['from']}), strength {number(light['strength'])} "
            f"{light['strength_unit']}, colour {_rgb(light['colour'])}"
        )
        for i, pair in enumerate(light["pairs"], 1):
            lines.append(
                f"Pair {i} on frame {pair['frame']} ({pair['on']}): off by "
                f"{pair['residual_deg']:.2f} deg, {number(pair['residual'])} {u}, "
                f"{pair['residual_px']:.1f} px"
            )
    reference = light.get("reference")
    if reference:
        lines += [
            f"Reference sampled {_rgb(reference['sampled'])} over "
            f"{len(reference['frames'])} frames ({reference['colour_space']})",
            f"Card rendered {_rgb(reference['rendered'])}, off by "
            + ", ".join(f"{v:+.2f}%" for v in reference["difference_pct"]),
        ]
        if any(reference["other"]):
            lines.append(f"The scene's own lights give the card {_rgb(reference['other'])}")
    environment = light.get("environment")
    if environment:
        lines.append(
            f"Environment from {len(environment['frames'])} frames, "
            f"{environment['seen_pct']:.0f}% seen: {environment['path']}"
        )
        lines.append(f"Environment preview: {environment['preview']}")
    return lines
