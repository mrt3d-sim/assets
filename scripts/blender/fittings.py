"""Ticket gates, screen doors, lifts and the ticket machine (params/props.yaml), drawn with detail.py for props.py, each of the three levels for itself.

Frame of a prop as everywhere: metres, +X long side, +Y up, +Z front, base on y = 0, centred on X and Z. What is alike on both
sides is drawn once for z > 0 and mirrored. The viewer merges the gates by material and takes one material from each mesh:
so every mesh here has one.
"""

import math
from collections.abc import Callable, Sequence
from typing import Any

import bpy

import compat
from common import MATERIALS, hex_to_linear, link, make_material, to_blender
from detail import V2, V3, Drawing, Edge, Solid, Surface, add_solid, circle, corners, flat, lathe, left_turning, pane, places, prism, rect, rim, rounded, rounded_box, shrink, tint_by_mesh, tube
from ratangga import screen_mesh

Size = tuple[float, float, float]
Params = dict[str, Any]
LAMP = "mat.gate-lamp"  # the lit green of the gates and of the displays of the lifts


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


def facet(a: V2, b: V2) -> Any:
    """The flat side of a z-prism from outline point a to b: its coordinates run from a towards b and along z."""
    long = math.dist(a, b)
    return flat((a[0], a[1], 0.0), ((b[0] - a[0]) / long, (b[1] - a[1]) / long, 0.0), (0.0, 0.0, 1.0))


# ---------- ticket gates ----------

ARROW = [(-0.012, -0.055), (0.012, -0.055), (0.012, 0.005), (0.036, 0.005), (0.0, 0.055), (-0.036, 0.005), (-0.012, 0.005)]  # pointing up, round its middle


def gate_cabinet(p: Params, size: Size, level: int, flaps: int = 2) -> Solid:
    """One flap-gate cabinet with its middle at x = z = 0, alike on both lane sides, the reader at the entry end (-X). With one flap only the
    +Z side has the cover that it comes out of."""
    steel, dark, yellow, lamp = p["material_body"], p["material_top"], p["material_pad"], LAMP
    hx, height, hz = size[0] / 2, size[1], size[2] / 2
    q, b, c = p["hood"], p["body"], p["console"]
    r, fine = q["edge"], level == 0
    out, half, cover = Solid(), Solid(), Solid()

    # The hood: a folded steel channel over the whole length, its entry end sloping down to the reader.
    crest = -hx + q["slope"]
    profile = [(-hx, q["bottom"]), (hx, q["bottom"]), (hx, height), (crest, height), (-hx, q["front"])]
    outline = rounded(profile, q["corners"] if fine else [0.0, 0.0, *q["corners"][2:]], (1, 2, 4, 2, 4) if fine else (1, 1, 2 - level // 2, 1, 1))
    lines = [crest + 0.05, hx - q["rear_line"]] if fine else []
    outline = crossed(outline, lines, p["seam"])
    ends = list(zip(outline, [*outline[1:], outline[0]]))
    slope = max(range(len(ends)), key=lambda i: abs(ends[i][1][0][1] - ends[i][0][0][1]) * (ends[i][1][0][0] < ends[i][0][0][0] - 0.1))
    seams = [any(abs((e[0][0][0] + e[1][0][0]) / 2 - x) < 1e-6 for x in lines) for e in ends]
    # Dark below: from above, light steel there shows as a row of white dots.
    below = [e[0][0][1] + e[1][0][1] < 2 * q["bottom"] + 1e-6 for e in ends]
    out.extend(prism(outline, "xyz", -hz, hz, steel, r if fine else 0.0, (None, None) if fine else (True, True), tags=[None if i == slope else dark if seams[i] or below[i] else steel for i in range(len(ends))]))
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
    reader = rect(long - c["reader"][1], long - c["reader"][0], -c["reader"][2] / 2, c["reader"][2] / 2)
    if not fine:
        plate, top = Drawing(well, dark), Drawing(field, yellow)
        plate.hole(field)
        plate.lay(face, out)
        if level == 1:
            top.paint(reader, dark)
        top.lay(face, out)
    else:
        deep = c["depth"]
        plate = Drawing(rim(face, well, 0.003, deep, steel, out), dark)
        # On the screen, seen by one who walks in: a lit bar over an arrow and two lines.
        head, middle = screen[0][0], (reader[0][0] + reader[1][0]) / 2
        lit = [rect(head + 0.016, head + 0.024, -0.075, 0.075), [(head + 0.069 - 0.6 * y, 0.6 * x - 0.045) for x, y in ARROW], rect(head + 0.05, head + 0.06, 0.0, 0.072), rect(head + 0.074, head + 0.084, 0.0, 0.046)]
        field, screen = places(rounded(field, 0.014, 2)), places(rounded(screen, 0.008, 2))
        plate.hole(field)
        plate.hole(screen)
        plate.lay(face, out, deep)
        pane(face, screen, 0.008, 0.002, steel, dark, out, sink=deep, paints=[(area, lamp) for area in lit])
        up = 0.003
        top = Drawing(rim(face, field, 0.003, -up, yellow, out, deep), yellow)
        reader = places(rounded(reader, 0.012, 2))
        top.hole(reader)
        top.lay(face, out, deep - up)
        pane(face, reader, 0.004, -0.004, dark, dark, out, sink=deep - up, paints=[([(middle + 0.03 - u, v) for u, v in wave(0.0, 0.0, r)], yellow) for r in (0.018, 0.034, 0.05)])  # upwards: a cabinet may be mirrored

    # The body under it, set in on every side, on a dark plinth. Under the hood a dark gap runs round it.
    bx, bz, foot, y1 = hx - b["end"], hz - b["side"], b["plinth"], q["bottom"]
    n, gap = (2, y1 - b["gap"]) if fine else (1, y1)
    ring = rounded(rect(-bx, bx, -bz, bz), b["corner"], n)
    drawn = {k * (n + 1) + n: k for k in range(4)}  # the flat sides: lane, exit end, lane, entry end
    for low, high, tag in ((foot, gap, steel), (gap, y1, dark)):
        out.extend(prism(ring, "xzy", low, high, tag, caps=(False, False), tags=[None if i in drawn else tag for i in range(len(ring))]))
    inset = b["plinth_in"]
    out.extend(prism(rounded(rect(inset - bx, bx - inset, inset - bz, bz - inset), b["corner"] - inset, n), "xzy", 0.0, foot, dark, caps=(False, False)))
    wide = bx - b["corner"]
    lane = Drawing(rect(-wide, wide, foot, gap), steel)
    wall = flat((0.0, 0.0, bz), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    box = p["cassette"]
    cassette = rect(-box["width"] / 2, box["width"] / 2, box["bottom"], y1)
    if fine:
        # The cover is dark in a steel frame and ends behind the hood; the flap comes out of a slot in it. The panel at each end has a sensor let into it.
        front = Drawing(rim(wall, places(rounded(cassette, [box["corner"], box["corner"], 0.0, 0.0], 3)), box["frame"], -box["frame"], steel, cover), dark)
        slot = rect(-p["flap_thickness"] / 2 - 0.01, p["flap_thickness"] / 2 + 0.01, p["flap_top"] - p["flap_height"] - 0.01, p["flap_top"] + 0.01)
        front.hole(slot)
        front.lay(wall, cover, -box["frame"])
        pane(wall, slot, 0.004, box["frame"] - 0.001, steel, dark, cover, sink=-box["frame"])  # its bottom just before the wall
        off, *height = b["sensors"]
        for x0, x1 in ((-wide, lines[0]), (lines[1], wide)):
            sensor = places(rounded(rect(x0 + off, x1 - off, *height), 0.012, 2))
            lane.hole(sensor)
            pane(wall, sensor, 0.005, 0.004, steel, dark, half)
        for x in lines:
            lane.seam([(x, foot), (x, gap)], p["seam"], dark)
        half.face([((x, y, bz), (0.0, 0.0, 1.0)) for x, y in rect(-wide, wide, gap, y1)], dark)
    elif level == 1:
        cover.face([((x, y, bz + 0.004), (0.0, 0.0, 1.0)) for x, y in cassette], dark)
    lane.lay(wall, half)
    for sign in (-1, 1):
        end = Drawing(rect(b["corner"] - bz, bz - b["corner"], foot, gap), steel)
        surface = flat((sign * bx, 0.0, 0.0), (0.0, 0.0, -float(sign)), (0.0, 1.0, 0.0))
        if fine:
            out.face([surface(u, v) for u, v in rect(b["corner"] - bz, bz - b["corner"], gap, y1)], dark)
        w = b["window"]
        window = rect(-w[0] / 2, w[0] / 2, w[1], w[2])
        if fine:
            window = places(rounded(window, 0.012, 2))
            end.hole(window)
            sy = (w[1] + w[2]) / 2
            pane(surface, window, 0.004, 0.003, steel, dark, out, paints=[([(x, sy + y) for x, y in ARROW], lamp)] if sign < 0 else [])
        elif level == 1:
            end.paint(window, dark)
        end.lay(surface, out)
    for k, turn in enumerate((None, mirror_z)):
        out.extend(half, turn=turn)
        if k < flaps:
            out.extend(cover, turn=turn)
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
        # Drawn for the +Z lane, its free edge at the face; the rubber goes round all that comes out and stands out a little on both sides.
        outline = rounded([(-reach, y0), (0.0, y0), (0.0, y1), (-reach, y1)], (0.0, 0.05, 0.05, 0.0), (1, 4, 4, 1))
        drawn = prism(outline, "zyx", -t, t, glass, tags=[None] * len(outline))
        edge, out = outline[1:-1], t + 0.002
        rows = [[((x, at[1] - depth * n[1], at[0] - depth * n[0]), n) for at, n in edge] for depth, x in ((p["flap_edge"], -out), (0.0, -out), (0.0, out), (p["flap_edge"], out))]
        for one, two, facing in zip(rows, rows[1:], ((-1.0, 0.0, 0.0), None, (1.0, 0.0, 0.0))):
            drawn.strip(*([(at, facing or (0.0, n[1], n[0])) for at, n in row] for row in (one, two)), p["material_top"])
        solid.extend(drawn, (0.0, 0.0, face_z), None if direction > 0 else mirror_z)
    add_meshes(name, solid, {glass: "panel", p["material_top"]: "edge"}, mats, node)


def gate_materials(p: Params) -> dict[str, bpy.types.Material]:
    mats = {token: make_material(token) for token in dict.fromkeys((p["material_body"], p["material_top"], p["material_pad"], p["material_flap"]))}
    mats[LAMP] = lamp_material(LAMP, **p["lamp"])
    return mats


def gate_meshes(prop_id: str, solid: Solid, p: Params, mats: dict[str, bpy.types.Material], root: bpy.types.Object) -> None:
    add_meshes(prop_id, solid, {p["material_body"]: "body", p["material_top"]: "top", p["material_pad"]: "reader-pad", LAMP: "lamp"}, mats, root)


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
    cabinet, both = gate_cabinet(p, (sx, sy, depth), level, 1), Solid()
    for sign, turn in ((1, None), (-1, mirror_z)):
        both.extend(cabinet, (0.0, 0.0, sign * middle), turn)
    hinge, bottom, top = sz / 2 - depth + p["body"]["side"], p["leaf_bottom"], p["leaf_top"]
    if level == 0:
        # The post that a leaf turns on stands on the cabinet, just before x = 0.
        for sign in (1, -1):
            for y0, y1, r in ((bottom, top - 0.04, 0.011), (bottom - 0.03, bottom + 0.01, 0.018), (top - 0.04, top, 0.018)):
                both.extend(prism(circle(-0.02, sign * (hinge - 0.016), r, 6), "xzy", y0, y1, p["material_body"], caps=(r > 0.015, r > 0.015)))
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
        outline = rounded([(0.0, bottom), (reach, bottom), (reach, top), (0.0, top)], (0.0, 0.05, 0.05, 0.0) if level == 0 else 0.0, (1, 4, 4, 1) if level == 0 else 1)
        solid = prism(outline, "xyz", z0, z1, p["material_leaf"])
        if level == 0:
            for y in (bottom + 0.05, top - 0.11):
                solid.extend(rounded_box(0.0, 0.07, y, y + 0.06, z0 - 0.005, z1 + 0.005, 0.003, p["material_body"]))
        add_meshes(f"{prop_id}-leaf-{name}", solid, {p["material_leaf"]: "glass", p["material_body"]: "clamps"}, mats, leaf)


# ---------- screen doors ----------

# Colours in a mesh of steel, where a second material would be one more draw for each of the 48 doors.
DARK, PRINTED = "dark", "printed"
SILL = "mat.psd-sill"


def two_tone(token: str) -> bpy.types.Material:
    return tint_by_mesh(make_material(token))


def glazed(x0: float, x1: float, y0: float, y1: float, p: Params, level: int, steel: str, dark: str, leaf: bool = False) -> tuple[Solid, Solid]:
    """A pane over a kick plate, alike on both faces but for the lock and the sign, with a frosted stripe across it, so that nobody runs into it. The fixed
    glass is printed black all round, also over its frame, as on the real ones; that of a leaf has a rubber and a frame of steel, or one black upright ran
    into the next. Returns the frame and the glass; the glass has no edges, they would show as white lines."""
    s, foot, d, g = p["leaf_stile"], p["kick_plate"], p["leaf_depth"] / 2, p["glass_thickness"] / 2
    half, pane_, frame, glass = Solid(), Solid(), Solid(), Solid()
    face = flat((0.0, 0.0, d), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    r = p["edge"] if leaf and level == 0 else 0.0
    plate = Drawing(rect(x0 + r, x1 - r, y0 + r, y1 - r), steel)
    if not leaf:
        plate.paint(rect(x0, x1, y0 + foot, y1), PRINTED)
    opening = rect(x0 + s, x1 - s, y0 + foot, y1 - s)
    clear = Drawing(opening, "glass")
    clear.paint(rect(x0 + s, x1 - s, *p["frosted"]), "frosted")
    clear.lay(flat((0.0, 0.0, g), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), pane_)
    if level == 0:
        opening = places(rounded(opening, 0.012, 2))
        plate.seam([(x0 + r, y0 + foot - 0.012), (x1 - r, y0 + foot - 0.012)], 0.003, dark)
        printed = Drawing(rim(face, opening, p["seal"], d - g, dark, half), PRINTED)
        if not leaf:
            black = s + p["printed"]
            printed.hole(rect(x0 + black, x1 - black, y0 + foot + p["printed"], y1 - black))
            # A hair in front of the pane, which lies in the same plane.
            printed.lay(face, half, d - g - 0.0005)
        else:
            # In the stile where the two leaves meet a grip, let in, and a lock. The lock stands out on the platform side only: on the other the leaf
            # passes the jamb.
            u = x0 + s / 2
            grip, lock = places(rounded(rect(u - 0.012, u + 0.012, 0.98, 1.16), 0.011, 2)), places(circle(u, 0.92, 0.012, 8))
            plate.hole(grip)
            plate.paint(lock, dark)
            pane(face, grip, 0.004, 0.008, steel, dark, half)
            pane(face, lock, 0.002, -0.003, dark, steel, frame, paints=[(rect(u - 0.0015, u + 0.0015, 0.914, 0.926), dark)])
    elif level == 1:
        rim(face, opening, p["seal"] if leaf else p["printed"], d - g, dark if leaf else PRINTED, half)
        if leaf:
            for x in (x0, x1 - p["leaf_rubber"]):
                plate.paint(rect(x, x + p["leaf_rubber"], y0, y0 + foot), dark)
    if leaf:
        # On the glass, for those on the platform: which way the leaf slides.
        q = p["sign"]
        u, v = x0 + s + q["from"] + q["width"] / 2, q["middle"]
        sign = Drawing(places(rounded(rect(u - q["width"] / 2, u + q["width"] / 2, v - q["height"] / 2, v + q["height"] / 2), 0.012, 2 - min(level, 1))), dark)
        sign.paint([(u + y, v - x) for x, y in ARROW], "arrow")
        sign.lay(face, frame, d - g - 0.001)
    plate.hole(opening)
    plate.lay(face, half)
    for turn in (None, mirror_z):
        frame.extend(half, turn=turn)
        glass.extend(pane_, turn=turn)
    return frame, glass


def psd_panel(prop_id: str, size: Size, p: Params, level: int = 0) -> None:
    """One platform-screen-door bay, front (+Z) = platform side: end posts, matt sill, header with a dark strip
    set into its front, fixed side glass behind the bay centre plane and two closed sliding leaves in front
    of it. Each leaf is its own node with extras slideAxis / slideDistance (open = translate by it); the
    jambs stop behind the leaf plane, so a leaf slides over the jamb and the fixed glass without touching.
    The front of the header is painted light and matt: bright steel there mirrored the lamps of the platform as a white glare. The viewer writes on the
    field in its strip.
    Nothing light lies at the foot of a leaf or a pane: it shows through the glass as a white line. What is dark in header,
    posts and jambs is one mesh with the header strip; round the panes and on the leaves it is a colour of the steel."""
    sx, sy, sz = size
    hx, hz = sx / 2, sz / 2
    door_top, sill = sy - p["header_height"], p["sill_height"]
    half_door = p["door_opening"] / 2
    jamb_out = half_door + p["jamb_width"]
    inner = hx - p["post_width"]
    steel, light, dark, clear = p["material_frame"], p["material_header"], p["material_header_strip"], p["material_glass"]
    fine, r = level == 0, p["edge"] if level == 0 else 0.0
    worn = tint_by_mesh(make_material(steel, SILL))
    compat.principled_bsdf(worn).inputs["Roughness"].default_value = p["sill_roughness"]
    mats = {steel: two_tone(steel), SILL: worn, light: two_tone(light), LAMP: lamp_material(LAMP, **p["lamp"]), dark: make_material(dark), "glass": two_tone(clear)}
    root = link(bpy.data.objects.new(prop_id, None))
    out, panes = Solid(), Solid()
    # Neither steel nor header as light as their material: right before the camera, which brings the light of the station along, they were white.
    shade = f"{SILL}|shade"
    tones = {DARK: (0.03, 0.03, 0.03), PRINTED: (p["printed_tone"],) * 3, steel: (p["steel_tone"],) * 3, light: (p["header_tone"],) * 3, SILL: (p["sill_tone"],) * 3, shade: (p["sill_tone"] / 2,) * 3}
    hex_colour, _, _, opacity = MATERIALS[clear]
    tint, thin = p["glass_look"]["colour"], p["glass_look"]["opacity"]
    look = {"glass": (*(a / b for a, b in zip(hex_to_linear(tint), hex_to_linear(hex_colour))), thin / opacity)}

    leaf_back = p["leaf_offset"] - p["leaf_depth"] / 2
    # Post and jamb are sharp at their back, which one sees along the opening: a round edge there shows as a row of white dashes. Towards
    # the next bay the round edges are dark: they are the joint between two posts. Behind the fixed glass it is painted: steel mirrors the dark tunnel there.
    joint = [dark if fine and i in (2, 4) else light if i == 7 else steel for i in range(8)]
    post = prism(rounded(rect(inner, hx, -hz, hz), [0.0, r, r, r]), "xzy", 0.0, sy, steel, caps=(False, False), tags=joint)
    # The jamb wears a brush where the leaf passes it.
    jamb = rounded(rect(half_door, jamb_out, -hz, leaf_back), [0.0, 0.0, r, r])
    brush = [dark if fine and min(a[0][1], b[0][1]) > leaf_back - 1e-9 else steel for a, b in zip(jamb, [*jamb[1:], jamb[0]])]
    post.extend(prism(jamb, "xzy", sill, door_top, steel, caps=(False, False), tags=brush))
    frame, pane_ = glazed(jamb_out, inner, sill, door_top, p, level, steel, DARK)
    for turn in (None, mirror_x):
        out.extend(post, turn=turn)
        out.extend(frame, (0.0, 0.0, -p["leaf_offset"]), turn)
        panes.extend(pane_, (0.0, 0.0, -p["leaf_offset"]), turn)

    # Header: front with joints and a lit lamp over the doorway, under it the slot that the leaves hang in, the back. Its lower edge is sharp, as at the posts.
    front = hz - p["header_strip_depth"]
    cover = Drawing(rect(-inner, inner, door_top, sy), light)
    for half, high, r_, tag in ((0.18, 0.033, 0.016, dark), (0.15, 0.018, 0.012, LAMP)):
        lamp = rect(-half, half, door_top + 0.045 - high, door_top + 0.045 + high)
        cover.paint(places(rounded(lamp, r_, 2)) if fine else lamp, tag)
    under = Drawing(rect(-inner, inner, -hz, front), steel)
    if fine:
        for x in p["header_joints"]:
            cover.seam([(x, door_top), (x, sy)], 0.004, dark)
        for s in (-1, 1):
            cover.seam([(s * 0.17, door_top + 0.045), (s * inner, door_top + 0.045)], 0.004, dark)
        under.paint(rect(-inner + 1e-3, inner - 1e-3, leaf_back - 0.004, leaf_back + p["leaf_depth"] + 0.004), dark)
    cover.lay(flat((0.0, 0.0, front), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), out)
    under.lay(flat((0.0, door_top, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)), out)
    Drawing(rect(-inner, inner, door_top, sy), steel).lay(flat((0.0, 0.0, -hz), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), out)
    y0 = door_top + (p["header_height"] - p["header_strip_height"]) / 2
    out.extend(rounded_box(-inner, inner, y0, y0 + p["header_strip_height"], front, hz - 0.004, 0.003 if fine else 0.0, dark, "z0" if fine else "z0 x0 x1"))
    q = p["display"]
    blank = bpy.data.materials.new("interior.display")
    compat.screen_texture(blank, blank.name, tuple(int(q["colour"][i : i + 2], 16) / 255 for i in (1, 3, 5)))
    # Before the strip, but not before the budget depth.
    middle = y0 + p["header_strip_height"] / 2
    quad = [(x, y, hz - 0.001) for x, y in rect(-q["width"] / 2, q["width"] / 2, middle - q["height"] / 2, middle + q["height"] / 2)]
    screen = screen_mesh(f"{prop_id}-sign", (quad, [(0, 1, 2, 3)], [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]), blank, root)
    screen["display"], screen["aspect"] = "destination", q["width"] / q["height"]

    # Sill: the lying face only is of the darker steel; on one that stands, it is half as light as the posts. Beside the doorway it is darker
    # still: as a light sliver it lay at the foot of the fixed glass.
    out.extend(rounded_box(-inner, inner, 0.0, sill, -hz, hz, 0.0, steel, "y0 y1 x0 x1"))
    tread = Drawing(rect(-inner, inner, -hz, hz), SILL)
    for s in (-1, 1):
        tread.paint(rect(*sorted((s * half_door, s * inner)), -hz, hz), shade)
    if fine:
        for z, w in ((p["leaf_offset"], 0.012), (-0.02, 0.005), (-0.035, 0.005), (-0.085, 0.005)):
            tread.paint(rect(-half_door, half_door, z - w / 2, z + w / 2), shade)
    tread.lay(lambda x, z: ((x, sill, z), (0.0, 1.0, 0.0)), out)

    lit = Solid()
    lit.faces = [f for f in out.faces if f[1] != dark]
    add_solid(f"{prop_id}-frame", lit, mats, root, tones)
    add_solid(f"{prop_id}-header-strip", out.only(dark), mats, root)
    add_solid(f"{prop_id}-fixed-glass", panes, {"glass": mats["glass"]}, root, look)

    # One leaf, from x = 0 outwards, and its mirror image: the signs on them point away from each other.
    lip, d = p["leaf_rubber"] if fine else 0.0, p["leaf_depth"] / 2
    frame, pane_ = glazed(lip, half_door, sill, door_top, p, level, steel, DARK, True)
    edge = rounded(rect(lip, half_door, sill, door_top), r)
    foot = [DARK if fine and max(a[0][1], b[0][1]) < sill + 1e-9 else steel for a, b in zip(edge, [*edge[1:], edge[0]])]
    frame.extend(prism(edge, "xyz", -d, d, steel, r, (None, None) if fine else (False, False), tags=foot))
    if fine:
        nose = rounded(rect(0.0, lip + 0.004, 0.007 - d, d - 0.007), 0.007, 2)
        frame.extend(prism(nose, "xzy", sill, door_top, DARK, caps=(False, False)))
    for side, sign in (("left", -1), ("right", 1)):
        leaf = link(bpy.data.objects.new(f"{prop_id}-leaf-{side}", None), root)
        leaf["slideAxis"] = "x"
        leaf["slideDistance"] = sign * half_door
        for name, part, colours, own in (("frame", frame, tones, mats), ("glass", pane_, look, {"glass": mats["glass"]})):
            placed = Solid()
            placed.extend(part, (0.0, 0.0, p["leaf_offset"]), mirror_x if sign < 0 else None)
            add_solid(f"{prop_id}-leaf-{side}-{name}", placed, own, leaf, colours)


# ---------- lifts ----------

TONES = {DARK: (0.03, 0.03, 0.03), "rail": (0.2, 0.2, 0.2), "floor": (0.12, 0.12, 0.12), "window": (0.1, 0.13, 0.16)}


def quarter(n: int) -> Callable[[V3], V3]:
    """Turns the front (+Z) to +X (n = 1), to the back (2) or to -X (3). The shaft is square: its sides are one drawing."""
    return lambda v: ((v[0], v[1], v[2]), (v[2], v[1], -v[0]), (-v[0], v[1], -v[2]), (-v[2], v[1], v[0]))[n]


def sheet(out: Solid, x0: float, x1: float, y0: float, y1: float, z: float, tag: str, facing: float = 1.0) -> None:
    out.face([((x, y, z), (0.0, 0.0, facing)) for x, y in rect(x0, x1, y0, y1)], tag)


class Shaft:
    """Measures of a lift: half its width, the inner face of its posts, the middle of the band that posts, bars and glass share, its
    floors, the heights of the bars between them, half the width of the doors, of their portal and of the car."""

    def __init__(self, size: Size, p: Params) -> None:
        self.half, self.inner, self.mid = size[0] / 2, size[0] / 2 - p["post_width"], (size[0] - p["post_width"]) / 2
        self.upper, self.top = size[1] - p["shaft_head"], size[1] - p["roof_thickness"]
        self.door, self.high = p["door_width"] / 2, p["door_height"] + p["portal"]["head"]
        self.jamb, self.car = self.door + p["portal"]["jamb"], self.inner - p["car_clearance"]
        free = self.upper - p["transom"]["band"] - self.high
        n = round(free / p["transom"]["pitch"])
        self.between = [self.high + free * k / n for k in range(1, n)]


def lift_doors(p: Params, depth: float, steel: str) -> tuple[Solid, Solid]:
    """Two closed leaves with a narrow window each, alike on both faces, round z = 0 on y = 0. Returns the steel and the panes."""
    w, high, (x0, x1, y0, y1) = p["door_width"] / 2, p["door_height"], p["door_window"]
    half, glass, steel_ = Solid(), Solid(), Solid()
    face = flat((0.0, 0.0, depth / 2), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    leaves = Drawing(rect(-w, w, 0.0, high), steel)
    leaves.seam([(0.0, 0.0), (0.0, high)], 0.008, DARK)
    for sign in (-1, 1):
        window = places(rounded(rect(*sorted((sign * x0, sign * x1)), y0, y1), 0.02, 2))
        leaves.hole(window)
        # The rubber is wide enough to show on both sides of the window for one who stands beside the door.
        Drawing(rim(face, window, 0.02, depth / 2, DARK, half), "glass").lay(face, glass, depth / 2)
    leaves.lay(face, half)
    for turn in (None, mirror_z):
        steel_.extend(half, turn=turn)
    return steel_, glass


def lift_portal(p: Params, half: float, steel: str, way: int) -> Solid:
    """The steel round a pair of landing doors, on y = 0, its front `back` metres behind the posts: a display in its head with the arrow lit that
    leads up (`way` 1) or down (-1), on the right a call panel with a button for that way in a lit ring."""
    q, w, high, r = p["portal"], p["door_width"] / 2, p["door_height"], p["edge"]
    out, x, top = Solid(), w + q["jamb"], high + q["head"]
    outline = rounded([(-x, 0.0), (-w, 0.0), (-w, high), (w, high), (w, 0.0), (x, 0.0), (x, top), (-x, top)], r)
    front, back = half - q["back"], half - p["post_width"]
    feet = [abs(a[0][1]) < 1e-9 and abs(b[0][1]) < 1e-9 for a, b in zip(outline, [*outline[1:], outline[0]])]
    out.extend(prism(outline, "xyz", back, front, steel, r, (True, None), tags=[None if foot else steel for foot in feet]))
    face = flat((0.0, 0.0, front), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    plate = Drawing(places([((a[0] - r * n[0], a[1] - r * n[1]), n) for a, n in outline]), steel)
    for sign in (-1, 1):
        plate.seam([(sign * (w + r), high + r), (sign * (x - r), high + r)], 0.004, DARK)
    (dx, dy), (px, py0, py1) = q["display"], q["panel"]
    y, c = high + q["head"] / 2, w + q["jamb"] / 2
    display = places(rounded(rect(-dx / 2, dx / 2, y - dy / 2, y + dy / 2), 0.01, 2))
    plate.hole(display)
    arrows = [([(s * 0.05 - 0.022, y - s * 0.018), (s * 0.05 + 0.022, y - s * 0.018), (s * 0.05, y + s * 0.02)], LAMP if s == way else "rail") for s in (-1, 1)]
    pane(face, display, 0.004, 0.004, steel, DARK, out, paints=arrows)
    plate.paint(places(rounded(rect(c - px / 2, c + px / 2, py0, py1), 0.008, 2)), DARK)
    at, tip = (py0 + py1) / 2, 0.008 * way
    for r1, tag in ((0.025, LAMP), (0.018, steel)):
        plate.paint(places(circle(c, at, r1, 14)), tag)
    plate.paint([(c - 0.009, at - tip), (c + 0.009, at - tip), (c, at + tip)], DARK)
    plate.lay(face, out)
    return out


def lift_car(p: Params, half: float, sides: Sequence[int], panel: str) -> Solid:
    """The car on y = 0, `half` metres to each side: a floor, a ceiling with a beam over it, uprights in the corners, walls that are open to the
    glass of the shaft over a panel with a handrail, and beside the doors plates over the whole height."""
    out, w, high, r = Solid(), p["door_width"] / 2, p["car_height"], 0.005
    up, sill, roof = 0.05, p["car_window"], high - 0.2
    for n in range(4):
        side, x, z = Solid(), half - up, half - 0.02
        side.extend(prism(rounded(rect(x, half, x, half), r), "xzy", 0.0, roof, panel, caps=(False, False)))
        if n in sides:
            plate = Solid()
            for a, b in ((w, x), (-x, -w)):
                plate.extend(rounded_box(a, b, 0.0, roof, z, half, 0.0, panel, "y0 y1"))
            plate.extend(rounded_box(-w, w, p["door_height"], roof, z, half, 0.0, panel, "x0 x1 y1"))
            # The panel with the buttons, inside and on the right of the one who goes in.
            inside_ = flat((0.0, 0.0, z - 0.004), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
            board = Drawing(places(rounded(rect(-w - 0.21, -w - 0.09, 0.85, 1.55), 0.01, 2)), DARK)
            for k in range(6):
                board.paint(places(circle(-w - 0.15 + (0.025 if k % 2 else -0.025), 1.0 + 0.09 * (k // 2), 0.014, 6)), panel)
            board.lay(inside_, plate)
            side.extend(plate)
        else:
            for y0, y1, edge in ((0.02, sill, "x0 x1 y0"), (p["door_height"], roof, "x0 x1 y1")):
                side.extend(rounded_box(-x, x, y0, y1, z, half, r, panel, edge))
            side.extend(rounded_box(-x, x, sill / 2 - 0.003, sill / 2 + 0.003, z - 0.001, half + 0.001, 0.0, DARK, "x0 x1 y0 y1"))
            side.extend(tube([(-x + 0.08, sill - 0.08, z - 0.05), (x - 0.08, sill - 0.08, z - 0.05)], 0.017, 6, panel))
        out.extend(side, turn=quarter(n))
    floor = Drawing(rect(-half, half, -half, half), "floor")
    floor.lay(lambda x, z: ((x, 0.02, z), (0.0, 1.0, 0.0)), out)
    ceiling = Drawing(rect(-half, half, -half, half), panel)
    for x in (-0.3, 0.3):
        ceiling.seam([(x, -half), (x, half)], 0.008, DARK)
    ceiling.lay(lambda x, z: ((x, roof, z), (0.0, -1.0, 0.0)), out)
    # Dark on top, with the beam it hangs from and the drive of each pair of doors: one looks down on it, and a white lid was a box.
    out.extend(rounded_box(-half, half, roof, high - 0.1, -half, half, 0.012, "floor", "y0"))
    out.extend(rounded_box(-half + 0.02, half - 0.02, high - 0.1, high, -0.07, 0.07, 0.006, "rail", "y0"))
    for n in sides:
        drive = rounded_box(-0.45, 0.45, high - 0.1, high - 0.02, half - 0.24, half - 0.06, 0.006, "rail", "y0")
        out.extend(drive, turn=quarter(n))
    return out


def shaft_side(s: Shaft, p: Params, door: bool, steel: str) -> dict[str, Solid]:
    """One side of the finest level, as the front (+Z): a post, bars across the glass, then the landing doors or a guide rail. The glass is a
    sheet that shows from both sides: each further layer makes the pale panes whiter."""
    out = {name: Solid() for name in ("frame", "glass", "doors", "car-door")}
    frame, glass, b, r = out["frame"], out["glass"], p["transom"], p["edge"]

    def bar(x0: float, x1: float, y0: float, high: float) -> None:
        # Dark below: light steel that lies along the view breaks into white dashes.
        outline = rounded(rect(s.mid - b["depth"] / 2, s.mid + b["depth"] / 2, y0, y0 + high), r)
        frame.extend(prism(outline, "zyx", x0, x1, steel, caps=(False, False), tags=[DARK] * 3 + [steel] * 5))

    frame.extend(prism(rounded(rect(s.inner, s.half, s.inner, s.half), r), "xzy", 0.0, s.top, steel, caps=(False, False)))
    for y in s.between:
        bar(-s.inner, s.inner, y - b["height"] / 2, b["height"])
    # 2 mm lower than the plinth that stands on it: two faces on the same points make a mesh invalid.
    bar(-s.inner, s.inner, s.upper - b["band"], b["band"] - 0.002)
    for y0, y1 in ((s.high, s.upper), (s.upper + s.high, s.top)):
        sheet(glass, -s.inner, s.inner, y0, y1, s.mid, "glass")
    for y0 in (0.0, s.upper):
        for x0, x1 in ((-s.inner, -s.jamb), (s.jamb, s.inner)) if door else ((-s.inner, s.inner),):
            sheet(glass, x0, x1, y0, y0 + s.high, s.mid, "glass")
            for y, high in ((0.0, b["plinth"]), (b["low"], b["height"]), (s.high - b["height"], b["height"])):
                bar(x0, x1, y0 + y, high)
    if door:
        leaves, windows = lift_doors(p, p["door_depth"], steel)
        for y0 in (0.0, s.upper):
            frame.extend(lift_portal(p, s.half, steel, -1 if y0 else 1), (0.0, y0, 0.0))
            # The sill of the doors, dark: light steel that lies flat shows as a white strip.
            frame.face([((x, y0 + 0.003, z), (0.0, 1.0, 0.0)) for x, z in rect(-s.jamb, s.jamb, s.inner, s.half)], "rail")
            out["doors"].extend(leaves, (0.0, y0, s.inner + p["door_depth"] / 2))
            glass.extend(windows, (0.0, y0, s.inner + p["door_depth"] / 2))
        out["car-door"].extend(lift_doors(p, p["car_door_depth"], steel)[0], (0.0, 0.0, s.car + p["car_door_depth"] / 2))
        return out
    g = p["guide_rail"]
    z0, z1, x, wide = s.inner - g["height"], s.inner - 0.01, g["web"] / 2, g["flange"] / 2
    tee = [(-x, z0), (x, z0), (x, z1 - 0.01), (wide, z1 - 0.01), (wide, z1), (-wide, z1), (-wide, z1 - 0.01), (-x, z1 - 0.01)]
    frame.extend(prism(corners(tee), "xzy", 0.0, s.top, "rail", caps=(False, False)))
    for y in (b["low"], *s.between, s.upper - b["band"] / 2, s.upper + b["low"]):
        frame.extend(rounded_box(-0.07, 0.07, y - 0.025, y + 0.025, z1, s.mid - b["depth"] / 2, 0.0, "rail", "z0 z1"))
    return out


def hoist(s: Shaft, p: Params, fine: bool) -> Solid:
    """What the car hangs on, before the front (+Z) between its wall and the glass, beside the guide rail: the counterweight, which is up while the car is
    down, the ropes of both over a wheel, the motor on a beam under the cap."""
    q, out = p["hoist"], Solid()
    z, r, hub = s.inner - p["car_clearance"] / 2, q["wheel"], s.top - q["below_cap"]
    x0, x1, t = q["from"], q["from"] + q["width"], q["thickness"] / 2
    y0, middle = s.upper + q["over_floor"], (x0 + x1) / 2 - r
    y1 = y0 + q["height"]
    if not fine:
        for area in ((x0, x1, y0, y1), (middle - r, middle + r, hub - r, hub + r)):
            sheet(out, *area, z, "rail")
        return out
    out.extend(rounded_box(x0, x1, y0, y1, z - t, z + t, 0.0, "rail"))
    for k in range(1, 5):  # the plates that it is stacked of
        for facing in (-1.0, 1.0):
            sheet(out, x0, x1, y0 + k * (y1 - y0) / 5 - 0.004, y0 + k * (y1 - y0) / 5 + 0.004, z + facing * (t + 0.001), DARK, facing)
    for x, foot in ((middle + r, y1), (middle - r, p["car_height"])):
        for by in (-0.012, 0.012):
            out.extend(tube([(x, foot, z + by), (x, hub, z + by)], 0.006, 3, "rail", caps=False))
    out.extend(lathe([((0.0, -0.03), (0.0, -1.0)), ((r, -0.03), (0.0, -1.0)), ((r, -0.03), (1.0, 0.0)), ((r, 0.03), (1.0, 0.0)), ((r, 0.03), (0.0, 1.0)), ((0.0, 0.03), (0.0, 1.0))], (middle, hub, z), "z", 12, "rail"))
    out.extend(lathe([((0.0, -0.4), (0.0, -1.0)), ((0.13, -0.4), (0.0, -1.0)), ((0.13, -0.4), (1.0, 0.0)), ((0.13, -0.05), (1.0, 0.0))], (middle, hub, z), "z", 10, "rail"))
    out.extend(rounded_box(-s.inner, s.inner, hub + 0.14, hub + 0.24, z - 0.25, z - 0.15, 0.0, "rail", "x0 x1"))
    return out


def plain_side(s: Shaft, p: Params, door: bool, level: int, steel: str, panel: str) -> dict[str, Solid]:
    """The same for the coarser levels, in sheets: the materials show from both sides. On a side with doors the glass and its bars go on
    behind the leaves, which are drawn shut."""
    out = {name: Solid() for name in ("frame", "glass", "doors", "car-door", "car-body")}
    frame, shut, b = out["frame"], out["doors"], p["transom"]
    z = s.mid - (0.035 if door else 0.0)
    rows = [(y - b["height"] / 2, b["height"]) for y in s.between] + [(s.upper - b["band"], b["band"])]
    for y0 in (0.0, s.upper):
        rows += [(y0, b["plinth"]), (y0 + b["low"], b["height"])] if level == 1 else []
        rows.append((y0 + s.high - b["height"], b["height"]))
    for y0, high in rows:
        sheet(frame, -s.inner, s.inner, y0, y0 + high, z + b["depth"] / 2, steel)
    for sign in (-1, 1):
        sheet(frame, *sorted((sign * s.inner, sign * s.half)), 0.0, s.top, s.half, steel)
    sheet(out["glass"], -s.inner, s.inner, 0.0, s.top, z, "glass")
    if level == 1:
        for x0, x1, y1 in ((-s.car, -s.door, p["car_height"]), (s.door, s.car, p["car_height"])) if door else ((-s.car, s.car, p["car_window"]),):
            sheet(out["car-body"], x0, x1, 0.0, y1, s.car, panel)
    if not door:
        return out
    z, front, (x0, x1, low, high) = s.inner + p["door_depth"], s.half - p["portal"]["back"], p["door_window"]
    (dx, dy), (px, py0, py1), middle, call = p["portal"]["display"], p["portal"]["panel"], (p["door_height"] + s.high) / 2, (s.door + s.jamb) / 2
    for y0 in (0.0, s.upper):
        for a, c, foot in ((-s.jamb, -s.door, 0.0), (s.door, s.jamb, 0.0), (-s.door, s.door, p["door_height"])):
            sheet(frame, a, c, y0 + foot, y0 + s.high, front, steel)
        # Higher than the opening and as wide as the portal: nobody looks through over them or beside them.
        sheet(shut, -s.jamb, s.jamb, y0, y0 + p["door_height"] + 0.05, z, steel)
        for sign in (-1, 1):
            sheet(shut, *sorted((sign * x0, sign * x1)), y0 + low, y0 + high, z + 0.004, "window")
        if level == 1:
            sheet(shut, -0.005, 0.005, y0, y0 + p["door_height"], z + 0.004, DARK)
            sheet(frame, -dx / 2, dx / 2, y0 + middle - dy / 2, y0 + middle + dy / 2, front + 0.004, DARK)
            sheet(frame, call - px / 2, call + px / 2, y0 + py0, y0 + py1, front + 0.004, DARK)
            for x in (-s.door, s.door):
                frame.face([((x, y, w), (-x / s.door, 0.0, 0.0)) for y, w in rect(y0, y0 + p["door_height"], z, front)], steel)
    sheet(out["car-door"], -s.door, s.door, 0.0, p["door_height"], s.car + p["car_door_depth"], steel)
    return out


def lift(prop_id: str, size: Size, p: Params, level: int = 0) -> None:
    """Glazed shaft, front (+Z) = landing doors, at the back too when params/shell.yaml says `doors: both`. Upper landing = size y -
    shaft_head. Posts in the corners, a cap, glass with bars across it, a steel portal with two closed leaves at both floors, guide rails
    behind the glass, and the car at the lower landing as node `<id>-car` (extras travelAxis / travelDistance: translate it by that to reach
    the upper landing)."""
    steel, panel, fine, s = p["material_frame"], p["material_car"], level == 0, Shaft(size, p)
    mats = {steel: two_tone(steel), "glass": make_material(p["material_glass"]), panel: two_tone(panel)}
    root = link(bpy.data.objects.new(prop_id, None))
    doors, high = (0, 2) if p["doors"] == "both" else (0,), p["car_height"]
    parts = {name: Solid() for name in ("frame", "glass", "doors", "car-body", "car-door")}
    for side in range(4):
        one = shaft_side(s, p, side in doors, steel) if fine else plain_side(s, p, side in doors, level, steel, panel)
        for name, part in one.items():
            parts[name].extend(part, turn=quarter(side))
    parts["frame"].extend(rounded_box(-s.half, s.half, s.top, size[1], -s.half, s.half, 0.012 if fine else 0.0, steel))
    if level < 2:
        parts["frame"].extend(hoist(s, p, fine), turn=quarter(1))
    if fine:
        parts["car-body"] = lift_car(p, s.car, doors, panel)
        parts["lamp"], mats[LAMP] = parts["frame"].only(LAMP), lamp_material(LAMP, **p["lamp"])
        parts["frame"].faces = [face for face in parts["frame"].faces if face[1] != LAMP]
    else:
        parts["car-body"].extend(rounded_box(-s.car, s.car, high - 0.2 if level == 1 else 0.0, high, -s.car, s.car, 0.0, panel, "y1"))
        lid = Drawing(rect(-s.car, s.car, -s.car, s.car), "floor")
        lid.paint(rect(-s.car + 0.02, s.car - 0.02, -0.07, 0.07), "rail")
        lid.lay(lambda x, z: ((x, high, z), (0.0, 1.0, 0.0)), parts["car-body"])
    car = link(bpy.data.objects.new(f"{prop_id}-car", None), root)
    car["travelAxis"] = "y"
    car["travelDistance"] = s.upper
    for name, part in parts.items():
        token = {"glass": "glass", "car-body": panel, "lamp": LAMP}.get(name, steel)
        add_solid(f"{prop_id}-{name}", part, {token: mats[token]}, car if name.startswith("car") else root, TONES if any(tag in TONES for _, tag in part.faces) else None)


# ---------- ticket machine ----------

# The letters of the sign, one unit high, counter-clockwise.
LETTERS = {
    "T": [(0.24, 0.0), (0.42, 0.0), (0.42, 0.82), (0.66, 0.82), (0.66, 1.0), (0.0, 1.0), (0.0, 0.82), (0.24, 0.82)],
    "I": [(0.0, 0.0), (0.18, 0.0), (0.18, 1.0), (0.0, 1.0)],
    "K": [(0.0, 0.0), (0.18, 0.0), (0.18, 0.33), (0.27, 0.44), (0.5, 0.0), (0.72, 0.0), (0.39, 0.58), (0.7, 1.0), (0.48, 1.0), (0.18, 0.6), (0.18, 1.0), (0.0, 1.0)],
    "E": [(0.0, 0.0), (0.6, 0.0), (0.6, 0.18), (0.18, 0.18), (0.18, 0.41), (0.54, 0.41), (0.54, 0.59), (0.18, 0.59), (0.18, 0.82), (0.6, 0.82), (0.6, 1.0), (0.0, 1.0)],
}


class Plate:
    """A flat side with parts. On the finest level a part is a plate of its own, set in or standing out, and may hold others; on the coarser
    ones the same calls paint it on."""

    def __init__(self, surface: Surface, border: Sequence[V2], tag: str, out: Solid, fine: bool, up: float = 0.0) -> None:
        self.surface, self.out, self.fine, self.up = surface, out, fine, up
        self.plan, self.parts = Drawing(border, tag), list[Plate]()

    def paint(self, outline: Sequence[V2], tag: str) -> None:
        self.plan.paint(outline, tag)

    def part(self, outline: Sequence[V2], up: float, tag: str, lip: float = 0.004, seal: str | None = None) -> "Plate":
        """`up` metres in front of this plate (behind it when less than 0), its edge `lip` wide."""
        if not self.fine:
            self.paint(outline, tag)
            return self
        self.plan.hole(outline)
        inner = rim(self.surface, outline, lip, -up, seal or tag, self.out, -self.up)
        self.parts.append(Plate(self.surface, inner, tag, self.out, True, self.up + up))
        return self.parts[-1]

    def lay(self) -> None:
        self.plan.lay(self.surface, self.out, -self.up)
        for part in self.parts:
            part.lay()


def slope(low: V2, high: V2) -> tuple[Surface, float]:
    """The plane over the whole width that rises from `low` to `high` (z, y), facing the front, and how long it is."""
    long = math.dist(low, high)
    return flat((0.0, low[1], low[0]), (1.0, 0.0, 0.0), (0.0, (high[1] - low[1]) / long, (high[0] - low[0]) / long)), long


def wave(u: float, v: float, radius: float) -> list[V2]:
    """One of the three bent strokes of a contactless reader."""
    turns = [0.3 * k - 0.9 for k in range(7)]
    return [(u + (radius + s) * math.cos(a), v + (radius + s) * math.sin(a)) for s, row in ((0.002, turns), (-0.002, turns[::-1])) for a in row]


class TicketMachine:
    """Its parts, all into one mesh, from the outer sides inwards."""

    def __init__(self, size: Size, p: Params, level: int) -> None:
        self.hx, self.top, self.hz = size[0] / 2, size[1], size[2] / 2
        self.p, self.level, self.fine, self.r = p, level, level == 0, p["edge"] if level == 0 else 0.0
        self.steel, self.dark, self.gap = p["material_frame"], p["material_panel"], p["material_gap"]
        self.inner, self.cap = self.hx - p["cheek"]["thickness"], self.top - p["cap"]
        self.out = Solid()
        self.cheeks()
        self.lower_front()
        self.console()
        self.head()
        self.back()

    def block(self, area: Sequence[float], radius: float = 0.004, n: int = 2) -> list[V2]:
        return places(rounded(rect(*area), radius, n)) if self.fine else rect(*area)

    def cheeks(self) -> None:
        """A sheet of steel on each side with a bent front edge, a painted panel set into it."""
        c, hz, r, side = self.p["cheek"], self.hz, self.r, Solid()
        profile = [(-hz, c["foot"]), (c["front"], c["foot"]), (c["front"], c["bend"]), tuple(c["waist"]), (hz, c["brow"]), (hz, self.cap), (-hz, self.cap)]
        steps = ((1, 3, 7, 14, 6, 1, 1), (1, 1, 2, 3, 1, 1, 1), (1, 1, 1, 2, 1, 1, 1))[self.level]
        outline = rounded(profile, [0.012, 0.03, 0.35, 0.15, 0.04, 0.012, 0.012], steps)
        side.extend(prism(outline, "zyx", self.inner, self.hx, self.steel, r, (True, None)))
        # Drawn on the outer face, where the front is at the left.
        cheek = Plate(flat((self.hx, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)), left_turning([(r * n[0] - a[0], a[1] - r * n[1]) for a, n in outline]), self.steel, side, self.fine)
        field = shrink(left_turning([(-z, y) for z, y in profile]), c["border"])
        panel = cheek.part(places(rounded(field, [0.012, 0.012, 0.05, 0.17, 0.3, 0.012, 0.012], [1, 1, 5, 12, 6, 1, 1] if self.fine else [1, 1, 1, 3, 1, 1, 1])), -0.003, self.p["material_side"], 0.003, self.gap)
        if self.fine:
            y = self.p["ledge"]["bottom"]
            panel.paint(rect(-hz, hz, y - 0.004, y), self.gap)
            for k in range(5):
                panel.paint(rect(0.2, 0.38, 0.17 + 0.034 * k, 0.182 + 0.034 * k), self.gap)
        cheek.lay()
        for turn in (None, mirror_x):
            self.out.extend(side, turn=turn)

    def lower_front(self) -> None:
        """Kick plates and a door before a black sheet, so that the gaps between them have a bottom; the ledge over them."""
        d, tray, (x, r, z) = self.p["doors"], self.p["tray"], (self.inner - self.p["gap"], self.r, self.p["doors"]["front"])
        back = z - d["hollow"]
        behind = Drawing(rect(-self.inner, self.inner, d["heights"][0], self.p["ledge"]["top"] - 0.03), self.gap)
        if self.fine:
            behind.hole(rect(*tray["area"]))
        behind.lay(flat((0.0, 0.0, back), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), self.out)
        face = flat((0.0, 0.0, z), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
        for k, (y0, y1) in enumerate(zip(d["heights"], d["heights"][1:])):
            tag = self.dark if k == 2 else self.steel
            edge = rounded(rect(-x, x, y0, y1 - self.p["gap"]), r / 2)
            # The lying edges are as dark as the gap: light steel there breaks into white dashes.
            lying = [self.gap if self.fine and i in (1, 5) else tag for i in range(8)]
            self.out.extend(prism(edge, "xyz", back, z, tag, r / 2, (False, None), tags=lying))
            plate = Plate(face, places([((a[0] - r / 2 * n[0], a[1] - r / 2 * n[1]), n) for a, n in edge]), tag, self.out, self.fine)
            if k == 2:
                u0, u1, v0, v1 = tray["area"]
                f, high = tray["frame"], tray["flap"]
                hollow = plate.part(self.block((u0 - f, u1 + f, v0 - f, v1 + f), f, 3), 0.007, self.steel).part(self.block(tray["area"], 0.012), -tray["depth"], self.gap, 0.003)
                if self.fine:
                    self.flap(tray, z)
                    u, v = x - 0.073, v1 + 0.048
                    plate.part(places(circle(u, v, 0.014, 12)), 0.004, self.steel, 0.003).paint(rect(u - 0.0015, u + 0.0015, v - 0.007, v + 0.007), self.gap)
                else:
                    hollow.paint(rect(u0 + 0.007, u1 - 0.007, v1 - 0.01 - high, v1 - 0.01), self.steel)
            elif k == 0 and self.fine:
                for u in (0.04 - x, x - 0.04):
                    plate.part(places(circle(u, (y0 + y1) / 2, 0.008, 8)), -0.0015, self.steel, 0.002, self.gap)
            plate.lay()
        q = self.p["ledge"]
        (n0, n1), front, rear = q["nose"], self.p["cheek"]["front"] + 0.008, back - 0.075
        profile = [(rear, q["bottom"]), (front, q["bottom"]), (self.hz, n0), (self.hz, n1), (self.p["console"]["foot"][0] - 0.007, q["top"]), (rear, q["top"])]
        # It ends inside the cheeks, whose panels are set in by 3 mm.
        self.out.extend(prism(rounded(profile, [0.0, 0.03, 0.012, 0.012, 0.0, 0.0], [1, 2, 2, 3, 1, 1] if self.fine else 1), "zyx", 0.004 - self.hx, self.hx - 0.004, self.steel, r))

    def flap(self, tray: Params, z: float) -> None:
        """It hangs from the upper edge of the tray and leans in; under it one sees the steel floor."""
        u0, u1, v0, v1 = tray["area"]
        lean, high = math.radians(tray["lean_deg"]), tray["flap"]
        hang = flat((0.0, v1 - 0.01, z - 0.002), (1.0, 0.0, 0.0), (0.0, math.cos(lean), math.sin(lean)))
        leaf = Plate(hang, places(rounded(rect(u0 + 0.007, u1 - 0.007, -high, 0.0), 0.006, 2)), self.steel, self.out, True)
        leaf.paint(rect(-0.05, 0.05, 0.014 - high, 0.02 - high), self.gap)
        leaf.lay()
        self.out.face([((u, v, w), (0.0, 1.0, 0.1)) for u, v, w in ((u0, v0 + 0.017, z - 0.09), (u1, v0 + 0.017, z - 0.09), (u1, v0 + 0.005, z), (u0, v0 + 0.005, z))], self.steel)

    def console(self) -> None:
        q = self.p["console"]
        face, long = slope(q["foot"], q["head"])
        console = Plate(face, rect(-self.inner, self.inner, 0.0, long), self.dark, self.out, self.fine)
        self.screen(console)
        plates = {name: console.part(self.block(area, 0.008), 0.003, self.p["material_side"]) for name, area in self.p["modules"].items()}
        if self.level < 2:
            for name, plate in plates.items():
                getattr(self, name)(plate, *self.p["modules"][name])
        console.lay()

    def screen(self, console: Plate) -> None:
        """Behind glass in a black bezel. What it shows is light on the glass itself, which so reflects over it."""
        u0, u1, v0, v1 = self.p["screen"]["area"]
        m = self.p["screen"]["border"]
        opening = self.block((u0, u1, v0, v1), 0.014)
        glass = console.part(opening, 0.006, "off", 0.004, self.gap)
        if self.fine:
            glass = glass.part(shrink(opening, 0.004), -0.018, "off", 0.018)

        def field(a0: float, a1: float, b0: float, b1: float, tag: str) -> None:
            wide, high = u1 - u0 - 2 * m, v1 - v0 - 2 * m
            glass.paint(rect(u0 + m + wide * a0, u0 + m + wide * a1, v0 + m + high * b0, v0 + m + high * b1), tag)

        field(0.0, 1.0, 0.0, 1.0, "ground")
        if self.level == 2:
            return
        field(0.0, 1.0, 0.87, 1.0, "bar")
        field(0.03, 0.09, 0.9, 0.97, "letters")
        field(0.72, 0.97, 0.915, 0.955, "letters")
        for a, button in zip((0.04, 0.36, 0.68), ("wait", "change", "go")):
            for b in (0.36, 0.6):
                field(a, a + 0.28, b, b + 0.2, "letters")
                field(a + 0.03, a + 0.18, b + 0.12, b + 0.15, "bar")
            field(a, a + 0.28, 0.06, 0.24, button)

    def slot(self, plate: Plate, u0: float, u1: float, v: float, up: float, way: int) -> None:
        """A black mouth that stands out, over it a lit line and an arrow that says in (-1) or out (1)."""
        plate.part(self.block((u0, u1, v - 0.018, v + 0.018), 0.006), up, self.gap).part(rect(u0 + 0.013, u1 - 0.013, v - 0.004, v + 0.004), -0.02, self.gap, 0.002)
        y, u = v + 0.036, u0 + 0.008
        plate.paint(rect(u0 + 0.024, u1, y - 0.003, y + 0.003), "ready")
        plate.paint(left_turning([(u - 0.003, y - 0.009 * way), (u + 0.003, y - 0.009 * way), (u + 0.003, y), (u + 0.009, y), (u, y + 0.01 * way), (u - 0.009, y), (u - 0.003, y)]), self.gap)

    def help(self, plate: Plate, u0: float, u1: float, v0: float, v1: float) -> None:
        """Loudspeaker and call button."""
        for k in range(5):
            plate.paint(rect(u0 + 0.013, u0 + 0.098, v0 + 0.017 + 0.012 * k, v0 + 0.021 + 0.012 * k), self.gap)
        ring = places(circle(u1 - 0.045, (v0 + v1) / 2, 0.018, 12 if self.fine else 8))
        button = plate.part(ring, -0.003, "bar")
        if self.fine:
            button.part(shrink(ring, 0.004), 0.006, self.steel, 0.003)

    def notes(self, plate: Plate, u0: float, u1: float, v0: float, v1: float) -> None:
        self.slot(plate, u0 + 0.035, u1 - 0.035, (v0 + v1) / 2 - 0.004, 0.012, -1)

    def card(self, plate: Plate, u0: float, u1: float, v0: float, v1: float) -> None:
        """A terminal: waves for a card without contact, a small screen, twelve keys, the slot for the card at its foot."""
        u, v = (u0 + u1) / 2, v0 + 0.02
        body = plate.part(self.block((u - 0.05, u + 0.05, v, v1 - 0.012), 0.012), 0.018, self.gap, 0.006)
        body.paint(rect(u - 0.036, u + 0.036, v + 0.165, v + 0.212), "ground")
        body.paint(rect(u - 0.03, u + 0.03, v + 0.018, v + 0.024), "ready")
        for k in range(12):
            a, b = u + (k % 3 - 1) * 0.028, v + 0.058 + k // 3 * 0.024
            body.part(self.block((a - 0.0105, a + 0.0105, b - 0.0085, b + 0.0085), 0.003, 1), 0.003, ("stop", "change", "go")[k] if k < 3 else self.p["material_key"], 0.0015)
        self.waves(body, u - 0.018, v + 0.25, 0.01, "letters")

    def tickets(self, plate: Plate, u0: float, u1: float, v0: float, v1: float) -> None:
        """The field for a ticket or card, the slot that new tickets come out of, the slot for coins."""
        v = (v0 + v1) / 2
        reader = plate.part(self.block((u0 + 0.027, u0 + 0.147, v - 0.06, v + 0.06), 0.014, 3), 0.01, self.gap, 0.005)
        reader.paint(self.block((u0 + 0.037, u0 + 0.137, v - 0.05, v + 0.05), 0.01), self.p["material_pad"])
        self.waves(reader, u0 + 0.075, v, 0.012, self.gap)
        self.slot(plate, u0 + 0.207, u1 - 0.099, v - 0.008, 0.008, 1)
        coin = u1 - 0.044
        plate.part(places(circle(coin, v, 0.022, 14 if self.fine else 8)), 0.005, self.steel).paint(rect(coin - 0.0015, coin + 0.0015, v - 0.014, v + 0.014), self.gap)

    def waves(self, plate: Plate, u: float, v: float, step: float, tag: str) -> None:
        for k in range(3 if self.fine else 0):
            plate.paint(wave(u, v, 0.013 + step * k), tag)

    def head(self) -> None:
        """A lamp on its underside, the lit word on its front."""
        q, low = self.p["head"], self.p["console"]["head"]
        (under, deep), (brow, high) = slope(low, q["front"]), slope(q["front"], (q["front"][0] + q["lean"], self.cap))

        def down(u: float, v: float) -> tuple[V3, V3]:
            at, n = under(u, v)
            return at, (-n[0], -n[1], -n[2])

        x, r = self.inner, self.r
        soffit = Plate(down, rect(-x, x, 0.0, deep - r), self.steel, self.out, self.fine)
        soffit.part(self.block(q["lamp"], 0.01), -0.004, "lamp")
        soffit.lay()
        self.out.strip([brow(u, r) for u in (-x, x)], [down(u, deep - r) for u in (-x, x)], self.steel)
        front = Plate(brow, rect(-x, x, r, high), self.steel, self.out, self.fine)
        sign = front.part(self.block((q["frame"] - x, x - q["frame"], q["frame"], high - q["frame"]), 0.012), -0.006, "off", 0.006, self.gap)
        if self.level < 2:
            letter, v = q["letter"], (high - q["letter"]) / 2
            wide = [max(a for a, _ in LETTERS[c]) + 0.16 for c in "TIKET"]
            u = -letter * (sum(wide) - 0.16) / 2
            for c, w in zip("TIKET", wide):
                sign.paint([(u + letter * a, v + letter * b) for a, b in LETTERS[c]], "letters")
                u += letter * w
        front.lay()

    def back(self) -> None:
        hx, hz, foot, x = self.hx, self.hz, self.p["cheek"]["foot"], self.inner
        self.out.extend(rounded_box(-hx, hx, self.cap, self.top, -hz, hz, 0.008 if self.fine else 0.0, self.steel, "" if self.fine else "y0"))
        self.out.extend(rounded_box(0.03 - hx, hx - 0.03, 0.0, foot + 0.002, 0.03 - hz, self.p["doors"]["front"] - 0.025, 0.0, self.gap, "y0 y1"))
        rear = Plate(flat((0.0, 0.0, 0.008 - hz), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), rect(-x, x, foot, self.cap), self.p["material_side"], self.out, self.fine)
        rear.part(rect(0.02 - x, x - 0.02, foot + 0.05, self.cap - 0.06), 0.004, self.p["material_side"], 0.003, self.gap)
        rear.lay()


def ticket_machine(prop_id: str, size: Size, p: Params, level: int = 0) -> None:
    """Steel cheeks and a head with the lit word round a dark console that leans back; under a ledge a door with the tray. One mesh, as the
    viewer draws every small prop; scripts/compose.ts makes its materials one."""
    solid = TicketMachine(size, p, level).out
    mats = {p[key]: make_material(p[key]) for key in p if key.startswith("material_")}
    for name, colour in p["lights"].items():
        mats[name] = lamp_material(f"mat.tvm-{name}", colour, 1.0)
        surface = compat.principled_bsdf(mats[name]).inputs
        surface["Base Color"].default_value = (*hex_to_linear(p["glass_colour"]), 1.0)
        surface["Metallic"].default_value, surface["Roughness"].default_value = p["glass_finish"]
    used = {tag for _, tag in solid.faces}
    add_solid(f"{prop_id}-body", solid, {tag: mat for tag, mat in mats.items() if tag in used}, link(bpy.data.objects.new(prop_id, None)))
