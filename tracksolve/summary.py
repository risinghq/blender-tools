"""Short lines that state a step's result, for the panel and the shell.
Plain Python, no bpy."""

from .verdict import frame_ranges


def _unit(report):
    return "m" if report["units"] == "metres" else "solve units"


def _n(value):
    return f"{value:.4g}"


def plane_line(index, plane, picked=False):
    mark = "*" if picked else " "
    return (
        f"{mark}{index + 1}. {plane['facing']}: {plane['points']} points, "
        f"RMS {_n(plane['rms'])}, area {_n(plane['area'])}, tilt {plane['tilt_deg']:.0f} deg"
    )


def found_lines(found):
    pick = found["pick"]
    return [
        f"{found['found']} of {found['solved']} solved tracks lie on plane {pick + 1} "
        f"of {len(found['planes'])}",
        *(plane_line(i, p, i == pick) for i, p in enumerate(found["planes"])),
        "Its tracks are selected: check them, then Set Surface",
    ]


def densify_lines(densify):
    return (
        f"Densify: {densify['added']} of {densify['detected']} new features lie on the surface, "
        f"{densify['points_before']} to {densify['points_after']} points, "
        f"RMS {_n(densify['rms_before'])} to {_n(densify['rms_after'])} solve units"
    )


def surface_lines(surface):
    unit = _unit(surface)
    h = surface["camera_height"]
    r = surface["residual"]
    return [
        f"Points: {surface['points']['used']} used, {surface['points']['rejected']} rejected",
        f"Residual: RMS {_n(r['rms'])}, worst {_n(r['worst'])} {unit}",
        f"Camera height: first {_n(h['first'])}, last {_n(h['last'])} {unit}",
        f"Lowest {_n(h['min'])} (frame {h['min_frame']}), "
        f"highest {_n(h['max'])} (frame {h['max_frame']}) {unit}",
        *(f"Warning: {w}" for w in surface["floor_check"]["warnings"]),
    ]


def scale_lines(scale):
    length = _n(scale["length_m"])
    known = scale.get("known_rectangle")
    if scale["tracks"]:
        metric = f"{scale['tracks'][0]} to {scale['tracks'][1]} is {length} m"
    elif known:
        width, height = known["size_m"]
        frames = ", ".join(known["clicks"])
        metric = f"the rectangle clicked on frame {frames} is {_n(width)} x {_n(height)} m"
    else:
        metric = f"the 2 points clicked on frame {scale['frame']} are {length} m apart"
    lines = [
        f"Metric: {metric}",
        f"1 solve unit = {_n(scale['factor'])} m",
    ]
    check = scale.get("sheet_check")
    if check:
        lines.append(
            f"Sheet sides: long {_n(check['long_m'])} m ({check['long_error']:+.1%}), "
            f"short {_n(check['short_m'])} m ({check['short_error']:+.1%})"
        )
    if known:
        lines.append(
            f"Rectangle fit: {known['reprojection_px']:.2g} px RMS, the plane turned "
            f"{known['tilt_change_deg']:.2g} deg"
        )
        for frame, row in known["frames"].items():
            sides = ", ".join(f"{e:+.1%}" for e in row["side_errors"])
            lines.append(
                f"Frame {frame}: sides {sides}, corners within "
                f"{row['worst_angle_error_deg']:.2g} deg of square"
            )
    return lines


def lens_lines(report):
    lens = report["lens"]
    over = report["overscan"]
    width, height = lens["size"]
    canvas_width, canvas_height = over["size"]
    terms = ", ".join(f"{k} {_n(v)}" for k, v in lens["coefficients"].items())
    trip = report["round_trip_px"]
    return [
        f"Lens: {lens['model'].lower()}, {terms}",
        f"Focal: {_n(lens['focal_px'])} px, {_n(lens['focal_mm'])} mm "
        f"on {_n(lens['sensor_width_mm'])} mm",
        f"Overscan: {width}x{height} to {canvas_width}x{canvas_height}, "
        f"{over['pad_px'][0]} and {over['pad_px'][1]} px each side",
        f"Round trip: {trip['rms']:.2g} px RMS, worst {trip['worst']:.2g} px",
    ]


def export_lines(report):
    camera = report["camera"]
    width, height = camera["resolution"]
    first, last = report["frames"]
    return [
        f"Camera: {_n(camera['focal_mm'])} mm on {_n(camera['sensor_width_mm'])} mm, "
        f"{width}x{height}, frames {first} to {last} at {_n(report['fps'])} fps",
        f"Objects: {', '.join(report['objects']) or 'none'}",
    ]


def planar_lines(name, summary):
    """Lines for the summary planar.planar_track stores of the plane track
    name."""
    frames = summary["frames"]
    kept = "Blender's plane solver" if summary["solver"] == "blender" else "the fit"
    counted = f"{frames['tracked']} of {frames['total']} frames"
    if frames.get("solved"):
        counted = (
            f"{frames['tracked']} tracked and {frames['solved']} solved of {frames['total']} frames"
        )
    lines = [
        f"{name}: {summary['verdict']}, {counted}",
        f"Fit error: worst {_n(summary['fit_error_px'])} px; corner drift: worst "
        + (f"{_n(summary['drift_px'])} px" if summary["drift_px"] is not None else "unmeasured"),
        f"Blender's solver drifts {_n(summary['blender_drift_px'])} px from the fit, {kept} kept",
        f"Features on the plane: at least {summary['features_min']} a frame",
    ]
    if frames["failed"]:
        lines.append(f"Failed: {len(frames['failed'])} frames, {frame_ranges(frames['failed'])}")
    plane = summary["plane_3d"]
    if plane and plane["placed"]:
        unit = _unit(plane)
        normal = ", ".join(f"{v:.3f}" for v in plane["normal"])
        width, height = plane["size"]
        lines.append(f"3D plane: {_n(width)} x {_n(height)} {unit}, normal ({normal})")
        if plane["corner_rms"] is not None:
            lines.append(
                f"3D plane to the 2D track: {_n(plane['corner_rms'])} px RMS, "
                f"{_n(plane['corner_rms_before'])} px before refining"
            )
    elif plane:
        lines.append(f"No 3D plane: {plane['reason']}")
    return lines


def proxy_lines(proxies):
    floor = proxies["floor"]
    if not proxies["kept"]:
        return [f"Floor: the rectangle around the surface, area {_n(floor['area'])}"]
    unit = _unit(proxies)
    lines = [
        f"Floor: the surface's outline grown by {_n(proxies['margin'])} {unit}, "
        f"area {_n(floor['area'])} {unit}^2"
    ]
    for o in proxies.get("outlined", []):
        lines.append(
            f"Outlined wall on frame {o['frame']}: {len(o['tracks'])} points on it "
            f"({o['existing']} solved, {o['added']} of {o['detected']} new features), "
            f"RMS {_n(o['rms'])} solve units"
        )
    for p in proxies["planes"]:
        width, height = p["size"]
        origin = f"plane {p['plane']}" if p["plane"] else f"{p['points']} named tracks"
        lines.append(f"Wall from {origin} ({p['facing']}): {_n(width)} x {_n(height)} {unit}")
    room = proxies["room_floor"]
    if room:
        shown = "clicked" if room["from"] == "clicks" else "typed"
        lines.append(f"Room floor: {_n(room['depth'])} {unit} below the surface ({shown})")
    return lines


def holdout_lines(holdout):
    unit = _unit(holdout)
    x, y, _ = holdout["centre"]
    if holdout["shape"] == "cylinder":
        size = f"radius {_n(holdout['radius'])}"
    else:
        width, depth, _ = holdout["dimensions"]
        size = f"{_n(width)} x {_n(depth)}"
    return [
        f"{holdout['name']}: {holdout['kind']} {size}, {_n(holdout['height'])} {unit} tall "
        f"({holdout['height_from']}), at {_n(x)}, {_n(y)}"
    ]


def _dropped(drop):
    source = drop.get("source")
    if not source or source["kind"] == "cubes":
        return f"cubes of {_n(drop['size'])} {_unit(drop)}"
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
    unit = _unit(smoke)
    domain = smoke["domain"]
    size = " x ".join(_n(v) for v in domain["size"])
    lines = [
        f"{smoke['kind'].capitalize()} from {smoke['emitter']['name']}",
        f"Domain {size} {unit}, {domain['resolution']} voxels across, "
        f"baked in {smoke['bake_seconds']:.0f} s",
    ]
    if smoke["plume"]:
        top = _n(smoke["plume"]["top"])
        lines.append(f"Top of the plume on frame {smoke['frames'][1]}: {top} {unit}")
    if smoke["warning"]:
        lines.append(f"Warning: {smoke['warning']}")
    return lines


def _rgb(values):
    return ", ".join(f"{v:.4f}" for v in values)


def _light_where(light, unit):
    if light["kind"] == "sun":
        return f"elevation {light['elevation_deg']:.1f} deg, azimuth {light['azimuth_deg']:.1f} deg"
    x, y, z = light["position"]
    return f"at {_n(x)}, {_n(y)}, {_n(z)} {unit}, {_n(light['distance'])} {unit} away"


def light_lines(light):
    """The fitted light, each pair's residual, the reference and the
    environment."""
    unit = _unit(light)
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
                f"{key['azimuth_deg']:.1f} deg, strength {_n(key['strength'])} "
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
        lines.append(f"{light['kind'].capitalize()} light ({how}): {_light_where(light, unit)}")
        size = light["size"]
        if light["kind"] == "sun":
            soft = f"{size['angle_deg']:.2f} deg across"
        else:
            soft = f"{_n(size['diameter'])} {unit} across"
        lines.append(
            f"Size {soft} ({size['from']}), strength {_n(light['strength'])} "
            f"{light['strength_unit']}, colour {_rgb(light['colour'])}"
        )
        for i, pair in enumerate(light["pairs"], 1):
            lines.append(
                f"Pair {i} on frame {pair['frame']} ({pair['on']}): off by "
                f"{pair['residual_deg']:.2f} deg, {_n(pair['residual'])} {unit}, "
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
