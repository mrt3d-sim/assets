"""Blender-version-specific calls (Blender 5.3). The only module touching operator signatures."""

import bpy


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
