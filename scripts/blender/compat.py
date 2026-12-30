"""Blender-version-specific calls (Blender 5.3). The only module touching operator signatures."""

import math
import os

import bmesh
import bpy
import numpy as np

# bmesh bevel profile 0.5 on a superellipse is a circular (quarter-round) edge.
BEVEL_PROFILE_TYPE = "SUPERELLIPSE"
BEVEL_PROFILE_CIRCULAR = 0.5


def blender_version() -> str:
    return bpy.app.version_string


def reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def set_alpha_blend(material: bpy.types.Material) -> None:
    material.surface_render_method = "BLENDED"


def export_glb(path: str) -> None:
    result = bpy.ops.export_scene.gltf(
        filepath=path,
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_materials="EXPORT",
        export_extras=True,
        export_cameras=False,
        export_lights=False,
        export_animations=False,
        export_skins=False,
        export_morph=False,
        export_texcoords=True,
        export_normals=True,
        export_vertex_color="MATERIAL",
        export_draco_mesh_compression_enable=False,
        export_gpu_instances=False,
        use_selection=False,
        use_visible=False,
    )
    if result != {"FINISHED"}:
        raise RuntimeError(f"glTF export failed: {result}")


def principled_bsdf(material: bpy.types.Material) -> bpy.types.Node:
    if material.node_tree is None:
        material.use_nodes = True
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            return node
    raise RuntimeError(f"{material.name}: no Principled BSDF node")


def vertex_colour_material(name: str, metallic: float, roughness: float) -> bpy.types.Material:
    """Opaque material whose base colour is the mesh's `Color` attribute (exported as COLOR_0)."""
    mat = bpy.data.materials.new(name)
    bsdf = principled_bsdf(mat)
    attr = mat.node_tree.nodes.new("ShaderNodeVertexColor")
    attr.layer_name = "Color"
    mat.node_tree.links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    return mat


def tint_by_mesh(mat: bpy.types.Material) -> bpy.types.Material:
    """Colour and opacity of the material times the `Color` attribute of the mesh (exported as COLOR_0): white leaves it as it is."""
    nodes, links, sockets = mat.node_tree.nodes, mat.node_tree.links, principled_bsdf(mat).inputs
    mix, colour = nodes.new("ShaderNodeMix"), nodes.new("ShaderNodeVertexColor")
    mix.data_type, mix.blend_type, colour.layer_name = "RGBA", "MULTIPLY", "Color"
    a, b = (s for s in mix.inputs if s.type == "RGBA")
    mix.inputs[0].default_value, a.default_value = 1.0, sockets["Base Color"].default_value
    links.new(colour.outputs["Color"], b)
    links.new(next(s for s in mix.outputs if s.type == "RGBA"), sockets["Base Color"])
    if sockets["Alpha"].default_value < 1:
        thin = nodes.new("ShaderNodeMath")
        thin.operation, thin.inputs[1].default_value = "MULTIPLY", sockets["Alpha"].default_value
        links.new(colour.outputs["Alpha"], thin.inputs[0])
        links.new(thin.outputs[0], sockets["Alpha"])
    return mat


def set_face_colours(mesh: bpy.types.Mesh, colours: list[tuple[float, float, float]]) -> None:
    """Linear RGB per polygon, written to every corner of it (attribute `Color`, float, corner domain)."""
    layer = mesh.color_attributes.new(name="Color", type="FLOAT_COLOR", domain="CORNER")
    for poly in mesh.polygons:
        rgba = (*colours[poly.index], 1.0)
        for li in poly.loop_indices:
            layer.data[li].color = rgba


def set_emission(material: bpy.types.Material, rgb: tuple[float, float, float], strength: float) -> None:
    bsdf = principled_bsdf(material)
    bsdf.inputs["Emission Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Emission Strength"].default_value = strength


def set_world(rgb: tuple[float, float, float], strength: float) -> None:
    world = bpy.data.worlds.new("bake-world")
    world.use_nodes = True
    background = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    background.inputs["Color"].default_value = (*rgb, 1.0)
    background.inputs["Strength"].default_value = strength
    bpy.context.scene.world = world


def configure_cycles_bake(seed: int, samples: int, bounces: int) -> None:
    """CPU Cycles with a fixed seed and no denoiser or adaptive sampling: same input, same pixels."""
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.seed = seed
    scene.cycles.use_animated_seed = False
    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    scene.cycles.max_bounces = bounces
    scene.cycles.diffuse_bounces = bounces
    scene.cycles.glossy_bounces = bounces
    scene.cycles.transmission_bounces = bounces


def _select_only(objects: list[bpy.types.Object]) -> None:
    for obj in bpy.context.view_layer.objects:
        obj.select_set(False)
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]


def smart_project(objects: list[bpy.types.Object], uv_layer: str, angle_limit_deg: float, island_margin: float) -> None:
    """Unwrap all `objects` together into one 0..1 atlas on `uv_layer` (multi-object edit mode)."""
    for obj in objects:
        obj.data.uv_layers.active = obj.data.uv_layers[uv_layer]
    _select_only(objects)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    result = bpy.ops.uv.smart_project(
        angle_limit=math.radians(angle_limit_deg),
        margin_method="FRACTION",
        rotate_method="AXIS_ALIGNED",
        island_margin=island_margin,
        area_weight=0.0,
        correct_aspect=True,
        scale_to_bounds=False,
    )
    bpy.ops.object.mode_set(mode="OBJECT")
    if result != {"FINISHED"}:
        raise RuntimeError(f"smart_project failed: {result}")


def pack_islands(objects: list[bpy.types.Object], uv_layer: str, island_margin: float) -> None:
    """Repack the islands of `uv_layer` of all `objects` into one 0..1 atlas, scaled to fill it; overlapping
    islands (the collapsed hidden faces) merge into one."""
    for obj in objects:
        obj.data.uv_layers.active = obj.data.uv_layers[uv_layer]
    _select_only(objects)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.select_all(action="SELECT")
    result = bpy.ops.uv.pack_islands(
        udim_source="CLOSEST_UDIM",
        rotate=True,
        rotate_method="CARDINAL",
        scale=True,
        merge_overlap=True,
        margin_method="FRACTION",
        margin=island_margin,
        pin=False,
        shape_method="CONCAVE",
    )
    bpy.ops.object.mode_set(mode="OBJECT")
    if result != {"FINISHED"}:
        raise RuntimeError(f"pack_islands failed: {result}")


def ray_hit(origin: tuple[float, float, float], direction: tuple[float, float, float], limit: float) -> tuple[float, float, float] | None:
    """Normal of the first surface of the evaluated scene along the ray, or None if it escapes within `limit`."""
    hit, _location, normal, _index, _obj, _matrix = bpy.context.scene.ray_cast(
        bpy.context.evaluated_depsgraph_get(), origin, direction, distance=limit
    )
    return (normal.x, normal.y, normal.z) if hit else None


def bake_diffuse_light(objects: list[bpy.types.Object], uv_layer: str, margin_px: int) -> None:
    """Bake diffuse direct + indirect light (no albedo) into each material's active image node, over what is there.
    The only call of Cycles: with NO_BAKE set (`make dry-run`, every test) nothing can render light."""
    if os.environ.get("NO_BAKE"):
        raise RuntimeError("NO_BAKE is set: this run must not bake light")
    _select_only(objects)
    result = bpy.ops.object.bake(
        type="DIFFUSE",
        pass_filter={"DIRECT", "INDIRECT"},
        margin=margin_px,
        margin_type="EXTEND",
        use_selected_to_active=False,
        target="IMAGE_TEXTURES",
        use_clear=False,
        uv_layer=uv_layer,
    )
    if result != {"FINISHED"}:
        raise RuntimeError(f"bake failed: {result}")


def denoise(image: bpy.types.Image, tmp_exr: str) -> bpy.types.Image:
    """OIDN (compositor Denoise node, HDR, CPU) on a linear float image; returns a new float image read back
    from a linear EXR. Runs in its own scene so the bake scene's render settings stay untouched.
    With the light alone OIDN takes noise for a texture here and there and leaves it in patches. So it is told that
    there is none: wherever light falls, the same albedo and the same normal."""
    scene = bpy.data.scenes.new("denoise")
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x, scene.render.resolution_y = image.size
    scene.render.resolution_percentage = 100
    scene.render.use_compositing = True
    tree = bpy.data.node_groups.new("denoise", "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    scene.compositing_node_group = tree
    src = tree.nodes.new("CompositorNodeImage")
    src.image = image
    node = tree.nodes.new("CompositorNodeDenoise")
    node.inputs["HDR"].default_value = True
    out = tree.nodes.new("NodeGroupOutput")
    tree.links.new(src.outputs["Image"], node.inputs["Image"])
    tree.links.new(node.outputs["Image"], out.inputs[0])
    light = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(light)
    lit = light.reshape(-1, 4)[:, :3].max(axis=1, keepdims=True) > 0
    guides = []
    for socket, value in (("Albedo", (1, 1, 1, 1)), ("Normal", (0, 0, 1, 1))):
        guide = bpy.data.images.new(f"denoise-{socket}", *image.size, alpha=False, float_buffer=True)
        guide.colorspace_settings.name = "Non-Color"
        guide.pixels.foreach_set((lit * np.array(value, dtype=np.float32)).ravel())
        source = tree.nodes.new("CompositorNodeImage")
        source.image = guide
        tree.links.new(source.outputs["Image"], node.inputs[socket])
        guides.append(guide)
    node.inputs["Prefilter"].default_value = "None"
    settings = scene.render.image_settings
    settings.file_format = "OPEN_EXR"
    settings.color_depth = "32"
    settings.exr_codec = "ZIP"
    scene.render.filepath = tmp_exr
    bpy.ops.render.render(write_still=True, scene=scene.name)
    result = bpy.data.images.load(tmp_exr)
    result.colorspace_settings.name = "Non-Color"
    result.pixels[0]  # force load before the file goes
    bpy.data.scenes.remove(scene)
    bpy.data.node_groups.remove(tree)
    for guide in guides:
        bpy.data.images.remove(guide)
    return result


def save_exr(image: bpy.types.Image, path: str) -> None:
    """A copy of a float image, 32 bit and lossless."""
    image.file_format = "OPEN_EXR"
    image.save(filepath=path, save_copy=True)


def load_exr(image: bpy.types.Image, path: str) -> None:
    """Put the pixels that save_exr stored into `image`."""
    stored = bpy.data.images.load(path)
    stored.colorspace_settings.name = "Non-Color"
    pixels = np.empty(len(stored.pixels), dtype=np.float32)
    stored.pixels.foreach_get(pixels)
    image.pixels.foreach_set(pixels)
    bpy.data.images.remove(stored)


def packed_image(name: str, rgba: np.ndarray, size: int) -> bpy.types.Image:
    """Square 8-bit sRGB image from RGBA rows (bottom-up, 0..1), packed into the .blend so the exporter embeds it."""
    image = bpy.data.images.new(name, size, size, alpha=False, float_buffer=False)
    image.colorspace_settings.name = "sRGB"
    image.pixels.foreach_set(rgba.ravel())
    image.pack()
    return image


def base_colour_texture(material: bpy.types.Material, image: bpy.types.Image, uv_layer: str, scale: float) -> None:
    """Base colour from `image` on `uv_layer`, repeating every 1 / scale UV units (Mapping node: the glTF exporter
    writes it as KHR_texture_transform)."""
    tree = material.node_tree
    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.uv_map = uv_layer
    mapping = tree.nodes.new("ShaderNodeMapping")
    mapping.vector_type = "POINT"
    mapping.inputs["Scale"].default_value = (scale, scale, 1.0)
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = image
    tex.interpolation = "Linear"
    tex.extension = "REPEAT"
    tree.links.new(uv.outputs["UV"], mapping.inputs["Vector"])
    tree.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
    tree.links.new(tex.outputs["Color"], principled_bsdf(material).inputs["Base Color"])


def save_png(image: bpy.types.Image, path: str) -> None:
    image.filepath_raw = path
    image.file_format = "PNG"
    image.save()


def bevel_edges(mesh: bpy.types.Mesh, width: float, segments: int) -> None:
    """Round every edge of `mesh` (fixed-width offset, circular profile)."""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.bevel(
        bm,
        geom=[*bm.verts, *bm.edges],
        offset=width,
        offset_type="OFFSET",
        profile_type=BEVEL_PROFILE_TYPE,
        segments=segments,
        profile=BEVEL_PROFILE_CIRCULAR,
        affect="EDGES",
        clamp_overlap=True,
    )
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


def shade_smooth_by_angle(mesh: bpy.types.Mesh, angle_deg: float) -> None:
    """Smooth shading, with edges sharper than `angle_deg` kept sharp (split normals in glTF)."""
    mesh.shade_smooth()
    mesh.set_sharp_from_angle(angle=math.radians(angle_deg))


def screen_texture(material: bpy.types.Material, name: str, rgb: tuple[float, float, float]) -> None:
    """Blank screen: a tiny flat-colour image as base colour and emission (strength 1) on the default UV map, so the
    mesh keeps TEXCOORD_0 and the viewer can swap both maps for a runtime canvas."""
    pixels = np.tile(np.array([*rgb, 1.0], dtype=np.float32), 4 * 4)
    image = bpy.data.images.new(name, 4, 4, alpha=False, float_buffer=False)
    image.colorspace_settings.name = "sRGB"
    image.pixels.foreach_set(pixels)
    image.pack()
    tree = material.node_tree
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = image
    bsdf = principled_bsdf(material)
    tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    tree.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 1.0
