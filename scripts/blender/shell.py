"""ASSET-01: build the Bundaran HI Bank Jakarta station shell headless and export GLB.

Usage: blender -b --factory-startup --python scripts/blender/shell.py -- <params.json> <out.glb>

Geometry is computed in the glTF frame (metres, +X north, +Y up, +Z east, origin = box centre on
the B2 platform finished floor) and mapped to Blender Z-up as (x, -z, y); the exporter's +Y-up
conversion maps it back. Every dimension comes from the params JSON (params/shell.yaml).
"""

import json
import math
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402

Vec3 = tuple[float, float, float]
Rect = tuple[float, float, float, float]  # x0, x1, z0, z1 in the glTF frame
Params = dict[str, Any]

# ../platform/docs/DESIGN.md "3D look" material table: sRGB base colour, metallic, roughness, alpha.
MATERIALS: dict[str, tuple[str, float, float, float]] = {
    "mat.wall-panel": ("#C9CCD1", 0.6, 0.35, 1.0),
    "mat.wall-white": ("#EEF0F2", 0.0, 0.6, 1.0),
    "mat.ceiling-baffle": ("#D7DADF", 0.8, 0.3, 1.0),
    "mat.ceiling-panel": ("#E3E5E8", 0.5, 0.4, 1.0),
    "mat.floor-concourse": ("#7A6A60", 0.0, 0.55, 1.0),
    "mat.floor-platform": ("#B9BCC4", 0.0, 0.5, 1.0),
    "mat.queue-line": ("#E8C25A", 0.0, 0.6, 1.0),
    "mat.psd-glass": ("#DDE6EC", 0.0, 0.05, 0.25),
    "mat.stainless": ("#B8BCC2", 1.0, 0.25, 1.0),
}

COORD_DECIMALS = 6


@dataclass
class MeshData:
    verts: list[Vec3] = field(default_factory=list)
    faces: list[tuple[int, ...]] = field(default_factory=list)
    slots: list[int] = field(default_factory=list)

    def extend(self, other: "MeshData", slot: int = 0) -> None:
        base = len(self.verts)
        self.verts.extend(other.verts)
        self.faces.extend(tuple(base + i for i in f) for f in other.faces)
        self.slots.extend([slot] * len(other.faces))


# ---------- pure geometry (glTF frame) ----------


def clip_rect(r: Rect, bounds: Rect) -> Rect | None:
    x0, x1 = max(r[0], bounds[0]), min(r[1], bounds[1])
    z0, z1 = max(r[2], bounds[2]), min(r[3], bounds[3])
    return (x0, x1, z0, z1) if x0 < x1 and z0 < z1 else None


def slab(rect: Rect, y0: float, y1: float, holes: list[Rect] | None = None) -> MeshData:
    """Closed slab over `rect` between y0 and y1 with rectangular through-voids, on a conforming grid."""
    clipped = [c for c in (clip_rect(h, rect) for h in holes or []) if c]
    xs = sorted({rect[0], rect[1], *(v for h in clipped for v in h[:2])})
    zs = sorted({rect[2], rect[3], *(v for h in clipped for v in h[2:])})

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

    for i in range(len(xs) - 1):
        for j in range(len(zs) - 1):
            if not solid(i, j):
                continue
            out.faces.append((v(i, j, 1), v(i, j + 1, 1), v(i + 1, j + 1, 1), v(i + 1, j, 1)))
            out.faces.append((v(i, j, 0), v(i + 1, j, 0), v(i + 1, j + 1, 0), v(i, j + 1, 0)))
            if not solid(i - 1, j):
                out.faces.append((v(i, j, 0), v(i, j + 1, 0), v(i, j + 1, 1), v(i, j, 1)))
            if not solid(i + 1, j):
                out.faces.append((v(i + 1, j, 0), v(i + 1, j, 1), v(i + 1, j + 1, 1), v(i + 1, j + 1, 0)))
            if not solid(i, j - 1):
                out.faces.append((v(i, j, 0), v(i, j, 1), v(i + 1, j, 1), v(i + 1, j, 0)))
            if not solid(i, j + 1):
                out.faces.append((v(i, j + 1, 0), v(i + 1, j + 1, 0), v(i + 1, j + 1, 1), v(i, j + 1, 1)))
    out.slots = [0] * len(out.faces)
    return out


def box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> MeshData:
    return slab((x0, x1, z0, z1), y0, y1)


def transformed(mesh: MeshData, cx: float, cy: float, cz: float, rotation_deg: float) -> MeshData:
    """Rotate about +Y by rotation_deg (0 = along +X), then translate."""
    a = math.radians(rotation_deg)
    c, s = math.cos(a), math.sin(a)
    verts = [(cx + x * c + z * s, cy + y, cz - x * s + z * c) for x, y, z in mesh.verts]
    return MeshData(verts, list(mesh.faces), list(mesh.slots))


def footprint(f: Params) -> Rect:
    a = math.radians(f["rotation_deg"])
    c, s = abs(math.cos(a)), abs(math.sin(a))
    hx = c * f["length"] / 2 + s * f["width"] / 2
    hz = s * f["length"] / 2 + c * f["width"] / 2
    return (f["x"] - hx, f["x"] + hx, f["z"] - hz, f["z"] + hz)


def needs_void(f: Params) -> bool:
    return f["kind"] in ("escalator", "stair", "lift")


def voids(p: Params, level: str) -> list[Rect]:
    """Platform-level ESC/STR/LFT voids pierce the B2 ceiling + B1 floor (LFT-1 spans B1-B2);
    concourse-level ESC/STR voids pierce the B1 ceiling slab towards the street."""
    return [footprint(f) for f in sorted(p["facilities"], key=lambda f: f["id"]) if f["level"] == level and needs_void(f)]


def level_ffl(p: Params, level: str) -> float:
    return p["levels"]["platform_ffl"] if level == "platform" else p["levels"]["concourse_ffl"]


# ---------- shell parts ----------


def inner(p: Params) -> tuple[float, float]:
    t = p["finishes"]["wall_thickness"]
    return p["box"]["length"] / 2 - t, p["box"]["width"] / 2 - t


def trackbed(p: Params, side: int) -> MeshData:
    hx, hz = inner(p)
    top = p["levels"]["platform_ffl"] - p["track"]["bed_depth"]
    z0, z1 = (-hz, 0.0) if side < 0 else (0.0, hz)
    return box(-hx, hx, top - p["levels"]["slab"], top, z0, z1)


def platform_floor(p: Params) -> MeshData:
    f, pf = p["finishes"], p["levels"]["platform_ffl"]
    hl, eo = p["platform"]["length"] / 2, p["platform"]["edge_offset"]
    out = MeshData()
    out.extend(box(-hl, hl, pf - p["track"]["bed_depth"], pf, -eo, eo), 0)
    inset, w, lift = f["queue_line_inset"], f["queue_line_width"], f["decal_lift"]
    for sign in (-1, 1):
        zc = sign * (eo - inset)
        out.extend(box(-hl, hl, pf, pf + lift, zc - w / 2, zc + w / 2), 1)
    return out


def platform_walls(p: Params) -> MeshData:
    lv, t = p["levels"], p["finishes"]["wall_thickness"]
    hl, hw = p["box"]["length"] / 2, p["box"]["width"] / 2
    y0 = lv["platform_ffl"] - p["track"]["bed_depth"] - lv["slab"]
    y1 = lv["concourse_ffl"] - lv["slab"]
    eo, co = p["platform"]["edge_offset"], p["track"]["centre_offset"]
    portal = 2 * co - eo
    out = MeshData()
    for sign in (-1, 1):
        out.extend(box(-hl, hl, y0, y1, *sorted((sign * (hw - t), sign * hw))))
        x0, x1 = sorted((sign * (hl - t), sign * hl))
        for z0, z1 in ((-(hw - t), -portal), (-eo, eo), (portal, hw - t)):
            if z0 < z1:
                out.extend(box(x0, x1, y0, y1, z0, z1))
    return out


def platform_ceiling(p: Params) -> MeshData:
    hx, hz = inner(p)
    y1 = p["levels"]["platform_ffl"] + p["levels"]["platform_height"]
    y0 = y1 - p["finishes"]["ceiling_panel_thickness"]
    return slab((-hx, hx, -hz, hz), y0, y1, voids(p, "platform"))


def concourse_floor(p: Params) -> MeshData:
    _, hz = inner(p)
    hl, cf = p["concourse"]["length"] / 2, p["levels"]["concourse_ffl"]
    return slab((-hl, hl, -hz, hz), cf - p["levels"]["slab"], cf, voids(p, "platform"))


def concourse_walls(p: Params) -> MeshData:
    lv, t = p["levels"], p["finishes"]["wall_thickness"]
    hl, hw = p["concourse"]["length"] / 2, p["box"]["width"] / 2
    y0, y1 = lv["concourse_ffl"], lv["concourse_ffl"] + lv["concourse_height"]
    out = MeshData()
    for sign in (-1, 1):
        out.extend(box(-hl, hl, y0, y1, *sorted((sign * (hw - t), sign * hw))))
        out.extend(box(*sorted((sign * (hl - t), sign * hl)), y0, y1, -(hw - t), hw - t))
    return out


def concourse_ceiling_y(p: Params) -> float:
    return p["levels"]["concourse_ffl"] + p["levels"]["concourse_height"]


def concourse_ceiling(p: Params) -> MeshData:
    t = p["finishes"]["wall_thickness"]
    hl, (_, hz) = p["concourse"]["length"] / 2 - t, inner(p)
    y0 = concourse_ceiling_y(p)
    return slab((-hl, hl, -hz, hz), y0, y0 + p["levels"]["slab"], voids(p, "concourse"))


def baffle_blade(p: Params) -> MeshData:
    c, f = p["concourse"]["ceiling"], p["finishes"]
    _, hz = inner(p)
    half = f["baffle_thickness"] / 2
    return box(-half, half, -c["baffle_depth"], 0.0, -hz, hz)


def baffle_positions(p: Params) -> list[float]:
    """Baffle centres along X at baffle_pitch; blades over a concourse ceiling void are left out."""
    c, f = p["concourse"]["ceiling"], p["finishes"]
    pitch, half = c["baffle_pitch"], f["baffle_thickness"] / 2
    limit = p["concourse"]["length"] / 2 - f["wall_thickness"]
    holes = voids(p, "concourse")
    out: list[float] = []
    i = 0
    while True:
        x = round(-limit + pitch / 2 + i * pitch, COORD_DECIMALS)
        if x + half > limit:
            return out
        if not any(h[0] < x + half and x - half < h[1] for h in holes):
            out.append(x)
        i += 1


def psd_rail(p: Params, side: int) -> MeshData:
    f, hl = p["finishes"], p["platform"]["length"] / 2
    eo = p["platform"]["edge_offset"]
    y0 = p["levels"]["platform_ffl"] + p["psd"]["height"]
    z0, z1 = sorted((side * eo, side * (eo - f["psd_rail_width"])))
    return box(-hl, hl, y0, y0 + f["psd_rail_depth"], z0, z1)


def stair_rise(p: Params, level: str) -> float:
    lv = p["levels"]
    if level == "platform":
        return lv["concourse_ffl"] - lv["platform_ffl"]
    return lv["concourse_height"] + lv["slab"]


def stair(p: Params, f: Params) -> MeshData:
    """Solid stepped block rising towards local +X over the footprint length."""
    rise = stair_rise(p, f["level"])
    n = math.ceil(rise / p["finishes"]["stair_riser_max"] - 1e-9)
    riser, tread = rise / n, f["length"] / n
    hl, hw = f["length"] / 2, f["width"] / 2
    local = MeshData()
    for i in range(n):
        local.extend(box(-hl + i * tread, -hl + (i + 1) * tread, 0.0, (i + 1) * riser, -hw, hw))
    return transformed(local, f["x"], level_ffl(p, f["level"]), f["z"], f["rotation_deg"])


def stairs(p: Params) -> MeshData:
    out = MeshData()
    for f in sorted(p["facilities"], key=lambda f: f["id"]):
        if f["kind"] == "stair":
            out.extend(stair(p, f))
    return out


def psd_anchors(p: Params) -> list[Params]:
    """PSD-1 on the -Z (west) track side, PSD-2 on +Z (east): centre of each platform-edge PSD line."""
    eo = p["platform"]["edge_offset"]
    return [
        {"id": "PSD-1", "kind": "psd", "level": "platform", "x": 0.0, "z": -eo, "rotation_deg": 0},
        {"id": "PSD-2", "kind": "psd", "level": "platform", "x": 0.0, "z": eo, "rotation_deg": 0},
    ]


# ---------- Blender side ----------


def to_blender(v: Vec3) -> Vec3:
    x, y, z = (round(c, COORD_DECIMALS) + 0.0 for c in v)
    return (x, -z + 0.0, y)


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def make_material(token: str) -> bpy.types.Material:
    hex_colour, metallic, roughness, alpha = MATERIALS[token]
    rgb = [srgb_to_linear(int(hex_colour[i : i + 2], 16) / 255) for i in (1, 3, 5)]
    mat = bpy.data.materials.new(token)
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


def add_mesh_object(name: str, data: MeshData, tokens: list[str], mats: dict[str, bpy.types.Material]) -> None:
    obj = link(bpy.data.objects.new(name, make_mesh(name, data, [mats[t] for t in tokens])))
    obj["materialToken"] = tokens[0]
    if len(tokens) > 1:
        obj["decalToken"] = tokens[1]


def add_baffles(p: Params, mats: dict[str, bpy.types.Material]) -> None:
    parent = link(bpy.data.objects.new("SHELL-baffles", None))
    parent.location = to_blender((0.0, concourse_ceiling_y(p), 0.0))
    parent["materialToken"] = "mat.ceiling-baffle"
    mesh = make_mesh("SHELL-baffle", baffle_blade(p), [mats["mat.ceiling-baffle"]])
    for i, x in enumerate(baffle_positions(p)):
        obj = link(bpy.data.objects.new(f"SHELL-baffle-{i:04d}", mesh), parent)
        obj.location = to_blender((x, 0.0, 0.0))
        obj["materialToken"] = "mat.ceiling-baffle"


def add_facility_empty(p: Params, f: Params) -> None:
    obj = link(bpy.data.objects.new(f["id"], None))
    obj.location = to_blender((f["x"], level_ffl(p, f["level"]), f["z"]))
    obj.rotation_euler = (0.0, 0.0, math.radians(f["rotation_deg"]))
    obj["facilityKind"] = f["kind"]
    obj["level"] = f["level"]


def build(p: Params) -> None:
    mats = {token: make_material(token) for token in MATERIALS}
    parts: list[tuple[str, MeshData, list[str]]] = [
        ("SHELL-trackbed-1", trackbed(p, -1), ["mat.floor-platform"]),
        ("SHELL-trackbed-2", trackbed(p, 1), ["mat.floor-platform"]),
        ("SHELL-platform-floor", platform_floor(p), ["mat.floor-platform", "mat.queue-line"]),
        ("SHELL-platform-walls", platform_walls(p), ["mat.wall-panel"]),
        ("SHELL-platform-ceiling", platform_ceiling(p), ["mat.ceiling-panel"]),
        ("SHELL-psd-rail-1", psd_rail(p, -1), ["mat.stainless"]),
        ("SHELL-psd-rail-2", psd_rail(p, 1), ["mat.stainless"]),
        ("SHELL-concourse-floor", concourse_floor(p), ["mat.floor-concourse"]),
        ("SHELL-concourse-walls", concourse_walls(p), ["mat.wall-white"]),
        ("SHELL-concourse-ceiling", concourse_ceiling(p), ["mat.ceiling-panel"]),
        ("SHELL-stairs", stairs(p), ["mat.floor-concourse"]),
    ]
    for name, data, tokens in parts:
        add_mesh_object(name, data, tokens, mats)
    add_baffles(p, mats)
    for f in sorted(p["facilities"] + psd_anchors(p), key=lambda f: f["id"]):
        add_facility_empty(p, f)


def parse_args(argv: list[str]) -> tuple[Path, Path]:
    args = argv[argv.index("--") + 1 :] if "--" in argv else []
    if len(args) != 2:
        raise SystemExit("usage: blender -b --python scripts/blender/shell.py -- <params.json> <out.glb>")
    return Path(args[0]), Path(args[1])


def main() -> None:
    params_path, out_path = parse_args(sys.argv)
    params: Params = json.loads(params_path.read_text(encoding="utf-8"))
    compat.reset_scene()
    build(params)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    compat.export_glb(str(out_path.resolve()))
    print(f"shell: wrote {out_path} (Blender {compat.blender_version()})")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        sys.exit(1)
