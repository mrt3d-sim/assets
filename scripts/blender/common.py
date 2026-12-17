"""Blender helpers shared by shell.py and placeholders.py: materials, mesh building, error wrapper.

Geometry is built in the glTF frame (metres, +X north, +Y up, +Z east) and mapped to Blender Z-up as
(x, -z, y); the exporter's +Y-up conversion maps it back.
"""

import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402

Vec3 = tuple[float, float, float]
Rect = tuple[float, float, float, float]  # x0, x1, z0, z1 in the glTF frame

# ../platform/docs/DESIGN.md "3D look" material table: sRGB base colour, metallic, roughness, alpha.
MATERIALS: dict[str, tuple[str, float, float, float]] = {
    "mat.wall-panel": ("#C9CCD1", 0.6, 0.35, 1.0),
    "mat.wall-white": ("#EEF0F2", 0.0, 0.6, 1.0),
    "mat.ceiling-baffle": ("#D7DADF", 0.8, 0.3, 1.0),
    "mat.ceiling-panel": ("#E3E5E8", 0.5, 0.4, 1.0),
    "mat.floor-concourse": ("#C4BEB6", 0.0, 0.45, 1.0),
    "mat.floor-platform": ("#B9BCC4", 0.0, 0.5, 1.0),
    "mat.queue-line": ("#E8C25A", 0.0, 0.6, 1.0),
    "mat.psd-glass": ("#DDE6EC", 0.0, 0.05, 0.25),
    "mat.stainless": ("#B8BCC2", 1.0, 0.25, 1.0),
    "mat.train-body": ("#C4C8CE", 1.0, 0.3, 1.0),
    "mat.sign-panel": ("#111721", 0.0, 0.4, 1.0),
    # Realism pass (decision 86), not in the DESIGN table: assumption colours.
    "mat.rail-steel": ("#6B6F75", 1.0, 0.45, 1.0),
    "mat.track-slab": ("#8C8E91", 0.0, 0.85, 1.0),
    "mat.mirror": ("#E6EAEE", 1.0, 0.04, 1.0),
    # Owner review 2026-12-15: light warm-grey granite concourse floor (was #7A6A60 brown; its tile pattern is
    # shell.py granite_pixels), grey stone stair treads with a dark anti-slip nosing. Assumption colours.
    "mat.stair-stone": ("#A4A6A9", 0.0, 0.6, 1.0),
    "mat.stair-nosing": ("#2A2C2F", 0.0, 0.8, 1.0),
    # Owner review 2026-12-16: escalator handrail black rubber (scripts/blender/props.py rubber_pixels). Assumption colour.
    "mat.handrail-rubber": ("#1A1B1E", 0.0, 0.7, 1.0),
    # World P1 (decision 108; owner photos ../_research/reference/bhi-2026-12-16). Assumption colours.
    "mat.floor-band": ("#3A3D41", 0.0, 0.55, 1.0),
    "mat.tactile-guide": ("#4B4F55", 0.0, 0.75, 1.0),
    "mat.canopy-white": ("#F1F2F3", 0.2, 0.35, 1.0),
    "mat.glass-green": ("#6F9F8D", 0.0, 0.05, 0.45),
    "mat.portal-cladding": ("#4A4E54", 0.5, 0.45, 1.0),
    "mat.paving": ("#8F8D88", 0.0, 0.85, 1.0),
    "mat.asphalt": ("#3C3D40", 0.0, 0.9, 1.0),
    "mat.road-marking": ("#E6E6E1", 0.0, 0.6, 1.0),
    "mat.hedge": ("#41693A", 0.0, 0.9, 1.0),
}


COORD_DECIMALS = 6


@dataclass
class MeshData:
    verts: list[Vec3] = field(default_factory=list)
    faces: list[tuple[int, ...]] = field(default_factory=list)
    slots: list[int] = field(default_factory=list)

    def extend(self, other: "MeshData", slot: int | None = 0) -> None:
        """Append `other` with every face in `slot`, or keeping other's own slots when slot is None."""
        base = len(self.verts)
        self.verts.extend(other.verts)
        self.faces.extend(tuple(base + i for i in f) for f in other.faces)
        self.slots.extend(list(other.slots) if slot is None else [slot] * len(other.faces))



def clip_rect(r: Rect, bounds: Rect) -> Rect | None:
    x0, x1 = max(r[0], bounds[0]), min(r[1], bounds[1])
    z0, z1 = max(r[2], bounds[2]), min(r[3], bounds[3])
    return (x0, x1, z0, z1) if x0 < x1 and z0 < z1 else None


def slab(rect: Rect, y0: float, y1: float, holes: list[Rect] | None = None, inlays: list[Rect] | None = None) -> MeshData:
    """Closed slab over `rect` between y0 and y1 with rectangular through-voids, on a conforming grid.
    Top cells inside an `inlays` rect take slot 1 (flush floor markings that share the slab's vertices, so the
    lightmap unwrap keeps them in the slab's UV island)."""
    clipped = [c for c in (clip_rect(h, rect) for h in holes or []) if c]
    marks = [c for c in (clip_rect(h, rect) for h in inlays or []) if c]
    xs = sorted({rect[0], rect[1], *(v for h in clipped + marks for v in h[:2])})
    zs = sorted({rect[2], rect[3], *(v for h in clipped + marks for v in h[2:])})

    def solid(i: int, j: int) -> bool:
        if not (0 <= i < len(xs) - 1 and 0 <= j < len(zs) - 1):
            return False
        cx, cz = (xs[i] + xs[i + 1]) / 2, (zs[j] + zs[j + 1]) / 2
        return not any(h[0] < cx < h[1] and h[2] < cz < h[3] for h in clipped)

    out = MeshData()
    index: dict[tuple[int, int, int], int] = {}

    def v(i: int, j: int, top: int) -> int:
        key = (i, j, top)
        if key not in index:
            index[key] = len(out.verts)
            out.verts.append((xs[i], y1 if top else y0, zs[j]))
        return index[key]

    slots: list[int] = []
    for i in range(len(xs) - 1):
        for j in range(len(zs) - 1):
            if not solid(i, j):
                continue
            cx, cz = (xs[i] + xs[i + 1]) / 2, (zs[j] + zs[j + 1]) / 2
            inlay = any(m[0] < cx < m[1] and m[2] < cz < m[3] for m in marks)
            out.faces.append((v(i, j, 1), v(i, j + 1, 1), v(i + 1, j + 1, 1), v(i + 1, j, 1)))
            slots.append(int(inlay))
            out.faces.append((v(i, j, 0), v(i + 1, j, 0), v(i + 1, j + 1, 0), v(i, j + 1, 0)))
            if not solid(i - 1, j):
                out.faces.append((v(i, j, 0), v(i, j + 1, 0), v(i, j + 1, 1), v(i, j, 1)))
            if not solid(i + 1, j):
                out.faces.append((v(i + 1, j, 0), v(i + 1, j, 1), v(i + 1, j + 1, 1), v(i + 1, j + 1, 0)))
            if not solid(i, j - 1):
                out.faces.append((v(i, j, 0), v(i, j, 1), v(i + 1, j, 1), v(i + 1, j, 0)))
            if not solid(i, j + 1):
                out.faces.append((v(i, j + 1, 0), v(i + 1, j + 1, 0), v(i + 1, j + 1, 1), v(i, j + 1, 1)))
            slots.extend([0] * (len(out.faces) - len(slots)))
    out.slots = slots
    return out


def box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> MeshData:
    return slab((x0, x1, z0, z1), y0, y1)


def to_blender(v: Vec3) -> Vec3:
    x, y, z = (round(c, COORD_DECIMALS) + 0.0 for c in v)
    return (x, -z + 0.0, y)


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear(hex_colour: str) -> tuple[float, float, float]:
    r, g, b = (srgb_to_linear(int(hex_colour[i : i + 2], 16) / 255) for i in (1, 3, 5))
    return (r, g, b)


def make_material(token: str, name: str | None = None) -> bpy.types.Material:
    hex_colour, metallic, roughness, alpha = MATERIALS[token]
    rgb = hex_to_linear(hex_colour)
    mat = bpy.data.materials.new(name or token)
    bsdf = compat.principled_bsdf(mat)
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Alpha"].default_value = alpha
    if alpha < 1.0:
        compat.set_alpha_blend(mat)
    return mat


def make_mesh(name: str, data: MeshData, materials: list[bpy.types.Material]) -> bpy.types.Mesh:
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([to_blender(v) for v in data.verts], [], data.faces)
    for mat in materials:
        mesh.materials.append(mat)
    mesh.polygons.foreach_set("material_index", data.slots)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return mesh


def link(obj: bpy.types.Object, parent: bpy.types.Object | None = None) -> bpy.types.Object:
    bpy.context.scene.collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def add_mesh_object(
    name: str,
    data: MeshData,
    tokens: list[str],
    mats: dict[str, bpy.types.Material],
    parent: bpy.types.Object | None = None,
) -> bpy.types.Object:
    obj = link(bpy.data.objects.new(name, make_mesh(name, data, [mats[t] for t in tokens])), parent)
    obj["materialToken"] = tokens[0]
    if len(tokens) > 1:
        obj["decalToken"] = tokens[1]
    return obj


def run_main(main: Callable[[], None]) -> None:
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        sys.exit(1)
