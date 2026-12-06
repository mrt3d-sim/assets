"""Ratangga (MRTJ 1000 series) cars: one shared cross-section and one livery for both cars.

Used by props.py. Car frame (README "Prop placement convention"): length along X, base y = 0 (rail top), centred
on Z, front +Z = right-hand side in the direction of travel; the head car's cab nose points to +X. Every
dimension comes from params/props.yaml `ratangga` (shared) and `props.<id>`; the car length, height and width
from config/budget.yaml. Door pitch = car length / doors_per_side (scripts/lib/scripted.ts asserts it equals
params/shell.yaml psd.door_pitch, so a stopped train lines up with the platform screen doors).

The body is one extrusion of the cross-section ring along X; its side faces are split on a grid of door,
window and stripe lines and each cell takes its livery material, so windows, window band and stripe sit flush
in the 3.0 m width. Each doorway is a hole in the side wall (the outer door seams stay on the wall as a dark
frame) closed by two leaves, pocket doors just inside the wall, in front of a dark vestibule box (part of the
shell mesh). Each leaf is its own node `<car>-door-<side>-<n><a|b>` under `<car>-doors-<side>` (side right =
+Z, left = -Z; n = 1..doors_per_side from -X; a = the -X leaf, b = the +X leaf) with extras slideAxis "x" /
slideDistance (open = translate by it, into the wall pocket), the psd-panel leaf convention. A leaf is one
primitive: material `livery.door-leaf` (the door finish) with the livery as vertex colours (COLOR_0), so a car
costs one draw call per leaf.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass

import bpy

import compat
from common import MeshData, add_mesh_object, box, hex_to_linear, link, make_material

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
    """Leaf cross-section: the outer face split on the side-wall rows between floor and door top, flat back."""
    rows = [y for y in wall_rows(car, []) if door_row(car, y)]
    return [*((z_out, y) for y in rows), (z_in, rows[-1]), (z_in, rows[0])]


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
        ring = [(sign * z, y) for z, y in leaf_ring(car, z_out, z_in)]
        outer = len(ring) - 3

        def cell(x: float, k: int) -> str:
            if 0 <= k < outer:
                return side_material(car, doors, [], x, (ring[k][1] + ring[k + 1][1]) / 2)
            return "livery.door"

        for n, c in enumerate(doors.centres, start=1):
            for leaf, direction in (("a", -1), ("b", 1)):
                name = f"{part_id}-door-{side}-{n}{leaf}"
                node = link(bpy.data.objects.new(name, None), group)
                node["slideAxis"] = "x"
                node["slideDistance"] = direction * lw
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
    shell.extend(vestibules(car, doors, hw, (s0, s1)), palette.slot("livery.window_band"))
    add(f"{part_id}-shell", shell, palette, mats, root, angle)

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
