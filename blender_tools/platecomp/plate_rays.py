"""The footage on the set's stand-ins for rays that bounce off or pass through
the CG. A glossy or refracted ray that lands on the surface, a wall proxy or a
holdout sees the plate where the camera saw that point, so water refracts the
real table and chrome reflects it. Camera, diffuse and shadow rays still see
the stand-in, so the caught shadows and the light the light step fitted stay
as they were.

A glossy or transmission ray that misses every stand-in, as through water
falling off the table's edge or off a puddle's top, meets the world. Inside
the frame it sees the plate the camera saw in its direction, as from a
backdrop at infinity. Outside the frame a mirror-smooth ray, as off water,
sees the plate's edge row past the sides and bottom, stretched like a blurred
room, and a room fading in above the top: a dim wall with a bank of windows
ahead of the camera. A frame cuts off the walls and windows over a table, and
water on a table mirrors them. A uniform sky there, light or dark, lays an
even veil over the water and turns it to a grey sticker; the panes and
mullions of a window, cut by the puddle's edge, are what tell water from a
stain. The room is fixed in the world, so its reflection holds still as the
camera moves, and its edges are soft, as a camera focused on the table sees a
far window. A rough ray outside the frame, as off a stand-in, sees the light
step's world: the light step fitted the stand-ins' shading under it, and a
room there would deepen the caught shadows past the real ones.

The render is undistorted and the comp gives it the clip's lens, so a point
the render shows at a pixel sits in the plate where the lens's undistort map
says. Both read the plate through that map."""

import math
from pathlib import Path

import bpy
from mathutils import Vector

from ..core.lens import Canvas, undistort_map
from ..core.lens_maps import RAW, clip_lens, write_map
from ..core.scene import HOLDOUT, PROXY, SURFACE, tagged

STAND_INS = (SURFACE, PROXY, HOLDOUT)
SWITCH = "Plate Rays"
# The window height (1 is the frame's top) where the room fully replaces the
# plate's edge row.
ROOM_SPAN = 1.6
# The room's radiance against the plate's paper white, in a warm white.
WALL = 0.3
WINDOW = 2.5
TINT = (1.0, 1.0, 0.97)
# The window bank in degrees: azimuth from the camera's heading, positive to
# its left, and elevation over the horizon. Its left edge sits a little left
# of the heading, so water near the frame's middle, which mirrors the room
# straight ahead, catches the edge of the bank as the camera pans.
BANK = (-36.0, 6.0)
SILL, LINTEL, TRANSOM = 2.0, 22.5, 12.0
PANE = 5.0
MULLION = 0.6
# How wide in degrees an edge of the bank blurs.
BLUR = 0.4


def _lens_map(clip):
    """The undistort map of clip's lens at the render's size, written next
    to the .blend so a render host gets it with the file's other inputs."""
    lens = clip_lens(clip)
    relative = f"//{Path(bpy.data.filepath).stem or 'clip'}-lens/plate-rays.exr"
    path = Path(bpy.path.abspath(relative))
    path.parent.mkdir(parents=True, exist_ok=True)
    write_map(path, undistort_map(lens, Canvas((0, 0), lens.size)))
    image = bpy.data.images.load(str(path), check_existing=True)
    image.reload()
    image.filepath = relative
    image.colorspace_settings.name = RAW
    return image


def _plate_lookup(nodes, links, clip, lens_map):
    """The plate's colour where the camera saw the shaded point."""
    coords = nodes.new("ShaderNodeTexCoord")
    where = nodes.new("ShaderNodeTexImage")
    where.image = lens_map
    where.extension = "EXTEND"
    texture = _plate_texture(nodes, clip)
    links.new(coords.outputs["Window"], where.inputs["Vector"])
    links.new(where.outputs["Color"], texture.inputs["Vector"])
    return texture.outputs["Color"]


def plate_colour(tree, clip):
    """The plate's colour where the camera saw the point a node in tree
    shades."""
    return _plate_lookup(tree.nodes, tree.links, clip, _lens_map(clip))


def _smooth(nodes, links, value, low, high):
    """0 at low rising smoothly to 1 at high; high may be below low."""
    ramp = nodes.new("ShaderNodeMapRange")
    ramp.interpolation_type = "SMOOTHSTEP"
    ramp.inputs["From Min"].default_value = low
    ramp.inputs["From Max"].default_value = high
    links.new(value, ramp.inputs["Value"])
    return ramp.outputs["Result"]


def _span(nodes, links, value, low, high):
    """1 for value inside low..high, with edges BLUR wide."""
    rise = _smooth(nodes, links, value, low - BLUR / 2, low + BLUR / 2)
    fall = _smooth(nodes, links, value, high + BLUR / 2, high - BLUR / 2)
    return _math(nodes, links, "MULTIPLY", rise, fall)


def _off_bar(nodes, links, distance):
    """0 on a bar MULLION wide, given the distance from its centre line."""
    return _smooth(nodes, links, distance, (MULLION - BLUR) / 2, (MULLION + BLUR) / 2)


def _bars(nodes, links, value, start, spacing):
    """0 on a bar centred every spacing from start, else 1."""
    phase = _math(nodes, links, "DIVIDE", _math(nodes, links, "SUBTRACT", value, start), spacing)
    into = _math(nodes, links, "MULTIPLY", _math(nodes, links, "FRACT", phase, 0.0), spacing)
    centred = _math(
        nodes, links, "ABSOLUTE", _math(nodes, links, "SUBTRACT", into, spacing / 2), 0.0
    )
    return _off_bar(nodes, links, _math(nodes, links, "SUBTRACT", spacing / 2, centred))


def _room(nodes, links, heading):
    """The room's colour in the direction a world ray leaves along, for a
    camera heading that many degrees from the world's x axis."""
    direction = nodes.new("ShaderNodeVectorMath")
    direction.operation = "NORMALIZE"
    links.new(nodes.new("ShaderNodeTexCoord").outputs["Generated"], direction.inputs[0])
    xyz = nodes.new("ShaderNodeSeparateXYZ")
    links.new(direction.outputs["Vector"], xyz.inputs[0])
    elevation = _math(
        nodes, links, "DEGREES", _math(nodes, links, "ARCSINE", xyz.outputs["Z"], 0.0), 0.0
    )
    bearing = _math(nodes, links, "ARCTAN2", xyz.outputs["Y"], xyz.outputs["X"])
    turned = _math(nodes, links, "SUBTRACT", _math(nodes, links, "DEGREES", bearing, 0.0), heading)
    azimuth = _math(nodes, links, "WRAP", turned, 180.0, -180.0)
    from_transom = _math(
        nodes, links, "ABSOLUTE", _math(nodes, links, "SUBTRACT", elevation, TRANSOM), 0.0
    )
    glass = _math(
        nodes,
        links,
        "MULTIPLY",
        _math(
            nodes,
            links,
            "MULTIPLY",
            _span(nodes, links, azimuth, *BANK),
            _span(nodes, links, elevation, SILL, LINTEL),
        ),
        _math(
            nodes,
            links,
            "MULTIPLY",
            _bars(nodes, links, azimuth, BANK[0], PANE),
            _off_bar(nodes, links, from_transom),
        ),
    )
    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = (*(WALL * t for t in TINT), 1.0)
    mix.inputs["B"].default_value = (*(WINDOW * t for t in TINT), 1.0)
    links.new(glass, mix.inputs["Factor"])
    return mix.outputs["Result"]


def _under_room(nodes, links, plate, room):
    """plate, fading to room for directions above the frame's top."""
    coords = nodes.new("ShaderNodeTexCoord")
    height = nodes.new("ShaderNodeSeparateXYZ")
    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    links.new(coords.outputs["Window"], height.inputs[0])
    links.new(_smooth(nodes, links, height.outputs["Y"], 1.0, ROOM_SPAN), mix.inputs["Factor"])
    links.new(plate, mix.inputs["A"])
    links.new(room, mix.inputs["B"])
    return mix.outputs["Result"]


def _heading(scene):
    """The camera's heading on the scene's first frame, in degrees from the
    world's x axis, or 0 with no camera. The current frame is kept."""
    if scene.camera is None:
        return 0.0
    current = scene.frame_current
    scene.frame_set(scene.frame_start)
    forward = scene.camera.matrix_world.to_3x3() @ Vector((0, 0, -1))
    scene.frame_set(current)
    return math.degrees(math.atan2(forward.y, forward.x))


def _plate_image(clip):
    image = bpy.data.images.load(bpy.path.abspath(clip.filepath), check_existing=True)
    # The clip's own path, relative to the file, so a render host finds it.
    image.filepath = clip.filepath
    image.source = clip.source
    image.colorspace_settings.name = clip.colorspace_settings.name
    return image


def _plate_texture(nodes, clip):
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = _plate_image(clip)
    texture.extension = "EXTEND"
    user = texture.image_user
    user.frame_start = clip.frame_start
    user.frame_offset = clip.frame_offset
    user.frame_duration = clip.frame_duration
    user.use_auto_refresh = True
    return texture


def _math(nodes, links, operation, *values):
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    for socket, value in zip(node.inputs, values, strict=False):
        if isinstance(value, float):
            socket.default_value = value
        else:
            links.new(value, socket)
    return node.outputs[0]


def _bounced(nodes, links):
    """1 for a glossy or a transmission ray, else 0."""
    path = nodes.new("ShaderNodeLightPath")
    return _math(
        nodes, links, "MAXIMUM", path.outputs["Is Glossy Ray"], path.outputs["Is Transmission Ray"]
    )


def _bounced_into_world(nodes, links):
    """1 for a glossy or a transmission ray that leaves inside the frame, or
    that is mirror-smooth, else 0."""
    window = nodes.new("ShaderNodeSeparateXYZ")
    links.new(nodes.new("ShaderNodeTexCoord").outputs["Window"], window.inputs[0])
    off = [
        _math(nodes, links, "ABSOLUTE", _math(nodes, links, "SUBTRACT", axis, 0.5), 0.0)
        for axis in (window.outputs["X"], window.outputs["Y"])
    ]
    inside = _math(nodes, links, "LESS_THAN", _math(nodes, links, "MAXIMUM", *off), 0.5)
    singular = nodes.new("ShaderNodeLightPath").outputs["Is Singular Ray"]
    seen = _math(nodes, links, "MAXIMUM", inside, singular)
    return _math(nodes, links, "MULTIPLY", seen, _bounced(nodes, links))


def _show_plate(tree, output, emitter, clip, lens_map, heading=None):
    """Switch the shader into tree's active output to emitter, showing the
    plate, for a glossy or transmission ray. Given the camera's heading, tree
    is the world's: the plate fades to the room above the frame, and the
    switch takes only the rays _bounced_into_world names."""
    nodes, links = tree.nodes, tree.links
    out = next(n for n in nodes if n.type == output and n.is_active_output)
    if not out.inputs["Surface"].links:
        return
    shader = out.inputs["Surface"].links[0].from_socket
    if shader.node.name == SWITCH:
        return
    # The plate is the colour the camera recorded, so it is emitted as is.
    emission = nodes.new(emitter)
    switch = nodes.new("ShaderNodeMixShader")
    switch.name = SWITCH
    plate = _plate_lookup(nodes, links, clip, lens_map)
    factor = _bounced(nodes, links)
    if heading is not None:
        plate = _under_room(nodes, links, plate, _room(nodes, links, heading))
        factor = _bounced_into_world(nodes, links)
    links.new(plate, emission.inputs["Color"])
    links.new(factor, switch.inputs[0])
    links.new(shader, switch.inputs[1])
    links.new(emission.outputs[0], switch.inputs[2])
    links.new(switch.outputs[0], out.inputs["Surface"])


def plate_rays(scene, clip):
    """Make each stand-in's material, and the world, show clip's plate to
    glossy and transmission rays. A tree that shows it already keeps its
    nodes."""
    lens_map = _lens_map(clip)
    if scene.world is not None:
        scene.world.use_nodes = True
        tree = scene.world.node_tree
        heading = _heading(scene)
        _show_plate(tree, "OUTPUT_WORLD", "ShaderNodeBackground", clip, lens_map, heading)
    materials = {
        slot.material
        for role in STAND_INS
        for obj in tagged(role)
        for slot in obj.material_slots
        if slot.material
    }
    for mat in materials:
        mat.use_nodes = True
        _show_plate(mat.node_tree, "OUTPUT_MATERIAL", "ShaderNodeEmission", clip, lens_map)
