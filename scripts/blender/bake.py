"""Baked lightmaps for the static shell (DESIGN "3D look" Lighting, ASSET-01).

Per level: a box-projected `UVMap` (TEXCOORD_0, metres) and a smart-projected `UVMap_lightmap`
(TEXCOORD_1) shared by every lightmapped mesh of the level. The meshes are first split at `lightmap.island_cuts_x`
(no island spans the box, which would cap the texel density), and hidden faces (flush against geometry or facing
out of the model) are collapsed to no area before the islands are repacked to fill the atlas. Then a Cycles DIFFUSE (direct + indirect,
no albedo) bake, zone by zone into one float image, scaled by `lightmap.exposure`, quantised to 8 bit and saved as
`lightmap-<level>.png` (linear, Non-Color). With `lightmap.denoise`, OIDN runs on the float bake first. scripts/lightmap.ts embeds it as occlusionTexture.
After each zone the float image is stored in `zones/` beside the PNGs, and a bake that was stopped goes on from there.
Material extras: lightMap (image name), lightMapTexCoord (1), lightMapExposure (the scale applied).

DIFFUSE light without colour, not COMBINED: COMBINED multiplies in the albedo, which the viewer
applies again (glTF occlusion / three.js lightMap both multiply the lit base colour).
"""

import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402
from common import hex_to_linear  # noqa: E402

Params = dict[str, Any]

BASE_UV = "UVMap"
LIGHTMAP_UV = "UVMap_lightmap"
# Read at the start: a script that is edited while the bake runs is not the one that makes the light.
SCRIPTS = "".join(path.read_text(encoding="utf-8") for path in sorted(Path(__file__).resolve().parent.glob("*.py")))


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


def unroll_columns(objects: list[bpy.types.Object]) -> None:
    """The round side of every column as one rectangle, at the scale of the other faces: the unwrap by angles cuts it into strips, and the light
    ends at the edge of each. The columns lie beside each other and above the square that the unwrap filled, for packing puts what overlaps on one place."""
    faces = [(obj, poly) for obj in objects for poly in obj.data.polygons if not obj.name.endswith("-columns")]
    faces = sorted(faces, key=lambda f: -f[1].area)[:200]
    scale = float(np.median([(area_2d([f[0].data.uv_layers[LIGHTMAP_UV].data[li].uv for li in f[1].loop_indices]) / f[1].area) ** 0.5 for f in faces]))
    for obj in (obj for obj in objects if obj.name.endswith("-columns")):
        mesh, layer = obj.data, obj.data.uv_layers[LIGHTMAP_UV]
        first = list(range(len(mesh.vertices)))  # of each vertex: one of its own column

        def root(i: int) -> int:
            while first[i] != i:
                i = first[i]
            return i

        for poly in mesh.polygons:
            for i in poly.vertices:
                first[root(i)] = root(poly.vertices[0])
        around: dict[int, list[bpy.types.MeshPolygon]] = {}
        for poly in mesh.polygons:
            if abs(poly.normal.z) < 0.5:
                around.setdefault(root(poly.vertices[0]), []).append(poly)
        for k, polys in enumerate(around.values()):
            at = np.array([mesh.vertices[i].co for poly in polys for i in poly.vertices])
            (x0, y0, _), (x1, y1, _) = at.min(0), at.max(0)
            x, y, r = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2
            for poly in polys:
                middle = np.arctan2(poly.center.y - y, poly.center.x - x)
                for li in poly.loop_indices:
                    v = mesh.vertices[mesh.loops[li].vertex_index].co
                    turn = (np.arctan2(v.y - y, v.x - x) - middle + np.pi) % (2 * np.pi) - np.pi
                    layer.data[li].uv = ((k * 8 * r + (middle + turn) * r) * scale, 1 + (v.z + 1) * scale)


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


def face_texels(objects: list[bpy.types.Object], size: int) -> tuple[np.ndarray, np.ndarray]:
    """The texels whose centre lies on a face; the other lit ones are the margin that the bake lays around every island. A face between two rows
    of centres counts with every texel that it touches, because the bake lights those too: without them the narrow rims went black. And of each
    centre on a face the place in the station and the way that the face looks."""
    on, places = np.zeros((size, size), dtype=bool), np.full((size, size, 2, 3), np.nan, np.float32)
    for obj in objects:
        mesh = obj.data
        uvs, solid = np.empty(len(mesh.loops) * 2, np.float32), np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.uv_layers[LIGHTMAP_UV].data.foreach_get("uv", uvs)
        mesh.vertices.foreach_get("co", solid)
        loops, corners = np.empty((2, len(mesh.loop_triangles) * 3), np.int32)
        mesh.loop_triangles.foreach_get("loops", loops)
        mesh.loop_triangles.foreach_get("vertices", corners)
        flat = uvs.reshape(-1, 2)[loops].reshape(-1, 3, 2).astype(np.float64) * size
        for tri, at, face in zip(flat, solid.reshape(-1, 3)[corners].reshape(-1, 3, 3), mesh.loop_triangles):
            (x0, y0), (x1, y1) = np.floor(tri.min(0)).astype(int), np.ceil(tri.max(0)).astype(int)
            x, y = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
            side = np.array([(b[0] - a[0]) * (y - a[1]) - (x - a[0]) * (b[1] - a[1]) for a, b in zip(tri, np.roll(tri, -1, 0))])
            inside = (side.min(0) >= 0) | (side.max(0) <= 0)
            on[y0:y1, x0:x1] |= inside if inside.any() else True
            share = np.roll(side, -1, 0)[:, inside] / side.sum(0)[inside]
            places[y0:y1, x0:x1][inside] = np.stack((share.T @ at, np.broadcast_to(face.normal, share.T.shape)), 1)
    return on, places


def free_texels(face: np.ndarray, places: np.ndarray, light: np.ndarray) -> np.ndarray:
    """The texels `face` without those whose centre lies inside another part, like the top of a wall in the ceiling, or the floor under a stair or a thin
    wall. Those have no light, or little where a strip of the texel is free: then the way from the centre to the next one goes out through the back of a surface."""
    corners, polygons = [], []
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH":
            polygons += [[len(corners) + i for i in poly.vertices] for poly in obj.data.polygons]
            corners += [obj.matrix_world @ v.co for v in obj.data.vertices]
    tree = BVHTree.FromPolygons(corners, polygons)
    free = face & (light > 0)
    for row, column in np.argwhere(free & ~np.isnan(places[..., 0, 0])):
        here, looks = places[row, column].astype(np.float64)
        start = Vector(here + looks * 0.002)
        for down, right in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            forth = Vector(places[(row + down) % len(face), (column + right) % len(face), 0] - here)
            ahead = None if np.isnan(forth.x) else tree.ray_cast(start, forth, forth.length)[1]
            if ahead is not None and ahead.dot(forth) > 0:
                free[row, column] = False
                break
    return free


def noisy_margin(light: np.ndarray, face: np.ndarray, reach: int, rng: np.random.Generator) -> np.ndarray:
    """The light on the texels `face`, and round them, `reach` far, that of texels picked at random just inside the edge: straight inwards, up to
    two deep and two to a side. So a lamp that ends at the edge goes on as a line; picked from further away it lights the ceiling beside it."""
    light = np.where(face[..., None], light, 0)
    for axis in (0, 1):
        step = np.zeros(face.shape, dtype=int)  # along the axis to the nearest face
        for far in range(reach, 0, -1):
            for way in (-far, far):
                step[np.roll(face, -way, axis)] = way
        margin = ~face & (step != 0)
        at = np.argwhere(margin)
        for _ in range(60):
            pick = at.copy()
            inwards = step[tuple(at.T)]
            pick[:, axis] += inwards + np.sign(inwards) * rng.integers(0, 2, len(at))
            pick[:, 1 - axis] += rng.integers(-2, 2, len(at), endpoint=True)
            hit = face[tuple(pick.T)]
            light[tuple(at[hit].T)] = light[tuple(pick[hit].T)]
            at = at[~hit]
        face = face | margin
    return light


def across_edges(objects: list[bpy.types.Object], size: int, reach: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Where a surface goes on in another light sheet, or at the other end of its own, as round a column: the texels up to `reach` beside the edge, the
    places where the surface has them there, and the texels nearest to those; all as (row, column)."""
    solids, sheets, normals = [], [], []
    for obj in objects:
        uvs = obj.data.uv_layers[LIGHTMAP_UV].data
        for poly in obj.data.polygons:
            sheet = np.array([uvs[li].uv[::-1] for li in poly.loop_indices], np.float64) * size
            if np.ptp(sheet, 0).max() > 5e-4 * size:  # else hidden: see collapse_hidden
                solids.append(np.array([obj.data.vertices[i].co for i in poly.vertices], np.float64))
                sheets.append(sheet)
                normals.append(np.array(poly.normal, np.float64))
    starts = np.cumsum([0] + [len(solid) for solid in solids])
    tree = BVHTree.FromPolygons(np.concatenate(solids).tolist(), [range(a, b) for a, b in zip(starts, starts[1:])])
    edges = Counter(frozenset(map(tuple, np.round(pair * 8).astype(int))) for sheet in sheets for pair in np.stack((sheet, np.roll(sheet, -1, 0)), 1))
    nearest, found = np.full((size, size), float(reach)), np.zeros((size, size, 4))
    for own, (solid, sheet, normal) in enumerate(zip(solids, sheets, normals)):
        mirrored = np.sign(np.sum(sheet[:, 0] * np.roll(sheet[:, 1], -1) - sheet[:, 1] * np.roll(sheet[:, 0], -1)))
        for p, q, a, b in zip(solid, np.roll(solid, -1, 0), sheet, np.roll(sheet, -1, 0)):
            long, metres = np.linalg.norm(b - a), np.linalg.norm(q - p)
            if long < 1e-3 or edges[frozenset(map(tuple, np.round(np.stack((a, b)) * 8).astype(int)))] > 1:
                continue
            along, forth = (b - a) / long, (q - p) / metres
            out, forward = np.array((along[1], -along[0])) * mirrored, np.cross(forth, normal)
            box = np.stack((a, b, a + out * reach, b + out * reach))
            (y0, x0), (y1, x1) = np.clip(np.floor(box.min(0)), 0, size).astype(int), np.clip(np.ceil(box.max(0)), 0, size).astype(int)
            at = np.stack(np.mgrid[y0:y1, x0:x1], -1).reshape(-1, 2)
            side, away = (at + 0.5 - a) @ along, (at + 0.5 - a) @ out
            here = (side >= 0) & (side <= long) & (away > 0) & (away < nearest[tuple(at.T)])
            pieces = int(np.ceil(long))
            for piece in np.unique((side[here] / long * pieces).astype(int).clip(0, pieces - 1)):
                middle = (piece + 0.5) / pieces
                hit = tree.find_nearest(p + (q - p) * middle + forward * 0.002, 0.004)[2]
                if hit is None or hit == own or normals[hit] @ normal < 0.8:  # a column of ten sides turns by 36 degrees at an edge
                    continue
                to_sheet = np.linalg.pinv(solids[hit] - solids[hit][0]) @ (sheets[hit] - sheets[hit][0])
                there = sheets[hit][0] + (p + (q - p) * middle - solids[hit][0]) @ to_sheet
                on, ahead = (way @ to_sheet / np.linalg.norm(way @ to_sheet) for way in (forth, forward))
                mine = here & ((side / long * pieces).astype(int).clip(0, pieces - 1) == piece)
                texels = tuple(at[mine].T)
                nearest[texels] = away[mine]
                spot = there + (side[mine, None] - long * middle) * on
                found[texels] = np.hstack((spot + away[mine, None] * ahead, spot + np.maximum(away[mine, None], 0.5) * ahead))
    texels = np.argwhere(nearest < reach)
    places = found[tuple(texels.T)]
    return texels, places[:, :2], np.floor(places[:, 2:]).astype(int)


def between(light: np.ndarray, at: np.ndarray) -> np.ndarray:
    """The light at places (row, column) between the centres of the texels, as the graphics card mixes it."""
    first = np.floor(at - 0.5).astype(int)
    (y, x), (v, u) = first.T, (at - 0.5 - first).T.reshape(2, -1, *(1,) * (light.ndim - 2))
    return (1 - v) * ((1 - u) * light[y, x] + u * light[y, x + 1]) + v * ((1 - u) * light[y + 1, x] + u * light[y + 1, x + 1])


def denoise(image: bpy.types.Image, objects: list[bpy.types.Object], lm: Params, tmp_exr: Path) -> None:
    """The float bake without its noise. The margin of the bake repeats the noise at the edge of an island in streaks, and OIDN takes those for a
    pattern: they stay as stains along every edge and all over a strip of a few texels. So up to the next island (2 x margin) it gets more of
    the same noise instead, and the light is the mean of `lm["denoise"]` times, each with another pick. Texels without any light lie inside another
    part, like the top of a wall in the ceiling: they are margin too, for a black edge leaves the same stains. Where the surface goes on in another
    sheet, the margin gets the light of that one, before and after: else both ends run flat, and a line stands on every column. And all of it twice:
    where some texels side by side happen to be dark together, the first light has a stain. The second starts from the first, and every texel gets the
    noise of another one near it."""
    margin, runs = lm["margin_px"], lm["denoise"]
    pad = 2 * margin + 2
    inner = (slice(pad, -pad),) * 2
    baked = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(baked)
    baked = baked.reshape(lm["size"], lm["size"], 4)
    face = free_texels(*face_texels(objects, lm["size"]), baked[..., :3].max(-1))
    texels, places, near = across_edges(objects, lm["size"], margin)
    lit = face[tuple(near.clip(0, len(face) - 1).T)]
    texels, places, near = texels[lit], places[lit], near[lit]
    baked, face = np.pad(baked, ((pad, pad), (pad, pad), (0, 0))), np.pad(face, pad)
    rng = np.random.default_rng(lm["seed"])
    texel, noisy, once = np.indices(face.shape), baked, np.empty(len(image.pixels), dtype=np.float32)
    for again in (False, True):
        if again:
            clean = np.pad(light, ((pad, pad), (pad, pad), (0, 0)))
            noise = np.where(face[..., None], baked / np.maximum(clean, 1e-6), 1)
        light = np.zeros_like(baked[inner])
        for _ in range(runs):
            if again:
                other = tuple(np.clip(texel + rng.integers(-margin, margin, texel.shape, endpoint=True), 0, face.shape[0] - 1))
                noisy = clean * noise[other]
            whole = noisy_margin(noisy, face, 2 * margin, rng)[inner]
            whole[tuple(texels.T)] = whole[tuple(near.T)]
            image.pixels.foreach_set(whole.ravel())
            result = compat.denoise(image, str(tmp_exr.resolve()))
            result.pixels.foreach_get(once)
            light += once.reshape(light.shape) / runs
            bpy.data.images.remove(result)
    tmp_exr.unlink()
    for _ in range(64):  # the margins of both sides rest on each other, until they agree
        light[tuple(texels.T)] = between(light, places)
    for axis in (0, 1) * margin:
        face = face | np.roll(face, 1, axis) | np.roll(face, -1, axis)
    light[~face[inner]] = 0
    image.pixels.foreach_set(light.ravel())


def layout_lightmaps(p: Params, levels: dict[str, list[bpy.types.Object]]) -> dict[str, set[int]]:
    """Cut and unwrap the lightmapped meshes and pack one atlas per level; no light yet. Returns the numbers of the
    hidden faces of each object."""
    lm = p["lightmap"]
    margin = 2 * lm["margin_px"] / lm["size"]
    if hall_x0(p) not in lm["island_cuts_x"]["concourse"]:
        raise ValueError(f"lightmap.island_cuts_x: no cut at the hall's south wall x {hall_x0(p)}, so an island would lie in two zones of the bake")
    for level, objects in levels.items():
        cut_islands(objects, lm["island_cuts_x"][level])
        add_uv_layers(objects)
    without_light: dict[str, set[int]] = {}
    for level, objects in sorted(levels.items()):
        compat.smart_project(objects, LIGHTMAP_UV, lm["uv_angle_limit_deg"], margin)
        unroll_columns(objects)
        collapsed = collapse_hidden(objects, lm["hidden_face_eps"])
        compat.pack_islands(objects, LIGHTMAP_UV, margin)
        print(f"shell: {level}: {sum(map(len, collapsed.values()))} hidden faces without lightmap area", flush=True)
        without_light |= collapsed
    return without_light


def hall_x0(p: Params) -> float:
    return next(r["x0"] for r in p["concourse"]["public"] if r["name"] == "hall")


def zone_of(p: Params, level: str, name: str, x: float) -> str:
    """Zone of a lightmapped face with its centre at x: the platform level, and of the concourse level the entrances
    (street) and the box south of the hall (corridor) and from there on (hall)."""
    if level == "platform":
        return "platform"
    if name.startswith("SHELL-passage-"):
        return "street"
    return "corridor" if x < hall_x0(p) else "hall"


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


def bake_key(p: Params) -> str:
    """Another one for other parameters, Blender scripts or Blender version: all that the light depends on."""
    return hashlib.sha256((json.dumps(p, sort_keys=True) + compat.blender_version() + SCRIPTS).encode()).hexdigest()[:16]


def bake_zone(p: Params, level: str, zone: str, objects: list[bpy.types.Object]) -> None:
    """Bake the faces of one zone into the atlas. For that time the lightmap UVs of the others lie outside of it, where
    nothing is baked: the scene stays whole for the light."""
    outside = {obj: [poly for poly in obj.data.polygons if zone_of(p, level, obj.name, poly.center.x) != zone] for obj in objects}
    baked = [obj for obj in objects if len(outside[obj]) < len(obj.data.polygons)]
    layout = {obj: [tuple(corner.uv) for corner in obj.data.uv_layers[LIGHTMAP_UV].data] for obj in baked}
    for obj in baked:
        for poly in outside[obj]:
            for li in poly.loop_indices:
                obj.data.uv_layers[LIGHTMAP_UV].data[li].uv = (-1.0, -1.0)
    compat.bake_diffuse_light(baked, LIGHTMAP_UV, p["lightmap"]["margin_px"])
    for obj in baked:
        for corner, uv in zip(obj.data.uv_layers[LIGHTMAP_UV].data, layout[obj]):
            corner.uv = uv


def bake_level(p: Params, level: str, objects: list[bpy.types.Object], out_dir: Path) -> Path:
    lm = p["lightmap"]
    size = lm["size"]
    image = bpy.data.images.new(image_name(level), size, size, alpha=False, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    added = attach_bake_target(objects, image)
    for zone in sorted({zone_of(p, level, obj.name, poly.center.x) for obj in objects for poly in obj.data.polygons}):
        stored = out_dir / "zones" / f"{zone}-{bake_key(p)}.exr"
        if stored.exists():
            compat.load_exr(image, str(stored.resolve()))
            print(f"shell: {level}: {zone} kept from an earlier run", flush=True)
            continue
        print(f"shell: {level}: {zone} started", flush=True)
        start = time.monotonic()
        bake_zone(p, level, zone, objects)
        stored.parent.mkdir(exist_ok=True)
        unfinished = stored.with_suffix(".tmp")
        compat.save_exr(image, str(unfinished.resolve()))
        unfinished.replace(stored)
        print(f"shell: {level}: {zone} done in {time.monotonic() - start:.1f} s", flush=True)
    for mat, node in added:
        mat.node_tree.nodes.remove(node)
        mat["lightMap"] = image_name(level)
        mat["lightMapTexCoord"] = 1
        mat["lightMapExposure"] = lm["exposure"]
    path = out_dir / f"{image_name(level)}.png"
    if lm["denoise"]:
        denoise(image, objects, lm, out_dir / f"{image_name(level)}.denoise.exr")
    write_png(image, lm["exposure"], path)
    bpy.data.images.remove(image)
    return path


def bake_lightmaps(p: Params, levels: dict[str, list[bpy.types.Object]], out_dir: Path) -> None:
    """The light, one PNG per level, on the atlases of layout_lightmaps."""
    lm = p["lightmap"]
    world = p["lighting"]["world"]
    compat.set_world(hex_to_linear(world["colour"]), world["strength"])
    old = [path.name for path in (out_dir / "zones").glob("*.exr") if bake_key(p) not in path.name]
    if old:
        print(f"shell: {len(old)} stored zones do not count: the parameters, the scripts or Blender have changed since", flush=True)
    for level in sorted(levels):
        compat.configure_cycles_bake(lm["seed"], lm["samples"][level], lm["bounces"])
        start = time.monotonic()
        path = bake_level(p, level, levels[level], out_dir)
        print(f"shell: baked {path} in {time.monotonic() - start:.1f} s", flush=True)
