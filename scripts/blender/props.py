"""Scripted props: dimension-critical props built exactly to their budget size, one GLB per prop id.

Usage: blender -b --factory-startup --python scripts/blender/props.py -- <budget.json> <props.params.json> <out-dir>

Rule (docs/decisions/0001-scripted-vs-tripo-props.md): dimension-critical props are Blender scripts,
shape-heavy props come from Tripo3D. The overall size [x, y, z] comes from budget.json `props.<id>.size`;
every other dimension from props.params.json `props.<id>` (params/props.yaml). Each prop follows the README
"Prop placement convention": root empty named after the prop id, front +Z, long side X, base on Y = 0,
centred on X and Z. Add a prop by writing a builder and registering it in BUILDERS. A variant (params
`variant_of: <id>`, such as escalator-concourse) is built from that prop's params under its own.

Composite props (COMPOSITES) are built as parts into <out-dir>/parts/<part>.glb; scripts/compose.ts joins
them into <out-dir>/<id>.glb. Ratangga cars (CAR_PROPS, scripts/blender/ratangga.py) get the shared
params/props.yaml `ratangga` block merged under their own entry.
"""

import json
import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402
import ratangga  # noqa: E402
from common import MATERIALS, MeshData, add_mesh_object, box, hex_to_linear, link, make_material, run_main, to_blender  # noqa: E402

Size = tuple[float, float, float]
Params = dict[str, Any]


def cylinder_y(cx: float, cz: float, radius: float, y0: float, y1: float, segments: int) -> MeshData:
    """Closed prism around a vertical axis at (cx, cz), `segments` sides, from y0 to y1."""
    ring = [(cx + radius * math.cos(2 * math.pi * i / segments), cz + radius * math.sin(2 * math.pi * i / segments)) for i in range(segments)]
    verts = [(x, y, z) for y in (y0, y1) for x, z in ring]
    n = segments
    sides = [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
    caps = [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    faces = [*sides, *caps]
    return MeshData(verts, faces, [0] * len(faces))


def finish(obj: bpy.types.Object, bevel_width: float, bevel_segments: int, smooth_angle_deg: float) -> None:
    if bevel_width > 0:
        compat.bevel_edges(obj.data, bevel_width, bevel_segments)
    compat.shade_smooth_by_angle(obj.data, smooth_angle_deg)


def sign_frame(prop_id: str, size: Size, p: Params) -> None:
    """Slim panel with rounded edges and a flat blank front (+Z), two hanger rods on top. The budget
    height is the overall height: panel height = size y - rod_length."""
    sx, sy, sz = size
    panel_h = sy - p["rod_length"]
    mat = make_material(p["material"])
    mats = {p["material"]: mat}
    root = link(bpy.data.objects.new(prop_id, None))

    panel = add_mesh_object(f"{prop_id}-panel", box(-sx / 2, sx / 2, 0.0, panel_h, -sz / 2, sz / 2), [p["material"]], mats, root)
    finish(panel, p["bevel_width"], p["bevel_segments"], p["smooth_angle_deg"])

    rods = MeshData()
    rod_x = sx / 2 - p["rod_inset"]
    for cx in (-rod_x, rod_x):
        rods.extend(cylinder_y(cx, 0.0, p["rod_diameter"] / 2, panel_h, sy, p["rod_segments"]))
    rod_obj = add_mesh_object(f"{prop_id}-rods", rods, [p["material"]], mats, root)
    finish(rod_obj, 0.0, 0, p["smooth_angle_deg"])


def mesh_part(
    name: str,
    data: MeshData,
    token: str,
    mats: dict[str, bpy.types.Material],
    parent: bpy.types.Object,
    smooth_angle_deg: float,
    bevel_width: float = 0.0,
    bevel_segments: int = 0,
) -> bpy.types.Object:
    if token not in mats:
        mats[token] = make_material(token)
    obj = add_mesh_object(name, data, [token], mats, parent)
    finish(obj, bevel_width, bevel_segments, smooth_angle_deg)
    return obj


def psd_panel(prop_id: str, size: Size, p: Params) -> None:
    """One platform-screen-door bay, front (+Z) = platform side: end posts, sill, header with a dark strip
    set into its front, fixed side glass behind the bay centre plane and two closed sliding leaves in front
    of it. Each leaf is its own node with extras slideAxis / slideDistance (open = translate by it); the
    jambs stop behind the leaf plane, so a leaf slides over the jamb and the fixed glass without touching."""
    sx, sy, sz = size
    hx, hz = sx / 2, sz / 2
    angle = p["smooth_angle_deg"]
    door_top = sy - p["header_height"]
    half_door = p["door_opening"] / 2
    jamb_out = half_door + p["jamb_width"]
    inner = hx - p["post_width"]
    mats: dict[str, bpy.types.Material] = {}
    root = link(bpy.data.objects.new(prop_id, None))

    s, d = p["leaf_stile"], p["leaf_depth"] / 2
    z0, z1 = p["leaf_offset"] - d, p["leaf_offset"] + d
    frame, jambs = MeshData(), MeshData()
    for sign in (-1, 1):
        frame.extend(box(*sorted((sign * hx, sign * inner)), 0.0, sy, -hz, hz))
        jambs.extend(box(*sorted((sign * half_door, sign * jamb_out)), p["sill_height"], door_top, -hz, z0))
    frame.extend(box(-inner, inner, 0.0, p["sill_height"], -hz, hz))
    frame.extend(box(-inner, inner, door_top, sy, -hz, hz - p["header_strip_depth"]))
    mesh_part(f"{prop_id}-frame", frame, p["material_frame"], mats, root, angle)
    mesh_part(f"{prop_id}-jambs", jambs, p["material_frame"], mats, root, angle)

    strip_y0 = door_top + (p["header_height"] - p["header_strip_height"]) / 2
    strip = box(-inner, inner, strip_y0, strip_y0 + p["header_strip_height"], hz - p["header_strip_depth"], hz)
    mesh_part(f"{prop_id}-header-strip", strip, p["material_header_strip"], mats, root, angle)

    g = p["glass_thickness"] / 2
    fixed = MeshData()
    for sign in (-1, 1):
        fixed.extend(box(*sorted((sign * jamb_out, sign * inner)), p["sill_height"], door_top, -p["leaf_offset"] - g, -p["leaf_offset"] + g))
    mesh_part(f"{prop_id}-fixed-glass", fixed, p["material_glass"], mats, root, angle)

    y0, y1 = p["sill_height"], door_top
    for side, sign, (x0, x1) in (("left", -1, (-half_door, 0.0)), ("right", 1, (0.0, half_door))):
        leaf = link(bpy.data.objects.new(f"{prop_id}-leaf-{side}", None), root)
        leaf["slideAxis"] = "x"
        leaf["slideDistance"] = sign * half_door
        stiles = MeshData()
        stiles.extend(box(x0, x0 + s, y0, y1, z0, z1))
        stiles.extend(box(x1 - s, x1, y0, y1, z0, z1))
        stiles.extend(box(x0 + s, x1 - s, y0, y0 + s, z0, z1))
        stiles.extend(box(x0 + s, x1 - s, y1 - s, y1, z0, z1))
        mesh_part(f"{prop_id}-leaf-{side}-frame", stiles, p["material_frame"], mats, leaf, angle)
        pane = box(x0 + s, x1 - s, y0 + s, y1 - s, p["leaf_offset"] - g, p["leaf_offset"] + g)
        mesh_part(f"{prop_id}-leaf-{side}-glass", pane, p["material_glass"], mats, leaf, angle)


def gate_cabinet(p: Params, size: Size, zc: float, facing: int) -> dict[str, MeshData]:
    """One flap-gate cabinet centred at z = zc: body, top panel overhanging the lane face (+Z when facing = 1,
    -Z when -1) and the reader pad at the entry end (-X)."""
    sx, sy, sz = size
    hx, hz = sx / 2, sz / 2
    top_y = sy - p["pad_thickness"]
    body_top = top_y - p["top_thickness"]
    lane = hz - p["top_overhang"]
    z0, z1 = sorted((zc - facing * hz, zc + facing * lane))
    pad_x0 = -hx + p["pad_inset"]
    half_pad = p["pad_size"] / 2
    return {
        "body": box(-hx, hx, 0.0, body_top, z0, z1),
        "top": box(-hx, hx, body_top, top_y, zc - hz, zc + hz),
        "pad": box(pad_x0, pad_x0 + p["pad_size"], top_y, sy, zc - half_pad, zc + half_pad),
    }


def gate_flap(name: str, p: Params, size: Size, face_z: float, direction: int, mats: dict[str, bpy.types.Material], root: bpy.types.Object) -> None:
    """Flap at rest retracted in the cabinet body behind the face at face_z (rest = open, so the prop keeps its
    budget size). Extras: close = translate by slideDistance along z (flap_reach into the lane, direction +1 = +Z)."""
    body_top = size[1] - p["pad_thickness"] - p["top_thickness"]
    half = p["flap_thickness"] / 2
    node = link(bpy.data.objects.new(name, None), root)
    node["slideAxis"] = "z"
    node["slideDistance"] = direction * p["flap_reach"]
    node["restState"] = "open"
    z0, z1 = sorted((face_z, face_z - direction * p["flap_reach"]))
    panel = box(-half, half, body_top - p["flap_height"], body_top, z0, z1)
    mesh_part(f"{name}-panel", panel, p["material_flap"], mats, node, p["smooth_angle_deg"])


def ticket_gate(prop_id: str, size: Size, p: Params) -> None:
    """One flap-gate cabinet, long side along the passage (X), front (+Z) = the lane face: bevelled body, top
    panel overhanging the lane side, reader pad at the entry end (-X), and two bi-parting flaps (retracted at
    rest): `<id>-flap-a` closes into the +Z lane, `<id>-flap-b` into the -Z lane; closed, each meets the next
    cabinet's opposite flap with a gap of lane_pitch - depth - 2 * flap_reach."""
    hz = size[2] / 2
    mats: dict[str, bpy.types.Material] = {}
    root = link(bpy.data.objects.new(prop_id, None))
    parts = gate_cabinet(p, size, 0.0, 1)
    angle = p["smooth_angle_deg"]
    mesh_part(f"{prop_id}-body", parts["body"], p["material_body"], mats, root, angle, p["bevel_width"], p["bevel_segments"])
    mesh_part(f"{prop_id}-top", parts["top"], p["material_top"], mats, root, angle)
    mesh_part(f"{prop_id}-reader-pad", parts["pad"], p["material_pad"], mats, root, angle)
    gate_flap(f"{prop_id}-flap-a", p, size, hz - p["top_overhang"], 1, mats, root)
    gate_flap(f"{prop_id}-flap-b", p, size, -hz, -1, mats, root)


def ticket_gate_wide(prop_id: str, size: Size, p: Params) -> None:
    """Wide (accessible) gate: two cabinets of the ticket-gate size facing each other across a wide_lane lane,
    closed by two glass swing leaves; each cabinet's outer face has a normal flap (`<id>-flap-a` +Z, `-flap-b`
    -Z) for the next standard lane. Leaf nodes `<id>-leaf-a` (on the -Z cabinet) and `<id>-leaf-b` sit at the
    hinge (x = 0 on the lane face). Rest = open: each leaf lies along its cabinet towards +X (the walking
    direction); close = rotate by swingAngleDeg about local y, into the lane."""
    sx, sy, sz = size
    cab: Size = (sx, sy, p["cabinet_depth"])
    hz, ch = sz / 2, p["cabinet_depth"] / 2
    lane = ch - p["top_overhang"]
    mats: dict[str, bpy.types.Material] = {}
    root = link(bpy.data.objects.new(prop_id, None))
    merged: dict[str, MeshData] = {"body": MeshData(), "top": MeshData(), "pad": MeshData()}
    for zc, facing in ((-hz + ch, 1), (hz - ch, -1)):
        for k, m in gate_cabinet(p, cab, zc, facing).items():
            merged[k].extend(m)
    angle = p["smooth_angle_deg"]
    mesh_part(f"{prop_id}-body", merged["body"], p["material_body"], mats, root, angle, p["bevel_width"], p["bevel_segments"])
    mesh_part(f"{prop_id}-top", merged["top"], p["material_top"], mats, root, angle)
    mesh_part(f"{prop_id}-reader-pad", merged["pad"], p["material_pad"], mats, root, angle)
    gate_flap(f"{prop_id}-flap-a", p, cab, hz, 1, mats, root)
    gate_flap(f"{prop_id}-flap-b", p, cab, -hz, -1, mats, root)

    body_top = sy - p["pad_thickness"] - p["top_thickness"]
    reach = (sz - 2 * (p["cabinet_depth"] - p["top_overhang"]) - p["leaf_gap"]) / 2
    g = p["leaf_thickness"] / 2
    for name, face, direction in (("a", -hz + ch + lane, 1), ("b", hz - ch - lane, -1)):
        leaf = link(bpy.data.objects.new(f"{prop_id}-leaf-{name}", None), root)
        leaf.location = to_blender((0.0, 0.0, face))
        leaf["hingeAxis"] = "y"
        leaf["swingAngleDeg"] = -direction * p["leaf_open_angle_deg"]
        leaf["restState"] = "open"
        z0, z1 = sorted((0.0, direction * 2 * g))
        pane = box(0.0, reach, p["leaf_bottom"], body_top, z0, z1)
        mesh_part(f"{prop_id}-leaf-{name}-glass", pane, p["material_leaf"], mats, leaf, angle)


def profile_prism(xs: list[float], bottom: Callable[[float], float], top: Callable[[float], float], z0: float, z1: float) -> MeshData:
    """Closed solid between z0 and z1 whose XY profile is bounded by the piecewise-linear `bottom` and `top`
    curves sampled at the breakpoints `xs`. Where top == bottom the two vertices merge (wedge end)."""
    out = MeshData()
    columns: list[tuple[tuple[int, int], tuple[int, int]]] = []
    for x in xs:
        yb, yt = bottom(x), top(x)
        pair: list[tuple[int, int]] = []
        for z in (z0, z1):
            b = len(out.verts)
            out.verts.append((x, yb, z))
            t = b
            if not math.isclose(yt, yb, abs_tol=1e-9):
                t = len(out.verts)
                out.verts.append((x, yt, z))
            pair.append((b, t))
        columns.append((pair[0], pair[1]))

    def face(*idx: int) -> None:
        unique = [v for i, v in enumerate(idx) if v != idx[i - 1]]
        if len(set(unique)) >= 3:
            out.faces.append(tuple(unique))

    for (n0, n1), (m0, m1) in zip(columns, columns[1:]):
        face(n0[0], m0[0], m0[1], n0[1])
        face(n1[0], n1[1], m1[1], m1[0])
        face(n0[1], m0[1], m1[1], n1[1])
        face(n0[0], n1[0], m1[0], m0[0])
    for (c0, c1) in (columns[0], columns[-1]):
        face(c0[0], c0[1], c1[1], c1[0])
    out.slots = [0] * len(out.faces)
    return out


class HandrailLoop:
    """Centre line of one closed handrail loop in the XY plane (glTF frame) and the glass outline inside it. The top
    run is handrail_height / 2 below balustrade_height over the step line; at each landing it turns down round a
    semicircular newel into a return run deck_height / 2 over the step line, inside the truss side panel. The loop
    starts at the foot of the lower newel (hidden in the truss) and runs up the top run in +X, the riding direction."""

    def __init__(self, path: list[tuple[float, float]], glass_xs: list[float], glass_bottom: Callable[[float], float], glass_top: Callable[[float], float]):
        self.path, self.glass_xs, self.glass_bottom, self.glass_top = path, glass_xs, glass_bottom, glass_top


def handrail_loop(p: Params, hx: float, xa: float, xb: float, step_line: Callable[[float], float]) -> HandrailLoop:
    hh = p["handrail_height"] / 2
    top, ret = p["balustrade_height"] - hh, p["deck_height"] / 2
    radius = (top - ret) / 2
    mid = (top + ret) / 2
    n = p["handrail_arc_segments"]
    # The mitred ring at the arc's outermost vertex reaches hh / cos(half the chord angle): keep it on the budget length.
    reach = hh / math.cos(math.pi / (2 * n)) + radius
    ends = (-hx + reach, hx - reach)
    if not (ends[0] <= xa and xb <= ends[1]):
        raise RuntimeError(f"newel radius {radius:.3f} m does not fit on the landings")

    def arc(cx: float, start: float) -> list[tuple[float, float]]:
        cy = step_line(cx) + mid
        return [(cx + radius * math.cos(start - math.pi * k / n), cy + radius * math.sin(start - math.pi * k / n)) for k in range(1, n)]

    path = [(ends[0], step_line(ends[0]) + ret), *arc(ends[0], -math.pi / 2)]
    # On the incline the section is perpendicular to the rail, so its top sits hh / cos(incline) above the centre:
    # that run is lowered to keep the top balustrade_height above the nosing line, which moves both kinks up-slope.
    incline = math.atan2(step_line(xb) - step_line(xa), xb - xa)
    shift = hh * (1 / math.cos(incline) - 1) / math.tan(incline)
    path += [(ends[0], step_line(ends[0]) + top), (xa + shift, step_line(xa) + top), (xb + shift, step_line(xb) + top), (ends[1], step_line(ends[1]) + top)]
    path += arc(ends[1], math.pi / 2)
    path += [(x, step_line(x) + ret) for x in (ends[1], xb, xa)]

    def newel(x: float) -> tuple[float, float] | None:
        """(dx, centre y) when x is past a newel centre, outward."""
        for cx, outward in ((ends[0], -1), (ends[1], 1)):
            if (x - cx) * outward > 0:
                return x - cx, step_line(cx) + mid
        return None

    def glass_top(x: float) -> float:
        e = newel(x)
        return step_line(x) + top if e is None else e[1] + math.sqrt(max(radius**2 - e[0] ** 2, 0.0))

    def glass_bottom(x: float) -> float:
        e = newel(x)
        deck = step_line(x) + p["deck_height"]
        return deck if e is None else max(deck, e[1] - math.sqrt(max(radius**2 - e[0] ** 2, 0.0)))

    # Glass edge = loop centre line: sample the newel arcs where the rail does, plus where the lower arc meets the deck.
    deck_dx = math.sqrt(max(radius**2 - (mid - p["deck_height"]) ** 2, 0.0))
    xs = {xa, xb, *(c + s * radius * math.cos(math.pi * k / n) for c, s in ((ends[0], -1), (ends[1], 1)) for k in range(n // 2 + 1))}
    xs |= {ends[0] - deck_dx, ends[1] + deck_dx}
    return HandrailLoop(path, sorted(xs), glass_bottom, glass_top)


def sweep_tube(path: list[tuple[float, float]], zc: float, ry: float, rz: float, segments: int, u_per_metre: float) -> tuple[MeshData, list[dict[int, tuple[float, float]]]]:
    """Closed elliptical tube along the closed XY polyline `path` at z = zc: semi-axis ry in the path's plane (mitred at
    the bends, so the thickness holds), rz across it. Returns the mesh and, per face, each corner vertex's UV:
    U = distance along the centre line x u_per_metre, V = 0..1 round the section (seams at the loop start and V = 0)."""
    m = len(path)
    seg = [(path[(i + 1) % m][0] - path[i][0], path[(i + 1) % m][1] - path[i][1]) for i in range(m)]
    lengths = [math.hypot(*d) for d in seg]
    units = [(d[0] / l, d[1] / l) for d, l in zip(seg, lengths)]
    out, s = MeshData(), [0.0]
    for length in lengths:
        s.append(s[-1] + length)
    for i, (x, y) in enumerate(path):
        tx, ty = units[i - 1][0] + units[i][0], units[i - 1][1] + units[i][1]
        tl = math.hypot(tx, ty)
        nx, ny = -ty / tl, tx / tl
        miter = 1 / (nx * -units[i][1] + ny * units[i][0])
        for j in range(segments):
            a = 2 * math.pi * j / segments
            out.verts.append((x + nx * ry * miter * math.cos(a), y + ny * ry * miter * math.cos(a), zc + rz * math.sin(a)))
    uvs: list[dict[int, tuple[float, float]]] = []
    for i in range(m):
        for j in range(segments):
            corners = [(i, j), ((i + 1) % m, j), ((i + 1) % m, (j + 1) % segments), (i, (j + 1) % segments)]
            face = tuple(r * segments + c for r, c in corners)
            out.faces.append(face)
            u = (s[i] * u_per_metre, s[i + 1] * u_per_metre)
            uvs.append({face[k]: (u[k in (1, 2)], (j + (k in (2, 3))) / segments) for k in range(4)})
    out.slots = [0] * len(out.faces)
    return out, uvs


def set_corner_uvs(mesh: bpy.types.Mesh, corner_uvs: list[dict[int, tuple[float, float]]]) -> None:
    """Per-face-corner UVs keyed by vertex index (robust to the face flips of make_mesh's normal recalculation)."""
    layer = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        for li in poly.loop_indices:
            layer.data[li].uv = corner_uvs[poly.index][mesh.loops[li].vertex_index]


def rubber_pixels(p: Params) -> np.ndarray:
    """RGBA (0..1, sRGB, rows bottom-up) of one repeat of the handrail rubber: the material colour with fine ribs
    across the rail (image x = U, along the rail, so scrolling shows) and seeded grain."""
    size = p["handrail_texture_px"]
    rng = np.random.default_rng(p["handrail_texture_seed"])
    rib = np.cos(2 * np.pi * p["handrail_texture_ribs"] * np.arange(size) / size)
    shade = 1.0 + p["handrail_texture_contrast"] * rib[None, :] + p["handrail_texture_grain"] * rng.normal(0.0, 1.0, (size, size))
    hex_colour = MATERIALS[p["material_handrail"]][0]
    base = np.array([int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)])
    rgba = np.concatenate([np.clip(base[None, None, :] * shade[:, :, None], 0.0, 1.0), np.ones((size, size, 1))], axis=2)
    return (np.round(rgba * 255) / 255).astype(np.float32)


def escalator(prop_id: str, size: Size, p: Params) -> None:
    """Platform-to-concourse escalator, travel along X: lower landing on y = 0 at -X, upper landing at +X at
    rise = size y - balustrade_height (the shell's concourse floor). Truss side panels with skirts, a centre
    truss under the steps, whole steps whose nosings lie on the step line, landing plates flush with the
    floors, glass balustrades and handrails (balustrade_height above the nosing line) on both skirts.
    Front (+Z) = right-hand side when riding up."""
    sx, sy, sz = size
    hx, hz = sx / 2, sz / 2
    angle = p["smooth_angle_deg"]
    rise = sy - p["balustrade_height"]
    slope = math.tan(math.radians(p["incline_deg"]))
    run = rise / slope
    xa = -run / 2
    xb = run / 2
    truss_foot = xa + p["truss_depth"] / slope
    xs = [-hx, xa, truss_foot, xb, hx]
    inner = hz - p["skirt_width"]
    mats: dict[str, bpy.types.Material] = {}
    root = link(bpy.data.objects.new(prop_id, None))

    def step_line(x: float) -> float:
        return min(max((x - xa) * slope, 0.0), rise)

    def underside(x: float) -> float:
        return min(max((x - xa) * slope - p["truss_depth"], 0.0), rise - p["truss_depth"])

    def offset(dy: float) -> Callable[[float], float]:
        return lambda x: step_line(x) + dy

    n = max(1, round(run / p["step_depth"]))
    tread, riser = run / n, rise / n
    first_nosing = xa + tread

    def tread_underside(x: float) -> float:
        return max(step_line(x) - riser, 0.0)

    truss = MeshData()
    for z0, z1 in ((-hz, -inner), (inner, hz)):
        truss.extend(profile_prism(xs, underside, offset(p["deck_height"]), z0, z1))
    truss.extend(profile_prism([first_nosing, *xs[2:]], underside, tread_underside, -inner, inner))
    mesh_part(f"{prop_id}-truss", truss, p["material_truss"], mats, root, angle)

    # Nosing line = step_line: a step's nosing (its -X top edge) lies on it, tread i spanning [x_i, x_i+1] with
    # its top at step_line(x_i) = i * riser; tread 0 is the lower landing plate. Moving steps (decision 86):
    # `<id>-steps` carries the path in extras (pathStart = nosing of the first incline step, pathEnd = the upper
    # landing edge, inclineDeg, stepPitch along the path, stepCount = (pathEnd - pathStart) / stepPitch); its child
    # `<id>-step` is ONE step mesh with its nosing at its node origin, placed at pathStart. The viewer instances
    # it at pathStart + k * stepPitch along the path, k = 0..stepCount-1, shifted by a phase in [0, stepPitch).
    start, end = (first_nosing, riser, 0.0), (xb, rise, 0.0)
    path = link(bpy.data.objects.new(f"{prop_id}-steps", None), root)
    path["pathStart"] = [round(v, 6) for v in start]
    path["pathEnd"] = [round(v, 6) for v in end]
    path["inclineDeg"] = p["incline_deg"]
    path["stepPitch"] = round(math.hypot(tread, riser), 6)
    path["stepCount"] = n - 1
    step = mesh_part(f"{prop_id}-step", box(0.0, tread, -riser, 0.0, -inner, inner), p["material_steps"], mats, path, angle)
    step.location = to_blender(start)

    plates = MeshData()
    plates.extend(box(-hx, first_nosing, 0.0, p["plate_thickness"], -inner, inner))
    plates.extend(box(xb, hx, rise - p["plate_thickness"], rise, -inner, inner))
    plates.extend(box(xb, hx, rise - riser, rise - p["plate_thickness"], -inner, inner))
    mesh_part(f"{prop_id}-landings", plates, p["material_steps"], mats, root, angle)

    loop = handrail_loop(p, hx, xa, xb, step_line)
    glass, rails = MeshData(), MeshData()
    corner_uvs: list[dict[int, tuple[float, float]]] = []
    for zc in (-hz + p["skirt_width"] / 2, hz - p["skirt_width"] / 2):
        g = p["glass_thickness"] / 2
        glass.extend(profile_prism(loop.glass_xs, loop.glass_bottom, loop.glass_top, zc - g, zc + g))
        tube, uvs = sweep_tube(loop.path, zc, p["handrail_height"] / 2, p["handrail_width"] / 2, p["handrail_segments"], 1 / p["handrail_texture_repeat"])
        corner_uvs += [{len(rails.verts) + v: uv for v, uv in c.items()} for c in uvs]
        rails.extend(tube)
    mesh_part(f"{prop_id}-balustrades", glass, p["material_glass"], mats, root, angle)
    # Own material and UVs: U = metres along the loop x uPerMetre, so the viewer scrolls U at the step speed.
    rubber = make_material(p["material_handrail"])
    compat.base_colour_texture(rubber, compat.packed_image("handrail-rubber", rubber_pixels(p), p["handrail_texture_px"]), "UVMap", 1.0)
    mats[p["material_handrail"]] = rubber
    rail_obj = add_mesh_object(f"{prop_id}-handrails", rails, [p["material_handrail"]], mats, root)
    set_corner_uvs(rail_obj.data, corner_uvs)
    rail_obj.data.shade_smooth()
    rail_obj["scrollAxis"] = "u"
    rail_obj["speedMatchesSteps"] = True
    rail_obj["uPerMetre"] = round(1 / p["handrail_texture_repeat"], 6)


def lift(prop_id: str, size: Size, p: Params) -> None:
    """LFT-1 glazed shaft, front (+Z) = landing doors, at the back too when params/shell.yaml says `doors: both`.
    Upper landing = size y - shaft_head (the concourse floor). Corner posts and cap, glass on every side between
    the posts (it leaves the two door openings on a side with doors), closed landing doors in the post band at
    both floors, and the car at the platform landing as node `<id>-car` (extras travelAxis / travelDistance:
    translate it by that to reach the concourse landing)."""
    sx, sy, sz = size
    hx, hz = sx / 2, sz / 2
    angle = p["smooth_angle_deg"]
    pw, g = p["post_width"], p["glass_thickness"] / 2
    upper = sy - p["shaft_head"]
    top = sy - p["roof_thickness"]
    dw, dh = p["door_width"] / 2, p["door_height"]
    sides = (1, -1) if p["doors"] == "both" else (1,)
    mats: dict[str, bpy.types.Material] = {}
    root = link(bpy.data.objects.new(prop_id, None))

    frame = MeshData()
    for cx in (-hx + pw / 2, hx - pw / 2):
        for cz in (-hz + pw / 2, hz - pw / 2):
            frame.extend(box(cx - pw / 2, cx + pw / 2, 0.0, top, cz - pw / 2, cz + pw / 2))
    frame.extend(box(-hx, hx, top, sy, -hz, hz))
    mesh_part(f"{prop_id}-frame", frame, p["material_frame"], mats, root, angle)

    ix, iz = hx - pw, hz - pw
    fx, fz = hx - pw / 2, hz - pw / 2
    glass = MeshData()
    glass.extend(box(-fx - g, -fx + g, 0.0, top, -iz, iz))
    glass.extend(box(fx - g, fx + g, 0.0, top, -iz, iz))
    if -1 not in sides:
        glass.extend(box(-ix, ix, 0.0, top, -fz - g, -fz + g))
    for s in sides:
        for x0, x1 in ((-ix, -dw), (dw, ix)):
            glass.extend(box(x0, x1, 0.0, top, s * fz - g, s * fz + g))
        for y0, y1 in ((dh, upper), (upper + dh, top)):
            glass.extend(box(-dw, dw, y0, y1, s * fz - g, s * fz + g))
    mesh_part(f"{prop_id}-glass", glass, p["material_glass"], mats, root, angle)

    dd = p["door_depth"] / 2
    doors = MeshData()
    for s in sides:
        for y0 in (0.0, upper):
            doors.extend(box(-dw, dw, y0, y0 + dh, s * fz - dd, s * fz + dd))
    mesh_part(f"{prop_id}-doors", doors, p["material_frame"], mats, root, angle)

    car = link(bpy.data.objects.new(f"{prop_id}-car", None), root)
    car["travelAxis"] = "y"
    car["travelDistance"] = upper
    cx, cz = ix - p["car_clearance"], iz - p["car_clearance"]
    mesh_part(f"{prop_id}-car-body", box(-cx, cx, 0.0, p["car_height"], -cz, cz), p["material_car"], mats, car, angle)
    car_doors = box(-dw, dw, 0.0, dh, cz, cz + p["car_door_depth"])
    if -1 in sides:
        car_doors.extend(box(-dw, dw, 0.0, dh, -cz - p["car_door_depth"], -cz))
    mesh_part(f"{prop_id}-car-door", car_doors, p["material_frame"], mats, car, angle)


def platform_bench(prop_id: str, size: Size, p: Params) -> None:
    """One flat slab on four square legs, each on a dark foot plate; no backrest, no separate seats. The budget size is
    the box over the plates, which stand out round the slab. One mesh with one material, as the viewer draws every small
    prop, so the plates are dark by vertex colour (COLOR_0, like the door leaves of the train). The legs reach a bevel into
    slab and plate, so their own blunted ends do not show as a groove."""
    sx, sy, sz = size
    bevel, foot = p["bevel_width"], p["plate_thickness"]
    leg, plate = p["leg_width"] / 2, p["plate_width"] / 2
    slab_y = sy - p["slab_thickness"]
    out = plate - leg - p["leg_inset"]
    hx, hz = sx / 2 - out, sz / 2 - out
    data = box(-hx, hx, slab_y, sy, -hz, hz)
    for cx in (plate - sx / 2, sx / 2 - plate):
        for cz in (plate - sz / 2, sz / 2 - plate):
            data.extend(box(cx - leg, cx + leg, foot - bevel, slab_y + bevel, cz - leg, cz + leg))
            data.extend(box(cx - plate, cx + plate, 0.0, foot, cz - plate, cz + plate))

    steel, metallic, roughness, _ = MATERIALS[p["material_steel"]]
    dark = MATERIALS[p["material_plate"]][0]
    mats = {prop_id: compat.vertex_colour_material(prop_id, metallic, roughness)}
    root = link(bpy.data.objects.new(prop_id, None))
    body = mesh_part(f"{prop_id}-body", data, prop_id, mats, root, p["smooth_angle_deg"], bevel, 1)
    compat.set_face_colours(body.data, [hex_to_linear(dark if face.center.z < foot + 1e-6 else steel) for face in body.data.polygons])


def ratangga_head(prop_id: str, size: Size, p: Params, parts: dict[str, Any]) -> dict[str, Callable[[], None]]:
    """Head car parts: body (car length - nose length) and the scripted nose (budget.json parts.<id>-nose)."""
    body_id, nose_id = f"{prop_id}-body", f"{prop_id}-nose"
    nose_size: Size = tuple(float(v) for v in parts[nose_id]["size"])  # type: ignore[assignment]
    return {
        body_id: lambda: ratangga.ratangga_head_body(body_id, size, nose_size[0], p),
        nose_id: lambda: ratangga.ratangga_nose(nose_id, nose_size, p),
    }


BUILDERS: dict[str, Callable[[str, Size, Params], None]] = {
    "sign-frame": sign_frame,
    "psd-panel": psd_panel,
    "ticket-gate": ticket_gate,
    "ticket-gate-wide": ticket_gate_wide,
    "escalator": escalator,
    "escalator-concourse": escalator,
    "lift": lift,
    "lift-street": lift,
    "platform-bench": platform_bench,
    "ratangga-middle": ratangga.ratangga_middle,
}

COMPOSITES: dict[str, Callable[[str, Size, Params, dict[str, Any]], dict[str, Callable[[], None]]]] = {
    "ratangga-head": ratangga_head,
}

CAR_PROPS = ("ratangga-middle", "ratangga-head")


def parse_args(argv: list[str]) -> tuple[Path, Path, Path]:
    args = argv[argv.index("--") + 1 :] if "--" in argv else []
    if len(args) != 3:
        raise SystemExit("usage: blender -b --python scripts/blender/props.py -- <budget.json> <props.params.json> <out-dir>")
    return Path(args[0]), Path(args[1]), Path(args[2])


def main() -> None:
    budget_path, params_path, out_dir = parse_args(sys.argv)
    budget_doc: dict[str, Any] = json.loads(budget_path.read_text(encoding="utf-8"))
    budget: dict[str, Any] = budget_doc["props"]
    doc: dict[str, Any] = json.loads(params_path.read_text(encoding="utf-8"))
    params: dict[str, Any] = doc["props"]
    ids = [*BUILDERS, *COMPOSITES]
    if set(params) != set(ids):
        raise RuntimeError(f"params/props.yaml props {sorted(params)} must match the scripted builders {sorted(ids)}")
    missing = sorted(set(ids) - set(budget))
    if missing:
        raise RuntimeError(f"budget.json has no props entry for: {', '.join(missing)}")

    def prop_params(prop_id: str) -> Params:
        own = {k: v for k, v in params[prop_id].items() if k != "variant_of"}
        if "variant_of" in params[prop_id]:
            return {**params[params[prop_id]["variant_of"]], **own}
        return {**doc["ratangga"], **own} if prop_id in CAR_PROPS else own

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "parts").mkdir(exist_ok=True)
    for prop_id, builder in BUILDERS.items():
        size: Size = tuple(float(v) for v in budget[prop_id]["size"])  # type: ignore[assignment]
        compat.reset_scene()
        builder(prop_id, size, prop_params(prop_id))
        compat.export_glb(str((out_dir / f"{prop_id}.glb").resolve()))
        print(f"props: wrote {prop_id}.glb")
    for prop_id, composite in COMPOSITES.items():
        size = tuple(float(v) for v in budget[prop_id]["size"])  # type: ignore[assignment]
        for part_id, build in composite(prop_id, size, prop_params(prop_id), budget_doc.get("parts", {})).items():
            compat.reset_scene()
            build()
            compat.export_glb(str((out_dir / "parts" / f"{part_id}.glb").resolve()))
            print(f"props: wrote parts/{part_id}.glb")
    print(f"props: done (Blender {compat.blender_version()})")


if __name__ == "__main__":
    run_main(main)
