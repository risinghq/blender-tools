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
room, and a lit ceiling fading in above the top. A frame cuts off the lamps
and windows over a table, so its top row is the dark far wall, and water that
mirrors that row loses the sheen that tells water from a stain. The light
step's world has no detail above the table, so water that mirrors it turns to
a flat grey sheet, and without the plate it turns to chrome. A rough ray
outside the frame, as off a stand-in, still sees that world: the light step
fitted the stand-ins' shading under it, and a ceiling there would deepen the
caught shadows past the real ones.

The render is undistorted and the comp gives it the clip's lens, so a point
the render shows at a pixel sits in the plate where the lens's undistort map
says. Both read the plate through that map."""

from pathlib import Path

import bpy

from ..core.lens import Canvas, undistort_map
from ..core.lens_maps import RAW, clip_lens, write_map
from ..core.scene import HOLDOUT, PROXY, SURFACE, tagged

STAND_INS = (SURFACE, PROXY, HOLDOUT)
SWITCH = "Plate Rays"
# The ceiling's radiance, about the plate's paper white, and the window height
# (1 is the frame's top) where it fully replaces the plate's edge row.
CEILING = (1.0, 1.0, 0.97, 1.0)
CEILING_SPAN = 1.6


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


def _under_ceiling(nodes, links, plate):
    """plate, fading to CEILING for directions above the frame's top."""
    coords = nodes.new("ShaderNodeTexCoord")
    height = nodes.new("ShaderNodeSeparateXYZ")
    fade = nodes.new("ShaderNodeMapRange")
    fade.interpolation_type = "SMOOTHSTEP"
    fade.inputs["From Min"].default_value = 1.0
    fade.inputs["From Max"].default_value = CEILING_SPAN
    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["B"].default_value = CEILING
    links.new(coords.outputs["Window"], height.inputs[0])
    links.new(height.outputs["Y"], fade.inputs["Value"])
    links.new(fade.outputs["Result"], mix.inputs["Factor"])
    links.new(plate, mix.inputs["A"])
    return mix.outputs["Result"]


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


def _math(nodes, links, operation, a, b):
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    for socket, value in zip(node.inputs, (a, b), strict=False):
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


def _show_plate(tree, output, emitter, clip, lens_map, ceiling=False):
    """Switch the shader into tree's active output to emitter, showing the
    plate, for a glossy or transmission ray. Given ceiling, tree is the
    world's: the plate fades to the ceiling above the frame, and the switch
    takes only the rays _bounced_into_world names."""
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
    if ceiling:
        plate = _under_ceiling(nodes, links, plate)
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
        _show_plate(tree, "OUTPUT_WORLD", "ShaderNodeBackground", clip, lens_map, ceiling=True)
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
