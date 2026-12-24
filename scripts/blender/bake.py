"""Baked lightmaps for the static shell (DESIGN "3D look" Lighting, ASSET-01).

Per level: a box-projected `UVMap` (TEXCOORD_0, metres) and a smart-projected `UVMap_lightmap`
(TEXCOORD_1) shared by every lightmapped mesh of the level. The meshes are first split at `lightmap.island_cuts_x`
(no island spans the box, which would cap the texel density), and hidden faces (flush against geometry or facing
out of the model) are collapsed to no area before the islands are repacked to fill the atlas. Then one Cycles DIFFUSE (direct + indirect,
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

import bmesh
import bpy
import numpy as np
from mathutils import Vector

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


def cut_islands(objects: list[bpy.types.Object], cuts_x: list[float]) -> None:
    """Cut every face crossing a plane x = c and split the mesh there, so no lightmap UV island spans it."""
    for obj in objects:
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        for c in cuts_x:
            bmesh.ops.bisect_plane(bm, geom=[*bm.verts, *bm.edges, *bm.faces], plane_co=(c, 0.0, 0.0), plane_no=(1.0, 0.0, 0.0))
            bmesh.ops.split(bm, geom=[f for f in bm.faces if f.calc_center_median().x > c])
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()


def hidden(poly: bpy.types.MeshPolygon, mesh: bpy.types.Mesh, eps: float) -> bool:
    """True if every probe point eps in front of the face (centre, and 90 % of the way to each corner) lies inside
    a closed solid (the first surface along the normal is a back face: flush against a floor, ceiling or wall) or
    its ray along the normal escapes the model (faces the ground or the void)."""
    centre, normal = Vector(poly.center), Vector(poly.normal)
    probes = [centre] + [centre.lerp(mesh.vertices[i].co, 0.9) for i in poly.vertices]
    for p in probes:
        n = compat.ray_hit(tuple(p + normal * eps), tuple(normal), 1e4)
        if n is not None and Vector(n).dot(normal) < 0:
            return False
    return True


def collapse_hidden(objects: list[bpy.types.Object], eps: float) -> dict[str, set[int]]:
    """Map the lightmap UVs of every hidden face onto one tiny shared square: packing merges them into a single
    island, so they take no atlas area. Returns the numbers of the hidden faces of each object."""
    corners = ((0.0, 0.0), (1e-4, 0.0), (1e-4, 1e-4), (0.0, 1e-4))
    faces = [(obj, [poly for poly in obj.data.polygons if hidden(poly, obj.data, eps)]) for obj in objects]
    for obj, polys in faces:
        layer = obj.data.uv_layers[LIGHTMAP_UV]
        for poly in polys:
            for k, li in enumerate(poly.loop_indices):
                layer.data[li].uv = corners[k % 4]
    return {obj.name: {poly.index for poly in polys} for obj, polys in faces}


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


def layout_lightmaps(p: Params, levels: dict[str, list[bpy.types.Object]]) -> dict[str, set[int]]:
    """Cut and unwrap the lightmapped meshes and pack one atlas per level; no light yet. Returns the numbers of the
    hidden faces of each object."""
    lm = p["lightmap"]
    margin = 2 * lm["margin_px"] / lm["size"]
    for level, objects in levels.items():
        cut_islands(objects, lm["island_cuts_x"][level])
        add_uv_layers(objects)
    without_light: dict[str, set[int]] = {}
    for level, objects in sorted(levels.items()):
        compat.smart_project(objects, LIGHTMAP_UV, lm["uv_angle_limit_deg"], margin)
        collapsed = collapse_hidden(objects, lm["hidden_face_eps"])
        compat.pack_islands(objects, LIGHTMAP_UV, margin)
        print(f"shell: {level}: {sum(map(len, collapsed.values()))} hidden faces without lightmap area", flush=True)
        without_light |= collapsed
    return without_light


def zone_of(p: Params, level: str, name: str, x: float) -> str:
    """Zone of a lightmapped face with its centre at x: the platform level, and of the concourse level the entrances
    (street) and the box south of the hall (corridor) and from there on (hall)."""
    if level == "platform":
        return "platform"
    if name.startswith("SHELL-passage-"):
        return "street"
    return "corridor" if x < next(r["x0"] for r in p["concourse"]["public"] if r["name"] == "hall") else "hall"


def area_2d(pts: list[Vector]) -> float:
    return abs(sum(a.x * b.y - b.x * a.y for a, b in zip(pts, pts[1:] + pts[:1]))) / 2


def zone_report(p: Params, levels: dict[str, list[bpy.types.Object]], without_light: dict[str, set[int]]) -> dict[str, Params]:
    """Per zone: its level, faces, hidden faces, lit area (m2) and texels of the atlas."""
    size = p["lightmap"]["size"]
    zones: dict[str, Params] = {}
    for level, objects in levels.items():
        for obj in objects:
            uvs = obj.data.uv_layers[LIGHTMAP_UV].data
            for poly in obj.data.polygons:
                name = zone_of(p, level, obj.name, poly.center.x)
                zone = zones.setdefault(name, {"level": level, "faces": 0, "hiddenFaces": 0, "litM2": 0.0, "texels": 0.0})
                zone["faces"] += 1
                if poly.index in without_light[obj.name]:
                    zone["hiddenFaces"] += 1
                    continue
                zone["litM2"] += poly.area
                zone["texels"] += area_2d([uvs[li].uv for li in poly.loop_indices]) * size * size
    return zones


def bake_level(level: str, objects: list[bpy.types.Object], lm: Params, out_dir: Path) -> Path:
    size, margin = lm["size"], lm["margin_px"]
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
    """The light, one PNG per level, on the atlases of layout_lightmaps."""
    lm = p["lightmap"]
    world = p["lighting"]["world"]
    compat.set_world(hex_to_linear(world["colour"]), world["strength"])
    for level in sorted(levels):
        compat.configure_cycles_bake(lm["seed"], lm["samples"][level], lm["bounces"])
        start = time.monotonic()
        path = bake_level(level, levels[level], lm, out_dir)
        print(f"shell: baked {path} in {time.monotonic() - start:.1f} s", flush=True)
