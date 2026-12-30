"""Ratangga (MRTJ 1000 series) cars: one shared cross-section and one livery for both cars.

Used by props.py. Car frame (README "Prop placement convention"): length along X, base y = 0 (rail top), centred
on Z, front +Z = right-hand side in the direction of travel; the head car's cab nose (ratangga_nose.py) points to +X. Every
dimension comes from params/props.yaml `ratangga` (shared) and `props.<id>`; the car length, height and width
from config/budget.yaml. Door pitch = car length / doors_per_side (scripts/lib/scripted.ts asserts it equals
params/shell.yaml psd.door_pitch, so a stopped train lines up with the platform screen doors).

Each side wall is one flat drawing (detail.Drawing) in the 3.0 m width: doorways, windows set into it behind a rubber seal,
the window band and the stripe between the doors, the lines between the panels. Its light is that of a wall that is a little
curved. Each doorway is a hole closed by two leaves, pocket doors just inside the wall, in front of a dark vestibule box (node
`<car>-vestibules`, hidden by the viewer while the interior shows). `<car>-interior` (decision 135) holds the car
interior; see interior(). Each leaf is its own node `<car>-door-<side>-<n><a|b>` under `<car>-doors-<side>` (side right =
+Z, left = -Z; n = 1..doors_per_side from -X; a = the -X leaf, b = the +X leaf) with extras slideAxis "x" /
slideDistance (open = translate by it, into the wall pocket, the psd-panel leaf convention) and side; the group
carries side and sideNormal. Right / left = as seen facing +X (the head car's cab direction) with +Y up. A leaf is one
primitive: material `livery.door-leaf` (the door finish) with the livery as vertex colours (COLOR_0), so a car
costs one draw call per leaf.

`level` is the LOD: 0 has everything, 1 the same outlines without the small parts, 2 only what makes the outline.
"""

import math
from dataclasses import dataclass

import bpy

import compat
import detail
from common import MeshData, add_mesh_object, box, hex_to_linear, link, make_material, to_blender
from detail import V2, V3, Corner, Drawing, Edge, Solid, Surface, add_solid, corners, lathe, pane, places, prism, rect, rim, rounded, rounded_box, unit

LEAF_MATERIAL = "livery.door-leaf"
DARK = "livery.window_band"  # rubber, the bottom of a gap, the window band
UNDER = "livery.skirt"  # what hangs under the floor, the roof
# How light the parts under the floor are against the tyres: in one grey they looked like one casting.
BELOW = {"tyre": (1.0, 1.0, 1.0), "wheel": (0.5, 0.48, 0.46), "frame": (0.3, 0.3, 0.32), "axle box": (0.55, 0.53, 0.5), "spring": (0.12, 0.12, 0.12), "box": (0.42, 0.43, 0.46), "lid": (0.1, 0.1, 0.11), "tank": (0.72, 0.72, 0.72)}
# The two slopes of a fold of the bellows, as with light from one end of the car.
FOLDS = {"to the light": (1.0, 1.0, 1.0), "away": (0.28, 0.28, 0.29)}
# How far the end wall of the body stands clear of that of the saloon. The length that 8 mm gives the shell lays the grid of its finished mesh
# (config/optimize.yaml positionBits) within 0.4 mm of the sides; with 5 mm the head came out 1.2 mm too narrow (`make budget`).
END_CLEAR = 0.008

Params = dict[str, object]


def num(p: Params, key: str) -> float:
    return float(p[key])  # type: ignore[arg-type]


def group(p: Params, key: str) -> Params:
    return p[key]  # type: ignore[return-value]


class Palette:
    """Material slots of one mesh: token -> slot index, in first-use order."""

    def __init__(self) -> None:
        self.tokens: list[str] = []

    def slot(self, token: str) -> int:
        if token not in self.tokens:
            self.tokens.append(token)
        return self.tokens.index(token)


def livery_materials(car: Params) -> dict[str, bpy.types.Material]:
    """One material per livery colour (`livery.<name>`), plus the DESIGN token for the body."""
    livery: dict[str, str] = car["livery"]  # type: ignore[assignment]
    finish: dict[str, list[float]] = car["finish"]  # type: ignore[assignment]
    mats = {car["material_body"]: make_material(str(car["material_body"]))}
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


# ---------- cross-section ----------


def half_width(car: Params, hw: float, y: float) -> float:
    """Of the cross-section at height y: a flat wall up to the eave, then the roof, upright at the eave and lying flat at the crown."""
    eave = num(car, "eave_height")
    over = min(1.0, max(0.0, (y - eave) / (num(car, "roof_crown") - eave)))
    return hw * (1 - over**2) ** (1 / 3)


ROOF_STEPS = (8, 5, 4)


def roof_ring(car: Params, hw: float, n: int) -> list[Edge]:
    """The right half of the roof from the eave to the crown, (z, y) with its normals; the steps are short at the eave, where it bends most."""
    eave, rise = num(car, "eave_height"), num(car, "roof_crown") - num(car, "eave_height")
    ys = [eave + rise * math.sin((k / n) ** 1.35 * math.pi / 2) for k in range(n + 1)]
    out: list[Edge] = []
    for y in ys:
        z = half_width(car, hw, y)
        a, b = unit((3 * z**2 / hw**3, 2 * (y - eave) / rise**2))
        out.append(((z, y), unit((a, b + lean(car, y) * a))))  # type: ignore[arg-type]
    return out


def lean(car: Params, y: float) -> float:
    """How far the light of the flat side wall leans up at height y, as on a wall that bulges a little; nothing on the roof and the apron."""
    low, high = car["wall_light"]  # type: ignore[misc]
    bottom, eave = num(car, "body_bottom"), num(car, "eave_height")
    fade = max(0.0, 1 - max(y - eave, bottom - y, 0.0) / 0.15)
    return float(fade * (low + (high - low) * min(1.0, max(0.0, (y - bottom) / (eave - bottom)))))


def wall(car: Params, z: float, sign: int) -> Surface:
    """The upright plane |z| on one side, coordinates x and y."""
    return lambda x, y: ((x, y, sign * z), unit((0.0, lean(car, y), sign)))  # type: ignore[return-value]


# ---------- doors ----------


@dataclass
class Doors:
    centres: list[float]
    width: float
    seam: float

    @property
    def leaf(self) -> float:
        """Leaf width: door centre to the outer seam."""
        return self.width / 2 - self.seam


def car_doors(car: Params, length: float) -> Doors:
    n = int(car["doors_per_side"])  # type: ignore[arg-type]
    pitch = length / n
    return Doors([round(-length / 2 + pitch * (i + 0.5), 6) for i in range(n)], num(car, "door_width"), num(car, "door_seam"))


def vestibules(car: Params, doors: Doors, hw: float, body: tuple[float, float]) -> MeshData:
    """One dark box per door across the car behind the leaves, wide enough to back both open leaves (clamped to
    the body, so the head car's stays clear of the nose)."""
    back, lw = hw - num(car, "vestibule_inset"), doors.leaf
    y0 = num(car, "floor_height")
    out = MeshData()
    for c in doors.centres:
        out.extend(box(max(body[0], c - 2 * lw), min(body[1], c + 2 * lw), y0, y0 + num(car, "door_height"), -back, back))
    return out


def door_leaf(car: Params, width: float, z_out: float, z_in: float, direction: int, level: int) -> Solid:
    """One leaf on the right side, its closing edge on x = 0 and the rest of it in `direction`: steel, a window with round corners behind
    a rubber seal, a rubber lip on the closing edge."""
    q = group(car, "leaf")
    y0, y1 = num(car, "floor_height"), num(car, "floor_height") + num(car, "door_height")
    lo, hi = num(car, "window_bottom") + num(car, "window_inset"), num(car, "window_top") - num(car, "window_inset") + num(q, "window_over")
    a, b = num(q, "lip") + num(q, "stile_closing"), width - num(q, "stile")
    span = lambda u0, u1: (u0, u1) if direction > 0 else (-u1, -u0)  # noqa: E731
    out = Solid()
    front, back = wall(car, z_out, 1), wall(car, z_in, 1)
    face = Drawing(rect(*span(0.0, width), y0, y1), "door")
    if level < 2:
        face.paint(rect(*span(0.0, num(q, "lip")), y0, y1), "window_band")
    window = places(rounded(rect(*span(a, b), lo, hi), num(q, "corner"), (2, 1, 1)[level]))
    if level < 2:
        face.hole(window)
        pane(front, window, num(car, "seal_width"), num(q, "set_in"), "window_band", "glass", out, turned=False)
    else:
        face.paint(window, "glass")
    face.lay(front, out)
    rear = Drawing(rect(*span(0.0, width), y0, y1), "door")
    rear.paint(rect(*span(a, b), lo, hi), "glass")
    inner = Solid()
    rear.lay(back, inner)
    for corners, tag in inner.faces:
        out.face([(p, (0.0, 0.0, -1.0)) for p, _ in corners], tag)
    # Of its edges only the closing one is ever seen; the others stay in the wall.
    out.face([((0.0, y, z), (-direction, 0.0, 0.0)) for y, z in ((y0, z_in), (y0, z_out), (y1, z_out), (y1, z_in))], "window_band")
    return out


def door_leaves(part_id: str, car: Params, doors: Doors, hw: float, mats: dict[str, bpy.types.Material], root: bpy.types.Object, level: int) -> None:
    """Two pocket leaves per door on each side, each one primitive coloured by the side livery."""
    livery: dict[str, str] = car["livery"]  # type: ignore[assignment]
    colours = {name: hex_to_linear(colour) for name, colour in livery.items()}
    z_out = hw - num(car, "door_leaf_inset")
    leaves = {d: door_leaf(car, doors.leaf, z_out, z_out - num(car, "door_leaf_depth"), d, level) for d in (-1, 1)}
    for side, sign in (("right", 1), ("left", -1)):
        node = link(bpy.data.objects.new(f"{part_id}-doors-{side}", None), root)
        node["side"] = side
        node["sideNormal"] = [0, 0, sign]
        for n, c in enumerate(doors.centres, start=1):
            for leaf, direction in (("a", -1), ("b", 1)):
                name = f"{part_id}-door-{side}-{n}{leaf}"
                holder = link(bpy.data.objects.new(name, None), node)
                holder["slideAxis"] = "x"
                holder["slideDistance"] = direction * doors.leaf
                holder["side"] = side
                solid = Solid()
                solid.extend(leaves[direction], (c, 0.0, 0.0), lambda v: (v[0], v[1], sign * v[2]))
                add_solid(f"{name}-panel", solid, {LEAF_MATERIAL: mats[LEAF_MATERIAL]}, holder, colours)


# ---------- body ----------


def windows(car: Params, doors: Doors, x0: float, x1: float) -> list[tuple[float, float]]:
    """Panes on each pier between the doors and the car ends, clear of them by window_margin; a long one is two with a post between."""
    edges = [x0, *(v for c in doors.centres for v in (c - doors.width / 2, c + doors.width / 2)), x1]
    m, post = num(car, "window_margin"), num(car, "window_post")
    out = []
    for a, b in zip(edges[::2], edges[1::2]):
        a, b = max(a, x0) + m, min(b, x1) - m
        if b - a > num(car, "window_longest"):
            out.extend(((a, (a + b - post) / 2), ((a + b + post) / 2, b)))
        elif b > a:
            out.append((a, b))
    return out


def side_wall(car: Params, doors: Doors, hw: float, ends: tuple[float, float], joint: bool, panes: list[tuple[float, float]], sign: int, out: Solid, level: int) -> None:
    surface = wall(car, hw, sign)
    s0, s1 = ends
    k = (3, 1, 1)[level]
    r = num(car, "edge_radius")
    bottom, eave, floor, top = num(car, "body_bottom") + r, num(car, "eave_height"), num(car, "floor_height"), num(car, "floor_height") + num(car, "door_height")
    # The lower edge is round. Before the nose, whose skin ends in a sharp one, that fades out, or the outline has a step at the joint.
    edge = [(s0, r), (s1 - 0.4, r), (s1, 0.0)] if joint else [(s0, r), (s1, r)]
    drawing = Drawing([*((x, bottom) for x, _ in edge), (s1, eave), (s0, eave)], str(car["material_body"]))
    lip, frame = num(car, "door_seal"), num(car, "door_frame")
    half = doors.leaf + lip
    piers = [s0, *(v for c in doors.centres for v in (c - half - frame, c + half + frame)), s1]
    for a, b in zip(piers[::2], piers[1::2]):
        drawing.paint(rect(a, b, num(car, "stripe_bottom"), num(car, "stripe_top")), "livery.stripe")
        drawing.paint(rect(a, b, num(car, "window_bottom"), num(car, "window_top")), DARK)
    drawing.paint(rect(s0, s1, eave - num(car, "gutter"), eave), DARK)

    z_in = hw - num(car, "door_leaf_inset") + 0.001  # the leaf slides behind the seal
    lap = lip + 0.006  # and the seal lies over its edge, or one looks past it into the wall
    for c in doors.centres:
        hole = places(rounded([(c - half, floor), (c + half, floor), (c + half, top + lip), (c - half, top + lip)], [0.0, 0.0, num(car, "door_corner"), num(car, "door_corner")], k))
        drawing.hole(hole)
        # Rubber round the opening, with the light of the wall: turned into the gap it was a row of white dashes. A matt sill under the leaves: bright steel
        # mirrored the ceiling there as a white line.
        mouth = [(min(max(x, c - half + lap), c + half - lap), y - lap * (y > floor + 1e-6)) for x, y in hole]
        mouth = [(x + (0.0 if abs(x - c) > half - lap - 1e-6 else math.copysign(lip * 0.3, c - x)), y) for x, y in mouth]
        start = hole.index(max((q for q in hole if q[1] == floor), key=lambda q: q[0]))
        order = [(start + i) % len(hole) for i in range(len(hole))]
        rows: tuple[list[Corner], list[Corner]] = ([], [])
        for i in order:
            place, normal = surface(*hole[i])
            rows[0].append((place, normal))
            rows[1].append(((*mouth[i], sign * z_in), normal))
        out.strip(*rows, UNDER)
        back = z_in - 0.001 - num(car, "door_leaf_depth")
        out.face([((x, floor - 0.002, sign * z), (0.0, 1.0, 0.0)) for x, z in ((c - half, back), (c + half, back), (c + half, hw), (c - half, hw))], UNDER)

    inset = num(car, "window_inset")
    for a, b in panes:
        outline = places(rounded(rect(a, b, num(car, "window_bottom") + inset, num(car, "window_top") - inset), num(car, "window_corner"), k))
        if level < 2:
            drawing.hole(outline)
            # Matt rubber: the glossy black round it showed as a row of light dots along the glass.
            pane(surface, outline, num(car, "seal_width"), num(car, "set_in"), UNDER, "livery.glass", out)
        else:
            drawing.paint(outline, "livery.glass")

    border = num(group(car, "side_sign"), "frame")
    drawing.hole(sign_outline(car, border))
    rim(surface, sign_outline(car, border), border, num(car, "set_in"), DARK, out)
    if level == 0:
        width, low = num(car, "seam_width"), num(car, "sill_seam")
        drawing.seam([(s0, low), (s1, low)], width, DARK)
        for a, b in zip(piers[::2], piers[1::2]):
            x = (a + b) / 2
            drawing.seam([(x, low + width / 2), (x, num(car, "stripe_bottom"))], width, DARK)
            drawing.seam([(x, num(car, "window_top")), (x, eave - num(car, "gutter"))], width, DARK)
        for x, y, w, h in car["side_plates"]:  # type: ignore[union-attr]
            if s0 < x - w and x + w < s1:  # steel like the wall, with its lock: as dark plates they looked like holes
                outline = rect(x - w / 2, x + w / 2, y - h / 2, y + h / 2)
                drawing.seam([*outline, outline[0]], width, DARK)
                drawing.paint(rect(x - 0.012, x + 0.012, y - h * 0.3, y - h * 0.3 + 0.024), DARK)
    drawing.lay(surface, out)
    y0 = bottom - r
    # Dark like what hangs below it: steel turning downwards was a row of light dots from some metres off.
    out.strip([surface(x, bottom) for x, _ in edge], [((x, y0, sign * (hw - by)), (0.0, -1.0, 0.0) if by else surface(x, y0)[1]) for x, by in edge], UNDER)
    out.face([((x, y0, sign * z), (0.0, -1.0, 0.0)) for x, z in ((s1, 0.0), (s0, 0.0), *((x, hw - by) for x, by in edge))], UNDER)


def sign_outline(car: Params, frame: float = 0.0) -> list[V2]:
    """The display on a side wall, with its frame."""
    q = group(car, "side_sign")
    x, y, w, h = num(q, "at"), num(q, "middle"), num(q, "width") / 2 + frame, num(q, "height") / 2 + frame
    return rect(x - w, x + w, y - h, y + h)


def side_signs(part_id: str, car: Params, hw: float, mats: dict[str, bpy.types.Material], root: bpy.types.Object) -> None:
    """One mesh with the display of each side, upright for one who stands beside the car."""
    a, b, c, d = sign_outline(car)
    z = hw - num(car, "set_in")
    quads = [(x, y, sign * z) for sign, ring in ((1, (a, b, c, d)), (-1, (b, a, d, c))) for x, y in ring]
    node = screen_mesh(f"{part_id}-sign", (quads, [(0, 1, 2, 3), (4, 5, 6, 7)], [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)] * 2), mats["interior.display"], root)
    node["display"] = "destination"
    node["aspect"] = num(group(car, "side_sign"), "width") / num(group(car, "side_sign"), "height")


def body_end(car: Params, hw: float, x: float, outward: int, out: Solid, gap: Solid, level: int) -> None:
    """The end wall of a car with its round edge: steel along the sides, with the light of the wall, for its own mirrored the lamps as a white line. The face itself
    goes into `gap`: between two cars there is no light."""
    r, bottom = num(car, "edge_radius") + END_CLEAR, num(car, "body_bottom")
    half = [((hw, bottom + r), (1.0, 0.0)), *roof_ring(car, hw, ROOF_STEPS[level])]
    ring = [*half, *(((-z, y), (-a, b)) for (z, y), (a, b) in reversed(half[:-1]))]
    low = [((-hw + r, bottom), (0.0, -1.0)), ((hw - r, bottom), (0.0, -1.0))]
    ring += low
    start, end = sorted((x, x - outward * r))
    tags = [str(car["material_body"]) if min(abs(a[0][0]), abs(b[0][0])) > hw - 1e-6 else UNDER for a, b in zip(ring, [*ring[1:], ring[0]])]
    for corners, tag in prism(ring, "zyx", start, end, UNDER, r, (outward < 0, outward > 0), tags).faces:
        if all(abs(n[0]) == 1 for _, n in corners):
            gap.face(corners, "away")
        else:
            out.face(corners if tag == UNDER else [(p, wall(car, hw, 1 if p[2] > 0 else -1)(p[0], p[1])[1]) for p, _ in corners], tag)


def roof(car: Params, hw: float, ends: tuple[float, float], out: Solid, level: int) -> None:
    ring = roof_ring(car, hw, ROOF_STEPS[level])
    ring = [*ring, *(((-z, y), (-a, b)) for (z, y), (a, b) in reversed(ring[:-1]))]
    out.strip(*([((x, y, z), (0.0, b, a)) for (z, y), (a, b) in ring] for x in ends), UNDER)
    q = group(car, "roof_units")
    for x in q["at"]:  # type: ignore[union-attr]
        roof_unit(q, float(x), out, level)
    if level == 0:
        for z in (1, -1):
            w, h = q["duct"]  # type: ignore[misc]
            zc = z * num(q, "duct_from_middle")
            y = roof_height(car, hw, abs(zc))
            out.extend(rounded_box(ends[0] + 0.5, ends[1] - 0.5, y - 0.02, y + h, zc - w / 2, zc + w / 2, 0.0, UNDER, "y0"))


def roof_height(car: Params, hw: float, z: float) -> float:
    eave = num(car, "eave_height")
    return eave + (num(car, "roof_crown") - eave) * math.sqrt(1 - (z / hw) ** 3)


def roof_unit(q: Params, x: float, out: Solid, level: int) -> None:
    """Air conditioner on the roof, as dark as that: sloping ends, louvres on its sides, two fans under grilles."""
    length, width, y0, y1 = num(q, "length"), num(q, "width"), num(q, "bottom"), num(q, "top")
    slope, tilt, r = num(q, "end_slope"), num(q, "side_slope"), num(q, "corner")
    n = (2, 1, 1)[level]
    edge = 0.03

    def ring(by_x: float, by_z: float, y: float, up: tuple[float, float]) -> list[Corner]:
        """The plan at a height, drawn in by these; `up` is how far the light leans up on the ends and on the sides."""
        plan = rounded(rect(-length / 2 + by_x, length / 2 - by_x, -width / 2 + by_z, width / 2 - by_z), r, n)
        return [((x + a, y, b), unit((nx, up[0] * nx**2 + up[1] * nz**2, nz))) for (a, b), (nx, nz) in plan]  # type: ignore[misc]

    rows = [ring(0.0, 0.0, y0, (slope / (y1 - y0), tilt / (y1 - y0))), ring(slope, tilt, y1 - edge * 0.5, (slope / (y1 - y0), tilt / (y1 - y0)))]
    lid = [(p, (0.0, 1.0, 0.0)) for p, _ in ring(slope + edge * 1.5, tilt + edge, y1, (0.0, 0.0))]
    out.strip(*rows, UNDER, closed=True)
    out.strip(rows[1], lid, UNDER, closed=True)
    top = Drawing([(p[0], -p[2]) for p, _ in reversed(lid)], UNDER)
    plate: Surface = lambda a, b: ((a, y1, -b), (0.0, 1.0, 0.0))  # noqa: E731
    fr = num(q, "fan_radius")
    for fx in (x + length * 0.17, x - length * 0.17):
        well, deep = places(detail.circle(fx, 0.0, fr, 16)), 0.0 if level else 0.03
        top.hole(well)
        if deep:
            well = rim(plate, well, 0.03, deep, UNDER, out)
        # Its bottom has the light of a wall: glossy black there mirrors a lamp as a white disc.
        out.face([((a, y1 - deep, -b), unit((0.95, 0.3, 0.0))) for a, b in well], UNDER)  # type: ignore[misc]
        if level:
            continue
        out.extend(lathe([((fr * 0.3, -0.012), (0.7, 0.7)), ((0.0, 0.0), (0.0, 1.0))], (fx, y1, 0.0), "y", 8, UNDER))
        for k in range(6):  # blades: each leans the way it turns, so no two of them are equally light
            a = k * math.pi / 3
            lean_ = unit((-0.5 * math.sin(a + 0.35), 1.0, 0.5 * math.cos(a + 0.35)))
            out.face([((fx + r * math.cos(a + w), y1 - 0.022, r * math.sin(a + w)), lean_) for r, w in ((fr * 0.28, 0.0), (fr * 0.88, 0.0), (fr * 0.88, 0.6), (fr * 0.28, 0.7))], UNDER)  # type: ignore[misc]
        for a in (0.0, math.pi / 2):  # bars of the grille
            dx, dz = math.cos(a), math.sin(a)
            out.face([((fx + u * dx - v * dz, y1 - 0.008, u * dz + v * dx), (0.0, 1.0, 0.0)) for u, v in ((-fr, -0.012), (fr, -0.012), (fr, 0.012), (-fr, 0.012))], UNDER)
    top.lay(plate, out)
    if level < 2:
        # Louvres lie on the sloping side, a little proud of it.
        for sign in (1, -1):
            for x0, x1 in ((-0.36, -0.06), (0.06, 0.36)):
                for i in range((3, 1)[level]):
                    h = (y1 - y0) * ((0.42, 0.56, 0.7)[i] if level == 0 else 0.56)
                    t = (0.05, 0.16)[level] * (y1 - y0)
                    z = lambda y: sign * (width / 2 - tilt * (y - y0) / (y1 - y0) + 0.002)  # noqa: E731,B023
                    normal = unit((0.0, tilt / (y1 - y0), sign))
                    out.face([((x + u * length, v, z(v)), normal) for u, v in ((x0, y0 + h - t), (x1, y0 + h - t), (x1, y0 + h + t), (x0, y0 + h + t))], DARK)  # type: ignore[misc]


# ---------- under the floor ----------


def underframe(car: Params, wall: tuple[float, float], below: Solid, level: int) -> None:
    """Two bogies with their wheels on the rails, the boxes and tanks between them, and from end to end of `wall` something dark behind all that."""
    q = group(car, "bogie")
    # Along the middle nobody looks through: between the boxes one saw the bright wall on the other side.
    for sign in (1, -1):
        below.face([((a, b, 0.01 * sign), (0.0, 0.0, float(sign))) for a, b in rect(*wall, num(car, "under_middle"), num(car, "body_bottom"))], "lid")
    half = num(q, "wheelbase") / 2
    for x in (-num(q, "from_middle"), num(q, "from_middle")):
        for sign in (1, -1):
            for axle in (-half, half):
                wheel(q, x + axle, sign, below, level)
            bogie_side(q, x, sign, below, level)
        if level < 2:
            for axle in (-half, half):
                below.extend(lathe([((0.08, -0.5), (1.0, 0.0)), ((0.08, 0.5), (1.0, 0.0))], (x + axle, num(q, "wheel_radius"), 0.0), "z", 4, "wheel"))
            below.extend(rounded_box(x - 0.35, x + 0.35, 0.36, 0.74, -0.8, 0.8, 0.0, "frame", "y1 z0 z1"))
    y1 = num(car, "body_bottom")
    for x0, x1, y0, z0, z1 in car["under_boxes"]:  # type: ignore[union-attr]
        below.extend(rounded_box(x0, x1, y0, y1, z0, z1, 0.0, "box", "y1 z0" if z0 > 0 else "y1 z1"))
        if level == 0:  # the gaps between its lids
            n, z = max(1, round((x1 - x0) / 0.7)), (z1 + 0.002) if z0 > 0 else (z0 - 0.002)
            for k in range(1, n):
                x = x0 + (x1 - x0) * k / n
                below.face([((a, b, z), (0.0, 0.0, math.copysign(1.0, z))) for a, b in rect(x - 0.008, x + 0.008, y0 + 0.02, y1)], "lid")
            if x1 - x0 > 2:  # the slots through which the largest ones breathe
                for k in range(6):
                    below.face([((a, b, z), (0.0, 0.0, math.copysign(1.0, z))) for a, b in rect(x0 + 0.1, x0 + 0.6, y0 + 0.08 + 0.05 * k, y0 + 0.1 + 0.05 * k)], "lid")
    if level < 2:
        for x0, x1, y, z, r in car["under_pipes"]:  # type: ignore[union-attr]
            below.extend(lathe([((r, x0), (1.0, 0.0)), ((r, x1), (1.0, 0.0))], (0.0, y, z), "x", 6 - 2 * level, "tank"))
        for x0, x1, y, z, r in car["under_tanks"]:  # type: ignore[union-attr]
            h = (x1 - x0) / 2
            below.extend(lathe([((0.0, -h), (0.0, -1.0)), ((r * 0.75, -h), (0.4, -0.92)), ((r, -h + 0.05), (1.0, 0.0)), ((r, h - 0.05), (1.0, 0.0)), ((r * 0.75, h), (0.4, 0.92)), ((0.0, h), (0.0, 1.0))], ((x0 + x1) / 2, y, z), "x", (8, 6)[level], "tank"))


def wheel(q: Params, x: float, sign: int, below: Solid, level: int) -> None:
    """Standing on the rail, its tyre lighter than its disc. All of it dark: bright steel shone like a lamp there, where no light comes in truth."""
    r, tyre = num(q, "wheel_radius"), num(q, "wheel_radius") - num(q, "tyre")
    centre = (x, r, sign * (num(q, "gauge") / 2 + num(q, "tread")))
    n = 16 if level else 24  # by four: a corner stands on the rail
    below.extend(lathe([((r, -sign * num(q, "tread")), (1.0, 0.0)), ((r, 0.0), (0.8, 0.6 * sign))], centre, "z", n, "tyre"))
    if level < 2:
        below.extend(lathe([((r, 0.0), (0.3, 0.95 * sign)), ((tyre, 0.0), (0.0, sign))], centre, "z", n, "tyre"))
    if level:
        below.extend(lathe([((tyre if level == 1 else r, 0.0), (0.0, sign)), ((0.0, 0.0), (0.0, sign))], centre, "z", n, "wheel"))
    else:  # its bowl begins behind the edge of the tyre, so half the corners will do
        below.extend(lathe([((tyre / math.cos(math.pi / 12), -0.002 * sign), (0.8, 0.6 * sign)), ((tyre * 0.8, -0.05 * sign), (0.0, sign)), ((0.0, -0.05 * sign), (0.0, sign))], centre, "z", 12, "wheel"))


def bogie_side(q: Params, x: float, sign: int, below: Solid, level: int) -> None:
    """Side frame outside the wheels: a beam that dips between the axles, axle boxes, the air spring over its middle, a damper."""
    half, r, face = num(q, "wheelbase") / 2, num(q, "wheel_radius"), num(q, "frame_out")
    z0, z1 = sorted((sign * num(q, "frame_in"), sign * face))
    beam = [(-half - 0.3, 0.47), (-half + 0.24, 0.47), (-half + 0.46, 0.34), (half - 0.46, 0.34), (half - 0.24, 0.47), (half + 0.3, 0.47), (half + 0.26, 0.64), (half - 0.12, 0.68), (half - 0.42, 0.59), (-half + 0.42, 0.59), (-half + 0.12, 0.68), (-half - 0.26, 0.64)]
    if level == 2:
        beam = beam[:1] + beam[5:7] + beam[-1:]
    below.extend(prism(corners([(x + a, b) for a, b in beam]), "xyz", z0, z1, "frame", caps=(sign < 0, sign > 0)))
    if level == 2:
        return
    for axle in (-half, half):
        below.extend(prism(rounded(rect(x + axle - 0.15, x + axle + 0.15, r - 0.15, r + 0.12), 0.035), "xyz", z0 - 0.03, z1 + 0.03, "axle box", caps=(sign < 0, sign > 0)))
        if level == 0:
            below.extend(lathe([((0.085, sign * 0.03), (0.7, 0.7 * sign)), ((0.0, sign * 0.055), (0.0, float(sign)))], (x + axle, r, sign * face), "z", 8, "tyre"))
    below.extend(lathe([((0.19, 0.0), (0.9, -0.44)), ((0.26, 0.1), (1.0, 0.0)), ((0.19, 0.2), (0.9, 0.44))] if level == 0 else [((0.23, 0.0), (1.0, 0.0)), ((0.23, 0.2), (1.0, 0.0))], (x, 0.6, sign * num(q, "spring")), "y", 6, "spring"))
    if level == 0:
        below.extend(lathe([((0.035, 0.0), (1.0, 0.0)), ((0.035, 0.36), (1.0, 0.0))], (x + 0.55, 0.45, sign * (face + 0.06)), "y", 6, "tank"))


# ---------- the car ----------


def bellows(car: Params, x0: float, x1: float, level: int) -> Solid:
    """Gangway at a car end: folds of rubber, wider all round than the passage in them."""
    (side, wall), floor = car["gangway_wall"], num(car, "floor_height")  # type: ignore[misc]
    hw, y0, y1 = num(car, "gangway_width") / 2 + side, floor - wall, floor + num(car, "gangway_height") + wall
    folds, deep = (3, 2, 2)[level], num(car, "gangway_fold")
    out = Solid()
    rows = []
    for i in range(2 * folds + 1):
        by = deep if i % 2 else 0.0
        plan = rounded(rect(-hw + by, hw - by, y0 + by, y1 - by), num(car, "gangway_corner"), 1)
        rows.append((x0 + (x1 - x0) * i / (2 * folds), plan))
    tilt = deep * 2 * folds / (x1 - x0)
    for (xa, a), (xb, b) in zip(rows, rows[1:]):
        t = tilt if a[0][0][0] < b[0][0][0] else -tilt
        out.strip([((xa, p[1], p[0]), (t, n[1], n[0])) for p, n in a], [((xb, p[1], p[0]), (t, n[1], n[0])) for p, n in b], "to the light" if t > 0 else "away", closed=True)
    for x, plan, facing in ((x0, rows[0][1], -1.0), (x1, rows[-1][1], 1.0)):
        out.face([((x, p[1], p[0]), (facing, 0.0, 0.0)) for p, _ in plan], "away")
    return out


def car_body(part_id: str, car: Params, car_length: float, size: V3, gangways: tuple[bool, bool], level: int) -> None:
    """Body from x = -car_length / 2 to -car_length / 2 + size x: shell (sides, roof with its units, underside), the bogies and
    boxes under the floor down to y = 0 (`-skirt`) and a gangway at each end in `gangways` (-X, +X). An end without a gangway is
    closed flush (the head car's joint to the nose)."""
    sx, _, sz = size
    hw = sz / 2
    x0 = -car_length / 2
    x1 = x0 + sx
    gd, r = num(car, "gangway_depth"), num(car, "edge_radius")
    s0 = x0 + gd if gangways[0] else x0
    s1 = x1 - gd if gangways[1] else x1
    mats = {**livery_materials(car), **interior_materials(car)}
    root = link(bpy.data.objects.new(part_id, None))
    doors = car_doors(car, car_length)

    shell, below, gangway = Solid(), Solid(), Solid()
    ends = (s0 + r if gangways[0] else s0, s1 - r if gangways[1] else s1)
    for sign in (1, -1):
        side_wall(car, doors, hw, ends, not gangways[1], windows(car, doors, x0, x1), sign, shell, level)
    roof(car, hw, ends, shell, level)
    for x, outward, open_end in ((s0, -1, gangways[0]), (s1, 1, gangways[1])):
        if open_end:
            body_end(car, hw, x + END_CLEAR * outward, outward, shell, gangway, level)
        else:  # against the nose: only a dark wall, should the two ever leave a gap
            ring = [q for q, _ in roof_ring(car, hw, ROOF_STEPS[level])]
            half = [(hw, num(car, "body_bottom")), *ring]
            shell.face([((x, y, z), (float(outward), 0.0, 0.0)) for z, y in [*half, *((-z, y) for z, y in reversed(half[:-1]))]], DARK)
    # Not as far as the joint: by what it finds there scripts/compose.ts fits the nose.
    underframe(car, (x0, x1 if gangways[1] else x1 - 0.07), below, level)
    add_solid(f"{part_id}-shell", shell, mats, root)
    side_signs(part_id, car, hw, mats, root)

    vest = Palette()
    vest.slot(DARK)
    add_mesh_object(f"{part_id}-vestibules", vestibules(car, doors, hw, (s0, s1)), vest.tokens, mats, root)
    interior(part_id, car, doors, hw, (s0, s1), mats, root, level)
    dark = {UNDER: compat.tint_by_mesh(mats[UNDER])}
    add_solid(f"{part_id}-skirt", below, dark, root, BELOW)
    door_leaves(part_id, car, doors, hw, mats, root, level)

    for end, (a, b) in zip(gangways, ((x0, s0), (s1, x1))):
        if end:
            gangway.extend(bellows(car, a, b, level))
    if gangway.faces:
        add_solid(f"{part_id}-gangway", gangway, dark, root, FOLDS)


def ratangga_middle(prop_id: str, size: V3, p: Params, level: int = 0) -> None:
    """Intermediate car: full-length body with a gangway at both ends (doors on both sides, symmetric)."""
    car_body(prop_id, p, size[0], size, (True, True), level)


def ratangga_head_body(part_id: str, car_size: V3, nose_length: float, p: Params, level: int = 0) -> None:
    """Head car body: car_length - nose_length from the -X gangway end to the joint, where the nose attaches."""
    sx, sy, sz = car_size
    car_body(part_id, p, sx, (sx - nose_length, sy, sz), (True, False), level)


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


def flat_ring_z(cx: float, cy: float, cz: float, r_out: float, r_in: float, n: int) -> MeshData:
    """The same ring without thickness, for the lower levels."""
    verts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n), cz) for r in (r_out, r_in) for i in range(n)]
    return MeshData(verts, [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)], [0] * n)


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
    # Nothing of the lining goes farther out than the end walls: its upper corners came through the round edge of the body.
    for sign in (1, -1):
        z0, z1 = sorted((sign * (wi - t), sign * wi))
        for a, b in spans_between(doors, s0 + t, s1 - t, 0.0):
            for y0, y1, token in rows:
                out.extend(box(a, b, y0, y1, z0, z1), palette.slot(token))
        for c in doors.centres:
            a, b = c - doors.width / 2, c + doors.width / 2
            out.extend(box(a, b, door_top, cove, z0, z1), palette.slot("interior.lining"))
            r0, r1 = sorted((sign * (wi - t), sign * leaf_back))
            for x0, x1 in ((a - rv, a), (b, b + rv)):
                out.extend(box(x0, x1, yf, door_top + rv, r0, r1), palette.slot("mat.stainless"))
            out.extend(box(a, b, door_top, door_top + rv, r0, r1), palette.slot("mat.stainless"))
            # Black rubber on the floor behind the sill: seen from above, an open doorway was one grey plate like a shut door.
            m0, m1 = sorted((sign * leaf_back, sign * (leaf_back - num(q, "door_mat"))))
            out.extend(MeshData([(a, yf + 0.004, m0), (a, yf + 0.004, m1), (b, yf + 0.004, m1), (b, yf + 0.004, m0)], [(0, 1, 2, 3)], [0]), palette.slot("interior.window"))
        out.extend(prism_x(s0 + t, s1 - t, [(sign * wi, cove), (sign * cw, ceil), (sign * cw, ceil + t)]), palette.slot("interior.lining"))
    out.extend(box(s0 + t, s1 - t, ceil, ceil + t, -cw, cw), palette.slot("interior.lining"))
    end = [(-wi, yf), (wi, yf), (wi, cove), (cw, ceil), (-cw, ceil), (-wi, cove)]
    gw, gh = num(car, "gangway_width") / 2, num(car, "gangway_height")
    for x, inward in ((s0 + t, 1), (s1 - t, -1)):
        out.extend(MeshData([(x, y, z) for z, y in end[::-inward]], [tuple(range(len(end)))], [0]), palette.slot("interior.lining"))
        out.extend(box(*sorted((x, x + inward * t)), yf, yf + gh, -gw, gw), palette.slot("interior.window"))
    return out


def interior_fittings(car: Params, doors: Doors, hw: float, ends: tuple[float, float], palette: Palette, level: int) -> MeshData:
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
            # The back begins in the seat: only touching it, the wall showed between them as a dashed white line.
            out.extend(box(a, b, seat_y - 0.01, yf + num(q, "back_height"), *sorted((sign * face, sign * (face - num(q, "back_thickness"))))), palette.slot("interior.seat"))
            k = int((b - a) // pitch) if level < 2 else 0
            for i in range(k):
                hx = a + (b - a - (k - 1) * pitch) / 2 + i * pitch
                strap_bottom = rail_y - num(q, "handle_strap")
                if level:
                    z = sign * rail_z
                    out.extend(MeshData([(hx - ht, strap_bottom, z), (hx + ht, strap_bottom, z), (hx + ht, rail_y, z), (hx - ht, rail_y, z)], [(0, 1, 2, 3)], [0]), palette.slot("mat.stainless"))
                    out.extend(flat_ring_z(hx, strap_bottom - ring_r, z, ring_r, ring_r - 2 * ht, n), palette.slot("mat.stainless"))
                    continue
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


def screen_mesh(name: str, quads: tuple[list[V3], list[tuple[int, ...]], list[tuple[float, float]]], mat: bpy.types.Material, parent: bpy.types.Object) -> bpy.types.Object:
    """Quads with a UV each for the viewer to write on: `display` says what."""
    verts, faces, uvs = quads
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([to_blender(v) for v in verts], [], faces)
    mesh.materials.append(mat)
    layer = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        for k, li in enumerate(poly.loop_indices):
            layer.data[li].uv = uvs[poly.index * 4 + k]
    mesh.update()
    obj = link(bpy.data.objects.new(name, mesh), parent)
    obj["materialToken"] = mat.name
    return obj


def interior(part_id: str, car: Params, doors: Doors, hw: float, ends: tuple[float, float], mats: dict[str, bpy.types.Material], root: bpy.types.Object, level: int) -> None:
    """`<part>-interior` (extras: when the viewer shows it) with `<part>-interior-saloon` (lining, seats, poles,
    rails, handles, lights, display housings) and `<part>-interior-display-<right|left>` (the door indicator screens,
    material interior.display, UV 0..1 per screen; README "Ratangga cars")."""
    q: Params = car["interior"]  # type: ignore[assignment]
    node = link(bpy.data.objects.new(f"{part_id}-interior", None), root)
    node["showWhen"] = "doorsOpen or cameraNear"
    node["hideWhileShown"] = f"{part_id}-vestibules"
    palette = Palette()
    data = interior_shell(car, doors, hw, ends, palette)
    data.extend(interior_fittings(car, doors, hw, ends, palette, level), None)
    add_mesh_object(f"{part_id}-interior-saloon", data, palette.tokens, mats, node)
    for side, sign in (("right", 1), ("left", -1)):
        obj = screen_mesh(f"{part_id}-interior-display-{side}", display_quads(car, doors, hw, sign), mats["interior.display"], node)
        obj["display"] = "door-indicator"
        obj["side"] = side
        obj["doors"] = len(doors.centres)
        obj["aspect"] = num(q, "display_width") / num(q, "display_height")
