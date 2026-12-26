"""ASSET-01: build the Bundaran HI station shell headless and export GLB.

Usage: blender -b --factory-startup --python scripts/blender/shell.py -- [--dry-run] <params.json> <out.glb>

Geometry is computed in the glTF frame (metres, +X north, +Y up, +Z east, origin = platform centre on
the B2 platform finished floor; the box is centred on box.centre_x) and mapped to Blender Z-up as (x, -z, y); the exporter's +Y-up
conversion maps it back. Every dimension comes from the params JSON (params/shell.yaml).
Also writes lightmap-<level>.png next to <out.glb> (bake.py); `make shell` then embeds them
(scripts/lightmap.ts). With --dry-run it bakes no light: beside <out.glb> it writes a report of the zones as JSON
(`make dry-run`, scripts/dry-run.ts).
"""

import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402
from bake import BASE_UV, bake_lightmaps, box_project, layout_lightmaps, zone_report  # noqa: E402
from common import COORD_DECIMALS, MATERIALS, MeshData, Rect, add_mesh_object, box, link, make_material, make_mesh, run_main, slab, srgb_to_linear, to_blender  # noqa: E402

Params = dict[str, Any]

SHELL_MATERIALS = tuple(t for t in MATERIALS if t != "mat.train-body")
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


def voids(p: Params, level: str) -> list[Rect]:
    """The openings over the platform groups and the shaft of LFT-1 pierce the B2 ceiling + B1 floor; on the concourse level the
    entrance wells and the street lifts pierce the B1 ceiling, the passage ceilings and the street slabs."""
    if level == "concourse":
        return wells(p) + street_lift_footprints(p)
    return [o for o, _ in platform_openings(p)] + [footprint(f) for f in p["facilities"] if f["level"] == level and f["kind"] == "lift"]


def covered_run(p: Params, f: Params) -> float:
    """How far from its foot a platform stair runs under the closed ceiling: up to the last tread that has headroom_min under the blades."""
    clear = p["levels"]["platform_height"] - p["platform"]["ceiling"]["baffle_depth"] - p["stair"]["headroom_min"]
    return max((x0 for x0, _, y in stair_treads(p, f) if y <= clear + EPS), default=-f["length"] / 2) + f["length"] / 2


def platform_openings(p: Params) -> list[tuple[Rect, list[Params]]]:
    """(opening, its units) of every platform group: the stairs and escalators whose heads lie in line share one opening in the ceiling and
    the concourse floor. It ends at the heads and starts where the stair would run out of headroom; an escalator beside it is lower there."""
    groups: dict[tuple[float, float], list[Params]] = {}
    for f in sorted(p["facilities"], key=lambda f: f["id"]):
        if f["level"] == "platform" and f["kind"] in ("escalator", "stair"):
            fp, up = footprint(f), f["rotation_deg"]
            if up not in (0, 180):
                raise RuntimeError(f"{f['id']}: a platform stair or escalator rises along X")
            groups.setdefault((up, round(fp[1] if up == 0 else fp[0], COORD_DECIMALS)), []).append(f)
    out = []
    for (up, head), units in groups.items():
        rects = [footprint(f) for f in units]
        run = max(abs(head - (f["x"] + math.copysign(f["length"] / 2, up - 90))) - (covered_run(p, f) if f["kind"] == "stair" else 0.0) for f in units if f["kind"] == "stair" or len(units) == 1)
        out.append(((*sorted((head, head + math.copysign(run, up - 90))), min(r[2] for r in rects), max(r[3] for r in rects)), units))
    return out


def level_ffl(p: Params, level: str) -> float:
    return p["levels"]["platform_ffl"] if level == "platform" else p["levels"]["concourse_ffl"]


# ---------- shell parts ----------


def box_x(p: Params, level: str = "platform") -> tuple[float, float]:
    """Inner faces of the box end walls along X (the box is centred on box.centre_x, not on x = 0)."""
    (x0, x1), t = outer_x(p, level), p["finishes"]["wall_thickness"]
    return x0 + t, x1 - t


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


def scissors_x(p: Params) -> tuple[float, float]:
    """X range of the scissors crossing: legs 2 x centre_offset x frog_ratio long, centred on x_centre. Raises if it
    leaves the box or reaches the platform."""
    t = p["track"]
    s = t["scissors"]
    half = t["centre_offset"] * s["frog_ratio"]
    x0, x1 = s["x_centre"] - half, s["x_centre"] + half
    bx0, bx1 = box_x(p)
    hl = p["platform"]["length"] / 2
    if not (bx0 < x0 and x1 < bx1 and (x1 < -hl or x0 > hl)):
        raise RuntimeError(f"track.scissors: x {x0}..{x1} must lie inside the box and clear of the platform")
    return x0, x1


def scissors_legs(p: Params) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Centrelines ((x, z) start, end) of the two crossover legs: track 1 to track 2 and track 2 to track 1."""
    x0, x1 = scissors_x(p)
    co = p["track"]["centre_offset"]
    return [((x0, -co), (x1, co)), ((x0, co), (x1, -co))]


def slab_track_rects(p: Params, side: int) -> list[Rect]:
    """Plan rects of the slab track on one side: the strip on the track centreline, and under the scissors crossing
    this side's half of one full-width slab (centreline to the outer strip edge)."""
    x0, x1 = box_x(p)
    sx0, sx1 = scissors_x(p)
    t = p["track"]
    zc, hw = side * t["centre_offset"], t["slab_width"] / 2
    strip = (zc - hw, zc + hw)
    full = (-(t["centre_offset"] + hw), 0.0) if side < 0 else (0.0, t["centre_offset"] + hw)
    return [(x0, sx0, *strip), (sx0, sx1, *full), (sx1, x1, *strip)]


def trackbed(p: Params, side: int) -> MeshData:
    """Trackbed (slot 0) plus the slab track along the whole box (slot 1), centred on the track centreline."""
    x0, x1 = box_x(p)
    hz = inner_z(p)
    t = p["track"]
    top = trackbed_top(p)
    z0, z1 = (-hz, 0.0) if side < 0 else (0.0, hz)
    out = box(x0, x1, top - p["levels"]["slab"], top, z0, z1)
    for r in slab_track_rects(p, side):
        out.extend(box(r[0], r[1], top, top + t["slab_thickness"], r[2], r[3]), slot=1)
    return out


def rail_pair(p: Params, x0: float, x1: float, top: float) -> MeshData:
    """Two rails (head + web, no foot) along local X from x0 to x1 about local z 0, head top at `top`, standing on
    the slab track; gauge = inner head faces."""
    t = p["track"]
    y0 = rail_top(p) - t["rail_height"]
    head_bottom = top - t["rail_head_depth"]
    out = MeshData()
    for rail in (-1, 1):
        zc = rail * (t["gauge"] + t["rail_head_width"]) / 2
        out.extend(box(x0, x1, head_bottom, top, zc - t["rail_head_width"] / 2, zc + t["rail_head_width"] / 2))
        out.extend(box(x0, x1, y0, head_bottom, zc - t["rail_web_width"] / 2, zc + t["rail_web_width"] / 2))
    return out


def rails(p: Params) -> MeshData:
    """Two rails per track along the whole box length, plus the scissors crossing legs."""
    x0, x1 = box_x(p)
    out = MeshData()
    for side in (-1, 1):
        out.extend(transformed(rail_pair(p, x0, x1, rail_top(p)), 0.0, 0.0, side * p["track"]["centre_offset"], 0.0))
    out.extend(scissors_rails(p))
    return out


def scissors_rails(p: Params) -> MeshData:
    """Rail pairs along both crossover legs; leg k's heads sit (k + 1) x rail_drop below the main rail top."""
    drop = p["track"]["scissors"]["rail_drop"]
    out = MeshData()
    for k, ((ax, az), (bx, bz)) in enumerate(scissors_legs(p)):
        half = math.hypot(bx - ax, bz - az) / 2
        pair = rail_pair(p, -half, half, rail_top(p) - (k + 1) * drop)
        out.extend(transformed(pair, (ax + bx) / 2, 0.0, (az + bz) / 2, -math.degrees(math.atan2(bz - az, bx - ax))))
    return out


def point_machines(p: Params) -> MeshData:
    """One point machine box on the slab track beside the outer rail at each of the 4 turnouts (leg ends), flush
    with the slab's outer edge. Raises if it would touch the outer rail."""
    t = p["track"]
    length, width, height = t["scissors"]["point_machine"]
    edge = t["centre_offset"] + t["slab_width"] / 2
    if edge - width <= t["centre_offset"] + t["gauge"] / 2 + t["rail_head_width"]:
        raise RuntimeError("track.scissors.point_machine: too wide for the slab beside the outer rail")
    y0 = trackbed_top(p) + t["slab_thickness"]
    out = MeshData()
    for x in scissors_x(p):
        for side in (-1, 1):
            out.extend(box(x - length / 2, x + length / 2, y0, y0 + height, *sorted((side * edge, side * (edge - width)))))
    return out


def platform_floor(p: Params) -> MeshData:
    f, pf = p["finishes"], p["levels"]["platform_ffl"]
    hl, eo = p["platform"]["length"] / 2, p["platform"]["edge_offset"]
    inset, w = f["queue_line_inset"], f["queue_line_width"]
    lines = [(-hl, hl, zc - w / 2, zc + w / 2) for zc in (sign * (eo - inset) for sign in (-1, 1))]
    return slab((-hl, hl, -eo, eo), trackbed_top(p), pf, inlays=lines)


def platform_rect(p: Params) -> Rect:
    hl, eo = p["platform"]["length"] / 2, p["platform"]["edge_offset"]
    return (-hl, hl, -eo, eo)


def platform_inner_x(p: Params) -> float:
    """Inner face of the platform's end walls (+-)."""
    return p["platform"]["length"] / 2 - p["finishes"]["wall_thickness"]


def platform_walls(p: Params) -> MeshData:
    """Box walls of the platform level, open to the tunnels; the platform's own end walls, with a solid piece from the last screen door to each;
    and the walls round the stairs, whose inner faces go on in the sides of the opening above."""
    lv = p["levels"]
    y0 = trackbed_top(p) - lv["slab"]
    y1 = lv["concourse_ffl"] - lv["slab"]
    eo, co = p["platform"]["edge_offset"], p["track"]["centre_offset"]
    portal = 2 * co - eo
    hz = inner_z(p)
    out = MeshData()
    for zs in box_shell(p):
        out.extend(box(*outer_x(p, "platform"), y0, y1, *zs))
    for xs in end_walls_x(p, "platform"):
        for z0, z1 in ((-hz, -portal), (-eo, eo), (portal, hz)):
            if z0 < z1:
                out.extend(box(*xs, y0, y1, z0, z1))
    ffl, (hl, inner), doors = lv["platform_ffl"], (platform_rect(p)[1], platform_inner_x(p)), p["psd"]["door_pitch"] * p["psd"]["door_count_per_side"] / 2
    w = p["finishes"]["psd_rail_width"]
    if not doors < inner:
        raise RuntimeError(f"platform.length: {2 * hl} m leaves no room for end walls beside {2 * doors} m of screen doors")
    for side in (-1, 1):
        out.extend(box(*sorted((side * inner, side * hl)), ffl, ffl + lv["platform_height"], -eo, eo))
        for zs in ((-eo, -eo + w), (eo - w, eo)):
            out.extend(box(*sorted((side * doors, side * inner)), ffl, ffl + p["psd"]["height"], *zs))
    for outline, inside in stair_walls(p):
        out.extend(slab(outline, ffl, ffl + lv["platform_height"], [inside]))
    return out


def outer_x(p: Params, level: str) -> tuple[float, float]:
    """Outer faces of the box end walls along X; the concourse level is shorter in the south than the tracks below it."""
    c, h = p["box"]["centre_x"], p["box"]["length"] / 2
    return p["box"]["concourse_x0"] if level == "concourse" else c - h, c + h


def box_shell(p: Params) -> list[tuple[float, float]]:
    """Z ranges of the two long box walls (-Z, +Z), wall_thickness thick inside the outer faces."""
    hz, hw = inner_z(p), p["box"]["width"] / 2
    return [(-hw, -hz), (hz, hw)]


def end_walls_x(p: Params, level: str) -> list[tuple[float, float]]:
    (o0, o1), (i0, i1) = outer_x(p, level), box_x(p, level)
    return [(o0, i0), (i1, o1)]


def stair_walls(p: Params) -> list[tuple[Rect, Rect]]:
    """(outline, inside) in plan of the wall round every platform group, open only at the front: across the end under the head, and along both sides to
    the end of the escalator or of the handrails, whichever reaches farther. It fills the gap between the stairs and the columns, where check_columns
    leaves room for the railing upstairs. A round column touches it in one line only: where the wall would end beside a column but short of
    that line, it goes on past it, or one looks through the slit."""
    q, out = p["columns"], []
    face, r, rail = (q["across"] - q["thickness"]) / 2, q["thickness"] / 2, p["stair"]["handrail_extension"]
    for (_, _, z0, z1), units in platform_openings(p):
        thick, up = face - max(-z0, z1), 1 if units[0]["rotation_deg"] == 0 else -1
        foot = min(up * f["x"] - f["length"] / 2 - (rail if f["kind"] == "stair" else 0) for f in units)
        past = [up * x - thick / 2 for x, _ in columns(p, "platform")]
        foot, head = min([foot, *(x for x in past if x < foot < x + r)]), max(up * f["x"] + f["length"] / 2 for f in units)
        outline, inside = [sorted((up * foot, up * end)) for end in (head + thick, head)]
        out.append(((*outline, -face, face), (*inside, z0, z1)))
    return out


def platform_ceiling(p: Params) -> MeshData:
    """A panel over the tracks; over the platform the closed ceiling, thick up to the panel's top, with the openings of the groups and the lift; and
    along both edges a panel between the header of the screen doors and that ceiling."""
    lv, f, hz = p["levels"], p["finishes"], inner_z(p)
    ffl, inner, over = lv["platform_ffl"], platform_inner_x(p), platform_rect(p)
    top, low, header = ffl + lv["trackway_height"], ffl + lv["platform_height"], ffl + p["psd"]["height"] + f["psd_rail_depth"]
    if not header < low < top - f["ceiling_panel_thickness"]:
        raise RuntimeError("levels.platform_height must lie between the screen doors and the panel over the tracks")
    out = slab((*box_x(p), -hz, hz), top - f["ceiling_panel_thickness"], top, [over])
    out.extend(slab(over, low, top, voids(p, "platform")))
    for zs in ((over[2], over[2] + f["psd_rail_width"]), (over[3] - f["psd_rail_width"], over[3])):
        out.extend(box(-inner, inner, header, low, *zs))
    return out


def concourse_floor(p: Params) -> MeshData:
    hz, cf = inner_z(p), p["levels"]["concourse_ffl"]
    return slab((*box_x(p, "concourse"), -hz, hz), cf - p["levels"]["slab"], cf, voids(p, "platform"))


def wall_with_holes(rect: Rect, z0: float, z1: float, holes: list[Rect]) -> MeshData:
    """Wall in the XY plane over rect (x0, x1, y0, y1), z0..z1 thick, with rectangular openings (x0, x1, y0, y1):
    common.slab on a conforming grid with its axes swapped, so the wall keeps one lightmap patch round a hole."""
    plate = slab(rect, z0, z1, holes)
    return MeshData([(x, z, y) for x, y, z in plate.verts], plate.faces, plate.slots)


def concourse_walls(p: Params) -> MeshData:
    """Box walls (slot 0) with the passage mouths, the walls round the public concourse (the back of house behind
    them is closed, no interiors) with the staff door holes and their dark reveals (slot 1), and the room walls."""
    lv = p["levels"]
    hz = inner_z(p)
    x0, x1 = outer_x(p, "concourse")
    y0, y1 = lv["concourse_ffl"], concourse_ceiling_y(p)
    out = MeshData()
    for sign, zs in zip((-1, 1), box_shell(p)):
        holes = [(a, b, y0, y1) for side, a, b in passage_mouths(p) if side == sign]
        out.extend(wall_with_holes((x0, x1, y0, y1), zs[0], zs[1], holes))
    for xs in end_walls_x(p, "concourse"):
        out.extend(box(*xs, y0, y1, -hz, hz))
    out.extend(walls_with_doors(p, public_and_passage_walls(p)[0], y0, y1))
    for d in p["staff_doors"]:
        out.extend(staff_door_parts(p, d)[1], slot=1)
    for room, front in rooms(p):
        out.extend(wall_room(p, room, front)[0])
    return out


# ---------- rooms, staff doors, fences, kiosks (local frame: back face on the wall at z 0, front towards +Z) ----------


def placed(p: Params, mesh: MeshData, a: Params) -> MeshData:
    """Local mesh (y from the concourse floor) at item a: (x, z) on the wall face, turned by rotation_deg."""
    return transformed(mesh, a["x"], p["levels"]["concourse_ffl"], a["z"], a["rotation_deg"])


def plan_rect(a: Params, x0: float, x1: float, z0: float, z1: float) -> Rect:
    """World plan rect of the local rect (x0, x1, z0, z1) of item a (rotation_deg a multiple of 90)."""
    pts = transformed(MeshData([(x, 0.0, z) for x in (x0, x1) for z in (z0, z1)]), a["x"], 0.0, a["z"], a["rotation_deg"]).verts
    xs, zs = [round(v[0], COORD_DECIMALS) for v in pts], [round(v[2], COORD_DECIMALS) for v in pts]
    return (min(xs), max(xs), min(zs), max(zs))


def gate_offices(p: Params) -> list[Params]:
    """The ticket office in each gate line as a room: its back in the paid area, its front to the unpaid hall."""
    q = p["gate_line"]
    return [
        {"x": g["x"] - out * q["office_inside"], "z": 0.0, "rotation_deg": 90 * out, "width": q["office_width"], "depth": q["office_inside"] + q["office_outside"]}
        for g, out in zip(gate_line(p), (-1, 1))
    ]


def office_door(p: Params, office: Params) -> tuple[float, float]:
    """The door of a ticket office in a gate line along its local +X side: right behind the front, before the gates. At its back the opening of the stairs begins."""
    z1 = office["depth"] - p["ticket_office"]["jamb_width"]
    return z1 - p["room"]["door_width"], z1


def rooms(p: Params) -> list[tuple[Params, str]]:
    """(room, front) for every ticket office at a wall (window) or in a gate line (office), amenity (doors) and retail unit (shopfront)."""
    o = p["ticket_office"]
    return (
        [({**t, "width": o["width"], "depth": o["depth"]}, "window") for t in p["ticket_offices"]]
        + [(g, "office") for g in gate_offices(p)]
        + [(a, "doors") for a in p["amenities"]]
        + [(r, "shopfront") for r in p["retail_units"]]
    )


def room_rect(r: Params) -> Rect:
    return plan_rect(r, -r["width"] / 2, r["width"] / 2, 0.0, r["depth"])


def wall_room(p: Params, room: Params, front: str) -> tuple[MeshData, MeshData, MeshData]:
    """(walls, glass, steel) of a room against a wall: two side walls up to the ceiling and a front wall, one of
    window (ticket office: sill, glazed window between jambs, head, counter through it), doors (solid front with
    door openings, closed leaves) or shopfront (glass with one door opening, solid head). An office is a window room
    that stands free: windows in its side walls too, a closed door in one of them (office_door) and a plain back."""
    o, r = p["ticket_office"], p["room"]
    h = ceiling_y_at(p, room["x"]) - p["levels"]["concourse_ffl"]
    t = o["wall_thickness"] if front in ("window", "office") else r["wall_thickness"]
    hw, d = room["width"] / 2, room["depth"]
    zf = (d - t, d)
    zc, g = d - t / 2, p["railings"]["glass_thickness"] / 2
    fx0, fx1 = -hw + t, hw - t
    walls, glass, steel = MeshData(), MeshData(), MeshData()
    dw, dh = r["door_width"], r["door_height"]
    if front == "office":
        door = office_door(p, room)
        for x0, x1, end, holes in ((-hw, fx0, d, []), (fx1, hw, door[0], [(*door, 0.0, dh)])):
            view = (o["jamb_width"], end - o["jamb_width"], o["counter_height"], o["window_top"])
            side = wall_with_holes((0.0, d, 0.0, h), x0, x1, [view, *holes])
            walls.extend(MeshData([(z, y, x) for x, y, z in side.verts], side.faces, side.slots))
            glass.extend(box((x0 + x1) / 2 - g, (x0 + x1) / 2 + g, view[2], view[3], view[0], view[1]))
        walls.extend(box(fx0, fx1, 0.0, h, 0.0, t))
        steel.extend(box(hw - (t + r["leaf_thickness"]) / 2, hw - (t - r["leaf_thickness"]) / 2, 0.0, dh, *door))
    else:
        walls.extend(box(-hw, fx0, 0.0, h, 0.0, d))
        walls.extend(box(fx1, hw, 0.0, h, 0.0, d))
    if front in ("window", "office"):
        if not o["counter_height"] + o["counter_thickness"] < o["window_top"] < h:
            raise RuntimeError("ticket_office: counter below window_top below the ceiling")
        ch, wt, jb = o["counter_height"], o["window_top"], o["jamb_width"]
        walls.extend(box(fx0, fx1, 0.0, ch, *zf))
        walls.extend(box(fx0, fx1, wt, h, *zf))
        walls.extend(box(fx0, -hw + jb, ch, wt, *zf))
        walls.extend(box(hw - jb, fx1, ch, wt, *zf))
        glass.extend(box(-hw + jb, hw - jb, ch + o["counter_thickness"], wt, zc - g, zc + g))
        steel.extend(box(-hw + jb, hw - jb, ch, ch + o["counter_thickness"], d - t - o["counter_depth"], d + o["counter_depth"]))
    elif front == "doors":
        if not dh < h or any(not fx0 < x - dw / 2 < x + dw / 2 < fx1 for x in room["doors"]):
            raise RuntimeError(f"{room['kind']}: door openings must fit the front wall and the ceiling")
        walls.extend(wall_with_holes((fx0, fx1, 0.0, h), *zf, [(x - dw / 2, x + dw / 2, 0.0, dh) for x in room["doors"]]))
        lt = r["leaf_thickness"] / 2
        for x in room["doors"]:
            steel.extend(box(x - dw / 2, x + dw / 2, 0.0, dh, zc - lt, zc + lt))
    else:
        head = r["shopfront_head"]
        if not (dh < head < h and fx0 < -dw / 2):
            raise RuntimeError(f"{room['id']}: shop door below shopfront_head below the ceiling, inside the front")
        walls.extend(box(fx0, fx1, head, h, *zf))
        for x0, x1, y0 in ((fx0, -dw / 2, 0.0), (dw / 2, fx1, 0.0), (-dw / 2, dw / 2, dh)):
            glass.extend(box(x0, x1, y0, head, zc - g, zc + g))
    return placed(p, walls, room), placed(p, glass, room), placed(p, steel, room)


def staff_door_hole(p: Params, d: Params) -> Rect:
    """Plan rect of the opening through the wall behind the door's (x, z)."""
    s = p["staff_door"]
    return plan_rect(d, -s["width"] / 2, s["width"] / 2, -p["finishes"]["wall_thickness"], 0.0)


def staff_door_parts(p: Params, d: Params) -> tuple[MeshData, MeshData]:
    """(stainless architrave proud of the wall face, dark reveal panel at the outer face of the opening)."""
    s = p["staff_door"]
    hw, h, fw, fd = s["width"] / 2, s["height"], s["frame_width"], s["frame_depth"]
    t = p["finishes"]["wall_thickness"]
    frame = MeshData()
    frame.extend(box(-hw - fw, -hw, 0.0, h, 0.0, fd))
    frame.extend(box(hw, hw + fw, 0.0, h, 0.0, fd))
    frame.extend(box(-hw - fw, hw + fw, h, h + fw, 0.0, fd))
    reveal = box(-hw, hw, 0.0, h, -t, -t + s["reveal_depth"])
    return placed(p, frame, d), placed(p, reveal, d)


def door_holes(p: Params, footprints: list[Rect]) -> list[Rect]:
    """Staff door openings; raises if one is not inside exactly one of the wall footprints."""
    holes = [staff_door_hole(p, d) for d in p["staff_doors"]]
    for h in holes:
        if sum(contains(w, h) for w in footprints) != 1 or any(intersects(w, h) and not contains(w, h) for w in footprints):
            raise RuntimeError(f"staff door opening {h} must lie inside exactly one public boundary wall")
    return holes


def walls_with_doors(p: Params, footprints: list[Rect], y0: float, y1: float) -> MeshData:
    """Wall boxes over `footprints`, with a staff door opening through the wall that holds each door. Raises if a
    door is not inside exactly one wall."""
    holes = door_holes(p, footprints)
    top = y0 + p["staff_door"]["height"]
    if not top < y1:
        raise RuntimeError("staff_door: height must stay below the ceiling")
    out = MeshData()
    for w in footprints:
        mine = [h for h in holes if contains(w, h)]
        if not mine:
            out.extend(box(w[0], w[1], y0, y1, w[2], w[3]))
        elif w[1] - w[0] > w[3] - w[2]:
            out.extend(wall_with_holes((w[0], w[1], y0, y1), w[2], w[3], [(h[0], h[1], y0, top) for h in mine]))
        else:
            m = wall_with_holes((w[2], w[3], y0, y1), w[0], w[1], [(h[2], h[3], y0, top) for h in mine])
            out.extend(MeshData([(z, y, x) for x, y, z in m.verts], m.faces, m.slots))
    return out


def staff_door_leaf(p: Params, d: Params) -> tuple[tuple[float, float, float], MeshData]:
    """Hinge point (the door's local +X jamb on the wall face) and the closed leaf, flush in the opening, in an
    unrotated node frame at the hinge: open = rotate by swing_angle_deg about +Y (local -X towards local +Z)."""
    s = p["staff_door"]
    hinge = placed(p, MeshData([(s["width"] / 2, 0.0, 0.0)]), d).verts[0]
    leaf = transformed(box(-s["width"], 0.0, 0.0, s["height"], -s["leaf_thickness"], 0.0), 0.0, 0.0, 0.0, d["rotation_deg"])
    return hinge, leaf


def kiosk_dims(p: Params, k: Params) -> Params:
    return p["kiosk"]["types"][k["type"]]


def kiosk_parts(p: Params) -> MeshData:
    """Kiosk bodies and info counters (slot 0) and the kiosks' screen panels (slot 1), wall_gap off the wall."""
    q = p["kiosk"]
    gap, inset = q["wall_gap"], q["screen_inset"]
    out = MeshData()
    for k in p["kiosks"]:
        dm = kiosk_dims(p, k)
        hw, h, d = dm["width"] / 2, dm["height"], dm["depth"]
        if not q["screen_bottom"] < h - inset:
            raise RuntimeError(f"kiosk {k['type']}: screen_bottom must lie below its top less screen_inset")
        out.extend(placed(p, box(-hw, hw, 0.0, h, gap, gap + d), k))
        out.extend(placed(p, box(-hw + inset, hw - inset, q["screen_bottom"], h - inset, gap + d, gap + d + q["screen_thickness"]), k), slot=1)
    c = p["info_counter"]
    for i in p["info_points"]:
        out.extend(placed(p, box(-c["width"] / 2, c["width"] / 2, 0.0, c["height"], gap, gap + c["depth"]), i))
    return out


def gate_line(p: Params) -> tuple[Params, Params]:
    gates = sorted((f for f in p["facilities"] if f["kind"] == "gate"), key=lambda f: f["x"])
    return gates[0], gates[-1]


def gate_groups(p: Params, g: Params) -> list[Rect]:
    """Plan rects of the gates of one gate line, the group on the -Z side first, both right beside the ticket office. Raises when they do not fit
    between the side fence and the +Z box wall, or when the footprint of the facility does not hold them."""
    q = p["gate_line"]
    if q["wide"] not in ("west", "east", "none"):
        raise RuntimeError(f"gate_line.wide must be west, east or none, not {q['wide']}")
    half, hw = q["office_width"] / 2, g["width"] / 2
    west, east = (q["lanes"][side] * q["lane_pitch"] + sum(q["cabinet_reach"]) + (q["wide_length"] if q["wide"] == side else 0.0) for side in ("west", "east"))
    rects = [(g["x"] - hw, g["x"] + hw, -half - west, -half), (g["x"] - hw, g["x"] + hw, half, half + east)]
    z0, z1, fz, hz = rects[0][2], rects[1][3], p["paid_area"]["side_fence_z"], inner_z(p)
    if z0 < fz - EPS or z1 > hz + EPS:
        raise RuntimeError(f"{g['id']}: the gates and the ticket office take z {z0:.2f}..{z1:.2f}, but only {fz}..{hz} is free between the side fence and the wall: see gate_line.lanes, gate_line.wide, paid_area.side_fence_z")
    if not all(contains(footprint(g), r) for r in rects):
        raise RuntimeError(f"{g['id']}: its footprint z {footprint(g)[2]:.2f}..{footprint(g)[3]:.2f} must hold its gates, z {z0:.2f}..{z1:.2f}")
    return rects


def side_exit_rect(p: Params) -> Rect:
    """The opening in the side fence and the gates in it, which stand inside the paid area."""
    q, fz = p["paid_area"]["side_exit"], p["paid_area"]["side_fence_z"]
    return (q["x0"], q["x1"], fz, fz + q["depth"])


def fence_runs(p: Params) -> list[tuple[str, float, float, float]]:
    """(axis, fixed coordinate, start, end) of each paid-area fence line: along X at side_fence_z between the gate
    lines but for the side exit, along Z at each gate x wherever neither gates nor the ticket office stand up to the +Z box wall; no piece is shorter than the rail is wide."""
    g1, g2 = gate_line(p)
    fz, hz, office = p["paid_area"]["side_fence_z"], inner_z(p), p["gate_line"]["office_width"] / 2
    runs = [("x", fz, a, b) for a, b in subtract((g1["x"], g2["x"]), [side_exit_rect(p)[:2]])]
    for g in (g1, g2):
        taken = [(r[2], r[3]) for r in gate_groups(p, g)] + [(-office, office)]
        runs += [("z", g["x"], a, b) for a, b in subtract((fz, hz), taken) if b - a > p["railings"]["rail_width"]]
    return runs


def fences(p: Params) -> tuple[MeshData, MeshData]:
    """Glass panels and stainless top rail (railings dims) along the paid-area fence runs. The rail along X reaches
    rail_width / 2 over the corners at the gate lines, the Z runs start short of side_fence_z, so no two parts overlap."""
    r = p["railings"]
    g, w = r["glass_thickness"] / 2, r["rail_width"] / 2
    y0 = p["levels"]["concourse_ffl"]
    under, top = y0 + r["height"] - r["rail_depth"], y0 + r["height"]
    fz = p["paid_area"]["side_fence_z"]
    corners = [line["x"] for line in gate_line(p)]
    glass, rail = MeshData(), MeshData()
    for axis, c, a, b in fence_runs(p):
        if axis == "x":
            glass.extend(box(a, b, y0, under, c - g, c + g))
            rail.extend(box(a - w if a in corners else a, b + w if b in corners else b, under, top, c - w, c + w))
        else:
            ga, ra = (a + g, a + w) if abs(a - fz) < EPS else (a, a)
            glass.extend(box(c - g, c + g, y0, under, ga, b))
            rail.extend(box(c - w, c + w, under, top, ra, b))
    return glass, rail


def item_rects(p: Params) -> list[tuple[str, Rect]]:
    """Plan rects of every room, door swing of an office or for the staff, kiosk, info counter and fence run."""
    q = p["kiosk"]
    out = [(f"{front} room at ({r['x']}, {r['z']})", room_rect(r)) for r, front in rooms(p)]
    hw, w = p["gate_line"]["office_width"] / 2, p["room"]["door_width"]
    out += [(f"ticket office door at ({g['x']}, {g['z']})", plan_rect(g, hw, hw + w, *office_door(p, g))) for g in gate_offices(p)]
    w = p["staff_door"]["width"]
    out += [(f"staff door at ({d['x']}, {d['z']})", plan_rect(d, -w / 2, w / 2, 0.0, w)) for d in p["staff_doors"]]
    for k in p["kiosks"]:
        dm = kiosk_dims(p, k)
        out.append((f"{k['type']} kiosk at ({k['x']}, {k['z']})", plan_rect(k, -dm["width"] / 2, dm["width"] / 2, q["wall_gap"], q["wall_gap"] + dm["depth"])))
    c = p["info_counter"]
    out += [(f"info counter at ({i['x']}, {i['z']})", plan_rect(i, -c["width"] / 2, c["width"] / 2, q["wall_gap"], q["wall_gap"] + c["depth"])) for i in p["info_points"]]
    rw = p["railings"]["rail_width"] / 2
    for axis, c0, a, b in fence_runs(p):
        start = a + rw if abs(a - p["paid_area"]["side_fence_z"]) < EPS else a
        out.append((f"fence {axis} {c0}", (a, b, c0 - rw, c0 + rw) if axis == "x" else (c0 - rw, c0 + rw, start, b)))
    return out


def check_rooms(p: Params) -> None:
    """Rooms, door swings, kiosks, counters and fences lie inside the public rects, clear of every concourse-floor
    void, passage rect, passage mouth (the wall_thickness deep band in front of the box-wall opening), group of gates, column
    and each other; every staff door opening lies in a public boundary wall. Raises RuntimeError."""
    hz, t = inner_z(p), p["finishes"]["wall_thickness"]
    obstacles = [(f"void {v}", v) for v in voids(p, "platform") + voids(p, "concourse")]
    obstacles += [(f"passage {r}", r) for r in passage_rects(p)]
    obstacles += [(f"passage mouth {a}..{b}", (a, b, *sorted((side * hz, side * (hz - t))))) for side, a, b in passage_mouths(p)]
    obstacles += gate_rects(p) + column_rects(p, "concourse")
    door_holes(p, public_and_passage_walls(p)[0])
    items = item_rects(p)
    public = public_rects(p)
    for i, (name, r) in enumerate(items):
        if not covered(r, public):
            raise RuntimeError(f"{name}: {r} must lie inside the public concourse rects")
        for other, o in obstacles + items[i + 1 :]:
            if intersects(r, o):
                raise RuntimeError(f"{name}: {r} overlaps {other}")


def gate_rects(p: Params) -> list[tuple[str, Rect]]:
    return [(f"gates of {g['id']}", r) for g in gate_line(p) for r in gate_groups(p, g)] + [("gates of the side exit", side_exit_rect(p))]


# ---------- columns ----------


def columns(p: Params, level: str) -> list[tuple[float, float]]:
    """(x, z) of every column: pairs at one pitch, which the gate lines give. In the hall none stands in a gate line itself (its ticket office does);
    on the platform they go on to platform_margin before the end walls, right under those of the hall."""
    q, (g1, g2) = p["columns"], gate_line(p)
    n, beyond = q["pairs_between_gates"] + 1, q["pairs_beyond_gates"]
    pitch = (g2["x"] - g1["x"]) / n
    if level == "concourse":
        ks = [k for k in range(-beyond, n + beyond + 1) if k not in (0, n)]
    else:
        reach = p["platform"]["length"] / 2 - q["platform_margin"]
        ks = [k for k in range(-100, 100) if abs(g1["x"] + k * pitch) <= reach]
    return [(round(g1["x"] + k * pitch, COORD_DECIMALS), side * q["across"] / 2) for k in ks for side in (-1, 1)]


def column_rects(p: Params, level: str) -> list[tuple[str, Rect]]:
    r = p["columns"]["thickness"] / 2
    return [(f"column at ({x}, {z}), see columns.pairs_between_gates, columns.pairs_beyond_gates", (x - r, x + r, z - r, z + r)) for x, z in columns(p, level)]


def column_mesh(p: Params, level: str) -> MeshData:
    """Round columns from the floor to the ceiling, both ends 1 cm deep in it."""
    n, r, deep = p["columns"]["sides"], p["columns"]["thickness"] / 2, 0.01
    y0 = level_ffl(p, level) - deep
    y1 = deep + (hall_ceiling_y(p) if level == "concourse" else p["levels"]["platform_ffl"] + p["levels"]["platform_height"])
    out = MeshData()
    for x, z in columns(p, level):
        ring = [(x + r * math.cos(2 * math.pi * i / n), z + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
        sides = [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
        out.extend(MeshData([(a, y, b) for y in (y0, y1) for a, b in ring], [*sides, tuple(range(n)), tuple(range(n, 2 * n))]))
    return out


def check_columns(p: Params) -> None:
    """Every column clear of the railed openings, the gates and the ways to the entrances in the hall, and of the facilities on the platform. Raises."""
    m = p["railings"]["setback"] + p["railings"]["rail_width"] / 2
    hz, t = inner_z(p), p["finishes"]["wall_thickness"]
    hall = [(f"void {v}", (v[0] - m, v[1] + m, v[2] - m, v[3] + m)) for v in voids(p, "platform")] + gate_rects(p)
    hall += [(f"passage mouth {a}..{b}", (a, b, *sorted((side * hz, side * (hz - t))))) for side, a, b in passage_mouths(p)]
    platform = [(f["id"], footprint(f)) for f in p["facilities"] if f["level"] == "platform"]
    for level, obstacles, floor in (("concourse", hall, public_rects(p)), ("platform", platform, [platform_rect(p)])):
        for name, r in column_rects(p, level):
            if not covered(r, floor):
                raise RuntimeError(f"{level} {name} does not stand on the floor")
            for other, o in obstacles:
                if intersects(r, o):
                    raise RuntimeError(f"{level} {name} overlaps {other}")


# ---------- concourse ceiling: corridor, hall with vaults ----------


def concourse_ceiling_y(p: Params) -> float:
    """Underside of the ceiling in the corridor and the passages; the hall has its own (hall_ceiling_y)."""
    return p["levels"]["concourse_ffl"] + p["levels"]["concourse_height"]


def hall_ceiling_y(p: Params) -> float:
    return p["levels"]["concourse_ffl"] + p["concourse"]["ceiling"]["hall_height"]


def roof_y(p: Params) -> float:
    return p["levels"]["concourse_ffl"] + p["levels"]["roof_height"]


def hall_rect(p: Params) -> Rect:
    return next(rect_of(r) for r in p["concourse"]["public"] if r["name"] == "hall")


def ceiling_y_at(p: Params, x: float) -> float:
    x0, x1 = hall_rect(p)[:2]
    return hall_ceiling_y(p) if x0 - EPS <= x <= x1 + EPS else concourse_ceiling_y(p)


def vault_zone(p: Params) -> Rect:
    """From the first beam or gate line to the last one, as wide as a vault: the part of the hall that the vaults light."""
    q = p["concourse"]["ceiling"]
    xs = [x for x, _ in columns(p, "concourse")] + [g["x"] for g in gate_line(p)]
    return (min(xs) - q["beam_width"] / 2, max(xs) + q["beam_width"] / 2, -q["vault_width"] / 2, q["vault_width"] / 2)


def vault_bays(p: Params) -> list[Rect]:
    """Plan rect of every vault: the vault zone but the beams over the pairs of columns and the ticket offices with office_margin round them."""
    q = p["concourse"]["ceiling"]
    x0, x1, z0, z1 = vault_zone(p)
    stops = [(x - q["beam_width"] / 2, x + q["beam_width"] / 2) for x in sorted({x for x, _ in columns(p, "concourse")})]
    stops += [(r[0] - q["office_margin"], r[1] + q["office_margin"]) for r in map(room_rect, gate_offices(p))]
    return [(a, b, z0, z1) for a, b in subtract((x0, x1), stops)]


def vault_arc(p: Params) -> list[tuple[float, float]]:
    """(z, y) along the underside of a vault: an arc over its width from vault_side above the flat ceiling up to vault_crown."""
    q = p["concourse"]["ceiling"]
    half, y0, top = q["vault_width"] / 2, hall_ceiling_y(p) + q["vault_side"], p["levels"]["concourse_ffl"] + q["vault_crown"]
    if not y0 < top < roof_y(p) - p["finishes"]["ceiling_panel_thickness"]:
        raise RuntimeError("concourse.ceiling: vault_crown must lie above the start of the vault and below the roof")
    radius = (half**2 + (top - y0) ** 2) / (2 * (top - y0))
    turn, n = math.asin(half / radius), q["vault_segments"]
    return [(radius * math.sin(a), top - radius + radius * math.cos(a)) for a in (turn * (2 * i / n - 1) for i in range(n + 1))]


def across(pts: list[tuple[float, float, float]], x0: float, x1: float) -> MeshData:
    """`band` turned to run across the hall: x0..x1 thick between the lower and upper edge of pts (z, y low, y high)."""
    m = band(pts, x0, x1)
    return MeshData([(z, y, x) for x, y, z in m.verts], m.faces, m.slots)


def concourse_ceiling(p: Params) -> MeshData:
    """Over the corridor and the back of house one slab up to the roof; over the hall a lower one in three layers, so that the walls of a vault end where
    one sees them: the flat ceiling up to where the vaults start, up to their crown, and the rest. Each vault fills its bay from above."""
    q, hz, (x0, x1), roof = p["concourse"]["ceiling"], inner_z(p), box_x(p, "concourse"), roof_y(p)
    hall, bays, arc = hall_rect(p), vault_bays(p), vault_arc(p)
    start, top = arc[0][1], p["levels"]["concourse_ffl"] + q["vault_crown"] + p["finishes"]["ceiling_panel_thickness"]
    out = slab((x0, hall[0], -hz, hz), concourse_ceiling_y(p), roof, voids(p, "concourse"))
    out.extend(slab((hall[1], x1, -hz, hz), concourse_ceiling_y(p), roof, voids(p, "concourse")))
    out.extend(slab(hall, hall_ceiling_y(p), start, bays))
    out.extend(slab(hall, start, top, bays))
    out.extend(slab(hall, top, roof))
    for b in bays:
        out.extend(across([(z, y, top) for z, y in arc], b[0], b[1]))
    return out


def public_rects(p: Params) -> list[Rect]:
    return sorted((r["x0"], r["x1"], r["z0"], r["z1"]) for r in p["concourse"]["public"])


def baffle_rect(p: Params) -> Rect:
    """The middle of the platform's ceiling, which the blades cross."""
    inner, reach = platform_inner_x(p), p["platform"]["ceiling"]["baffle_reach"]
    return (-inner, inner, -reach, reach)


def baffle_blade(p: Params, r: Rect) -> MeshData:
    """One blade spanning rect r across Z."""
    half = p["finishes"]["baffle_thickness"] / 2
    return box(-half, half, -p["platform"]["ceiling"]["baffle_depth"], 0.0, r[2], r[3])


def baffle_positions(p: Params, r: Rect) -> list[float]:
    """Blade centres along X over rect r at baffle_pitch; blades over an opening are left out."""
    pitch, half = p["platform"]["ceiling"]["baffle_pitch"], p["finishes"]["baffle_thickness"] / 2
    holes = voids(p, "platform")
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
    f, hl = p["finishes"], platform_inner_x(p)
    eo = p["platform"]["edge_offset"]
    y0 = p["levels"]["platform_ffl"] + p["psd"]["height"]
    z0, z1 = sorted((side * eo, side * (eo - f["psd_rail_width"])))
    return box(-hl, hl, y0, y0 + f["psd_rail_depth"], z0, z1)


def stair_rise(p: Params, level: str) -> float:
    lv = p["levels"]
    if level == "platform":
        return lv["concourse_ffl"] - lv["platform_ffl"]
    return street_rise(p)


def stair_treads(p: Params, f: Params) -> list[tuple[float, float, float]]:
    """(x0, x1, top y) of every tread from the foot up, in the stair's local frame (x along the footprint, y from the
    lower floor). n equal risers, `steps` of the stair or as many as stair.riser_max asks for, split into flights of at most
    flight_risers_max; a flight's last tread is the landing, the top one is flush with the upper floor. Raises if the footprint length does not fit."""
    q, rise = p["stair"], stair_rise(p, f["level"])
    n = f.get("steps") or math.ceil(rise / q["riser_max"] - 1e-9)
    flights = math.ceil(n / q["flight_risers_max"])
    out: list[tuple[float, float, float]] = []
    x = -f["length"] / 2
    for k in range(flights):
        risers = n // flights + (k < n % flights)
        for j in range(risers):
            depth = q["landing_depth"] if j == risers - 1 and k < flights - 1 else q["tread"]
            out.append((x, x + depth, (len(out) + 1) * rise / n))
            x += depth
    if abs(x - f["length"] / 2) > EPS:
        raise RuntimeError(f"{stair_name(f)}: length {f['length']} must be {x + f['length'] / 2:.3f} ({n} risers in {flights} flights, params stair)")
    return out


def stair_name(f: Params) -> str:
    return f.get("id") or f"street stair {f['entrance']}"


def stair(p: Params, f: Params) -> MeshData:
    """Solid stepped block rising towards local +X over the footprint length: stone (slot 0) with a flush anti-slip
    nosing strip (slot 1) along the front edge of every tread and landing."""
    nose, hw = p["stair"]["nosing_depth"], f["width"] / 2
    if not nose < p["stair"]["tread"]:
        raise RuntimeError("stair: nosing_depth must be less than the tread")
    local = MeshData()
    for x0, x1, y in stair_treads(p, f):
        local.extend(slab((x0, x1, -hw, hw), 0.0, y, inlays=[(x0, x0 + nose, -hw, hw)]), slot=None)
    return transformed(local, f["x"], level_ffl(p, f["level"]), f["z"], f["rotation_deg"])


Line = list[tuple[float, float]]


def nosing_line(p: Params, f: Params) -> Line:
    """(x, y) of the line the guards and handrails follow: along the nosings of each flight, level over the landings,
    level for handrail_extension before the first riser and past the last one."""
    q, treads = p["stair"], stair_treads(p, f)
    foot, head = treads[0], treads[-1]
    out = [(foot[0] - q["handrail_extension"], foot[2]), (foot[0], foot[2])]
    for x0, x1, y in treads[:-1]:
        if x1 - x0 > q["tread"] + EPS:
            out += [(x0, y), (x1 - q["tread"], y)]
    return [*out, (head[0], head[2]), (head[0] + q["handrail_extension"], head[2])]


def line_below(line: Line, y: float) -> Line:
    """The part of a rising line up to height y."""
    for i, ((x0, y0), (x1, y1)) in enumerate(zip(line, line[1:])):
        if y1 > y:
            return [*line[: i + 1], (x0 + (y - y0) / (y1 - y0) * (x1 - x0), y)]
    return line


def band(pts: list[tuple[float, float, float]], z0: float, z1: float) -> MeshData:
    """Closed strip z0..z1 thick between the lower and upper edge of pts (x, y low, y high)."""
    out = MeshData([(x, y, z) for x, lo, hi in pts for z in (z0, z1) for y in (lo, hi)])
    for i in range(0, 4 * (len(pts) - 1), 4):
        out.faces += [(i, i + 1, i + 5, i + 4), (i + 2, i + 6, i + 7, i + 3), (i + 1, i + 3, i + 7, i + 5), (i, i + 4, i + 6, i + 2)]
    e = 4 * (len(pts) - 1)
    out.faces += [(0, 2, 3, 1), (e, e + 1, e + 3, e + 2)]
    out.slots = [0] * len(out.faces)
    return out


def local_rect(f: Params, r: Rect) -> Rect:
    """World plan rect r in the local frame of f."""
    return plan_rect({"x": 0.0, "z": 0.0, "rotation_deg": -f["rotation_deg"]}, r[0] - f["x"], r[1] - f["x"], r[2] - f["z"], r[3] - f["z"])


def opening_of(p: Params, f: Params) -> Rect:
    """The opening a stair or escalator rises through: that of its group on the platform level, its well to the street."""
    if f["level"] == "platform":
        return next(o for o, units in platform_openings(p) if f["id"] in [u["id"] for u in units])
    return next(w for w in wells(p) if contains(w, footprint(f)))


def stair_guards(p: Params, f: Params) -> tuple[MeshData, MeshData]:
    """(glass, steel) of one stair: on each side a glass balustrade with a top rail (railings dims) standing in the
    steps, up to the ceiling where the side of the opening takes over as the wall, or up to the upper floor where the
    opening runs on beside the stair (an escalator in the same opening); none along a wall: both sides of an `enclosed` stair, and on the
    platform the side where the opening ends (stair_walls). Inside it a handrail from end post to end post, on brackets to the glass or the wall.
    With `middle_rail` one more in the middle, on posts."""
    q, r = p["stair"], p["railings"]
    hw, line = f["width"] / 2, nosing_line(p, f)
    riser = line[0][1]
    h, hd, half = q["handrail_height"], q["handrail_size"], q["handrail_size"] / 2
    zg = hw - r["rail_width"]
    zh = zg - r["glass_thickness"] / 2 - q["handrail_clearance"] - half
    under = r["height"] - r["rail_depth"]
    ceiling = p["levels"]["concourse_height" if f["level"] == "concourse" else "platform_height"]
    opening = local_rect(f, opening_of(p, f))
    xs, ys = [x for x, _ in line], [y for _, y in line]
    glass, steel = MeshData(), MeshData()
    for side, edge in ((-1, -opening[2]), (1, opening[3])):
        top = math.inf if edge > hw + EPS else ceiling
        wall = f.get("enclosed") or (f["level"] == "platform" and top == ceiling)
        if not wall:
            lap = top + r["rail_depth"]
            run = line_below(line, lap - under)
            # One riser more than that: a tread is lower than the line through the nosings above it.
            run += [v for v in line_below(line, lap + riser) if v[0] > run[-1][0] + EPS]
            g, w = r["glass_thickness"] / 2, r["rail_width"] / 2
            glass.extend(band([(x, y - 2 * riser, min(y + under, lap)) for x, y in run], side * zg - g, side * zg + g))
            steel.extend(band([(x, y + under, y + r["height"]) for x, y in line_below(line, top - r["height"])], side * zg - w, side * zg + w))
        zc = side * zh
        steel.extend(band([(x, y + h - hd, y + h) for x, y in line], zc - half, zc + half))
        for x0, floor, y in ((xs[0], 0.0, ys[0]), (xs[-1] - hd, ys[-1], ys[-1])):
            steel.extend(box(x0, x0 + hd, floor, y + h - hd, zc - half, zc + half))
        n = math.ceil((xs[-1] - xs[0]) / q["bracket_pitch"])
        for i in range(1, n):
            x = xs[0] + i * (xs[-1] - xs[0]) / n
            y = float(np.interp(x, xs, ys)) + h - half
            on_glass = not wall and y < top
            steel.extend(box(x - half / 2, x + half / 2, y - half / 2, y + half / 2, *sorted((zc, side * (zg if on_glass else hw)))))
    if f.get("middle_rail"):
        steel.extend(band([(x, y + h - hd, y + h) for x, y in line], -half, half))
        posts = [(xs[0], 0.0), (xs[-1] - hd, ys[-1])] + [(x0 + q["tread"] / 2, y) for x0, _, y in stair_treads(p, f)[:-1][:: round(q["bracket_pitch"] / q["tread"])]]
        for x, floor in posts:
            steel.extend(box(x, x + hd, floor, float(np.interp(x, xs, ys)) + h - hd, -half, half))
    at = (f["x"], level_ffl(p, f["level"]), f["z"], f["rotation_deg"])
    return transformed(glass, *at), transformed(steel, *at)


def circulation(p: Params) -> list[Params]:
    """Every escalator and stair (facilities and plain street stairs), as facility-like dicts with a level."""
    out = [f for f in sorted(p["facilities"], key=lambda f: f["id"]) if f["kind"] in ("escalator", "stair")]
    return out + [{**s, "kind": "stair", "level": "concourse"} for s in p["street_stairs"]]


def tactile_strips(p: Params) -> MeshData:
    """Yellow tactile warning strips across the full width, gap beyond the bottom and top end of every stair and
    escalator footprint: on the lower floor and on the upper floor (or the street plinth)."""
    t = p["tactile"]
    out = MeshData()
    for f in circulation(p):
        hl, hw, rise = f["length"] / 2, f["width"] / 2, stair_rise(p, f["level"])
        local = MeshData()
        local.extend(box(-hl - t["gap"] - t["depth"], -hl - t["gap"], 0.0, t["height"], -hw, hw))
        local.extend(box(hl + t["gap"], hl + t["gap"] + t["depth"], rise, rise + t["height"], -hw, hw))
        out.extend(transformed(local, f["x"], level_ffl(p, f["level"]), f["z"], f["rotation_deg"]))
    return out


def granite_pixels(p: Params) -> np.ndarray:
    return tile_pixels(p["floor_texture"], p["tiles"]["concourse"])


def tile_pixels(q: Params, tile_m: float) -> np.ndarray:
    """RGBA (0..1, sRGB, rows bottom-up) of a tiled finish texture (`floor_texture`, `street.paving`): tiles_per_side x
    tiles_per_side tiles of tile_m with darker joints, a per-tile tone and speckle; seeded, so the same params give
    the same image."""
    size, n = q["size_px"], q["tiles_per_side"]
    tile_px = size / n
    joint_px = q["joint_width"] * tile_px / tile_m
    rng = np.random.default_rng(q["seed"])
    tone = 1.0 + q["tone_variation"] * rng.uniform(-1.0, 1.0, (n, n))
    idx = np.arange(size)
    tiles = (idx // tile_px).astype(int)
    shade = tone[tiles[:, None], tiles[None, :]]
    grain = rng.normal(0.0, 0.5, (size, size))
    flecks = rng.random((size, size))
    grain = np.where(flecks < 0.04, -2.0, np.where(flecks > 0.97, 1.5, grain))
    grain = (grain + np.roll(grain, 1, 0) + np.roll(grain, 1, 1) + np.roll(grain, (1, 1), (0, 1))) / 4
    base = np.array([int(q["base_colour"][i : i + 2], 16) / 255 for i in (1, 3, 5)])
    joint = np.array([int(q["joint_colour"][i : i + 2], 16) / 255 for i in (1, 3, 5)])
    rgb = base[None, None, :] * (shade * (1.0 + q["speckle"] * grain))[:, :, None]
    edge = np.minimum(idx % tile_px, tile_px - idx % tile_px)
    on_joint = (edge[:, None] < joint_px / 2) | (edge[None, :] < joint_px / 2)
    rgb = np.where(on_joint[:, :, None], joint[None, None, :], rgb)
    rgba = np.concatenate([np.clip(rgb, 0.0, 1.0), np.ones((size, size, 1))], axis=2)
    return (np.round(rgba * 255) / 255).astype(np.float32)


def opening_railing(p: Params, opening: Rect, units: list[Params], y: float) -> tuple[MeshData, MeshData]:
    """Glass panels and top rail on the floor at y round one floor opening, set back outside its edge: both long sides
    and the foot end. The head end stays open over the width of each unit (escalator landing / stair top) and is
    closed on the edge between two units. Raises unless the units' heads lie on the opening's head edge, flush with
    both long sides."""
    r, f = p["railings"], units[0]
    g, w, s = r["glass_thickness"] / 2, r["rail_width"] / 2, r["setback"]
    if s < w:
        raise RuntimeError(f"railings: no room for the rail ({r['rail_width']} m) beside an opening")
    x0, x1, z0, z1 = local_rect(f, opening)
    heads = sorted((local_rect(f, footprint(u)) for u in units), key=lambda h: h[2])
    if any(abs(h[1] - x1) > EPS for h in heads) or abs(heads[0][2] - z0) > EPS or abs(heads[-1][3] - z1) > EPS:
        raise RuntimeError(f"opening {opening}: the heads of {[stair_name(u) for u in units]} must lie on its head edge and fill its width")
    under, top = r["height"] - r["rail_depth"], r["height"]
    glass, rail = MeshData(), MeshData()
    for zc in (z0 - s, z1 + s):
        glass.extend(box(x0 - s, x1, 0.0, under, zc - g, zc + g))
        rail.extend(box(x0 - s - w, x1, under, top, zc - w, zc + w))
    glass.extend(box(x0 - s - g, x0 - s + g, 0.0, under, z0 - s, z1 + s))
    rail.extend(box(x0 - s - w, x0 - s + w, under, top, z0 - s + w, z1 + s - w))
    for a, b in subtract((z0, z1), [(h[2], h[3]) for h in heads]):
        glass.extend(box(x1 + w - g, x1 + w + g, 0.0, under, a, b))
        rail.extend(box(x1, x1 + 2 * w, under, top, a, b))
    return tuple(transformed(m, f["x"], y, f["z"], f["rotation_deg"]) for m in (glass, rail))  # type: ignore[return-value]


def shell_glass(p: Params) -> MeshData:
    out = railings(p)[0]
    out.extend(fences(p)[0])
    for room, front in rooms(p):
        out.extend(wall_room(p, room, front)[1])
    return out


def shell_steel(p: Params) -> MeshData:
    out = railings(p)[1]
    out.extend(fences(p)[1])
    for room, front in rooms(p):
        out.extend(wall_room(p, room, front)[2])
    for d in p["staff_doors"]:
        out.extend(staff_door_parts(p, d)[0])
    out.extend(point_machines(p))
    return out


def railings(p: Params) -> tuple[MeshData, MeshData]:
    """Railings round the opening of every platform group in the concourse floor and every entrance well in the street plinths
    (the lifts are enclosed by their shafts), plus the balustrades and handrails of every stair."""
    glass, rail = MeshData(), MeshData()
    units = circulation(p)
    parts = [opening_railing(p, opening, group, p["levels"]["concourse_ffl"]) for opening, group in platform_openings(p)]
    parts += [opening_railing(p, w, [f for f in units if f["level"] == "concourse" and contains(w, footprint(f))], p["levels"]["street_datum"]) for w in wells(p)]
    parts += [stair_guards(p, f) for f in units if f["kind"] == "stair"]
    for g, r in parts:
        glass.extend(g)
        rail.extend(r)
    return glass, rail


def stairs(p: Params) -> MeshData:
    """STR-C / STR-P facilities plus the plain street stairs (concourse floor to the street, no facility ID)."""
    out = MeshData()
    for f in circulation(p):
        if f["kind"] == "stair":
            out.extend(stair(p, f), slot=None)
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
    """The pieces of a row between the holes, but none shorter than min_length."""
    led = p["lighting"]["led"]
    z0, z1 = zc - led["width"] / 2, zc + led["width"] / 2
    out = MeshData()
    for a, b in clear_spans(x0, x1, z0, z1, holes):
        if b - a >= led["min_length"]:
            out.extend(box(a, b, y_top - led["depth"], y_top, z0, z1))
    return out


def led_strips(p: Params) -> MeshData:
    """DESIGN "3D look" Lighting: LED strips under the platform ceiling on both sides of the blades, two across every way up between its walls, small lamps on the
    tunnel walls, rows under the concourse ceiling over each public rect that contains them, interrupted over ceiling voids,
    rooms (whose walls reach the ceiling) and the vaults, one lamp in every room with a window and one before each door of the others, one in every niche
    beside the rooms at the end walls of the hall, and strips across every vault."""
    led = p["lighting"]["led"]
    out = MeshData()
    platform_y = p["levels"]["platform_ffl"] + p["levels"]["platform_height"]
    for sign in (-1, 1):
        zc = sign * (p["platform"]["edge_offset"] - led["platform_edge_inset"])
        out.extend(strip_row(p, -platform_inner_x(p), platform_inner_x(p), zc, platform_y, voids(p, "platform")))
    blades, a, b = baffle_positions(p, baffle_rect(p)), led["width"], led["width"] / 2
    for (x0, x1, z0, z1), units in platform_openings(p):
        up, edge = (1, x0) if units[0]["rotation_deg"] == 0 else (-1, x1)
        x = min((x for x in blades if (edge - x) * up > 0), key=lambda x: abs(edge - x)) - up * p["platform"]["ceiling"]["baffle_pitch"] / 2
        out.extend(box(x - b, x + b, platform_y - led["depth"], platform_y, z0 + a, z1 - a))
        out.extend(box(*sorted((edge, edge + up * led["depth"])), platform_y + a, platform_y + 2 * a, z0 + a, z1 - a))
    (x0, x1), hz, half = box_x(p), inner_z(p), led["trackway_length"] / 2
    n = math.floor((x1 - x0) / led["trackway_pitch"])
    for x in (p["box"]["centre_x"] + (i - (n - 1) / 2) * led["trackway_pitch"] for i in range(n)):
        for side in (-1, 1):
            out.extend(box(x - half, x + half, led["trackway_y"], led["trackway_y"] + led["width"], *sorted((side * hz, side * (hz - led["depth"])))))
    room_holes = voids(p, "concourse") + [room_rect(r) for r, _ in rooms(p)] + [vault_zone(p)]
    for zc in led["concourse_rows_z"]:
        for r in public_rects(p):
            if r[2] < zc - led["width"] / 2 and zc + led["width"] / 2 < r[3]:
                out.extend(strip_row(p, r[0], r[1], zc, ceiling_y_at(p, (r[0] + r[1]) / 2), room_holes))
    for r, front in rooms(p):
        q, y, off = room_rect(r), ceiling_y_at(p, r["x"]), led["before_doors"]
        xc, zc, a, b = (q[0] + q[1]) / 2, (q[2] + q[3]) / 2, max(q[1] - q[0], q[3] - q[2]) / 2 - led["room_margin"], led["width"] / 2
        if q[3] - q[2] > q[1] - q[0]:
            a, b = b, a
        lamps = [(xc - a, xc + a, zc - b, zc + b)]
        if front == "doors":
            lamps = [plan_rect(r, x - off, x + off, r["depth"] + off - led["width"] / 2, r["depth"] + off + led["width"] / 2) for x in r["doors"]]
        for q in lamps:
            out.extend(box(q[0], q[1], y - led["depth"], y, q[2], q[3]))
    hall, m = hall_rect(p), led["room_margin"]
    for wall, into in ((hall[0], 1), (hall[1], -1)):
        beside = [r for r in [room_rect(r) for r, _ in rooms(p)] + public_rects(p) if r != hall and min(abs(r[0] - wall), abs(r[1] - wall)) < EPS]
        deep = max((r[1] - r[0] for r in beside if contains(hall, r)), default=0)  # without a room there is no niche
        for z0, z1 in subtract(hall[2:], [r[2:] for r in beside]) if deep else []:
            if z1 - z0 >= led["niche_min"] and not any(z0 < zc < z1 for zc in led["concourse_rows_z"]):
                zc = (z0 + z1) / 2
                out.extend(box(*sorted((wall + into * m, wall + into * (deep - m))), hall_ceiling_y(p) - led["depth"], hall_ceiling_y(p), zc - led["width"] / 2, zc + led["width"] / 2))
    for b in vault_bays(p):
        lights = max(1, round((b[1] - b[0]) / p["concourse"]["ceiling"]["vault_light_pitch"]))
        for x in (b[0] + (i + 0.5) / lights * (b[1] - b[0]) for i in range(lights)):
            out.extend(across([(z, y - led["depth"], y) for z, y in vault_arc(p)], x - led["width"] / 2, x + led["width"] / 2))
    for r in passage_rects(p):
        out.extend(passage_strip(p, r, concourse_ceiling_y(p), voids(p, "concourse")))
    return out


def strip_line(r: Rect, openings: list[Rect]) -> float:
    """Z of the strip row in rect r, walked along X: its centreline, or where a well lies on that and leaves 1 m or more
    beside it, the middle of the wider side; cut over the well, the row would leave the way up dark."""
    mid = (r[2] + r[3]) / 2
    sides = [side for w in openings if w[0] < r[1] and r[0] < w[1] and w[2] < mid < w[3] for side in ((r[2], w[2]), (w[3], r[3]))]
    z0, z1 = max(sides, key=lambda side: side[1] - side[0], default=(mid, mid))
    return (z0 + z1) / 2 if z1 - z0 >= 1 - EPS else mid


def passage_strip(p: Params, r: Rect, y_top: float, holes: list[Rect]) -> MeshData:
    """One strip row (strip_line) in passage rect r along its walking direction, under the passage ceiling,
    interrupted over the wells and street lifts: along Z for a rect that reaches a long box wall (walked through its
    mouth), else along its longer side."""
    hz = inner_z(p)
    at_wall = any(r[2] - EPS <= side * hz <= r[3] + EPS for side in (-1, 1))
    if r[1] - r[0] >= r[3] - r[2] and not at_wall:
        return strip_row(p, r[0], r[1], strip_line(r, wells(p)), y_top, holes)
    swap = lambda q: (q[2], q[3], q[0], q[1])  # noqa: E731
    m = strip_row(p, r[2], r[3], strip_line(swap(r), [swap(w) for w in wells(p)]), y_top, [swap(h) for h in holes])
    return MeshData([(z, y, x) for x, y, z in m.verts], m.faces, m.slots)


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


def plinth_rects(p: Params, letters: str | None = None) -> list[Rect]:
    """Street slabs of every entrance (or of the given letters): its `plinth` rects, or else its passages outside the box."""
    out: list[Rect] = []
    for e in (e for e in p["entrances"] if letters is None or e["id"][-1] in letters):
        out += [rect_of(r) for r in e["plinth"]] if "plinth" in e else [q for r in passage_rects(p, e["id"][-1]) for q in outside_box(p, r)]
    return sorted(out)


def street_lifts(p: Params) -> list[Params]:
    return [f for f in p["facilities"] if f["kind"] == "lift" and f["level"] == "concourse"]


def street_lift_footprints(p: Params) -> list[Rect]:
    return [footprint(f) for f in street_lifts(p)]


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
    a street stair; every well holds one and lies inside its entrance's passage rects and, with the railing round it, on its street
    slab, where every canopy stands too; every street lift inside the passages and clear of the wells; no canopy post
    stands in a well or its railing. Raises RuntimeError."""
    m = p["railings"]["setback"] + p["railings"]["rail_width"] / 2
    railed = lambda w: (w[0] - m, w[1] + m, w[2] - m, w[3] + m)  # noqa: E731
    owner = {rect_of(w): e["id"] for e in p["entrances"] for w in e.get("wells", [])}
    for e in p["entrances"]:
        letter = e["id"][-1]
        for w in (rect_of(w) for w in e.get("wells", [])):
            if not covered(w, passage_rects(p, letter)):
                raise RuntimeError(f"{e['id']}: well {w} is not inside its passage rects")
        for r in [railed(rect_of(w)) for w in e.get("wells", [])] + [rect_of(c) for c in e.get("canopies", [])]:
            if not covered(r, plinth_rects(p, letter)):
                raise RuntimeError(f"{e['id']}: railed well or canopy {r} is not on its street slab")
        for c in e.get("canopies", []):
            for post in canopy_posts(p, rect_of(c)):
                if any(intersects(post, railed(w)) for w in wells(p)):
                    raise RuntimeError(f"{e['id']}: canopy post {post} stands in a well or its railing")
    circulation = [(f["id"], footprint(f), None) for f in p["facilities"] if f["level"] == "concourse" and f["kind"] in ("escalator", "stair")]
    circulation += [(f"street stair {s['entrance']}", footprint(s), f"ENT-{s['entrance']}") for s in p["street_stairs"]]
    for name, fp, entrance in circulation:
        hits = [w for w in owner if contains(w, fp)]
        if len(hits) != 1 or (entrance is not None and owner[hits[0]] != entrance):
            raise RuntimeError(f"{name}: footprint {fp} must lie inside exactly one well{' of ' + entrance if entrance else ''} (inside {len(hits)})")
    for w, entrance in owner.items():
        if not any(contains(w, fp) for _, fp, _ in circulation):
            raise RuntimeError(f"{entrance}: no stair or escalator comes up through its well {w}")
    for f in street_lifts(p):
        fp = footprint(f)
        if not covered(fp, passage_rects(p)) or any(intersects(fp, w) for w in wells(p)):
            raise RuntimeError(f"{f['id']}: footprint {fp} must lie inside the passage rects, clear of the wells")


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
            out.extend(slab(q, y0, roof_y(p), voids(p, "concourse")))
    return out


def passage_walls(p: Params) -> MeshData:
    return wall_boxes(public_and_passage_walls(p)[1], p["levels"]["concourse_ffl"], concourse_ceiling_y(p))


def plinth_bottom(p: Params) -> float:
    return p["levels"]["street_datum"] - p["entrance"]["plinth_thickness"]


def well_walls(p: Params) -> MeshData:
    """Walls round each well and street-lift shaft from the passage ceiling top up to the plinth underside."""
    t = p["finishes"]["wall_thickness"]
    out = MeshData()
    for r in voids(p, "concourse"):
        out.extend(boundary_walls([r], [], t, roof_y(p), plinth_bottom(p)))
    return out


def plinths(p: Params) -> MeshData:
    """The street slabs, top at the street datum, with the wells and street lifts cut out."""
    out = MeshData()
    for r in plinth_rects(p):
        out.extend(slab(r, plinth_bottom(p), p["levels"]["street_datum"], voids(p, "concourse")))
    return out


def canopies(p: Params) -> MeshData:
    """Canopies of the entrances without a `style`: corner posts and a roof."""
    e, y = p["entrance"], p["levels"]["street_datum"]
    roof = y + e["canopy_height"] - e["canopy_roof"]
    out = MeshData()
    for c in (rect_of(c) for ent in p["entrances"] if "style" not in ent for c in ent.get("canopies", [])):
        for x0, x1, z0, z1 in canopy_posts(p, c):
            out.extend(box(x0, x1, y, roof, z0, z1))
        out.extend(box(c[0], c[1], roof, y + e["canopy_height"], c[2], c[3]))
    return out


# ---------- world P1 (decision 108): floor bands (I1), styled entrances and street (E1) ----------


def floor_bands(p: Params) -> MeshData:
    """Charcoal bands (slot 0) and dark tactile guide strips (slot 1) on the concourse and platform floors."""
    q = p["floor_bands"]
    out = MeshData()
    for b in q["items"]:
        y = level_ffl(p, b["level"])
        guide = b["kind"] == "guide"
        out.extend(box(b["x0"], b["x1"], y, y + q["guide_height" if guide else "band_height"], b["z0"], b["z1"]), slot=int(guide))
    return out


def check_floor_bands(p: Params) -> None:
    """Every band / guide lies on its floor (public concourse rects or the platform) and clear of the railed concourse
    voids, rooms, kiosks, counters, fences, gates and columns, or of the platform facilities, the walls round the stairs and the columns. Raises."""
    m = p["railings"]["setback"] + p["railings"]["rail_width"] / 2
    concourse = [(f"void {v}", (v[0] - m, v[1] + m, v[2] - m, v[3] + m)) for v in voids(p, "platform")]
    concourse += item_rects(p) + gate_rects(p) + column_rects(p, "concourse")
    platform = [(f["id"], footprint(f)) for f in p["facilities"] if f["level"] == "platform"]
    platform += [(f"wall round the stairs {outline}", outline) for outline, _ in stair_walls(p)] + column_rects(p, "platform")
    for b in p["floor_bands"]["items"]:
        r = rect_of(b)
        if b["kind"] not in ("band", "guide") or b["level"] not in ("concourse", "platform"):
            raise RuntimeError(f"floor band {r}: kind must be band or guide, level concourse or platform")
        on_floor = covered(r, public_rects(p)) if b["level"] == "concourse" else contains(platform_rect(p), r)
        if not on_floor:
            raise RuntimeError(f"floor {b['kind']} {r} is not on the {b['level']} floor")
        for name, o in concourse if b["level"] == "concourse" else platform:
            if intersects(r, o):
                raise RuntimeError(f"floor {b['kind']} {r} overlaps {name}")


def pavement_y(p: Params) -> float:
    return p["levels"]["street_datum"] - p["entrance_style"]["threshold_rise"]


def front_frame(c: Rect, rotation_deg: float) -> tuple[float, float, float, float]:
    """Front edge centre (x, z), depth (along the front direction) and width of canopy rect c whose open front faces
    the entrance's rotation_deg (0 +X, 180 -X, -90 +Z, 90 -Z), for `transformed` from the local frame where the
    building spans x -depth..0 and z -width/2..width/2 and the street lies at +x."""
    x0, x1, z0, z1 = c
    xc, zc = (x0 + x1) / 2, (z0 + z1) / 2
    fronts = {0: (x1, zc, x1 - x0, z1 - z0), 180: (x0, zc, x1 - x0, z1 - z0), -90: (xc, z1, z1 - z0, x1 - x0), 90: (xc, z0, z1 - z0, x1 - x0)}
    return fronts[int(rotation_deg)]


def steps_length(p: Params) -> float:
    q = p["entrance_style"]
    return (q["threshold_risers"] - 1) * q["threshold_tread"]


def steps_rect(p: Params, e: Params, c: Rect) -> Rect:
    """World plan rect of the threshold steps in front of a styled entrance (full canopy width for a canopy,
    between the portal walls for a portal)."""
    fx, fz, _, width = front_frame(c, e["rotation_deg"])
    half = width / 2 - (p["entrance_style"]["portal"]["wall"] if e["style"] == "portal" else 0.0)
    a = math.radians(e["rotation_deg"])
    dx, dz = math.cos(a), -math.sin(a)
    ex, ez = fx + dx * steps_length(p), fz + dz * steps_length(p)
    xs, zs = sorted((fx, ex)), sorted((fz, ez))
    return (xs[0], xs[1], fz - half, fz + half) if abs(dx) > 0.5 else (fx - half, fx + half, zs[0], zs[1])


def sloped_bar(x0: float, y0: float, x1: float, y1: float, z: float, s: float) -> MeshData:
    """Square bar of section s from (x0, y0) to (x1, y1) at z (handrail run)."""
    h = s / 2
    verts = [(x, y + dy, z + dz) for x, y in ((x0, y0), (x1, y1)) for dy, dz in ((-h, -h), (h, -h), (h, h), (-h, h))]
    faces = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    return MeshData(verts, faces, [0] * len(faces))


def threshold(p: Params, half: float, palette: dict[str, int]) -> MeshData:
    """Local frame (street at +x): steps down from the threshold at x 0 to the pavement, nosing on each tread, a
    yellow strip on the threshold and on the pavement, a handrail on posts at each side."""
    q, t, st = p["entrance_style"], p["tactile"], p["stair"]
    y, yp = p["levels"]["street_datum"], pavement_y(p)
    riser, tread, n = q["threshold_rise"] / q["threshold_risers"], q["threshold_tread"], q["threshold_risers"]
    run, nose = steps_length(p), st["nosing_depth"]
    bottom = yp - p["street"]["pavement_thickness"]
    out = MeshData()
    for k in range(1, n):
        top = y - k * riser
        out.extend(box((k - 1) * tread, k * tread - nose, bottom, top, -half, half), palette["mat.stair-stone"])
        out.extend(box(k * tread - nose, k * tread, bottom, top, -half, half), palette["mat.stair-nosing"])
    out.extend(box(-t["gap"] - t["depth"], -t["gap"], y, y + t["height"], -half + 0.2, half - 0.2), palette["mat.queue-line"])
    out.extend(box(run + t["gap"], run + t["gap"] + t["depth"], yp, yp + t["height"], -half, half), palette["mat.queue-line"])
    hh, hs, ext = st["handrail_height"], st["handrail_size"], st["handrail_extension"]
    for z in (-half + 0.35, half - 0.35):
        out.extend(sloped_bar(-ext, y + hh, 0.0, y + hh, z, hs), palette["mat.stainless"])
        out.extend(sloped_bar(0.0, y + hh, run, yp + hh + riser, z, hs), palette["mat.stainless"])
        out.extend(sloped_bar(run, yp + hh + riser, run + ext, yp + hh + riser, z, hs), palette["mat.stainless"])
        out.extend(box(-ext, -ext + hs, y, y + hh, z - hs / 2, z + hs / 2), palette["mat.stainless"])
        out.extend(box(run + ext - hs, run + ext, yp, yp + hh + riser, z - hs / 2, z + hs / 2), palette["mat.stainless"])
    return out


def canopy_style(p: Params, depth: float, width: float, palette: dict[str, int]) -> MeshData:
    """Local frame: corner frame posts, framed glass side and back walls (tinted lower part, vent gap under the roof),
    a white cantilevered roof with soffit panel joints and two rows of recessed linear lights."""
    q, e, y = p["entrance_style"]["canopy"], p["entrance"], p["levels"]["street_datum"]
    roof = y + e["canopy_height"] - e["canopy_roof"]
    glass_top, tint, mw = roof - q["vent_gap"], y + q["tint_height"], q["mullion"]
    hw = width / 2
    out = MeshData()
    for x0, x1, z0, z1 in canopy_posts(p, (-depth, 0.0, -hw, hw)):
        out.extend(box(x0, x1, y, roof, z0, z1), palette["mat.canopy-white"])
    walls = [("x", z, -depth, 0.0) for z in (-hw + mw, hw - mw)] + [("z", -depth + mw, -hw, hw)]
    for axis, c, a, b in walls:
        n = max(1, math.ceil((b - a) / q["mullion_pitch"]))
        cuts = [a + (b - a) * i / n for i in range(n + 1)]
        for lo, hi, token in ((y, tint, "mat.glass-green"), (tint, glass_top, "mat.psd-glass")):
            g = p["railings"]["glass_thickness"] / 2
            out.extend(box(a, b, lo, hi, c - g, c + g) if axis == "x" else box(c - g, c + g, lo, hi, a, b), palette[token])
        for v in cuts:
            out.extend(box(v - mw / 2, v + mw / 2, y, glass_top, c - mw / 2, c + mw / 2) if axis == "x" else box(c - mw / 2, c + mw / 2, y, glass_top, v - mw / 2, v + mw / 2), palette["mat.canopy-white"])
        for h in (tint, glass_top - mw):
            out.extend(box(a, b, h, h + mw, c - mw / 2, c + mw / 2) if axis == "x" else box(c - mw / 2, c + mw / 2, h, h + mw, a, b), palette["mat.canopy-white"])
    x0, x1, so = -depth, q["front_overhang"], q["side_overhang"]
    out.extend(box(x0, x1, roof, y + e["canopy_height"], -hw - so, hw + so), palette["mat.canopy-white"])
    j, pitch = q["soffit_joint"], q["soffit_panel"]
    for i in range(1, math.ceil((x1 - x0) / pitch)):
        out.extend(box(x0 + i * pitch - j / 2, x0 + i * pitch + j / 2, roof - 0.004, roof, -hw - so, hw + so), palette["mat.wall-panel"])
    for zj in (-hw / 2, 0.0, hw / 2):
        out.extend(box(x0, x1, roof - 0.004, roof, zj - j / 2, zj + j / 2), palette["mat.wall-panel"])
    ll, lw = q["light_length"] / 2, q["light_width"] / 2
    n = math.floor((x1 - x0) / q["light_pitch"])
    for i in range(n):
        xc = x0 + (x1 - x0 - (n - 1) * q["light_pitch"]) / 2 + i * q["light_pitch"]
        for zc in (-q["light_row_offset"], q["light_row_offset"]):
            out.extend(box(xc - ll, xc + ll, roof - 0.008, roof, zc - lw, zc + lw), palette[LED_TOKEN])
    return out


def portal_style(p: Params, depth: float, width: float, palette: dict[str, int]) -> MeshData:
    """Local frame: a box clad in dark-grey panels (side and back walls, roof block) over the opening, a front frame
    standing forward and outside it so the opening reads recessed, a soffit grid of square downlights."""
    q, y, yp = p["entrance_style"]["portal"], p["levels"]["street_datum"], pavement_y(p)
    hw, w, f = width / 2, q["wall"], q["frame"]
    top, soffit = y + q["height"], y + q["opening_height"]
    out = MeshData()
    for z0, z1 in ((-hw, -hw + w), (hw - w, hw)):
        out.extend(box(-depth, 0.0, y, soffit, z0, z1), palette["mat.portal-cladding"])
    out.extend(box(-depth, -depth + w, y, soffit, -hw + w, hw - w), palette["mat.portal-cladding"])
    out.extend(box(-depth, 0.0, soffit, top, -hw, hw), palette["mat.portal-cladding"])
    for z0, z1 in ((-hw - f, -hw + w), (hw - w, hw + f)):
        out.extend(box(0.0, f, yp, soffit, z0, z1), palette["mat.portal-cladding"])
    out.extend(box(0.0, f, soffit, top + f, -hw - f, hw + f), palette["mat.portal-cladding"])
    d, pitch = q["downlight"] / 2, q["downlight_pitch"]
    nz = max(1, math.floor((width - 2 * w) / pitch))
    nx = max(1, math.floor(depth / pitch))
    for i in range(nx):
        xc = -depth + (depth - (nx - 1) * pitch) / 2 + i * pitch
        for k in range(nz):
            zc = -(nz - 1) * pitch / 2 + k * pitch
            out.extend(box(xc - d, xc + d, soffit - 0.01, soffit, zc - d, zc + d), palette[LED_TOKEN])
    return out


ENTRANCE_TOKENS = ["mat.canopy-white", "mat.portal-cladding", "mat.psd-glass", "mat.glass-green", "mat.wall-panel", "mat.stair-stone", "mat.stair-nosing", "mat.queue-line", "mat.stainless", LED_TOKEN]


def styled_entrance(p: Params, e: Params) -> tuple[MeshData, list[str]]:
    """SHELL-entrance-<letter>: the style geometry and threshold steps of every canopy of a styled entrance, in world
    coordinates; returns the mesh and its slot tokens."""
    palette = {t: i for i, t in enumerate(ENTRANCE_TOKENS)}
    out = MeshData()
    for c in (rect_of(c) for c in e["canopies"]):
        fx, fz, depth, width = front_frame(c, e["rotation_deg"])
        local = (canopy_style if e["style"] == "canopy" else portal_style)(p, depth, width, palette)
        half = width / 2 - (p["entrance_style"]["portal"]["wall"] if e["style"] == "portal" else 0.0)
        local.extend(threshold(p, half, palette), None)
        out.extend(transformed(local, fx, 0.0, fz, e["rotation_deg"]), None)
    return out, ENTRANCE_TOKENS


def street_holes(p: Params) -> list[Rect]:
    """Plan rects the pavement leaves open: the plinths of the styled entrances and their threshold steps."""
    out: list[Rect] = []
    for e in p["entrances"]:
        if "style" in e:
            out += plinth_rects(p, e["id"][-1])
            out += [steps_rect(p, e, rect_of(c)) for c in e["canopies"]]
    return out


def pavement(p: Params) -> MeshData:
    """Pavement slabs (top threshold_rise below the street datum) with the plinths and steps cut out (slot 0), hedges
    (slot 1) and yellow tactile strips (slot 2)."""
    s, y = p["street"], pavement_y(p)
    out = MeshData()
    for r in s["pavement"]:
        out.extend(slab(rect_of(r), y - s["pavement_thickness"], y, street_holes(p)))
    for h in s["hedges"]:
        out.extend(box(h["x0"], h["x1"], y, y + h["height"], h["z0"], h["z1"]), slot=1)
    for t in s["tactile"]:
        out.extend(box(t["x0"], t["x1"], y, y + p["tactile"]["height"], t["z0"], t["z1"]), slot=2)
    return out


def road(p: Params) -> MeshData:
    """Road slab one kerb below the pavement (slot 0) with dashed lane lines and solid edge / centre lines (slot 1), open
    where a street slab stands in it: the road and its lines end road_lap under the slab's edge."""
    s = p["street"]
    x0, x1, z0, z1 = s["road"]
    y = pavement_y(p) - s["kerb"]
    w, h = s["marking_width"] / 2, s["marking_height"]
    dash, pitch = s["dash"]
    lap = s["road_lap"]
    holes = [(a + lap, b - lap, c + lap, d - lap) for a, b, c, d in plinth_rects(p) if contains((x0, x1, z0, z1), (a, b, c, d))]
    out = MeshData()
    out.extend(slab((x0, x1, z0, z1), y - s["road_thickness"], y, holes))
    lines = [(x0, x1, z) for z in s["edge_lines_z"]]
    for z in s["lane_lines_z"]:
        starts = [x0 + i * pitch + (pitch - dash) / 2 for i in range(math.floor((x1 - x0) / pitch))]
        lines += [(a, a + dash, z) for a in starts]
    for a, b, z in lines:
        for q0, q1 in clear_spans(a, b, z - w, z + w, holes):
            out.extend(box(q0, q1, y, y + h, z - w, z + w), slot=1)
    return out


def check_street(p: Params) -> None:
    """Every hedge and tactile rect lies on a pavement rect, clear of the plinths and steps; every styled entrance has
    a known style. Raises RuntimeError."""
    pavements, holes = [rect_of(r) for r in p["street"]["pavement"]], street_holes(p)
    for e in p["entrances"]:
        if "style" in e and e["style"] not in ("canopy", "portal"):
            raise RuntimeError(f"{e['id']}: style must be canopy or portal, got {e['style']}")
    for kind in ("hedges", "tactile"):
        for r in (rect_of(q) for q in p["street"][kind]):
            if not any(contains(v, r) for v in pavements) or any(intersects(r, h) for h in holes):
                raise RuntimeError(f"street {kind} {r} must lie on a pavement rect, clear of the plinths and steps")


# ---------- Blender side ----------


def add_world(p: Params, mats: dict[str, bpy.types.Material]) -> None:
    """World P1 nodes: SHELL-floor-bands under SHELL-tactile, SHELL-entrance-<letter> / SHELL-pavement / SHELL-road
    under SHELL-street (the viewer's cutaway ghosts / hides them with their parent). The pavement carries the paving
    texture on a metre box projection (TEXCOORD_0). Added after the bake: over the box roof they would turn its
    hidden faces visible to the hidden-face rays and take concourse lightmap area."""
    tactile, street_node = bpy.data.objects["SHELL-tactile"], bpy.data.objects["SHELL-street"]
    add_mesh_object("SHELL-floor-bands", floor_bands(p), ["mat.floor-band", "mat.tactile-guide"], mats, tactile)
    for e in (e for e in p["entrances"] if "style" in e):
        data, tokens = styled_entrance(p, e)
        used = sorted(set(data.slots))
        remap = {old: new for new, old in enumerate(used)}
        data.slots = [remap[s] for s in data.slots]
        obj = add_mesh_object(f"SHELL-entrance-{e['id'][-1]}", data, [tokens[i] for i in used], mats, street_node)
        obj["entranceStyle"] = e["style"]
    q = p["street"]["paving"]
    paving = mats["mat.paving"]
    image = compat.packed_image("street-paving", tile_pixels(q, q["tile"]), q["size_px"])
    compat.base_colour_texture(paving, image, BASE_UV, 1 / (q["tiles_per_side"] * q["tile"]))
    obj = add_mesh_object("SHELL-pavement", pavement(p), ["mat.paving", "mat.hedge", "mat.queue-line"], mats, street_node)
    obj.data.uv_layers.new(name=BASE_UV)
    box_project(obj.data)
    add_mesh_object("SHELL-road", road(p), ["mat.asphalt", "mat.road-marking"], mats, street_node)


def add_baffles(p: Params, mats: dict[str, bpy.types.Material]) -> None:
    """The blades under the platform's ceiling, one mesh for all of them."""
    parent = link(bpy.data.objects.new("SHELL-baffles", None))
    parent.location = to_blender((0.0, p["levels"]["platform_ffl"] + p["levels"]["platform_height"], 0.0))
    parent["materialToken"] = "mat.ceiling-baffle"
    r = baffle_rect(p)
    mesh = make_mesh("SHELL-baffle", baffle_blade(p, r), [mats["mat.ceiling-baffle"]])
    for i, x in enumerate(baffle_positions(p, r)):
        obj = link(bpy.data.objects.new(f"SHELL-baffle-{i:04d}", mesh), parent)
        obj.location = to_blender((x, 0.0, 0.0))
        obj["materialToken"] = "mat.ceiling-baffle"


def add_staff_doors(p: Params, mats: dict[str, bpy.types.Material]) -> None:
    """SHELL-staff-door-<n> hinge nodes (unrotated) with the closed leaf child SHELL-staff-door-<n>-leaf."""
    for n, d in enumerate(p["staff_doors"], start=1):
        hinge, leaf = staff_door_leaf(p, d)
        node = link(bpy.data.objects.new(f"SHELL-staff-door-{n}", None))
        node.location = to_blender(hinge)
        node["hingeAxis"] = "y"
        node["swingAngleDeg"] = p["staff_door"]["swing_angle_deg"]
        node["restState"] = "closed"
        add_mesh_object(f"SHELL-staff-door-{n}-leaf", leaf, ["mat.wall-panel"], mats, node)


def add_facility_empty(p: Params, f: Params) -> None:
    obj = link(bpy.data.objects.new(f["id"], None))
    obj.location = to_blender((f["x"], f["y"] if "y" in f else level_ffl(p, f["level"]), f["z"]))
    obj.rotation_euler = (0.0, 0.0, math.radians(f["rotation_deg"]))
    obj["facilityKind"] = f["kind"]
    obj["level"] = f["level"]
    if f["kind"] == "lift" and f["level"] == "concourse":
        obj["propKind"] = "lift-street"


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


def build(p: Params) -> tuple[dict[str, list[bpy.types.Object]], dict[str, bpy.types.Material]]:
    """Builds the scene but the world nodes; returns the lightmapped objects per level and the shell materials. Stairs span both levels and the
    baffles share one mesh, so neither is lightmapped (the PSD rails and LED strips neither)."""
    mats = {token: make_material(token) for token in SHELL_MATERIALS}
    mats[LED_TOKEN] = led_material(p)
    lit: list[tuple[str, str, MeshData, list[str]]] = [
        ("platform", "SHELL-trackbed-1", trackbed(p, -1), ["mat.floor-platform", "mat.track-slab"]),
        ("platform", "SHELL-trackbed-2", trackbed(p, 1), ["mat.floor-platform", "mat.track-slab"]),
        ("platform", "SHELL-platform-floor", platform_floor(p), ["mat.floor-platform", "mat.queue-line"]),
        ("platform", "SHELL-platform-walls", platform_walls(p), ["mat.wall-panel"]),
        ("platform", "SHELL-platform-ceiling", platform_ceiling(p), ["mat.ceiling-panel"]),
        ("platform", "SHELL-platform-columns", column_mesh(p, "platform"), ["mat.wall-panel"]),
        ("concourse", "SHELL-concourse-floor", concourse_floor(p), ["mat.floor-concourse"]),
        ("concourse", "SHELL-concourse-walls", concourse_walls(p), ["mat.wall-white", "mat.sign-panel"]),
        ("concourse", "SHELL-concourse-ceiling", concourse_ceiling(p), ["mat.ceiling-panel"]),
        ("concourse", "SHELL-concourse-columns", column_mesh(p, "concourse"), ["mat.wall-panel"]),
        ("concourse", "SHELL-passage-floor", passage_floor(p), ["mat.floor-concourse"]),
        ("concourse", "SHELL-passage-walls", passage_walls(p), ["mat.wall-white"]),
        ("concourse", "SHELL-passage-ceiling", passage_ceiling(p), ["mat.ceiling-panel"]),
    ]
    unlit: list[tuple[str, MeshData, list[str]]] = [
        ("SHELL-psd-rail-1", psd_rail(p, -1), ["mat.stainless"]),
        ("SHELL-psd-rail-2", psd_rail(p, 1), ["mat.stainless"]),
        ("SHELL-stairs", stairs(p), ["mat.stair-stone", "mat.stair-nosing"]),
        ("SHELL-tactile", tactile_strips(p), ["mat.queue-line"]),
        ("SHELL-rails", rails(p), ["mat.rail-steel"]),
        ("SHELL-glass", shell_glass(p), ["mat.psd-glass"]),
        ("SHELL-steel", shell_steel(p), ["mat.stainless"]),
        ("SHELL-led-strips", led_strips(p), [LED_TOKEN]),
        ("SHELL-wells", well_walls(p), ["mat.wall-white"]),
        ("SHELL-plinths", plinths(p), ["mat.track-slab"]),
        ("SHELL-canopies", canopies(p), ["mat.stainless"]),
        ("SHELL-kiosks", kiosk_parts(p), ["mat.wall-panel", "mat.sign-panel"]),
    ]
    levels: dict[str, list[bpy.types.Object]] = {}
    level_mats: dict[str, bpy.types.Material] = {}
    granite = compat.packed_image("floor-granite", granite_pixels(p), p["floor_texture"]["size_px"])
    period = p["floor_texture"]["tiles_per_side"] * p["tiles"]["concourse"]
    for level, name, data, tokens in lit:
        for t in tokens:
            if f"{t}@{level}" not in level_mats and t == "mat.floor-concourse":
                level_mats[f"{t}@{level}"] = level_material(t, level)
                compat.base_colour_texture(level_mats[f"{t}@{level}"], granite, "UVMap", 1 / period)
            level_mats.setdefault(f"{t}@{level}", level_material(t, level))
        local = {t: level_mats[f"{t}@{level}"] for t in tokens}
        levels.setdefault(level, []).append(add_mesh_object(name, data, tokens, local))
        if name.endswith("-columns"):
            compat.shade_smooth_by_angle(levels[level][-1].data, 45)
    # Slabs and roofs are nodes of their own: the viewer hides them while its own streets show.
    street = link(bpy.data.objects.new("SHELL-street", None))
    for name, data, tokens in unlit:
        add_mesh_object(name, data, tokens, mats, street if name in ("SHELL-plinths", "SHELL-canopies") else None)
    add_baffles(p, mats)
    add_staff_doors(p, mats)
    for f in sorted(p["facilities"] + psd_anchors(p) + entrance_anchors(p), key=lambda f: f["id"]):
        add_facility_empty(p, f)
    return levels, mats


def parse_args(argv: list[str]) -> tuple[bool, Path, Path]:
    args = argv[argv.index("--") + 1 :] if "--" in argv else []
    dry_run = args[:1] == ["--dry-run"]
    paths = args[1:] if dry_run else args
    if len(paths) != 2:
        raise SystemExit("usage: blender -b --python scripts/blender/shell.py -- [--dry-run] <params.json> <out.glb>")
    return dry_run, Path(paths[0]), Path(paths[1])


def check_plan(p: Params) -> None:
    """Every check of the plan that needs no mesh. Raises RuntimeError with what does not fit."""
    open_rects(p)
    check_entrances(p)
    check_rooms(p)
    check_columns(p)
    check_floor_bands(p)
    check_street(p)


def main() -> None:
    dry_run, params_path, out_path = parse_args(sys.argv)
    params: Params = json.loads(params_path.read_text(encoding="utf-8"))
    check_plan(params)
    compat.reset_scene()
    levels, mats = build(params)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    without_light = layout_lightmaps(params, levels)
    if dry_run:
        report = zone_report(params, levels, without_light)
        out_path.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    else:
        bake_lightmaps(params, levels, out_path.parent)
    add_world(params, mats)
    compat.export_glb(str(out_path.resolve()))
    print(f"shell: wrote {out_path} (Blender {compat.blender_version()})")


if __name__ == "__main__":
    run_main(main)
