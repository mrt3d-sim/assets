"""Baked lightmaps for the static shell (DESIGN "3D look" Lighting, ASSET-01).

Per level: a box-projected `UVMap` (TEXCOORD_0, metres) and a smart-projected `UVMap_lightmap`
(TEXCOORD_1) shared by every lightmapped mesh of the level, one Cycles DIFFUSE (direct + indirect,
no albedo) bake into a float image, scaled by `lightmap.exposure`, quantised to 8 bit and saved as
`lightmap-<level>.png` (linear, Non-Color). With `lightmap.denoise`, OIDN runs on the float bake first. scripts/lightmap.ts embeds it as occlusionTexture.
Material extras: lightMap (image name), lightMapTexCoord (1), lightMapExposure (the scale applied).

DIFFUSE light without colour, not COMBINED: COMBINED multiplies in the albedo, which the viewer
applies again (glTF occlusion / three.js lightMap both multiply the lit base colour).
"""

import sys
import time
from pathlib import Path
from typing import Any

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402
from common import hex_to_linear  # noqa: E402

Params = dict[str, Any]

BASE_UV = "UVMap"
LIGHTMAP_UV = "UVMap_lightmap"


def image_name(level: str) -> str:
    return f"lightmap-{level}"


def box_project(mesh: bpy.types.Mesh) -> None:
    """Metre-scale box projection on the dominant normal axis (tiled finishes use TEXCOORD_0)."""
    layer = mesh.uv_layers[BASE_UV]
    for poly in mesh.polygons:
        axis = max(range(3), key=lambda i: abs(poly.normal[i]))
        u, v = [i for i in range(3) if i != axis]
        for li in poly.loop_indices:
            co = mesh.vertices[mesh.loops[li].vertex_index].co
            layer.data[li].uv = (co[u], co[v])


def add_uv_layers(objects: list[bpy.types.Object]) -> None:
    for obj in objects:
        mesh = obj.data
        if mesh.uv_layers:
            raise RuntimeError(f"{obj.name}: unexpected UV layers before lightmap unwrap")
        mesh.uv_layers.new(name=BASE_UV)
        mesh.uv_layers.new(name=LIGHTMAP_UV)
        box_project(mesh)


def attach_bake_target(objects: list[bpy.types.Object], image: bpy.types.Image) -> list[tuple[bpy.types.Material, bpy.types.Node]]:
    added: list[tuple[bpy.types.Material, bpy.types.Node]] = []
    for mat in {m for obj in objects for m in obj.data.materials}:
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = image
        mat.node_tree.nodes.active = node
        added.append((mat, node))
    return added


def write_png(src: bpy.types.Image, exposure: float, path: Path) -> None:
    size = src.size[0]
    pixels = np.empty(size * size * 4, dtype=np.float32)
    src.pixels.foreach_get(pixels)
    rgba = pixels.reshape(-1, 4)
    rgba[:, :3] = np.round(np.clip(rgba[:, :3] * exposure, 0.0, 1.0) * 255.0) / 255.0
    rgba[:, 3] = 1.0
    out = bpy.data.images.new(f"{src.name}-png", size, size, alpha=False, float_buffer=False)
    out.colorspace_settings.name = "Non-Color"
    out.pixels.foreach_set(rgba.ravel())
    compat.save_png(out, str(path.resolve()))
    bpy.data.images.remove(out)


def bake_level(level: str, objects: list[bpy.types.Object], lm: Params, out_dir: Path) -> Path:
    size, margin = lm["size"], lm["margin_px"]
    compat.smart_project(objects, LIGHTMAP_UV, lm["uv_angle_limit_deg"], 2 * margin / size)
    image = bpy.data.images.new(image_name(level), size, size, alpha=False, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    added = attach_bake_target(objects, image)
    compat.bake_diffuse_light(objects, LIGHTMAP_UV, margin)
    for mat, node in added:
        mat.node_tree.nodes.remove(node)
        mat["lightMap"] = image_name(level)
        mat["lightMapTexCoord"] = 1
        mat["lightMapExposure"] = lm["exposure"]
    path = out_dir / f"{image_name(level)}.png"
    if lm["denoise"]:
        exr = out_dir / f"{image_name(level)}.denoise.exr"
        denoised = compat.denoise(image, str(exr.resolve()))
        exr.unlink()
        bpy.data.images.remove(image)
        image = denoised
    write_png(image, lm["exposure"], path)
    bpy.data.images.remove(image)
    return path


def bake_lightmaps(p: Params, levels: dict[str, list[bpy.types.Object]], out_dir: Path) -> None:
    lm = p["lightmap"]
    world = p["lighting"]["world"]
    compat.set_world(hex_to_linear(world["colour"]), world["strength"])
    compat.configure_cycles_bake(lm["seed"], lm["samples"], lm["bounces"])
    for objects in levels.values():
        add_uv_layers(objects)
    for level in sorted(levels):
        start = time.monotonic()
        path = bake_level(level, levels[level], lm, out_dir)
        print(f"shell: baked {path} in {time.monotonic() - start:.1f} s", flush=True)
