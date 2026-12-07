"""ASSET-01: build the Bundaran HI Bank Jakarta station shell headless and export GLB.

Usage: blender -b --factory-startup --python scripts/blender/shell.py -- <params.json> <out.glb>

Geometry is computed in the glTF frame (metres, +X north, +Y up, +Z east, origin = platform centre on
the B2 platform finished floor; the box is centred on box.centre_x) and mapped to Blender Z-up as (x, -z, y); the exporter's +Y-up
conversion maps it back. Every dimension comes from the params JSON (params/shell.yaml).
Also writes lightmap-<level>.png next to <out.glb> (bake.py); `make shell` then embeds them
(scripts/lightmap.ts).
"""

import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402
from bake import bake_lightmaps  # noqa: E402
from common import COORD_DECIMALS, MATERIALS, MeshData, Rect, add_mesh_object, box, link, make_material, make_mesh, run_main, slab, srgb_to_linear, to_blender  # noqa: E402

Params = dict[str, Any]

SHELL_MATERIALS = tuple(t for t in MATERIALS if t not in ("mat.train-body", "mat.sign-panel"))
LED_TOKEN = "mat.led-strip"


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


def box_x(p: Params) -> tuple[float, float]:
    """Inner faces of the box end walls along X (the box is centred on box.centre_x, not on x = 0)."""
    c, h = p["box"]["centre_x"], p["box"]["length"] / 2 - p["finishes"]["wall_thickness"]
    return c - h, c + h


def inner_z(p: Params) -> float:
    return p["box"]["width"] / 2 - p["finishes"]["wall_thickness"]


def street_rise(p: Params) -> float:
    return p["levels"]["street_datum"] - p["levels"]["concourse_ffl"]


def open_rects(p: Params) -> list[Rect]:
    """Public concourse rects (params concourse.public) plus any entrance passage rects, sorted; they must not
    overlap and must form one connected area (a rect touches another along an edge of positive length)."""
    rects = sorted(public_rects(p) + passage_rects(p))
    for i, a in enumerate(rects):
        for b in rects[i + 1 :]:
            if overlap(a[0], a[1], b[0], b[1]) > EPS and overlap(a[2], a[3], b[2], b[3]) > EPS:
                raise RuntimeError(f"open rects {a} and {b} overlap")
    seen, todo = {0}, [0]
    while todo:
        a = rects[todo.pop()]
        for j, b in enumerate(rects):
            if j not in seen and touches(a, b):
                seen.add(j)
                todo.append(j)
    if len(seen) != len(rects):
        raise RuntimeError(f"open rects are not connected: {[r for j, r in enumerate(rects) if j not in seen]}")
    return rects


EPS = 1e-6


def overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return min(a1, b1) - max(a0, b0)


def touches(a: Rect, b: Rect) -> bool:
    on_x = abs(a[1] - b[0]) < EPS or abs(b[1] - a[0]) < EPS
    on_z = abs(a[3] - b[2]) < EPS or abs(b[3] - a[2]) < EPS
    return (on_x and overlap(a[2], a[3], b[2], b[3]) > EPS) or (on_z and overlap(a[0], a[1], b[0], b[1]) > EPS)


def subtract(span: tuple[float, float], cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = [span]
    for c0, c1 in cuts:
        out = [q for a, b in out for q in (((a, b),) if c1 <= a or b <= c0 else ((a, c0), (c1, b))) if q[1] - q[0] > EPS]
    return out


def wall_footprints(rects: list[Rect], skip_lines: list[tuple[str, float]], t: float) -> list[Rect]:
    return [w for w, _ in owned_wall_footprints(rects, skip_lines, t)]


def owned_wall_footprints(rects: list[Rect], skip_lines: list[tuple[str, float]], t: float) -> list[tuple[Rect, Rect]]:
    """(wall, rect it bounds) pairs. Plan footprints of the walls round the union of `rects`, t thick, placed outside it: every rect edge minus the
    intervals it shares with a neighbour on its outer side; edges on a skip line (x or z = value, the box inner
    faces) are left out. Walls along Z own the corners: a wall along X reaches t past a convex corner to close it
    and stops t short of an inside corner, where the neighbour's wall along Z stands. Raises if two walls overlap."""

    def inside(x: float, z: float) -> bool:
        return any(r[0] < x < r[1] and r[2] < z < r[3] for r in rects)

    def skipped(axis: str, v: float) -> bool:
        return any(a == axis and abs(v - w) < EPS for a, w in skip_lines)

    def end_shift(x: float, z: float, out_dir: int) -> float:
        """+t past a convex corner, -t at an inside corner, 0 where the wall runs on along a neighbour."""
        if inside(x, z + out_dir * EPS):
            return -t
        return t if not inside(x, z - out_dir * EPS) else 0.0

    out: list[tuple[Rect, Rect]] = []
    for r in rects:
        x0, x1, z0, z1 = r
        for z, out_dir in ((z0, -1), (z1, 1)):
            if skipped("z", z):
                continue
            cuts = [(o[0], o[1]) for o in rects if o is not r and abs((o[3] if out_dir < 0 else o[2]) - z) < EPS]
            for a, b in subtract((x0, x1), cuts):
                out.append(((a - end_shift(a - EPS, z, out_dir), b + end_shift(b + EPS, z, out_dir), *sorted((z, z + out_dir * t))), r))
        for x, out_dir in ((x0, -1), (x1, 1)):
            if skipped("x", x):
                continue
            cuts = [(o[2], o[3]) for o in rects if o is not r and abs((o[1] if out_dir < 0 else o[0]) - x) < EPS]
            for a, b in subtract((z0, z1), cuts):
                out.append(((*sorted((x, x + out_dir * t)), a, b), r))
    for i, (a, _) in enumerate(out):
        for b, _ in out[i + 1 :]:
            if overlap(a[0], a[1], b[0], b[1]) > EPS and overlap(a[2], a[3], b[2], b[3]) > EPS:
                raise RuntimeError(f"boundary walls {a} and {b} overlap")
    return out


def boundary_walls(rects: list[Rect], skip_lines: list[tuple[str, float]], t: float, y0: float, y1: float) -> MeshData:
    return wall_boxes(wall_footprints(rects, skip_lines, t), y0, y1)


def wall_boxes(footprints: list[Rect], y0: float, y1: float) -> MeshData:
    out = MeshData()
    for x0, x1, z0, z1 in footprints:
        out.extend(box(x0, x1, y0, y1, z0, z1))
    return out


def public_and_passage_walls(p: Params) -> tuple[list[Rect], list[Rect]]:
    """Wall footprints round the union of the public rects and every passage rect (joins stay open), split into
    those bounding a public rect and those bounding a passage rect; the box inner faces are left to the box walls."""
    hz = inner_z(p)
    passages = set(passage_rects(p))
    owned = owned_wall_footprints(open_rects(p), [("z", -hz), ("z", hz)], p["finishes"]["wall_thickness"])
    return [w for w, r in owned if r not in passages], [w for w, r in owned if r in passages]


def rail_top(p: Params) -> float:
    return p["levels"]["platform_ffl"] - p["track"]["bed_depth"]


def trackbed_top(p: Params) -> float:
    """Rails stand on the slab track, which stands on the trackbed: rail top stays at -bed_depth."""
    t = p["track"]
    return rail_top(p) - t["rail_height"] - t["slab_thickness"]


def trackbed(p: Params, side: int) -> MeshData:
    """Trackbed (slot 0) plus the slab track along the whole box (slot 1), centred on the track centreline."""
    x0, x1 = box_x(p)
    hz = inner_z(p)
    t = p["track"]
    top = trackbed_top(p)
    z0, z1 = (-hz, 0.0) if side < 0 else (0.0, hz)
    out = box(x0, x1, top - p["levels"]["slab"], top, z0, z1)
    zc = side * t["centre_offset"]
    out.extend(box(x0, x1, top, top + t["slab_thickness"], zc - t["slab_width"] / 2, zc + t["slab_width"] / 2), slot=1)
    return out


def rails(p: Params) -> MeshData:
    """Two rails per track (head + web, no foot) on the slab track, gauge = inner head faces, whole box length."""
    x0, x1 = box_x(p)
    t = p["track"]
    y1 = rail_top(p)
    y0 = y1 - t["rail_height"]
    head_bottom = y1 - t["rail_head_depth"]
    out = MeshData()
    for side in (-1, 1):
        for rail in (-1, 1):
            zc = side * t["centre_offset"] + rail * (t["gauge"] + t["rail_head_width"]) / 2
            out.extend(box(x0, x1, head_bottom, y1, zc - t["rail_head_width"] / 2, zc + t["rail_head_width"] / 2))
            out.extend(box(x0, x1, y0, head_bottom, zc - t["rail_web_width"] / 2, zc + t["rail_web_width"] / 2))
    return out


def platform_floor(p: Params) -> MeshData:
    f, pf = p["finishes"], p["levels"]["platform_ffl"]
    hl, eo = p["platform"]["length"] / 2, p["platform"]["edge_offset"]
    inset, w = f["queue_line_inset"], f["queue_line_width"]
    lines = [(-hl, hl, zc - w / 2, zc + w / 2) for zc in (sign * (eo - inset) for sign in (-1, 1))]
    return slab((-hl, hl, -eo, eo), trackbed_top(p), pf, inlays=lines)


def platform_walls(p: Params) -> MeshData:
    lv = p["levels"]
    y0 = trackbed_top(p) - lv["slab"]
    y1 = lv["concourse_ffl"] - lv["slab"]
    eo, co = p["platform"]["edge_offset"], p["track"]["centre_offset"]
    portal = 2 * co - eo
    hz = inner_z(p)
    out = MeshData()
    for zs in box_shell(p):
        out.extend(box(*outer_x(p), y0, y1, *zs))
    for xs in end_walls_x(p):
        for z0, z1 in ((-hz, -portal), (-eo, eo), (portal, hz)):
            if z0 < z1:
                out.extend(box(*xs, y0, y1, z0, z1))
    out.extend(partition(p))
    return out


def outer_x(p: Params) -> tuple[float, float]:
    c, h = p["box"]["centre_x"], p["box"]["length"] / 2
    return c - h, c + h


def box_shell(p: Params) -> list[tuple[float, float]]:
    """Z ranges of the two long box walls (-Z, +Z), wall_thickness thick inside the outer faces."""
    hz, hw = inner_z(p), p["box"]["width"] / 2
    return [(-hw, -hz), (hz, hw)]


def end_walls_x(p: Params) -> list[tuple[float, float]]:
    (o0, o1), (i0, i1) = outer_x(p), box_x(p)
    return [(o0, i0), (i1, o1)]


def partition_spans(p: Params) -> list[tuple[float, float]]:
    """X spans of the centreline partition over the platform minus end_margin at each end, end_clearance clear of
    every platform-level facility footprint that it would run into; spans shorter than min_segment are dropped."""
    q = p["partition"]
    reach = p["platform"]["length"] / 2 - q["end_margin"]
    c, h = q["end_clearance"], q["thickness"] / 2
    holes = [(r[0] - c, r[1] + c, r[2], r[3]) for r in (footprint(f) for f in p["facilities"] if f["level"] == "platform")]
    return [(a, b) for a, b in clear_spans(-reach, reach, -h, h, holes) if b - a >= q["min_segment"]]


def partition(p: Params) -> MeshData:
    q, lv = p["partition"], p["levels"]
    h = q["thickness"] / 2
    y0 = lv["platform_ffl"]
    y1 = y0 + lv["platform_height"] - p["finishes"]["ceiling_panel_thickness"]
    out = MeshData()
    for a, b in partition_spans(p):
        out.extend(box(a, b, y0, y1, -h, h))
    return out


def partition_mirrors(p: Params) -> MeshData:
    """Mirror panels on both faces of every partition span, centred in it at mirror_width + mirror_gap pitch."""
    q, y0 = p["partition"], p["levels"]["platform_ffl"]
    h, w, gap = q["thickness"] / 2, q["mirror_width"], q["mirror_gap"]
    out = MeshData()
    for a, b in partition_spans(p):
        n = math.floor((b - a - gap) / (w + gap))
        start = (a + b) / 2 - (n * (w + gap) - gap) / 2
        for i in range(n):
            x0 = start + i * (w + gap)
            for side in (-1, 1):
                zs = sorted((side * h, side * (h + q["mirror_thickness"])))
                out.extend(box(x0, x0 + w, y0 + q["mirror_bottom"], y0 + q["mirror_top"], *zs))
    return out


def platform_ceiling(p: Params) -> MeshData:
    hz = inner_z(p)
    y1 = p["levels"]["platform_ffl"] + p["levels"]["platform_height"]
    y0 = y1 - p["finishes"]["ceiling_panel_thickness"]
    return slab((*box_x(p), -hz, hz), y0, y1, voids(p, "platform"))


def concourse_floor(p: Params) -> MeshData:
    hz, cf = inner_z(p), p["levels"]["concourse_ffl"]
    return slab((*box_x(p), -hz, hz), cf - p["levels"]["slab"], cf, voids(p, "platform"))


def wall_with_holes(rect: Rect, z0: float, z1: float, holes: list[Rect]) -> MeshData:
    """Wall in the XY plane over rect (x0, x1, y0, y1), z0..z1 thick, with rectangular openings (x0, x1, y0, y1):
    common.slab on a conforming grid with its axes swapped, so the wall keeps one lightmap patch round a hole."""
    plate = slab(rect, z0, z1, holes)
    return MeshData([(x, z, y) for x, y, z in plate.verts], plate.faces, plate.slots)


def door_span(p: Params) -> tuple[float, float]:
    d = p["staff_door"]
    return d["x"] - d["width"] / 2, d["x"] + d["width"] / 2


def concourse_walls(p: Params) -> MeshData:
    """Box walls (slot 0) with the passage mouths, the staff door hole and its dark reveal (slot 1), the walls round
    the public concourse (the back of house behind them is closed, no interiors) and the ticket office room."""
    lv = p["levels"]
    hw, hz = p["box"]["width"] / 2, inner_z(p)
    x0, x1 = outer_x(p)
    y0, y1 = lv["concourse_ffl"], concourse_ceiling_y(p)
    d = p["staff_door"]
    d0, d1 = door_span(p)
    if not (any(r[0] < d0 and d1 < r[1] and abs(r[2 if d["wall_side"] < 0 else 3] - d["wall_side"] * hz) < EPS for r in open_rects(p)) and d["height"] < lv["concourse_height"]):
        raise RuntimeError("staff_door must fit inside a box wall of a public concourse rect")
    out = MeshData()
    for sign, zs in zip((-1, 1), box_shell(p)):
        holes = [(a, b, y0, y1) for side, a, b in passage_mouths(p) if side == sign]
        if sign == d["wall_side"]:
            holes.append((d0, d1, y0, y0 + d["height"]))
            out.extend(box(d0, d1, y0, y0 + d["height"], *sorted((sign * hw, sign * (hw - d["reveal_depth"])))), slot=1)
        out.extend(wall_with_holes((x0, x1, y0, y1), zs[0], zs[1], holes))
    for xs in end_walls_x(p):
        out.extend(box(*xs, y0, y1, -hz, hz))
    out.extend(wall_boxes(public_and_passage_walls(p)[0], y0, y1))
    out.extend(ticket_office_walls(p))
    return out


def office_frame(p: Params) -> tuple[float, float, float, float, float]:
    """x0, x1, the box wall inner face z_in, the office front face z_front, and the inward sign."""
    o = p["ticket_office"]
    hz = inner_z(p)
    side = o["wall_side"]
    z_in = side * hz
    return o["x"] - o["width"] / 2, o["x"] + o["width"] / 2, z_in, z_in - side * o["depth"], -side


def ticket_office_walls(p: Params) -> MeshData:
    """Room against the box wall: two side walls and a front wall with a counter-height sill, a window opening
    between jambs and a head up to the ceiling."""
    o, lv = p["ticket_office"], p["levels"]
    x0, x1, z_in, z_front, inward = office_frame(p)
    if not (any(r[0] < x0 and x1 < r[1] and r[2] <= min(z_in, z_front) and max(z_in, z_front) <= r[3] for r in open_rects(p)) and o["counter_height"] + o["counter_thickness"] < o["window_top"] < lv["concourse_height"]):
        raise RuntimeError("ticket_office must fit a public concourse rect: counter below window_top below the ceiling")
    y0, y1 = lv["concourse_ffl"], lv["concourse_ffl"] + lv["concourse_height"]
    wt, jb = o["wall_thickness"], o["jamb_width"]
    zf = sorted((z_front, z_front - inward * wt))
    room = sorted((z_front, z_in))
    out = MeshData()
    out.extend(box(x0, x0 + wt, y0, y1, *room))
    out.extend(box(x1 - wt, x1, y0, y1, *room))
    out.extend(box(x0 + wt, x1 - wt, y0, y0 + o["counter_height"], *zf))
    out.extend(box(x0 + wt, x1 - wt, y0 + o["window_top"], y1, *zf))
    out.extend(box(x0 + wt, x0 + jb, y0 + o["counter_height"], y0 + o["window_top"], *zf))
    out.extend(box(x1 - jb, x1 - wt, y0 + o["counter_height"], y0 + o["window_top"], *zf))
    return out


def ticket_office_glass(p: Params) -> MeshData:
    o, y0 = p["ticket_office"], p["levels"]["concourse_ffl"]
    x0, x1, _, z_front, inward = office_frame(p)
    zc, g = z_front - inward * o["wall_thickness"] / 2, p["railings"]["glass_thickness"] / 2
    return box(x0 + o["jamb_width"], x1 - o["jamb_width"], y0 + o["counter_height"] + o["counter_thickness"], y0 + o["window_top"], zc - g, zc + g)


def ticket_office_counter(p: Params) -> MeshData:
    """Counter top through the window: counter_depth out into the concourse and as far into the office."""
    o, y0 = p["ticket_office"], p["levels"]["concourse_ffl"]
    x0, x1, _, z_front, inward = office_frame(p)
    zs = sorted((z_front + inward * o["counter_depth"], z_front - inward * (o["wall_thickness"] + o["counter_depth"])))
    return box(x0 + o["jamb_width"], x1 - o["jamb_width"], y0 + o["counter_height"], y0 + o["counter_height"] + o["counter_thickness"], *zs)


def staff_door_frame(p: Params) -> MeshData:
    d, y0 = p["staff_door"], p["levels"]["concourse_ffl"]
    hz = inner_z(p)
    d0, d1 = door_span(p)
    fw, side = d["frame_width"], d["wall_side"]
    zs = sorted((side * hz, side * (hz - d["frame_depth"])))
    out = MeshData()
    out.extend(box(d0 - fw, d0, y0, y0 + d["height"], *zs))
    out.extend(box(d1, d1 + fw, y0, y0 + d["height"], *zs))
    out.extend(box(d0 - fw, d1 + fw, y0 + d["height"], y0 + d["height"] + fw, *zs))
    return out


def concourse_ceiling_y(p: Params) -> float:
    return p["levels"]["concourse_ffl"] + p["levels"]["concourse_height"]


def concourse_ceiling(p: Params) -> MeshData:
    hz, y0 = inner_z(p), concourse_ceiling_y(p)
    return slab((*box_x(p), -hz, hz), y0, y0 + p["levels"]["slab"], voids(p, "concourse"))


def public_rects(p: Params) -> list[Rect]:
    return sorted((r["x0"], r["x1"], r["z0"], r["z1"]) for r in p["concourse"]["public"])


def baffle_blade(p: Params, r: Rect) -> MeshData:
    """One blade spanning public rect r across Z."""
    c, f = p["concourse"]["ceiling"], p["finishes"]
    half = f["baffle_thickness"] / 2
    return box(-half, half, -c["baffle_depth"], 0.0, r[2], r[3])


def baffle_positions(p: Params, r: Rect) -> list[float]:
    """Baffle centres along X over public rect r at baffle_pitch; blades over a concourse ceiling void are left out."""
    c, f = p["concourse"]["ceiling"], p["finishes"]
    pitch, half = c["baffle_pitch"], f["baffle_thickness"] / 2
    holes = voids(p, "concourse")
    out: list[float] = []
    i = 0
    while True:
        x = round(r[0] + pitch / 2 + i * pitch, COORD_DECIMALS)
        if x + half > r[1]:
            return out
        if not any(h[0] < x + half and x - half < h[1] and h[2] < r[3] and r[2] < h[3] for h in holes):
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
    return street_rise(p)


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


def side_setback(p: Params, f: Params, side: int) -> float:
    """railings.setback, or half the floor strip to a concourse stair block beside the void on that side
    (STR-C1 sits 0.1 m from the STR-P2 void), so the rail stays on the floor and clear of the block."""
    v = footprint(f)
    edge = v[3] if side > 0 else v[2]
    gaps = [
        (s[2] - edge) if side > 0 else (edge - s[3])
        for s in (footprint(c) for c in p["facilities"] if c["level"] == "concourse" and c["kind"] == "stair")
        if s[0] < v[1] and v[0] < s[1]
    ]
    gaps = [d for d in gaps if d >= 0]
    return min([p["railings"]["setback"], *(d / 2 for d in gaps)])


def railing_parts(p: Params, f: Params) -> tuple[MeshData, MeshData]:
    """Glass panels and top rail round one concourse-floor void, set back outside its edge: both long sides
    and the local -X end; the local +X end (escalator upper landing / stair top) stays open."""
    # shortcut: side clearance is computed in world Z, valid for rotation 0 only; generalise if a void turns.
    if f["rotation_deg"] != 0:
        raise RuntimeError(f"{f['id']}: railings support rotation_deg 0 only")
    r = p["railings"]
    g, w = r["glass_thickness"] / 2, r["rail_width"] / 2
    hl, hw = f["length"] / 2, f["width"] / 2
    ex = hl + r["setback"]
    z_lo, z_hi = -hw - side_setback(p, f, -1), hw + side_setback(p, f, 1)
    if min(z_hi - hw, -hw - z_lo) < w:
        raise RuntimeError(f"{f['id']}: no room for the railing rail ({r['rail_width']} m) beside the void")
    under, top = r["height"] - r["rail_depth"], r["height"]
    glass, rail = MeshData(), MeshData()
    for zc in (z_lo, z_hi):
        glass.extend(box(-ex, hl, 0.0, under, zc - g, zc + g))
        rail.extend(box(-ex - w, hl, under, top, zc - w, zc + w))
    glass.extend(box(-ex - g, -ex + g, 0.0, under, z_lo, z_hi))
    rail.extend(box(-ex - w, -ex + w, under, top, z_lo + w, z_hi - w))
    y = p["levels"]["concourse_ffl"]
    return tuple(transformed(m, f["x"], y, f["z"], f["rotation_deg"]) for m in (glass, rail))  # type: ignore[return-value]


def shell_glass(p: Params) -> MeshData:
    out = railings(p)[0]
    out.extend(ticket_office_glass(p))
    return out


def shell_steel(p: Params) -> MeshData:
    out = railings(p)[1]
    out.extend(ticket_office_counter(p))
    out.extend(staff_door_frame(p))
    return out


def railings(p: Params) -> tuple[MeshData, MeshData]:
    """Railings round every ESC-P / STR-P void in the concourse floor (LFT-1 is enclosed by its shaft)."""
    glass, rail = MeshData(), MeshData()
    for f in sorted(p["facilities"], key=lambda f: f["id"]):
        if f["level"] == "platform" and f["kind"] in ("escalator", "stair"):
            g, r = railing_parts(p, f)
            glass.extend(g)
            rail.extend(r)
    return glass, rail


def stairs(p: Params) -> MeshData:
    """STR-C / STR-P facilities plus the plain street stairs (concourse floor to the street, no facility ID)."""
    out = MeshData()
    for f in sorted(p["facilities"], key=lambda f: f["id"]):
        if f["kind"] == "stair":
            out.extend(stair(p, f))
    for s in p["street_stairs"]:
        out.extend(stair(p, {**s, "level": "concourse"}))
    return out


def clear_spans(x0: float, x1: float, z0: float, z1: float, holes: list[Rect]) -> list[tuple[float, float]]:
    """X spans of the strip [x0, x1] x [z0, z1] that do not cross any hole."""
    cuts = sorted((max(h[0], x0), min(h[1], x1)) for h in holes if h[2] < z1 and z0 < h[3] and h[0] < x1 and x0 < h[1])
    spans: list[tuple[float, float]] = []
    start = x0
    for a, b in cuts:
        if a > start:
            spans.append((start, a))
        start = max(start, b)
    if start < x1:
        spans.append((start, x1))
    return spans


def strip_row(p: Params, x0: float, x1: float, zc: float, y_top: float, holes: list[Rect]) -> MeshData:
    led = p["lighting"]["led"]
    z0, z1 = zc - led["width"] / 2, zc + led["width"] / 2
    out = MeshData()
    for a, b in clear_spans(x0, x1, z0, z1, holes):
        out.extend(box(a, b, y_top - led["depth"], y_top, z0, z1))
    return out


def led_strips(p: Params) -> MeshData:
    """DESIGN "3D look" Lighting: LED strips under the platform ceiling along both platform edges and
    rows under the concourse baffles over each public rect that contains them, interrupted over ceiling voids."""
    led = p["lighting"]["led"]
    out = MeshData()
    hl = p["platform"]["length"] / 2
    platform_y = p["levels"]["platform_ffl"] + p["levels"]["platform_height"] - p["finishes"]["ceiling_panel_thickness"]
    for sign in (-1, 1):
        zc = sign * (p["platform"]["edge_offset"] - led["platform_edge_inset"])
        out.extend(strip_row(p, -hl, hl, zc, platform_y, voids(p, "platform")))
    concourse_y = concourse_ceiling_y(p) - p["concourse"]["ceiling"]["baffle_depth"]
    for zc in led["concourse_rows_z"]:
        for r in public_rects(p):
            if r[2] < zc - led["width"] / 2 and zc + led["width"] / 2 < r[3]:
                out.extend(strip_row(p, r[0], r[1], zc, concourse_y, voids(p, "concourse")))
    return out


def kelvin_to_srgb(kelvin: float) -> tuple[float, float, float]:
    """Blackbody colour temperature to sRGB (0..1), Tanner Helland's fit to Mitchell Charity's
    blackbody table: https://tannerhelland.com/2012/09/18/convert-temperature-rgb-algorithm-code.html
    (5000 K -> #FFE4CE, 6500 K -> #FFFEFA)."""
    t = kelvin / 100

    def clamp(v: float) -> float:
        return min(255.0, max(0.0, v)) / 255

    if t <= 66:
        r = 255.0
        g = 99.4708025861 * math.log(t) - 161.1195681661
    else:
        r = 329.698727446 * (t - 60) ** -0.1332047592
        g = 288.1221695283 * (t - 60) ** -0.0755148492
    if t >= 66:
        b = 255.0
    elif t <= 19:
        b = 0.0
    else:
        b = 138.5177312231 * math.log(t - 10) - 305.0447927307
    return (clamp(r), clamp(g), clamp(b))


def psd_anchors(p: Params) -> list[Params]:
    """PSD-1 on the -Z (west) track side, PSD-2 on +Z (east): centre of each platform-edge PSD line."""
    eo = p["platform"]["edge_offset"]
    return [
        {"id": "PSD-1", "kind": "psd", "level": "platform", "x": 0.0, "z": -eo, "rotation_deg": 0},
        {"id": "PSD-2", "kind": "psd", "level": "platform", "x": 0.0, "z": eo, "rotation_deg": 0},
    ]


def entrance_anchors(p: Params) -> list[Params]:
    """ENT-<letter> street anchors (params/shell.yaml entrances) at y = levels.street_datum."""
    y = p["levels"]["street_datum"]
    return [{"id": e["id"], "kind": "entrance", "level": "street", "x": e["x"], "y": y, "z": e["z"], "rotation_deg": e["rotation_deg"]} for e in p["entrances"]]


# ---------- entrances: passages, wells, canopies, street lifts ----------


def rect_of(r: Params) -> Rect:
    return (r["x0"], r["x1"], r["z0"], r["z1"])


def passage_rects(p: Params, letters: str | None = None) -> list[Rect]:
    """Passage rects of every entrance (or of the entrances ENT-<letter> for each letter in `letters`), sorted."""
    return sorted(rect_of(q) for e in p["entrances"] if letters is None or e["id"][-1] in letters for q in e.get("passage", []))


def passage_mouths(p: Params) -> list[tuple[int, float, float]]:
    """(wall side -1 / 1, x0, x1) of each opening in a long box wall where a passage rect runs out through it; the
    opening is wall_thickness wider on each side, where the passage's side walls cross the box wall."""
    hz, t = inner_z(p), p["finishes"]["wall_thickness"]
    out = []
    for x0, x1, z0, z1 in passage_rects(p):
        if z0 <= hz + EPS and z1 > hz + EPS:
            out.append((1, x0 - t, x1 + t))
        if z1 >= -hz - EPS and z0 < -hz - EPS:
            out.append((-1, x0 - t, x1 + t))
    return sorted(out)


def outside_box(p: Params, r: Rect) -> list[Rect]:
    """The parts of rect r beyond the long box walls' inner faces (the box has its own floor and ceiling)."""
    hz = inner_z(p)
    parts = [(r[0], r[1], max(r[2], hz), r[3]), (r[0], r[1], r[2], min(r[3], -hz))]
    return [q for q in parts if q[3] - q[2] > EPS]


def street_lift_footprints(p: Params) -> list[Rect]:
    return [footprint(s) for s in p["street_lifts"]]


def wells(p: Params) -> list[Rect]:
    return sorted(rect_of(w) for e in p["entrances"] for w in e.get("wells", []))


def canopy_posts(p: Params, c: Rect) -> list[Rect]:
    """One square post in each corner of canopy rect c."""
    w = p["entrance"]["canopy_post"]
    return [(x, x + w, z, z + w) for x in (c[0], c[1] - w) for z in (c[2], c[3] - w)]


def contains(outer: Rect, inner: Rect) -> bool:
    return outer[0] <= inner[0] + EPS and inner[1] <= outer[1] + EPS and outer[2] <= inner[2] + EPS and inner[3] <= outer[3] + EPS


def covered(r: Rect, rects: list[Rect]) -> bool:
    """r lies inside the union of `rects` (which do not overlap, open_rects): their overlaps with r add up to r."""
    area = sum(max(0.0, overlap(r[0], r[1], q[0], q[1])) * max(0.0, overlap(r[2], r[3], q[2], q[3])) for q in rects)
    return abs(area - (r[1] - r[0]) * (r[3] - r[2])) < EPS


def intersects(a: Rect, b: Rect) -> bool:
    return overlap(a[0], a[1], b[0], b[1]) > EPS and overlap(a[2], a[3], b[2], b[3]) > EPS


def check_entrances(p: Params) -> None:
    """Every concourse-level escalator / stair and street stair lies inside exactly one well, of its own entrance for
    a street stair; every well and canopy lies inside its entrance's passage rects; every street lift inside the
    passages of its entrances and clear of the wells; no canopy post stands in a well. Raises RuntimeError."""
    owner = {rect_of(w): e["id"] for e in p["entrances"] for w in e.get("wells", [])}
    for e in p["entrances"]:
        rects = passage_rects(p, e["id"][-1])
        for kind in ("wells", "canopies"):
            for r in e.get(kind, []):
                if not covered(rect_of(r), rects):
                    raise RuntimeError(f"{e['id']}: {kind} rect {rect_of(r)} is not inside its passage rects")
        for c in e.get("canopies", []):
            for post in canopy_posts(p, rect_of(c)):
                if any(intersects(post, w) for w in wells(p)):
                    raise RuntimeError(f"{e['id']}: canopy post {post} stands in a well")
    circulation = [(f["id"], footprint(f), None) for f in p["facilities"] if f["level"] == "concourse" and f["kind"] in ("escalator", "stair")]
    circulation += [(f"street stair {s['entrance']}", footprint(s), f"ENT-{s['entrance']}") for s in p["street_stairs"]]
    for name, fp, entrance in circulation:
        hits = [w for w in owner if contains(w, fp)]
        if len(hits) != 1 or (entrance is not None and owner[hits[0]] != entrance):
            raise RuntimeError(f"{name}: footprint {fp} must lie inside exactly one well{' of ' + entrance if entrance else ''} (inside {len(hits)})")
    for s in p["street_lifts"]:
        fp = footprint(s)
        if not covered(fp, passage_rects(p, s["entrance"])) or any(intersects(fp, w) for w in wells(p)):
            raise RuntimeError(f"street lift {s['entrance']}: footprint {fp} must lie inside its entrances' passage rects, clear of the wells")


def passage_floor(p: Params) -> MeshData:
    cf = p["levels"]["concourse_ffl"]
    out = MeshData()
    for r in passage_rects(p):
        for q in outside_box(p, r):
            out.extend(slab(q, cf - p["levels"]["slab"], cf))
    return out


def passage_ceiling(p: Params) -> MeshData:
    """Ceiling slab at the concourse ceiling height over the passages outside the box, open over the wells and
    the street lifts."""
    y0 = concourse_ceiling_y(p)
    out = MeshData()
    for r in passage_rects(p):
        for q in outside_box(p, r):
            out.extend(slab(q, y0, y0 + p["levels"]["slab"], wells(p) + street_lift_footprints(p)))
    return out


def passage_walls(p: Params) -> MeshData:
    return wall_boxes(public_and_passage_walls(p)[1], p["levels"]["concourse_ffl"], concourse_ceiling_y(p))


def plinth_bottom(p: Params) -> float:
    return p["levels"]["street_datum"] - p["entrance"]["plinth_thickness"]


def well_walls(p: Params) -> MeshData:
    """Walls round each well and street-lift shaft from the passage ceiling top up to the plinth underside."""
    t = p["finishes"]["wall_thickness"]
    y0 = concourse_ceiling_y(p) + p["levels"]["slab"]
    out = MeshData()
    for r in wells(p) + street_lift_footprints(p):
        out.extend(boundary_walls([r], [], t, y0, plinth_bottom(p)))
    return out


def street(p: Params) -> MeshData:
    """Plinths over the passages outside the box with the wells and street lifts cut out (slot 0, top at the street
    datum), and the canopies: corner posts and a roof (slot 1)."""
    e, y = p["entrance"], p["levels"]["street_datum"]
    roof = y + e["canopy_height"] - e["canopy_roof"]
    out = MeshData()
    for r in passage_rects(p):
        for q in outside_box(p, r):
            out.extend(slab(q, plinth_bottom(p), y, wells(p) + street_lift_footprints(p)))
    for c in (rect_of(c) for ent in p["entrances"] for c in ent.get("canopies", [])):
        for x0, x1, z0, z1 in canopy_posts(p, c):
            out.extend(box(x0, x1, y, roof, z0, z1), slot=1)
        out.extend(box(c[0], c[1], roof, y + e["canopy_height"], c[2], c[3]), slot=1)
    return out


def street_lift_anchors(p: Params) -> list[Params]:
    """LIFT-STREET-<entrance> nodes on the concourse floor, where the lift-street prop stands (not facilities)."""
    return [{"id": f"LIFT-STREET-{s['entrance']}", "x": s["x"], "z": s["z"], "rotation_deg": s["rotation_deg"]} for s in p["street_lifts"]]


# ---------- Blender side ----------


def add_baffles(p: Params, mats: dict[str, bpy.types.Material]) -> None:
    parent = link(bpy.data.objects.new("SHELL-baffles", None))
    parent.location = to_blender((0.0, concourse_ceiling_y(p), 0.0))
    parent["materialToken"] = "mat.ceiling-baffle"
    i = 0
    for k, r in enumerate(public_rects(p)):
        mesh = make_mesh(f"SHELL-baffle-{k}", baffle_blade(p, r), [mats["mat.ceiling-baffle"]])
        for x in baffle_positions(p, r):
            obj = link(bpy.data.objects.new(f"SHELL-baffle-{i:04d}", mesh), parent)
            obj.location = to_blender((x, 0.0, 0.0))
            obj["materialToken"] = "mat.ceiling-baffle"
            i += 1


def add_staff_door(p: Params, mats: dict[str, bpy.types.Material]) -> None:
    """Leaf node at the hinge (the door's -X jamb on the wall face), closed at rest, flush in the wall opening."""
    d = p["staff_door"]
    hz = inner_z(p)
    side = d["wall_side"]
    d0, _ = door_span(p)
    node = link(bpy.data.objects.new("SHELL-staff-door", None))
    node.location = to_blender((d0, p["levels"]["concourse_ffl"], side * hz))
    node["hingeAxis"] = "y"
    node["swingAngleDeg"] = side * d["swing_angle_deg"]
    node["restState"] = "closed"
    leaf = box(0.0, d["width"], 0.0, d["height"], *sorted((0.0, side * d["leaf_thickness"])))
    add_mesh_object("SHELL-staff-door-leaf", leaf, ["mat.wall-panel"], mats, node)


def add_street_lift_empty(p: Params, a: Params) -> None:
    obj = link(bpy.data.objects.new(a["id"], None))
    obj.location = to_blender((a["x"], p["levels"]["concourse_ffl"], a["z"]))
    obj.rotation_euler = (0.0, 0.0, math.radians(a["rotation_deg"]))
    obj["propKind"] = "lift-street"
    obj["level"] = "concourse"


def add_facility_empty(p: Params, f: Params) -> None:
    obj = link(bpy.data.objects.new(f["id"], None))
    obj.location = to_blender((f["x"], f["y"] if "y" in f else level_ffl(p, f["level"]), f["z"]))
    obj.rotation_euler = (0.0, 0.0, math.radians(f["rotation_deg"]))
    obj["facilityKind"] = f["kind"]
    obj["level"] = f["level"]


def led_material(p: Params) -> bpy.types.Material:
    led = p["lighting"]["led"]
    rgb = tuple(srgb_to_linear(c) for c in kelvin_to_srgb(led["colour_temperature_k"]))
    mat = bpy.data.materials.new(LED_TOKEN)
    bsdf = compat.principled_bsdf(mat)
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    compat.set_emission(mat, (rgb[0], rgb[1], rgb[2]), led["emissive_strength"])
    return mat


def level_material(token: str, level: str) -> bpy.types.Material:
    """Lightmapped meshes get a per-level material copy (`<token>@<level>`): a glTF material holds one
    occlusionTexture, and tokens such as mat.ceiling-panel occur on both levels."""
    mat = make_material(token, f"{token}@{level}")
    mat["materialToken"] = token
    return mat


def build(p: Params) -> dict[str, list[bpy.types.Object]]:
    """Builds the scene; returns the lightmapped objects per level. Stairs span both levels and the
    baffles share one mesh, so neither is lightmapped (the PSD rails and LED strips neither)."""
    mats = {token: make_material(token) for token in SHELL_MATERIALS}
    mats[LED_TOKEN] = led_material(p)
    lit: list[tuple[str, str, MeshData, list[str]]] = [
        ("platform", "SHELL-trackbed-1", trackbed(p, -1), ["mat.floor-platform", "mat.track-slab"]),
        ("platform", "SHELL-trackbed-2", trackbed(p, 1), ["mat.floor-platform", "mat.track-slab"]),
        ("platform", "SHELL-platform-floor", platform_floor(p), ["mat.floor-platform", "mat.queue-line"]),
        ("platform", "SHELL-platform-walls", platform_walls(p), ["mat.wall-panel"]),
        ("platform", "SHELL-platform-ceiling", platform_ceiling(p), ["mat.ceiling-panel"]),
        ("concourse", "SHELL-concourse-floor", concourse_floor(p), ["mat.floor-concourse"]),
        ("concourse", "SHELL-concourse-walls", concourse_walls(p), ["mat.wall-white", "mat.sign-panel"]),
        ("concourse", "SHELL-concourse-ceiling", concourse_ceiling(p), ["mat.ceiling-panel"]),
        ("concourse", "SHELL-passage-floor", passage_floor(p), ["mat.floor-concourse"]),
        ("concourse", "SHELL-passage-walls", passage_walls(p), ["mat.wall-white"]),
        ("concourse", "SHELL-passage-ceiling", passage_ceiling(p), ["mat.ceiling-panel"]),
    ]
    unlit: list[tuple[str, MeshData, list[str]]] = [
        ("SHELL-psd-rail-1", psd_rail(p, -1), ["mat.stainless"]),
        ("SHELL-psd-rail-2", psd_rail(p, 1), ["mat.stainless"]),
        ("SHELL-stairs", stairs(p), ["mat.floor-concourse"]),
        ("SHELL-rails", rails(p), ["mat.rail-steel"]),
        ("SHELL-mirrors", partition_mirrors(p), ["mat.mirror"]),
        ("SHELL-glass", shell_glass(p), ["mat.psd-glass"]),
        ("SHELL-steel", shell_steel(p), ["mat.stainless"]),
        ("SHELL-led-strips", led_strips(p), [LED_TOKEN]),
        ("SHELL-wells", well_walls(p), ["mat.wall-white"]),
        ("SHELL-street", street(p), ["mat.track-slab", "mat.stainless"]),
    ]
    levels: dict[str, list[bpy.types.Object]] = {}
    level_mats: dict[str, bpy.types.Material] = {}
    for level, name, data, tokens in lit:
        for t in tokens:
            level_mats.setdefault(f"{t}@{level}", level_material(t, level))
        local = {t: level_mats[f"{t}@{level}"] for t in tokens}
        levels.setdefault(level, []).append(add_mesh_object(name, data, tokens, local))
    for name, data, tokens in unlit:
        add_mesh_object(name, data, tokens, mats)
    add_baffles(p, mats)
    add_staff_door(p, mats)
    for f in sorted(p["facilities"] + psd_anchors(p) + entrance_anchors(p), key=lambda f: f["id"]):
        add_facility_empty(p, f)
    for a in street_lift_anchors(p):
        add_street_lift_empty(p, a)
    return levels


def parse_args(argv: list[str]) -> tuple[Path, Path]:
    args = argv[argv.index("--") + 1 :] if "--" in argv else []
    if len(args) != 2:
        raise SystemExit("usage: blender -b --python scripts/blender/shell.py -- <params.json> <out.glb>")
    return Path(args[0]), Path(args[1])


def main() -> None:
    params_path, out_path = parse_args(sys.argv)
    params: Params = json.loads(params_path.read_text(encoding="utf-8"))
    open_rects(params)
    check_entrances(params)
    compat.reset_scene()
    levels = build(params)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bake_lightmaps(params, levels, out_path.parent)
    compat.export_glb(str(out_path.resolve()))
    print(f"shell: wrote {out_path} (Blender {compat.blender_version()})")


if __name__ == "__main__":
    run_main(main)
