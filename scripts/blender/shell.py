"""ASSET-01: build the Bundaran HI Bank Jakarta station shell headless and export GLB.

Usage: blender -b --factory-startup --python scripts/blender/shell.py -- <params.json> <out.glb>

Geometry is computed in the glTF frame (metres, +X north, +Y up, +Z east, origin = box centre on
the B2 platform finished floor) and mapped to Blender Z-up as (x, -z, y); the exporter's +Y-up
conversion maps it back. Every dimension comes from the params JSON (params/shell.yaml).
"""

import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402
from common import COORD_DECIMALS, MATERIALS, MeshData, Rect, add_mesh_object, box, link, make_material, make_mesh, run_main, slab, to_blender  # noqa: E402

Params = dict[str, Any]

SHELL_MATERIALS = tuple(t for t in MATERIALS if t != "mat.train-body")


# ---------- pure geometry (glTF frame) ----------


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
    mats = {token: make_material(token) for token in SHELL_MATERIALS}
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
    run_main(main)
