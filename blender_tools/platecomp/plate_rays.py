"""The footage on the set's stand-ins for rays that bounce off or pass through
the CG. A glossy or refracted ray that lands on the surface, a wall proxy or a
holdout sees the plate where the camera saw that point, so water refracts the
real table and chrome reflects it. Camera, diffuse and shadow rays still see
the stand-in, so the caught shadows and the light the light step fitted stay
as they were.

A ray that misses every stand-in, as through water running off the table's
edge, meets the backdrop: a plane far in front of the camera that shows the
plate where the camera saw it, to glossy and transmission rays only. Without
it such a ray sees the flat grey world, and the water turns to chrome.

The render is undistorted and the comp gives it the clip's lens, so a point
the render shows at a pixel sits in the plate where the lens's undistort map
says. Both read the plate through that map."""

from pathlib import Path

import bpy

from ..core.lens import Canvas, undistort_map
from ..core.lens_maps import RAW, clip_lens, write_map
from ..core.scene import HOLDOUT, PROXY, SURFACE, tag, tagged

STAND_INS = (SURFACE, PROXY, HOLDOUT)
SWITCH = "Plate Rays"
BACKDROP = "plate backdrop"
# Far enough that a bent ray lands on the plate near the pixel it left.
BACKDROP_DISTANCE = 50.0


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


def _bounced(nodes, links):
    """1 for a glossy or a transmission ray, else 0."""
    path = nodes.new("ShaderNodeLightPath")
    either = nodes.new("ShaderNodeMath")
    either.operation = "MAXIMUM"
    links.new(path.outputs["Is Glossy Ray"], either.inputs[0])
    links.new(path.outputs["Is Transmission Ray"], either.inputs[1])
    return either


def _show_plate(mat, clip, lens_map):
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    out = next(n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
    if not out.inputs["Surface"].links:
        return
    shader = out.inputs["Surface"].links[0].from_socket
    if shader.node.name == SWITCH:
        return
    # The plate is the colour the camera recorded, so it is emitted as is.
    emission = nodes.new("ShaderNodeEmission")
    switch = nodes.new("ShaderNodeMixShader")
    switch.name = SWITCH
    links.new(_plate_lookup(nodes, links, clip, lens_map), emission.inputs["Color"])
    links.new(_bounced(nodes, links).outputs[0], switch.inputs[0])
    links.new(shader, switch.inputs[1])
    links.new(emission.outputs[0], switch.inputs[2])
    links.new(switch.outputs[0], out.inputs["Surface"])


def _backdrop_material(clip, lens_map):
    mat = tag(bpy.data.materials.new("Plate Backdrop"), BACKDROP)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    emission = nodes.new("ShaderNodeEmission")
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(_plate_lookup(nodes, links, clip, lens_map), emission.inputs["Color"])
    links.new(emission.outputs[0], out.inputs["Surface"])
    return mat


def _backdrop(scene, clip, lens_map):
    """The plane that fills the camera's frame at BACKDROP_DISTANCE, made
    once and fitted to the camera's lens and shift each time."""
    camera = scene.camera
    corners = [c * (BACKDROP_DISTANCE / -c.z) for c in camera.data.view_frame(scene=scene)]
    found = tagged(BACKDROP)
    if found:
        obj = found[0]
        for vertex, corner in zip(obj.data.vertices, corners, strict=True):
            vertex.co = corner
    else:
        mesh = bpy.data.meshes.new("Plate Backdrop")
        mesh.from_pydata(corners, [], [(0, 1, 2, 3)])
        mesh.materials.append(_backdrop_material(clip, lens_map))
        obj = tag(bpy.data.objects.new("Plate Backdrop", mesh), BACKDROP)
        scene.collection.objects.link(obj)
        obj.hide_viewport = True
        for ray in ("camera", "diffuse", "shadow", "volume_scatter"):
            setattr(obj, f"visible_{ray}", False)
    obj.parent = camera
    obj.matrix_parent_inverse.identity()
    obj.matrix_basis.identity()


def plate_rays(scene, clip):
    """Make each stand-in's material, and the backdrop, show clip's plate to
    glossy and transmission rays. A material that shows it already keeps its
    nodes."""
    lens_map = _lens_map(clip)
    _backdrop(scene, clip, lens_map)
    materials = {
        slot.material
        for role in STAND_INS
        for obj in tagged(role)
        for slot in obj.material_slots
        if slot.material
    }
    for mat in materials:
        mat.use_nodes = True
        _show_plate(mat, clip, lens_map)
