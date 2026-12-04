"""Short lines that state the surface, densify, scale, proxy, holdout and
matte results. Plain Python, no bpy."""

from ..core.lines import frame_ranges, number, unit


def plane_line(index, plane, picked=False):
    mark = "*" if picked else " "
    return (
        f"{mark}{index + 1}. {plane['facing']}: {plane['points']} points, "
        f"RMS {number(plane['rms'])}, area {number(plane['area'])}, "
        f"tilt {plane['tilt_deg']:.0f} deg"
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
        f"RMS {number(densify['rms_before'])} to {number(densify['rms_after'])} solve units"
    )


def surface_lines(surface):
    u = unit(surface)
    h = surface["camera_height"]
    r = surface["residual"]
    lines = [
        f"Points: {surface['points']['used']} used, {surface['points']['rejected']} rejected",
        f"Residual: RMS {number(r['rms'])}, worst {number(r['worst'])} {u}",
        f"Camera height: first {number(h['first'])}, last {number(h['last'])} {u}",
        f"Lowest {number(h['min'])} (frame {h['min_frame']}), "
        f"highest {number(h['max'])} (frame {h['max_frame']}) {u}",
        *(f"Warning: {w}" for w in surface["floor_check"]["warnings"]),
    ]
    if surface.get("lowered"):
        lines.append(f"Lowered {number(surface['lowered'])} {u} below the tracks")
    if surface.get("outlined"):
        lines.append(
            f"Outline: {len(surface['outlined']['pixels'])} corners clicked on frame "
            f"{surface['outlined']['frame']}"
        )
    return lines


def scale_lines(scale):
    length = number(scale["length_m"])
    known = scale.get("known_rectangle")
    if scale["tracks"]:
        metric = f"{scale['tracks'][0]} to {scale['tracks'][1]} is {length} m"
    elif known:
        width, height = known["size_m"]
        frames = ", ".join(known["clicks"])
        metric = f"the rectangle clicked on frame {frames} is {number(width)} x {number(height)} m"
    else:
        metric = f"the 2 points clicked on frame {scale['frame']} are {length} m apart"
    lines = [
        f"Metric: {metric}",
        f"1 solve unit = {number(scale['factor'])} m",
    ]
    check = scale.get("sheet_check")
    if check:
        lines.append(
            f"Sheet sides: long {number(check['long_m'])} m ({check['long_error']:+.1%}), "
            f"short {number(check['short_m'])} m ({check['short_error']:+.1%})"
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


def proxy_lines(proxies):
    floor = proxies["floor"]
    if not proxies["kept"]:
        return [f"Floor: the rectangle around the surface, area {number(floor['area'])}"]
    u = unit(proxies)
    lines = [
        f"Floor: the surface's outline grown by {number(proxies['margin'])} {u}, "
        f"area {number(floor['area'])} {u}^2"
    ]
    for o in proxies.get("outlined", []):
        lines.append(
            f"Outlined wall on frame {o['frame']}: {len(o['tracks'])} points on it "
            f"({o['existing']} solved, {o['added']} of {o['detected']} new features), "
            f"RMS {number(o['rms'])} solve units"
        )
    for p in proxies["planes"]:
        width, height = p["size"]
        origin = f"plane {p['plane']}" if p["plane"] else f"{p['points']} named tracks"
        lines.append(f"Wall from {origin} ({p['facing']}): {number(width)} x {number(height)} {u}")
    room = proxies["room_floor"]
    if room:
        shown = "clicked" if room["from"] == "clicks" else "typed"
        lines.append(f"Room floor: {number(room['depth'])} {u} below the surface ({shown})")
    return lines


def holdout_lines(holdout):
    u = unit(holdout)
    x, y, _ = holdout["centre"]
    if holdout["shape"] == "cylinder":
        size = f"radius {number(holdout['radius'])}"
    else:
        width, depth, _ = holdout["dimensions"]
        size = f"{number(width)} x {number(depth)}"
    matted = ", matted" if holdout["matted"] else ""
    on = f" on {holdout['on']}" if holdout.get("on") else ""
    return [
        f"{holdout['name']}: {holdout['kind']} {size}, {number(holdout['height'])} {u} tall "
        f"({holdout['height_from']}), at {number(x)}, {number(y)}{on}{matted}"
    ]


def matte_lines(matte):
    first, last = matte["frames"]
    lines = [
        f"{matte['name']}: matte on frames {first} to {last}, from frame {matte['seed']}, "
        f"where it covers {number(matte['coverage'] * 100)}% of the frame"
    ]
    if matte["lost"]:
        lines.append(f"Warning: no object found on frames {frame_ranges(matte['lost'])}")
    return lines
