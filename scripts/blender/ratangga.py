"""Ratangga (MRTJ 1000 series) cars: one shared cross-section and one livery for both cars.

Used by props.py. Car frame (README "Prop placement convention"): length along X, base y = 0 (rail top), centred
on Z, front +Z = right-hand side in the direction of travel; the head car's cab nose points to +X. Every
dimension comes from params/props.yaml `ratangga` (shared) and `props.<id>`; the car length, height and width
from config/budget.yaml. Door pitch = car length / doors_per_side (scripts/lib/scripted.ts asserts it equals
params/shell.yaml psd.door_pitch, so a stopped train lines up with the platform screen doors).

The body is one extrusion of the cross-section ring along X; its side faces are split on a grid of door,
window and stripe lines and each cell takes its livery material, so windows, window band and stripe sit flush
in the 3.0 m width. Each doorway is a hole in the side wall (the outer door seams stay on the wall as a dark
frame) closed by two leaves, pocket doors just inside the wall, in front of a dark vestibule box (node
`<car>-vestibules`, hidden by the viewer while the interior shows). `<car>-interior` (decision 135) holds the car
interior; see interior(). Each leaf is its own node `<car>-door-<side>-<n><a|b>` under `<car>-doors-<side>` (side right =
+Z, left = -Z; n = 1..doors_per_side from -X; a = the -X leaf, b = the +X leaf) with extras slideAxis "x" /
slideDistance (open = translate by it, into the wall pocket, the psd-panel leaf convention) and side; the group
carries side and sideNormal. Right / left = as seen facing +X (the head car's cab direction) with +Y up. A leaf is one
primitive: material `livery.door-leaf` (the door finish) with the livery as vertex colours (COLOR_0), so a car
costs one draw call per leaf.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass

import bpy

import compat
from common import MeshData, add_mesh_object, box, hex_to_linear, link, make_material, to_blender

LEAF_MATERIAL = "livery.door-leaf"

Params = dict[str, object]
Ring = list[tuple[float, float]]  # (z, y)


def num(p: Params, key: str) -> float:
    return float(p[key])  # type: ignore[arg-type]


class Palette:
    """Material slots of one mesh: token -> slot index, in first-use order."""

    def __init__(self) -> None:
        self.tokens: list[str] = []

    def slot(self, token: str) -> int:
        if token not in self.tokens:
            self.tokens.append(token)
        return self.tokens.index(token)


def livery_materials(car: Params) -> dict[str, bpy.types.Material]:
    """One material per livery colour (`livery.<name>`), plus the DESIGN tokens for body and gangway."""
    livery: dict[str, str] = car["livery"]  # type: ignore[assignment]
    finish: dict[str, list[float]] = car["finish"]  # type: ignore[assignment]
    mats = {car["material_body"]: make_material(str(car["material_body"])), car["material_gangway"]: make_material(str(car["material_gangway"]))}
    for name, hex_colour in livery.items():
        metallic, roughness = finish[name]
        mat = bpy.data.materials.new(f"livery.{name}")
        bsdf = compat.principled_bsdf(mat)
        bsdf.inputs["Base Color"].default_value = (*hex_to_linear(hex_colour), 1.0)
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if name == "headlight":
            compat.set_emission(mat, hex_to_linear(hex_colour), num(car, "headlight_emission"))
        mats[f"livery.{name}"] = mat
    metallic, roughness = finish["door"]
    mats[LEAF_MATERIAL] = compat.vertex_colour_material(LEAF_MATERIAL, metallic, roughness)
    return mats  # type: ignore[return-value]


def wall_rows(car: Params, extra: list[float]) -> list[float]:
    """Heights splitting the flat side wall: floor, door top, stripe, window band and pane lines (+ nose rows)."""
    lo, hi = num(car, "body_bottom"), num(car, "eave_height")
    inset = num(car, "window_inset")
    rows = {
        lo,
        hi,
        num(car, "floor_height"),
        num(car, "floor_height") + num(car, "door_height"),
        num(car, "stripe_bottom"),
        num(car, "stripe_top"),
        num(car, "window_bottom"),
        num(car, "window_top"),
        num(car, "window_bottom") + inset,
        num(car, "window_top") - inset,
        *extra,
    }
    return sorted(round(y, 6) for y in rows if lo <= y <= hi)


def half_ring(car: Params, width: float, height: float, extra_rows: list[float]) -> Ring:
    """Right half of the cross-section (z >= 0) from the body underside up the flat wall, then the roof curve
    (quarter ellipse from the eave to the apex)."""
    hw = width / 2
    eave = num(car, "eave_height")
    out: Ring = [(hw, y) for y in wall_rows(car, extra_rows)]
    n = int(car["roof_segments"])  # type: ignore[arg-type]
    for k in range(1, n + 1):
        t = k * math.pi / 2 / n
        z = 0.0 if k == n else hw * math.cos(t)
        out.append((round(z, 6), round(eave + (height - eave) * math.sin(t), 6)))
    return out


def full_ring(half: Ring) -> Ring:
    """Closed cross-section: right half bottom to apex, then the left half apex to bottom (convex)."""
    return [*half, *((-z, y) for z, y in reversed(half[:-1]))]


@dataclass
class Doors:
    centres: list[float]
    width: float
    seam: float

    def at(self, x: float) -> float | None:
        for c in self.centres:
            if abs(x - c) <= self.width / 2:
                return c
        return None

    def seam_at(self, x: float, c: float) -> bool:
        d = x - c
        return abs(d) <= self.seam / 2 or abs(d) >= self.width / 2 - self.seam

    @property
    def leaf(self) -> float:
        """Leaf width: door centre to the outer seam (each leaf carries half the centre seam)."""
        return self.width / 2 - self.seam

    def in_leaf(self, x: float) -> bool:
        c = self.at(x)
        return c is not None and abs(x - c) < self.leaf


def car_doors(car: Params, length: float) -> Doors:
    n = int(car["doors_per_side"])  # type: ignore[arg-type]
    pitch = length / n
    return Doors([round(-length / 2 + pitch * (i + 0.5), 6) for i in range(n)], num(car, "door_width"), num(car, "door_seam"))


def panes(car: Params, doors: Doors, x0: float, x1: float) -> list[tuple[float, float]]:
    """Window panes: each pier between car end / door edges, shrunk by window_margin; piers too short get none."""
    edges = [x0, *(v for c in doors.centres for v in (c - doors.width / 2, c + doors.width / 2)), x1]
    m = num(car, "window_margin")
    out = []
    for a, b in zip(edges[::2], edges[1::2]):
        a, b = max(a, x0), min(b, x1)
        if b - a > 2 * m:
            out.append((round(a + m, 6), round(b - m, 6)))
    return out


def body_xs(car: Params, doors: Doors, x0: float, x1: float, window_panes: list[tuple[float, float]]) -> list[float]:
    xs = {x0, x1}
    for c in doors.centres:
        hw, s = doors.width / 2, doors.seam
        xs |= {c - hw, c - hw + s, c - s / 2, c + s / 2, c + hw - s, c + hw}
    for a, b in window_panes:
        xs |= {a, b}
    return sorted(round(x, 6) for x in xs if x0 <= x <= x1)


def side_material(car: Params, doors: Doors, window_panes: list[tuple[float, float]], x: float, y: float) -> str:
    """Livery of one side-wall cell (cell centre x, y): door leaves with seams and door windows, stripe, window
    band with panes, else body."""
    stripe = num(car, "stripe_bottom") <= y <= num(car, "stripe_top")
    band = num(car, "window_bottom") <= y <= num(car, "window_top")
    pane_row = num(car, "window_bottom") + num(car, "window_inset") <= y <= num(car, "window_top") - num(car, "window_inset")
    c = doors.at(x)
    if c is not None and door_row(car, y):
        if doors.seam_at(x, c):
            return "livery.window_band"
        if pane_row:
            return "livery.glass"
        if band:
            return "livery.window_band"
        return "livery.stripe" if stripe else "livery.door"
    if stripe:
        return "livery.stripe"
    if band:
        return "livery.glass" if pane_row and any(a <= x <= b for a, b in window_panes) else "livery.window_band"
    return str(car["material_body"])


def extrude(ring: Ring, xs: list[float], cell: Callable[[float, int], str | None], palette: Palette, caps: tuple[bool, bool]) -> MeshData:
    """Prism of `ring` along X through the breakpoints `xs`; face (interval i, ring edge k) takes cell(x_mid, k),
    or is left open where that is None. `caps` closes the -X / +X end with the ring polygon."""
    out = MeshData()
    n = len(ring)
    for x in xs:
        out.verts.extend((x, y, z) for z, y in ring)
    for i in range(len(xs) - 1):
        xm = (xs[i] + xs[i + 1]) / 2
        for k in range(n):
            token = cell(xm, k)
            if token is None:
                continue
            a, b = i * n + k, i * n + (k + 1) % n
            out.faces.append((a, b, b + n, a + n))
            out.slots.append(palette.slot(token))
    for at, closed in ((0, caps[0]), (len(xs) - 1, caps[1])):
        if closed:
            out.faces.append(tuple(at * n + k for k in range(n)))
            out.slots.append(palette.slot(str(cell(xs[at], -1))))
    return out


def door_row(car: Params, y: float) -> bool:
    return num(car, "floor_height") <= y <= num(car, "floor_height") + num(car, "door_height")


def body_cell(car: Params, ring: Ring, doors: Doors, window_panes: list[tuple[float, float]], hw: float) -> Callable[[float, int], str | None]:
    n = len(ring)

    def cell(x: float, k: int) -> str | None:
        if k < 0:
            return str(car["material_body"])
        (z0, y0), (z1, y1) = ring[k], ring[(k + 1) % n]
        if abs(y0 - y1) < 1e-9 and y0 <= num(car, "body_bottom") + 1e-9:
            return "livery.skirt"
        if abs(abs(z0) - hw) < 1e-9 and abs(abs(z1) - hw) < 1e-9:
            y = (y0 + y1) / 2
            return None if door_row(car, y) and doors.in_leaf(x) else side_material(car, doors, window_panes, x, y)
        return str(car["material_body"])

    return cell


def add(name: str, data: MeshData, palette: Palette, mats: dict[str, bpy.types.Material], parent: bpy.types.Object, angle: float) -> None:
    obj = add_mesh_object(name, data, palette.tokens, mats, parent)
    compat.shade_smooth_by_angle(obj.data, angle)


def leaf_ring(car: Params, z_out: float, z_in: float) -> Ring:
    """Leaf cross-section: the outer face split on the side-wall rows between floor and door top, then the inside
    face (seen from the saloon) split on the same rows, top to bottom."""
    rows = [y for y in wall_rows(car, []) if door_row(car, y)]
    return [*((z_out, y) for y in rows), *((z_in, y) for y in reversed(rows))]


def inner_material(car: Params, doors: Doors, x: float, y: float) -> str:
    """Leaf inside face: dark centre seam, door window pane, else the stainless leaf (no exterior stripe)."""
    c = doors.at(x)
    if c is not None and doors.seam_at(x, c):
        return "livery.window_band"
    pane = num(car, "window_bottom") + num(car, "window_inset") <= y <= num(car, "window_top") - num(car, "window_inset")
    return "livery.glass" if pane else "livery.door"


def vestibules(car: Params, doors: Doors, hw: float, body: tuple[float, float]) -> MeshData:
    """One dark box per door across the car behind the leaves, wide enough to back both open leaves (clamped to
    the body, so the head car's stays clear of the nose)."""
    back, lw = hw - num(car, "vestibule_inset"), doors.leaf
    y0 = num(car, "floor_height")
    out = MeshData()
    for c in doors.centres:
        out.extend(box(max(body[0], c - 2 * lw), min(body[1], c + 2 * lw), y0, y0 + num(car, "door_height"), -back, back))
    return out


def door_leaves(part_id: str, car: Params, doors: Doors, hw: float, mats: dict[str, bpy.types.Material], root: bpy.types.Object, angle: float) -> None:
    """Two pocket leaves per door on each side, each one primitive coloured per cell by the side livery."""
    livery: dict[str, str] = car["livery"]  # type: ignore[assignment]
    z_out = hw - num(car, "door_leaf_inset")
    z_in = z_out - num(car, "door_leaf_depth")
    lw, s = doors.leaf, doors.seam
    for side, sign in (("right", 1), ("left", -1)):
        group = link(bpy.data.objects.new(f"{part_id}-doors-{side}", None), root)
        group["side"] = side
        group["sideNormal"] = [0, 0, sign]
        ring = [(sign * z, y) for z, y in leaf_ring(car, z_out, z_in)]
        rows = len(ring) // 2

        def cell(x: float, k: int) -> str:
            if k < 0 or k in (rows - 1, len(ring) - 1):
                return "livery.door"
            y = (ring[k][1] + ring[k + 1][1]) / 2
            return side_material(car, doors, [], x, y) if k < rows - 1 else inner_material(car, doors, x, y)

        for n, c in enumerate(doors.centres, start=1):
            for leaf, direction in (("a", -1), ("b", 1)):
                name = f"{part_id}-door-{side}-{n}{leaf}"
                node = link(bpy.data.objects.new(name, None), group)
                node["slideAxis"] = "x"
                node["slideDistance"] = direction * lw
                node["side"] = side
                xs = sorted(round(c + direction * d, 6) for d in (0.0, s / 2, lw))
                palette = Palette()
                data = extrude(ring, xs, cell, palette, (True, True))
                colours = [hex_to_linear(livery[palette.tokens[i].removeprefix("livery.")]) for i in data.slots]
                obj = add_mesh_object(f"{name}-panel", MeshData(data.verts, data.faces, [0] * len(data.faces)), [LEAF_MATERIAL], mats, node)
                compat.set_face_colours(obj.data, colours)
                compat.shade_smooth_by_angle(obj.data, angle)


def car_body(part_id: str, car: Params, car_length: float, size: tuple[float, float, float], gangways: tuple[bool, bool]) -> None:
    """Body from x = -car_length / 2 to -car_length / 2 + size x: shell (sides, roof, underside), skirt block
    (bogies and underfloor equipment down to y = 0) and a gangway at each end in `gangways` (-X, +X). An end
    without a gangway is closed flush (the head car's joint to the nose)."""
    sx, sy, sz = size
    hw = sz / 2
    x0 = -car_length / 2
    x1 = x0 + sx
    gd = num(car, "gangway_depth")
    s0 = x0 + gd if gangways[0] else x0
    s1 = x1 - gd if gangways[1] else x1
    angle = num(car, "smooth_angle_deg")
    mats = livery_materials(car)
    root = link(bpy.data.objects.new(part_id, None))

    doors = car_doors(car, car_length)
    window_panes = panes(car, doors, x0, x1)
    ring = full_ring(half_ring(car, sz, sy, []))
    palette = Palette()
    shell = extrude(ring, body_xs(car, doors, s0, s1, window_panes), body_cell(car, ring, doors, window_panes, hw), palette, (True, True))
    add(f"{part_id}-shell", shell, palette, mats, root, angle)
    vest = Palette()
    vest.slot("livery.window_band")
    add(f"{part_id}-vestibules", vestibules(car, doors, hw, (s0, s1)), vest, mats, root, angle)
    interior(part_id, car, doors, hw, (s0, s1), mats, root)

    inset = hw - num(car, "skirt_inset")
    skirt = Palette()
    skirt.slot("livery.skirt")
    add(f"{part_id}-skirt", box(s0, s1, 0.0, num(car, "body_bottom"), -inset, inset), skirt, mats, root, angle)

    door_leaves(part_id, car, doors, hw, mats, root, angle)

    gw, gy0 = num(car, "gangway_width") / 2, num(car, "floor_height")
    gangway = MeshData()
    for end, (a, b) in zip(gangways, ((x0, s0), (s1, x1))):
        if end:
            gangway.extend(box(a, b, gy0, gy0 + num(car, "gangway_height"), -gw, gw))
    if gangway.faces:
        g = Palette()
        g.slot(str(car["material_gangway"]))
        add(f"{part_id}-gangway", gangway, g, mats, root, angle)


def nose_rows(nose: Params) -> list[float]:
    return [num(nose, k) for k in ("windscreen_bottom", "windscreen_top", "headlight_bottom", "headlight_top")]


def ratangga_middle(prop_id: str, size: tuple[float, float, float], p: Params) -> None:
    """Intermediate car: full-length body with a gangway at both ends (doors on both sides, symmetric)."""
    car_body(prop_id, p, size[0], size, (True, True))


def ratangga_head_body(part_id: str, car_size: tuple[float, float, float], nose_length: float, p: Params) -> None:
    """Head car body: car_length - nose_length from the -X gangway end to the joint, where the nose attaches.
    Its joint face is the shared cross-section (the nose's ring adds only collinear wall points)."""
    sx, sy, sz = car_size
    car_body(part_id, p, sx, (sx - nose_length, sy, sz), (True, False))


def front_material(car: Params, nose: Params, hw: float, u: float, y: float) -> str:
    z = abs(u) * hw
    if abs(u) >= 1 - num(nose, "flank_width") / hw:
        return str(car["material_body"])
    if num(nose, "windscreen_bottom") <= y <= num(nose, "windscreen_top") and z <= num(nose, "windscreen_half_width"):
        return "livery.glass"
    if num(nose, "headlight_bottom") <= y <= num(nose, "headlight_top") and num(nose, "headlight_z0") <= z <= num(nose, "headlight_z1"):
        return "livery.headlight"
    if num(car, "stripe_bottom") <= y <= num(car, "stripe_top"):
        return "livery.stripe"
    return "livery.cab_upper" if y > num(car, "stripe_top") else "livery.cab_lower"


def nose_columns(nose: Params, hw: float) -> list[float]:
    """Normalised front columns u = z / half-width in [-1, 1]: a uniform grid plus the flank, windscreen and
    headlight edges."""
    n = int(nose["front_columns"])  # type: ignore[arg-type]
    edges = [1 - num(nose, "flank_width") / hw, num(nose, "windscreen_half_width") / hw, num(nose, "headlight_z0") / hw, num(nose, "headlight_z1") / hw]
    us = {round(2 * j / n - 1, 6) for j in range(n + 1)} | {round(s * e, 6) for e in edges for s in (-1, 1)}
    return sorted(us)


def ratangga_nose(part_id: str, size: tuple[float, float, float], p: Params) -> None:
    """Scripted cab nose (fallback for the Tripo3D nose), in its own module frame: x from -L/2 (joint, the body
    cross-section) to +L/2 (tip), base y = 0, centred on Z. The front surface is set back from the tip by a
    windscreen rake above windscreen_bottom and a parabolic plan curve towards the corners."""
    car = nose = p
    length, sy, sz = size
    hw = sz / 2
    xj, tip = -length / 2, length / 2
    rake = math.tan(math.radians(num(nose, "rake_deg")))
    angle = num(car, "smooth_angle_deg")
    mats = livery_materials(car)
    root = link(bpy.data.objects.new(part_id, None))

    def front_x(z: float, y: float) -> float:
        return tip - max(0.0, y - num(nose, "windscreen_bottom")) * rake - num(nose, "plan_setback") * (z / hw) ** 2

    half = half_ring(car, sz, sy, nose_rows(nose))
    us = nose_columns(nose, hw)
    palette = Palette()
    out = MeshData()
    grid: list[list[int]] = []
    for i, (zi, yi) in enumerate(half):
        if i == len(half) - 1:
            out.verts.append((front_x(0.0, yi), yi, 0.0))
            grid.append([len(out.verts) - 1] * len(us))
            continue
        row = []
        for u in us:
            out.verts.append((front_x(u * zi, yi), yi, u * zi))
            row.append(len(out.verts) - 1)
        grid.append(row)
    for i in range(len(half) - 1):
        ym = (half[i][1] + half[i + 1][1]) / 2
        for j in range(len(us) - 1):
            mat = palette.slot(front_material(car, nose, hw, (us[j] + us[j + 1]) / 2, ym))
            a, b, c, d = grid[i][j], grid[i][j + 1], grid[i + 1][j + 1], grid[i + 1][j]
            face = tuple(v for k, v in enumerate((a, b, c, d)) if v != (a, b, c, d)[k - 1])
            out.faces.append(face)
            out.slots.append(mat)

    # Joint face (the body cross-section, closed) and the flanks from the joint to the front edge. full_ring puts
    # half[i] at back[i] (right, +Z) and its mirror at back[2n - 2 - i] (left); the apex is back[n - 1].
    back: list[int] = []
    for z, y in full_ring(half):
        out.verts.append((xj, y, z))
        back.append(len(out.verts) - 1)
    body = palette.slot(str(car["material_body"]))
    out.faces.append(tuple(back))
    out.slots.append(body)
    n = len(half)

    def mirror(i: int) -> int:
        return back[n - 1] if i == n - 1 else back[2 * n - 2 - i]

    for i in range(n - 1):
        out.faces.append((back[i], back[i + 1], grid[i + 1][-1], grid[i][-1]))
        out.faces.append((mirror(i), grid[i][0], grid[i + 1][0], mirror(i + 1)))
        out.slots.extend([body, body])
    out.faces.append((back[0], mirror(0), *grid[0]))
    out.slots.append(palette.slot("livery.skirt"))
    add(f"{part_id}-shell", out, palette, mats, root, angle)

    inset = hw - num(car, "skirt_inset")
    skirt_front = tip - num(nose, "plan_setback") * (inset / hw) ** 2
    s = Palette()
    s.slot("livery.cab_lower")
    add(f"{part_id}-skirt", box(xj, skirt_front, 0.0, num(car, "body_bottom"), -inset, inset), s, mats, root, angle)


# ---------- interior (decision 135) ----------


def prism_x(x0: float, x1: float, poly: list[tuple[float, float]]) -> MeshData:
    """Closed prism of the convex (z, y) polygon `poly` from x0 to x1."""
    n = len(poly)
    verts = [(x, y, z) for x in (x0, x1) for z, y in poly]
    faces = [*((i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)), tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    return MeshData(verts, faces, [0] * len(faces))


def circle(cy: float, cz: float, r: float, n: int) -> list[tuple[float, float]]:
    return [(cz + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def pole_y(cx: float, cz: float, r: float, y0: float, y1: float, n: int) -> MeshData:
    ring = [(cx + r * math.cos(2 * math.pi * i / n), cz + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    verts = [(x, y, z) for y in (y0, y1) for x, z in ring]
    faces = [*((i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)), tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    return MeshData(verts, faces, [0] * len(faces))


def ring_z(cx: float, cy: float, cz: float, r_out: float, r_in: float, t: float, n: int) -> MeshData:
    """Closed annulus in the x-y plane (hanging handle ring), `t` thick along z."""
    verts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n), cz + dz) for dz in (-t / 2, t / 2) for r in (r_out, r_in) for i in range(n)]
    o0, i0, o1, i1 = 0, n, 2 * n, 3 * n
    faces: list[tuple[int, ...]] = []
    for i in range(n):
        j = (i + 1) % n
        faces += [(o0 + i, o0 + j, o1 + j, o1 + i), (i0 + j, i0 + i, i1 + i, i1 + j), (o0 + j, o0 + i, i0 + i, i0 + j), (o1 + i, o1 + j, i1 + j, i1 + i)]
    return MeshData(verts, faces, [0] * len(faces))


def interior_materials(car: Params) -> dict[str, bpy.types.Material]:
    """`interior.<name>` per interior colour (light: emissive, display: blank screen texture), plus mat.stainless."""
    q: Params = car["interior"]  # type: ignore[assignment]
    colours: dict[str, str] = q["colours"]  # type: ignore[assignment]
    mats = {"mat.stainless": make_material("mat.stainless")}
    for name, hex_colour in colours.items():
        mat = bpy.data.materials.new(f"interior.{name}")
        bsdf = compat.principled_bsdf(mat)
        bsdf.inputs["Base Color"].default_value = (*hex_to_linear(hex_colour), 1.0)
        bsdf.inputs["Roughness"].default_value = 0.5
        if name == "light":
            compat.set_emission(mat, hex_to_linear(hex_colour), num(q, "light_emission"))
        if name == "screen_glass":
            bsdf.inputs["Alpha"].default_value = num(q, "screen_glass_alpha")
            bsdf.inputs["Roughness"].default_value = 0.05
            compat.set_alpha_blend(mat)
        if name == "display":
            compat.screen_texture(mat, f"interior.{name}", tuple(int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)))  # type: ignore[arg-type]
        mats[f"interior.{name}"] = mat
    return mats  # type: ignore[return-value]


def spans_between(doors: Doors, s0: float, s1: float, gap: float) -> list[tuple[float, float]]:
    """Free spans along one side between the car ends (s0, s1) and the door edges widened by `gap`."""
    cuts = [(c - doors.width / 2 - gap, c + doors.width / 2 + gap) for c in doors.centres]
    edges = [s0, *(v for cut in cuts for v in cut), s1]
    return [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b > a]


def interior_shell(car: Params, doors: Doors, hw: float, ends: tuple[float, float], palette: Palette) -> MeshData:
    """Floor, side lining (window band, door holes with reveals), cove, ceiling and the two end walls."""
    q: Params = car["interior"]  # type: ignore[assignment]
    s0, s1 = ends
    t, wi = num(q, "lining_thickness"), hw - num(car, "vestibule_inset")
    yf, door_top = num(car, "floor_height"), num(car, "floor_height") + num(car, "door_height")
    cove, ceil, cw = num(q, "cove_bottom_y"), num(q, "ceiling_y"), num(q, "ceiling_half_width")
    rows = [(yf, num(car, "window_bottom"), "interior.lining"), (num(car, "window_bottom"), num(car, "window_top"), "interior.window"), (num(car, "window_top"), cove, "interior.lining")]
    leaf_back = hw - num(car, "door_leaf_inset") - num(car, "door_leaf_depth")
    rv = num(q, "reveal")
    out = MeshData()
    out.extend(box(s0, s1, yf - num(q, "floor_thickness"), yf, -leaf_back, leaf_back), palette.slot("interior.floor"))
    for sign in (1, -1):
        z0, z1 = sorted((sign * (wi - t), sign * wi))
        for a, b in spans_between(doors, s0, s1, 0.0):
            for y0, y1, token in rows:
                out.extend(box(a, b, y0, y1, z0, z1), palette.slot(token))
        for c in doors.centres:
            a, b = c - doors.width / 2, c + doors.width / 2
            out.extend(box(a, b, door_top, cove, z0, z1), palette.slot("interior.lining"))
            r0, r1 = sorted((sign * (wi - t), sign * leaf_back))
            for x0, x1 in ((a - rv, a), (b, b + rv)):
                out.extend(box(x0, x1, yf, door_top + rv, r0, r1), palette.slot("mat.stainless"))
            out.extend(box(a, b, door_top, door_top + rv, r0, r1), palette.slot("mat.stainless"))
        out.extend(prism_x(s0, s1, [(sign * wi, cove), (sign * cw, ceil), (sign * cw, ceil + t), (sign * wi, cove + t)]), palette.slot("interior.lining"))
    out.extend(box(s0, s1, ceil, ceil + t, -cw, cw), palette.slot("interior.lining"))
    end = [(-wi, yf), (wi, yf), (wi, cove), (cw, ceil), (-cw, ceil), (-wi, cove)]
    gw, gh = num(car, "gangway_width") / 2, num(car, "gangway_height")
    for x0, x1, panel in ((s0, s0 + t, s0 + t), (s1 - t, s1, s1 - t)):
        out.extend(prism_x(x0, x1, end), palette.slot("interior.lining"))
        out.extend(box(*sorted((panel, panel + (t if panel == x1 else -t))), yf, yf + gh, -gw, gw), palette.slot("interior.window"))
    return out


def interior_fittings(car: Params, doors: Doors, hw: float, ends: tuple[float, float], palette: Palette) -> MeshData:
    """Benches between the doors, stanchion poles by every door, overhead grab rails with hanging handles over
    the benches, ceiling light strips and the display housings above the doors."""
    q: Params = car["interior"]  # type: ignore[assignment]
    s0, s1 = ends
    t, wi = num(q, "lining_thickness"), hw - num(car, "vestibule_inset")
    face = wi - t
    yf, door_top, ceil = num(car, "floor_height"), num(car, "floor_height") + num(car, "door_height"), num(q, "ceiling_y")
    n = int(q["pole_segments"])  # type: ignore[arg-type]
    seat_y = yf + num(q, "seat_height")
    rail_y, rail_z = yf + num(q, "rail_height"), face - num(q, "rail_from_wall")
    pitch, ring_r, ht = num(q, "handle_pitch"), num(q, "handle_ring_radius"), num(q, "handle_thickness")
    out = MeshData()
    benches = [(a, b) for a, b in spans_between(doors, s0 + t, s1 - t, num(q, "seat_door_gap")) if b - a >= num(q, "bench_min")]
    for sign in (1, -1):
        for a, b in benches:
            for x, outward in ((a, -1), (b, 1)):
                if x not in (s0 + t, s1 - t):
                    out.extend(end_screen(q, x, outward, sign, face, yf, palette), None)
            out.extend(box(a, b, seat_y - num(q, "seat_thickness"), seat_y, *sorted((sign * face, sign * (face - num(q, "seat_depth"))))), palette.slot("interior.seat"))
            out.extend(box(a, b, seat_y, yf + num(q, "back_height"), *sorted((sign * face, sign * (face - num(q, "back_thickness"))))), palette.slot("interior.seat"))
            k = int((b - a) // pitch)
            for i in range(k):
                hx = a + (b - a - (k - 1) * pitch) / 2 + i * pitch
                strap_bottom = rail_y - num(q, "handle_strap")
                out.extend(box(hx - ht, hx + ht, strap_bottom, rail_y, sign * rail_z - ht / 2, sign * rail_z + ht / 2), palette.slot("mat.stainless"))
                out.extend(ring_z(hx, strap_bottom - ring_r, sign * rail_z, ring_r, ring_r - 2 * ht, ht, n), palette.slot("mat.stainless"))
        out.extend(prism_x(s0 + t, s1 - t, circle(rail_y, sign * rail_z, num(q, "rail_radius"), n)), palette.slot("mat.stainless"))
        pz = sign * (face - num(q, "pole_from_wall"))
        for c in doors.centres:
            for px in (c - doors.width / 2 - num(q, "pole_from_door"), c + doors.width / 2 + num(q, "pole_from_door")):
                out.extend(pole_y(px, pz, num(q, "pole_radius"), yf, ceil, n), palette.slot("mat.stainless"))
            hw2 = num(q, "display_width") / 2 + num(q, "display_border")
            y0 = door_top + num(q, "display_gap")
            out.extend(box(c - hw2, c + hw2, y0, y0 + num(q, "display_height") + 2 * num(q, "display_border"), *sorted((sign * face, sign * (face - num(q, "display_depth"))))), palette.slot("interior.window"))
        lz, lw = sign * num(q, "light_offset"), num(q, "light_width") / 2
        out.extend(box(s0 + t, s1 - t, ceil - num(q, "light_depth"), ceil, lz - lw, lz + lw), palette.slot("interior.light"))
    return out


def end_screen(q: Params, x: float, outward: int, sign: int, face: float, yf: float, palette: Palette) -> MeshData:
    """Draft screen at the bench end `x` on the door side (`outward` -1 / +1 along X) of side `sign`: a stainless
    frame (wall post, front post, top and bottom rails) round a glass panel, `screen_width` out from the lining."""
    d, f, g = num(q, "screen_depth"), num(q, "screen_frame"), num(q, "screen_glass")
    x0, x1 = sorted((x, x + outward * d))
    xm = (x0 + x1) / 2
    y0, y1 = yf + num(q, "screen_bottom"), yf + num(q, "screen_top")
    z_wall, z_front = sign * face, sign * (face - num(q, "screen_width"))
    zf = sign * f

    def zs(a: float, b: float) -> tuple[float, float]:
        return tuple(sorted((a, b)))  # type: ignore[return-value]

    steel = palette.slot("mat.stainless")
    out = MeshData()
    for part in (box(x0, x1, y0, y1, *zs(z_wall, z_wall - zf)), box(x0, x1, y0, y1, *zs(z_front, z_front + zf)), box(x0, x1, y1 - f, y1, *zs(z_wall - zf, z_front + zf)), box(x0, x1, y0, y0 + f, *zs(z_wall - zf, z_front + zf))):
        out.extend(part, steel)
    out.extend(box(xm - g / 2, xm + g / 2, y0 + f, y1 - f, *zs(z_wall - zf, z_front + zf)), palette.slot("interior.screen_glass"))
    return out


def display_quads(car: Params, doors: Doors, hw: float, sign: int) -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]], list[tuple[float, float]]]:
    """One screen quad per door on side `sign` (+1 right / +Z), facing the car centreline, corners BL, BR, TR, TL as
    seen from inside, with UV 0..1 (Blender v up; glTF texcoord (0, 0) = top-left as seen)."""
    q: Params = car["interior"]  # type: ignore[assignment]
    w, h = num(q, "display_width"), num(q, "display_height")
    z = sign * (hw - num(car, "vestibule_inset") - num(q, "lining_thickness") - num(q, "display_depth") - 0.002)
    y0 = num(car, "floor_height") + num(car, "door_height") + num(q, "display_gap") + num(q, "display_border")
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, ...]] = []
    uvs: list[tuple[float, float]] = []
    for c in doors.centres:
        base = len(verts)
        left, right = c + sign * w / 2, c - sign * w / 2
        verts += [(left, y0, z), (right, y0, z), (right, y0 + h, z), (left, y0 + h, z)]
        faces.append((base, base + 1, base + 2, base + 3))
        uvs += [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    return verts, faces, uvs


def interior(part_id: str, car: Params, doors: Doors, hw: float, ends: tuple[float, float], body_mats: dict[str, bpy.types.Material], root: bpy.types.Object) -> None:
    """`<part>-interior` (extras: when the viewer shows it) with `<part>-interior-saloon` (lining, seats, poles,
    rails, handles, lights, display housings) and `<part>-interior-display-<right|left>` (the door indicator screens,
    material interior.display, UV 0..1 per screen; README "Ratangga cars")."""
    q: Params = car["interior"]  # type: ignore[assignment]
    mats = {**body_mats, **interior_materials(car)}
    node = link(bpy.data.objects.new(f"{part_id}-interior", None), root)
    node["showWhen"] = "doorsOpen or cameraNear"
    node["hideWhileShown"] = f"{part_id}-vestibules"
    palette = Palette()
    data = interior_shell(car, doors, hw, ends, palette)
    data.extend(interior_fittings(car, doors, hw, ends, palette), None)
    add_mesh_object(f"{part_id}-interior-saloon", data, palette.tokens, mats, node)
    for side, sign in (("right", 1), ("left", -1)):
        verts, faces, uvs = display_quads(car, doors, hw, sign)
        name = f"{part_id}-interior-display-{side}"
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([to_blender(v) for v in verts], [], faces)
        mesh.materials.append(mats["interior.display"])
        layer = mesh.uv_layers.new(name="UVMap")
        for poly in mesh.polygons:
            for k, li in enumerate(poly.loop_indices):
                layer.data[li].uv = uvs[poly.index * 4 + k]
        mesh.update()
        obj = link(bpy.data.objects.new(name, mesh), node)
        obj["materialToken"] = "interior.display"
        obj["display"] = "door-indicator"
        obj["side"] = side
        obj["doors"] = len(doors.centres)
        obj["aspect"] = num(q, "display_width") / num(q, "display_height")
