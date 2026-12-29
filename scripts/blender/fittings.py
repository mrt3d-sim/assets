"""Ticket gates and screen doors (params/props.yaml), drawn with detail.py for props.py, each of the three levels for itself.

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


def mirror_x(v: V3) -> V3:
    return (-v[0], v[1], v[2])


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


# ---------- screen doors ----------

DARK = "dark"  # a colour in a mesh of steel, where a second material would be one more draw for each of the 48 doors


def two_tone(token: str) -> bpy.types.Material:
    """The material of `token` times the colours of the mesh (COLOR_0): white leaves it as it is."""
    mat = make_material(token)
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    base = compat.principled_bsdf(mat).inputs["Base Color"]
    mix, colour = nodes.new("ShaderNodeMix"), nodes.new("ShaderNodeVertexColor")
    mix.data_type, mix.blend_type, colour.layer_name = "RGBA", "MULTIPLY", "Color"
    a, b = (s for s in mix.inputs if s.type == "RGBA")
    mix.inputs[0].default_value, a.default_value = 1.0, base.default_value
    links.new(colour.outputs["Color"], b)
    links.new(next(s for s in mix.outputs if s.type == "RGBA"), base)
    return mat


def glazed(x0: float, x1: float, y0: float, y1: float, p: Params, level: int, steel: str, dark: str, leaf: bool = False) -> tuple[Solid, Solid]:
    """A pane in a steel frame with a kick plate at its foot, alike on both faces: rubber round the glass, and the glass printed black along
    it. Returns the frame and the glass; the glass has no edges, they would show as white lines."""
    s, foot, d, g = p["leaf_stile"], p["kick_plate"], p["leaf_depth"] / 2, p["glass_thickness"] / 2
    half, pane_ = Solid(), Solid()
    face = flat((0.0, 0.0, d), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    r = p["edge"] if leaf and level == 0 else 0.0
    plate = Drawing(rect(x0 + r, x1 - r, y0 + r, y1 - r), steel)
    opening = rect(x0 + s, x1 - s, y0 + foot, y1 - s)
    Drawing(opening, "glass").lay(flat((0.0, 0.0, g), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), pane_)
    if level == 0:
        opening, black = places(rounded(opening, 0.012, 1)), p["printed"] + s
        plate.seam([(x0 + r, y0 + foot - 0.012), (x1 - r, y0 + foot - 0.012)], 0.003, dark)
        printed = Drawing(rim(face, opening, p["seal"], d - g, dark, half), dark)
        printed.hole(rect(x0 + black, x1 - black, y0 + foot + p["printed"], y1 - black))
        # A hair in front of the pane, which lies in the same plane.
        printed.lay(face, half, d - g - 0.0005)
        if leaf:
            # A lock and a grip in the stile where the two leaves meet.
            plate.paint(places(rounded(rect(x0 + s / 2 - 0.009, x0 + s / 2 + 0.009, 1.0, 1.16), 0.008, 2)), dark)
            plate.paint(places(circle(x0 + s / 2, 0.94, 0.011, 8)), dark)
    elif level == 1:
        rim(face, opening, p["printed"], d - g, dark, half)
        if leaf:
            for x in (x0, x1 - p["leaf_rubber"]):
                plate.paint(rect(x, x + p["leaf_rubber"], y0, y1), dark)
    plate.hole(opening)
    plate.lay(face, half)
    frame, glass = Solid(), Solid()
    for turn in (None, mirror_z):
        frame.extend(half, turn=turn)
        glass.extend(pane_, turn=turn)
    return frame, glass


def psd_panel(prop_id: str, size: Size, p: Params, level: int = 0) -> None:
    """One platform-screen-door bay, front (+Z) = platform side: end posts, matt sill, header with a dark strip
    set into its front, fixed side glass behind the bay centre plane and two closed sliding leaves in front
    of it. Each leaf is its own node with extras slideAxis / slideDistance (open = translate by it); the
    jambs stop behind the leaf plane, so a leaf slides over the jamb and the fixed glass without touching.
    Nothing light lies at the foot of a leaf or a pane: it shows through the glass as a white line. What is dark and stands still
    is one mesh with the header strip."""
    sx, sy, sz = size
    hx, hz = sx / 2, sz / 2
    door_top, sill = sy - p["header_height"], p["sill_height"]
    half_door = p["door_opening"] / 2
    jamb_out = half_door + p["jamb_width"]
    inner = hx - p["post_width"]
    steel, dark, clear = p["material_frame"], p["material_header_strip"], p["material_glass"]
    fine, r = level == 0, p["edge"] if level == 0 else 0.0
    mats = {steel: two_tone(steel) if level < 2 else make_material(steel), "mat.psd-sill": make_material(steel, "mat.psd-sill"), dark: make_material(dark), "glass": make_material(clear)}
    worn = compat.principled_bsdf(mats["mat.psd-sill"]).inputs
    worn["Roughness"].default_value = p["sill_roughness"]
    worn["Base Color"].default_value = (*(p["sill_tone"] * c for c in worn["Base Color"].default_value[:3]), 1.0)
    root = link(bpy.data.objects.new(prop_id, None))
    out, panes = Solid(), Solid()

    leaf_back = p["leaf_offset"] - p["leaf_depth"] / 2
    post = prism(rounded(rect(inner, hx, -hz, hz), r), "xzy", 0.0, sy, steel, caps=(False, False))
    if level < 2:
        # The jamb wears a brush where the leaf passes it.
        jamb = rounded(rect(half_door, jamb_out, -hz, leaf_back), r)
        brush = [dark if fine and a[0][1] == b[0][1] == leaf_back else steel for a, b in zip(jamb, [*jamb[1:], jamb[0]])]
        post.extend(prism(jamb, "xzy", sill, door_top, steel, caps=(False, False), tags=brush))
    frame, pane_ = glazed(jamb_out if level < 2 else half_door, inner, sill, door_top, p, level, steel, dark)
    for turn in (None, mirror_x):
        out.extend(post, turn=turn)
        out.extend(frame, (0.0, 0.0, -p["leaf_offset"]), turn)
        panes.extend(pane_, (0.0, 0.0, -p["leaf_offset"]), turn)

    # Header: front with joints, under it the slot that the leaves hang in, the back.
    front = hz - p["header_strip_depth"]
    cover = Drawing(rect(-inner, inner, door_top + r, sy), steel)
    under = Drawing(rect(-inner, inner, -hz, front - r), steel)
    if fine:
        for x in p["header_joints"]:
            cover.seam([(x, door_top + r), (x, sy)], 0.004, dark)
        cover.seam([(-inner, door_top + 0.045), (inner, door_top + 0.045)], 0.004, dark)
        cover.paint(places(rounded(rect(-0.07, 0.07, door_top + 0.013, door_top + 0.036), 0.01, 2)), dark)
        under.paint(rect(-inner + 1e-3, inner - 1e-3, leaf_back - 0.004, leaf_back + p["leaf_depth"] + 0.004), dark)
        out.strip([((x, door_top + r, front), (0.0, 0.0, 1.0)) for x in (-inner, inner)], [((x, door_top, front - r), (0.0, -1.0, 0.0)) for x in (-inner, inner)], steel)
    cover.lay(flat((0.0, 0.0, front), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), out)
    under.lay(flat((0.0, door_top, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)), out)
    Drawing(rect(-inner, inner, door_top, sy), steel).lay(flat((0.0, 0.0, -hz), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), out)
    y0 = door_top + (p["header_height"] - p["header_strip_height"]) / 2
    out.extend(rounded_box(-inner, inner, y0, y0 + p["header_strip_height"], front, hz, 0.003 if fine else 0.0, dark, "z0" if fine else "z0 x0 x1"))

    # Sill: the lying face only is of the darker steel; on one that stands, it is half as light as the posts.
    out.extend(rounded_box(-inner, inner, 0.0, sill, -hz, hz, 0.0, steel, "y0 y1 x0 x1"))
    tread = Drawing(rect(-inner, inner, -hz, hz), "mat.psd-sill")
    if fine:
        for z, w in ((p["leaf_offset"], 0.012), (-0.02, 0.005), (-0.035, 0.005), (-0.085, 0.005)):
            tread.paint(rect(-inner + 1e-3, inner - 1e-3, z - w / 2, z + w / 2), dark)
    tread.lay(lambda x, z: ((x, sill, z), (0.0, 1.0, 0.0)), out)

    lit = Solid()
    lit.faces = [f for f in out.faces if f[1] != dark]
    add_solid(f"{prop_id}-frame", lit, mats, root)
    add_solid(f"{prop_id}-header-strip", out.only(dark), mats, root)
    add_solid(f"{prop_id}-fixed-glass", panes, mats, root)

    # One leaf, from x = 0 outwards. The coarser levels have the same one twice, moved and not mirrored, so that the file holds it once.
    lip, d = p["leaf_rubber"] if fine else 0.0, p["leaf_depth"] / 2
    frame, pane_ = glazed(lip, half_door, sill, door_top, p, level, steel, DARK, True)
    frame.extend(prism(rounded(rect(lip, half_door, sill, door_top), r), "xyz", -d, d, steel, r, (None, None) if fine else (False, False)))
    if fine:
        nose = rounded(rect(0.0, lip + 0.004, 0.007 - d, d - 0.007), 0.007, 2)
        frame.extend(prism(nose, "xzy", sill, door_top, DARK, caps=(False, False)))
    tones = {DARK: (0.03, 0.03, 0.03)} if level < 2 else None
    for side, sign in (("left", -1), ("right", 1)):
        leaf = link(bpy.data.objects.new(f"{prop_id}-leaf-{side}", None), root)
        leaf["slideAxis"] = "x"
        leaf["slideDistance"] = sign * half_door
        turn, x = (mirror_x, 0.0) if fine and sign < 0 else (None, min(sign, 0) * half_door)
        for name, part, colours in (("frame", frame, tones), ("glass", pane_, None)):
            placed = Solid()
            placed.extend(part, (x, 0.0, p["leaf_offset"]), turn)
            add_solid(f"{prop_id}-leaf-{side}-{name}", placed, mats, leaf, colours)
