"""Ticket gates (params/props.yaml), drawn with detail.py for props.py, each of the three levels for itself.

Frame of a prop as everywhere: metres, +X long side, +Y up, +Z front, base on y = 0, centred on X and Z. What is alike on both
sides is drawn once for z > 0 and mirrored. The viewer merges the gates by material and takes one material from each mesh:
so every mesh here has one.
"""

import math
from collections.abc import Sequence
from typing import Any

import bpy

import compat
from common import hex_to_linear, link, make_material, to_blender
from detail import V2, V3, Drawing, Edge, Solid, add_solid, circle, flat, pane, places, prism, rect, rim, rounded, rounded_box

Size = tuple[float, float, float]
Params = dict[str, Any]


def mirror_z(v: V3) -> V3:
    return (v[0], v[1], -v[2])


def lamp_material(name: str, colour: str, strength: float) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    compat.principled_bsdf(mat).inputs["Base Color"].default_value = (*hex_to_linear(colour), 1.0)
    compat.set_emission(mat, hex_to_linear(colour), strength)
    return mat


def add_meshes(prefix: str, solid: Solid, names: dict[str, str], mats: dict[str, bpy.types.Material], parent: bpy.types.Object) -> None:
    """One mesh `<prefix>-<name>` for each tag that `solid` has."""
    lost = {tag for _, tag in solid.faces} - set(names)
    if lost:
        raise RuntimeError(f"{prefix}: no mesh for {lost}")
    for tag, name in names.items():
        part = solid.only(tag)
        if part.faces:
            add_solid(f"{prefix}-{name}", part, mats, parent)


def crossed(outline: Sequence[Edge], xs: Sequence[float], width: float) -> list[Edge]:
    """The closed outline with two more points, `width` apart, wherever one of its long edges passes an x of `xs`: a line runs through there."""
    out: list[Edge] = []
    for (p, n), (q, _) in zip(outline, [*outline[1:], outline[0]]):
        out.append((p, n))
        if abs(q[0] - p[0]) < 0.1:
            continue
        way = 1 if q[0] > p[0] else -1
        for x in sorted((x + s * width / 2 for x in xs for s in (-1, 1)), reverse=way < 0):
            if min(p[0], q[0]) < x < max(p[0], q[0]):
                k = (x - p[0]) / (q[0] - p[0])
                out.append(((x, p[1] + k * (q[1] - p[1])), n))
    return out


def facet(a: V2, b: V2, z: float = 0.0) -> Any:
    """The flat side of a z-prism from outline point a to b: its coordinates run from a towards b and along z."""
    long = math.dist(a, b)
    return flat((a[0], a[1], z), ((b[0] - a[0]) / long, (b[1] - a[1]) / long, 0.0), (0.0, 0.0, 1.0))


# ---------- ticket gates ----------


def gate_cabinet(p: Params, size: Size, level: int) -> Solid:
    """One flap-gate cabinet with its middle at x = z = 0, alike on both lane sides, the reader at the entry end (-X)."""
    steel, dark, yellow, lamp = p["material_body"], p["material_top"], p["material_pad"], "mat.gate-lamp"
    hx, height, hz = size[0] / 2, size[1], size[2] / 2
    q, b, c = p["hood"], p["body"], p["console"]
    r, fine = q["edge"], level == 0
    out, half = Solid(), Solid()

    # The hood: a folded steel channel over the whole length, its entry end sloping down to the reader.
    crest = -hx + q["slope"]
    profile = [(-hx, q["bottom"]), (hx, q["bottom"]), (hx, height), (crest, height), (-hx, q["front"])]
    outline = rounded(profile, q["corners"] if fine else [0.0, 0.0, *q["corners"][2:]], (1, 1, 4, 2, 4) if fine else (1, 1, 2 - level // 2, 1, 1))
    lines = [crest + 0.05, hx - q["rear_line"]] if fine else []
    outline = crossed(outline, lines, p["seam"])
    ends = list(zip(outline, [*outline[1:], outline[0]]))
    slope = max(range(len(ends)), key=lambda i: abs(ends[i][1][0][1] - ends[i][0][0][1]) * (ends[i][1][0][0] < ends[i][0][0][0] - 0.1))
    seams = [any(abs((e[0][0][0] + e[1][0][0]) / 2 - x) < 1e-6 for x in lines) for e in ends]
    out.extend(prism(outline, "xyz", -hz, hz, steel, r if fine else 0.0, (None, None) if fine else (True, True), tags=[None if i == slope else dark if seams[i] else steel for i in range(len(ends))]))
    if fine:
        side = Drawing(places([((e[0] - r * n[0], e[1] - r * n[1]), n) for e, n in outline]), steel)
        for x in lines:
            side.seam([(x, q["bottom"] + r), (x, height - r)], p["seam"], dark)
        x0, x1, y0, y1 = q["window"]
        side.paint(places(rounded(rect(hx - x1, hx - x0, y0, y1), 0.01, 2)), dark)
        side.lay(flat((0.0, 0.0, hz), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), half)

    # The console between the two cheeks: a dark plate set in, with the reader's yellow field standing out of it and a lit screen.
    (a, _), (e, _) = ends[slope]
    face, long = facet(a, e), math.dist(a, e)
    sloping = Drawing(rect(0.0, long, -(hz - (r if fine else 0.0)), hz - (r if fine else 0.0)), steel)
    well = rect(c["margin"], long - c["margin"], c["cheek"] - hz, hz - c["cheek"])
    sloping.hole(well)
    sloping.lay(face, out)
    half_field = c["field"][2] / 2
    field = rect(long - c["field"][1], long - c["field"][0], -half_field, half_field)
    screen = rect(long - c["screen"][1], long - c["screen"][0], -half_field, half_field)
    if not fine:
        plate = Drawing(well, dark)
        plate.hole(field)
        plate.lay(face, out)
        Drawing(field, yellow).lay(face, out)
    else:
        deep = c["depth"]
        plate = Drawing(rim(face, well, 0.003, deep, steel, out), dark)
        field, screen = places(rounded(field, 0.014, 2)), places(rounded(screen, 0.008, 2))
        plate.hole(field)
        plate.hole(screen)
        plate.lay(face, out, deep)
        pane(face, screen, 0.005, 0.002, steel, dark, out, sink=deep, paints=[(rect(screen[0][0] + 0.022, screen[2][0] - 0.022, 0.02 - half_field, half_field - 0.02), lamp)])
        up = 0.003
        top = Drawing(rim(face, field, 0.003, -up, yellow, out, deep), yellow)
        reader = places(rounded(rect(long - c["reader"][1], long - c["reader"][0], -c["reader"][2] / 2, c["reader"][2] / 2), 0.012, 2))
        top.hole(reader)
        top.lay(face, out, deep - up)
        pane(face, reader, 0.004, -0.004, dark, dark, out, sink=deep - up)

    # The body under it, set in on every side, on a dark plinth.
    bx, bz, foot = hx - b["end"], hz - b["side"], b["plinth"]
    n = 2 if fine else 1
    ring = rounded(rect(-bx, bx, -bz, bz), b["corner"], n)
    drawn = {k * (n + 1) + n: k for k in range(4)}  # the flat sides: lane, exit end, lane, entry end
    out.extend(prism(ring, "xzy", foot, q["bottom"], steel, caps=(False, False), tags=[None if i in drawn else steel for i in range(len(ring))]))
    inset = b["plinth_in"]
    out.extend(prism(rounded(rect(inset - bx, bx - inset, inset - bz, bz - inset), 0.0), "xzy", 0.0, foot, dark, caps=(False, False)))
    wide, y1 = bx - b["corner"], q["bottom"]
    lane = Drawing(rect(-wide, wide, foot, y1), steel)
    box = p["cassette"]
    cassette = rect(-box["width"] / 2, box["width"] / 2, box["bottom"], y1 - 0.02)
    if fine:
        cassette = places(rounded(cassette, box["corner"], 3))
        lane.hole(cassette)
        for x in lines:
            lane.seam([(x, foot), (x, y1)], p["seam"], dark)
        for sign in (-1, 1):
            s0, s1, sy0, sy1 = b["sensors"]
            lane.paint(places(rounded(rect(*sorted((sign * s0, sign * s1)), sy0, sy1), 0.012, 2)), dark)
            for x in (s0 + 0.02, s1 - 0.02):
                lane.paint(places(circle(sign * x, b["eyes"], 0.012, 6)), dark)
    elif level == 1:
        lane.paint(cassette, dark)
    wall = flat((0.0, 0.0, bz), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    lane.lay(wall, half)
    if fine:
        pane(wall, cassette, 0.004, -0.004, dark, dark, half)
    for sign in (-1, 1):
        end = Drawing(rect(b["corner"] - bz, bz - b["corner"], foot, y1), steel)
        surface = flat((sign * bx, 0.0, 0.0), (0.0, 0.0, -float(sign)), (0.0, 1.0, 0.0))
        w = b["window"]
        window = rect(-w[0] / 2, w[0] / 2, w[1], w[2])
        if fine:
            window = places(rounded(window, 0.012, 2))
            end.hole(window)
            sy = (w[1] + w[2]) / 2
            arrow = [(-0.012, sy - 0.055), (0.012, sy - 0.055), (0.012, sy + 0.005), (0.036, sy + 0.005), (0.0, sy + 0.055), (-0.036, sy + 0.005), (-0.012, sy + 0.005)]
            pane(surface, window, 0.004, 0.003, steel, dark, out, paints=[(arrow, lamp)] if sign < 0 else [])
        end.lay(surface, out)
    out.extend(half)
    out.extend(half, turn=mirror_z)
    return out


def gate_flap(name: str, p: Params, face_z: float, direction: int, level: int, mats: dict[str, bpy.types.Material], root: bpy.types.Object) -> None:
    """Glass flap with a rubber edge, at rest retracted in the cabinet behind the face at face_z (rest = open, so the prop keeps its
    budget size). Extras: close = translate by slideDistance along z (flap_reach into the lane, direction +1 = +Z)."""
    node = link(bpy.data.objects.new(name, None), root)
    node["slideAxis"] = "z"
    node["slideDistance"] = direction * p["flap_reach"]
    node["restState"] = "open"
    t, y1, y0, reach = p["flap_thickness"] / 2, p["flap_top"], p["flap_top"] - p["flap_height"], p["flap_reach"]
    glass, solid = p["material_flap"], Solid()
    if level:
        # Not mirrored, so that both flaps are one mesh in the file.
        solid.extend(rounded_box(-t, t, y0, y1, *sorted((face_z, face_z - direction * reach)), 0.0, glass))
    else:
        # Drawn for the +Z lane, its free edge at the face; the rubber goes round that edge and stands out a little on both sides.
        outline = rounded([(-reach, y0), (0.0, y0), (0.0, y1), (-reach, y1)], (0.0, 0.05, 0.05, 0.0), (1, 2, 2, 1))
        drawn = prism(outline, "zyx", -t, t, glass, 0.002)
        edge, out = [e for e in outline if e[0][0] > -0.06], t + 0.002
        rows = [[((x, at[1] - depth * n[1], at[0] - depth * n[0]), n) for at, n in edge] for depth, x in ((p["flap_edge"], -out), (0.0, -out), (0.0, out), (p["flap_edge"], out))]
        for one, two, facing in zip(rows, rows[1:], ((-1.0, 0.0, 0.0), None, (1.0, 0.0, 0.0))):
            drawn.strip(*([(at, facing or (0.0, n[1], n[0])) for at, n in row] for row in (one, two)), p["material_top"])
        solid.extend(drawn, (0.0, 0.0, face_z), None if direction > 0 else mirror_z)
    add_meshes(name, solid, {glass: "panel", p["material_top"]: "edge"}, mats, node)


def gate_materials(p: Params) -> dict[str, bpy.types.Material]:
    mats = {token: make_material(token) for token in dict.fromkeys((p["material_body"], p["material_top"], p["material_pad"], p["material_flap"]))}
    mats["mat.gate-lamp"] = lamp_material("mat.gate-lamp", p["lamp"]["colour"], p["lamp"]["strength"])
    return mats


def gate_meshes(prop_id: str, solid: Solid, p: Params, mats: dict[str, bpy.types.Material], root: bpy.types.Object) -> None:
    add_meshes(prop_id, solid, {p["material_body"]: "body", p["material_top"]: "top", p["material_pad"]: "reader-pad", "mat.gate-lamp": "lamp"}, mats, root)


def ticket_gate(prop_id: str, size: Size, p: Params, level: int = 0) -> None:
    """One flap-gate cabinet, long side along the passage (X), and two bi-parting flaps (retracted at rest): `<id>-flap-a` closes into
    the +Z lane, `<id>-flap-b` into the -Z lane; closed, each meets the next cabinet's opposite flap with a gap."""
    mats = gate_materials(p)
    root = link(bpy.data.objects.new(prop_id, None))
    gate_meshes(prop_id, gate_cabinet(p, size, level), p, mats, root)
    lane = size[2] / 2 - p["body"]["side"]
    gate_flap(f"{prop_id}-flap-a", p, lane, 1, level, mats, root)
    gate_flap(f"{prop_id}-flap-b", p, -lane, -1, level, mats, root)


def ticket_gate_wide(prop_id: str, size: Size, p: Params, level: int = 0) -> None:
    """Wide (accessible) gate: two cabinets of the ticket-gate size facing each other across a wide_lane lane,
    closed by two glass swing leaves; each cabinet's outer face has a normal flap (`<id>-flap-a` +Z, `-flap-b`
    -Z) for the next standard lane. Leaf nodes `<id>-leaf-a` (on the -Z cabinet) and `<id>-leaf-b` sit at the
    hinge (x = 0 on the lane face). Rest = open: each leaf lies along its cabinet towards +X (the walking
    direction); close = rotate by swingAngleDeg about local y, into the lane."""
    sx, sy, sz = size
    depth = p["cabinet_depth"]
    middle, lane = sz / 2 - depth / 2, depth / 2 - p["body"]["side"]
    mats = gate_materials(p)
    root = link(bpy.data.objects.new(prop_id, None))
    cabinet, both = gate_cabinet(p, (sx, sy, depth), level), Solid()
    for sign in (1, -1):
        both.extend(cabinet, (0.0, 0.0, sign * middle))
    hinge, bottom, top = sz / 2 - depth + p["body"]["side"], p["leaf_bottom"], p["leaf_top"]
    if level == 0:
        # The post that a leaf turns on stands on the cabinet, just before x = 0.
        for sign in (1, -1):
            for y0, y1, r in ((bottom, top - 0.04, 0.011), (bottom - 0.03, bottom + 0.01, 0.018), (top - 0.04, top, 0.018)):
                both.extend(prism(circle(-0.02, sign * (hinge - 0.016), r, 8), "xzy", y0, y1, p["material_body"], caps=(r > 0.015, r > 0.015)))
    gate_meshes(prop_id, both, p, mats, root)
    gate_flap(f"{prop_id}-flap-a", p, middle + lane, 1, level, mats, root)
    gate_flap(f"{prop_id}-flap-b", p, -middle - lane, -1, level, mats, root)

    reach, t = (2 * hinge - p["leaf_gap"]) / 2, p["leaf_thickness"]
    for name, face, direction in (("a", -hinge, 1), ("b", hinge, -1)):
        leaf = link(bpy.data.objects.new(f"{prop_id}-leaf-{name}", None), root)
        leaf.location = to_blender((0.0, 0.0, face))
        leaf["hingeAxis"] = "y"
        leaf["swingAngleDeg"] = -direction * p["leaf_open_angle_deg"]
        leaf["restState"] = "open"
        z0, z1 = sorted((0.0, direction * t))
        outline = rounded([(0.0, bottom), (reach, bottom), (reach, top), (0.0, top)], (0.0, 0.05, 0.05, 0.0) if level == 0 else 0.0, (1, 2, 2, 1) if level == 0 else 1)
        solid = prism(outline, "xyz", z0, z1, p["material_leaf"], 0.002 if level == 0 else 0.0)
        if level == 0:
            for y in (bottom + 0.05, top - 0.11):
                solid.extend(rounded_box(0.0, 0.07, y, y + 0.06, z0 - 0.005, z1 + 0.005, 0.003, p["material_body"]))
        add_meshes(f"{prop_id}-leaf-{name}", solid, {p["material_leaf"]: "glass", p["material_body"]: "clamps"}, mats, leaf)
