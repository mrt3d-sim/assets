"""The cab nose of the head car: a skin that is round in plan and in side view, with everything drawn on it, set into it or standing on it.

Module frame: x from -L/2 (the joint, where the cross-section is that of the body) to +L/2 (the tip), base y = 0 (rail top), centred on Z.
Every dimension comes from params/props.yaml `ratangga-head`.
"""

import math
from collections.abc import Callable, Sequence

import bpy
import numpy as np

from common import link
from detail import V2, V3, Corner, Drawing, Solid, add, add_solid, lathe, left_turning, pane, places, prism, rect, rim, rounded, rounded_box, smooth, tube, unit
from ratangga import DARK, ROOF_STEPS, Params, group, half_width, interior_materials, lean, livery_materials, num, roof_ring, screen_mesh


class Skin:
    """At every height y the plan of the nose is the curve (x / reach(y))^p + (|z| / wide(y))^q = 1, x from the joint: at the joint it has
    the width of the body and its direction. Coordinates for a `Drawing`: s runs round the widest plan (0 in the middle, + on the right),
    t up the middle line from the foot to the crown."""

    def __init__(self, car: Params, length: float, hw: float) -> None:
        q: Params = car["nose_shape"]  # type: ignore[assignment]
        self.car, self.length, self.hw, self.x0 = car, length, hw, -length / 2
        self.foot, self.tip, self.crown = num(q, "foot"), num(q, "tip"), num(car, "roof_crown")
        self.bottom, self.foot_hw = num(car, "body_bottom"), num(q, "foot_half_width")
        self.up, self.down, self.fall = num(q, "power_above"), num(q, "power_below"), num(q, "fall")
        self.p, self.q = (float(v) for v in q["plan"])  # type: ignore[union-attr]
        # Along the middle line and round the plan the tables step in the coordinate that moves there; both ways between them are exact.
        self.y1 = self.tip + 0.8 * (self.crown - self.tip)
        ys = [*np.linspace(self.foot, self.y1, 60), *(self.height_of(r) for r in np.linspace(self.reach(self.y1), 0.0, 60)[1:])]
        self.ws = np.array([self.w_of(y) for y in ys])
        self.ts = np.concatenate([[0.0], np.cumsum([math.dist((self.reach(a), a), (self.reach(b), b)) for a, b in zip(ys, ys[1:])])])
        self.z1 = 0.8
        zs = [*np.linspace(0.0, self.z1, 60), *(self.zeta_of(k) for k in np.linspace(self.xi_of(self.z1), 0.0, 60)[1:])]
        self.vs = np.array([self.v_of(z) for z in zs])
        plan = [(length * self.xi_of(z), hw * z) for z in zs]
        self.ss = np.concatenate([[0.0], np.cumsum([math.dist(a, b) for a, b in zip(plan, plan[1:])])])
        self.s_joint, self.t_crown = float(self.ss[-1]), float(self.ts[-1])

    def reach(self, y: float) -> float:
        if y >= self.tip:
            return self.length * math.sqrt(max(0.0, 1 - ((y - self.tip) / (self.crown - self.tip)) ** self.up))
        return self.length * math.sqrt(1 - ((self.tip - y) / self.fall) ** self.down)

    def height_of(self, reach: float) -> float:
        """The height over the tip where the middle line lies that far from the joint."""
        return self.tip + (self.crown - self.tip) * (1 - (reach / self.length) ** 2) ** (1 / self.up)

    def wide(self, y: float) -> float:
        if y >= self.bottom:
            return half_width(self.car, self.hw, y)
        return self.hw - (self.hw - self.foot_hw) * ((self.bottom - y) / (self.bottom - self.foot)) ** 2

    def xi_of(self, zeta: float) -> float:
        return max(0.0, 1 - zeta**self.q) ** (1 / self.p)

    def zeta_of(self, xi: float) -> float:
        return max(0.0, 1 - xi**self.p) ** (1 / self.q)

    def w_of(self, y: float) -> float:
        return y if y <= self.y1 else self.y1 + self.reach(self.y1) - self.reach(y)

    def v_of(self, zeta: float) -> float:
        return zeta if zeta <= self.z1 else self.z1 + self.xi_of(self.z1) - self.xi_of(zeta)

    def t(self, y: float) -> float:
        return float(np.interp(self.w_of(y), self.ws, self.ts))

    def y(self, t: float) -> float:
        w = float(np.interp(t, self.ts, self.ws))
        return w if w <= self.y1 else self.height_of(max(0.0, self.reach(self.y1) - (w - self.y1)))

    def s(self, zeta: float) -> float:
        return float(np.interp(self.v_of(zeta), self.vs, self.ss))

    def front(self, z: float, y: float) -> V2:
        """The place at height y whose distance from the middle is z."""
        wide = self.wide(y)
        return (math.copysign(self.s(min(1.0, abs(z) / wide)) if wide > 1e-9 else 0.0, z), self.t(y))

    def side(self, x: float, y: float, sign: int) -> V2:
        """The place at height y whose x (module frame) is given, on the right (+1) or the left."""
        reach = self.reach(y)
        return (sign * self.s(self.zeta_of(min(1.0, (x - self.x0) / reach)) if reach > 1e-9 else 1.0), self.t(y))

    def __call__(self, s: float, t: float) -> Corner:
        y = self.y(t)
        v = float(np.interp(abs(s), self.ss, self.vs))
        if v <= self.z1:
            zeta, xi = v, self.xi_of(v)
        else:
            xi = max(0.0, self.xi_of(self.z1) - (v - self.z1))
            zeta = self.zeta_of(xi)
        reach, wide, sign = self.reach(y), self.wide(y), 1.0 if s >= 0 else -1.0
        place = (self.x0 + xi * reach, y, sign * zeta * wide)
        if self.crown - y < 1e-7 or reach < 1e-6:
            return place, (0.0, 1.0, 0.0)
        # The normal is the slope of the equation of the skin.
        h = 1e-5
        slope = lambda f: (f(y) - f(y - h)) / (h * f(y))  # noqa: E731
        up = -self.p * xi**self.p * slope(self.reach) - self.q * zeta**self.q * slope(self.wide)
        normal = unit((self.p * xi ** (self.p - 1) / reach, up, sign * self.q * zeta ** (self.q - 1) / wide))
        return place, unit((normal[0], normal[1] + lean(self.car, y) * abs(normal[2]), normal[2]))  # type: ignore[return-value]

    def follow(self, points: Sequence[V2], place: Callable[[float, float], V2], off: float, closed: bool = True) -> list[V2]:
        """The line through `points`, whose places `place` gives, cut until no piece leaves the skin by more than `off`."""

        def between(a: V2, b: V2, deep: int) -> list[V2]:
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            p, q, r = (self(*place(*c))[0] for c in (a, b, m))
            if deep == 0 or math.dist(r, tuple((x + y) / 2 for x, y in zip(p, q))) <= off:
                return []
            return [*between(a, m, deep - 1), m, *between(m, b, deep - 1)]

        ends = [*points, points[0]] if closed else list(points)
        line = [q for a, b in zip(ends, ends[1:]) for q in (a, *between(a, b, 5))]
        out = [place(*q) for q in (line if closed else [*line, ends[-1]])]
        return left_turning(out) if closed else out

    def thin(self, line: Sequence[V2], off: float) -> list[V2]:
        """The points of a line without which it would leave its way by more than `off` (Douglas-Peucker)."""
        a, b = self(*line[0])[0], self(*line[-1])[0]
        way = tuple(y - x for x, y in zip(a, b))
        long = sum(c * c for c in way) or 1.0

        def far(q: V2) -> float:
            p = self(*q)[0]
            k = max(0.0, min(1.0, sum((x - y) * c for x, y, c in zip(p, a, way)) / long))
            return math.dist(p, tuple(x + k * c for x, c in zip(a, way)))

        worst = max(range(1, len(line) - 1), key=lambda i: far(line[i]), default=0)
        if not worst or far(line[worst]) <= off:
            return [line[0], line[-1]]
        return [*self.thin(line[: worst + 1], off)[:-1], *self.thin(line[worst:], off)]

    def turn(self, degrees: Sequence[float]) -> list[float]:
        """The s at which the widest plan has turned by these angles from straight ahead."""
        table = []
        for s in np.linspace(0.0, self.s_joint, 400):
            n = self(float(s), self.t(self.tip))[1]
            table.append(math.degrees(math.atan2(n[2], n[0])))
        return [float(np.interp(d, table, np.linspace(0.0, self.s_joint, 400))) for d in degrees]


def ratangga_nose(part_id: str, size: V3, p: Params, level: int = 0) -> None:
    skin = Skin(p, size[0], size[2] / 2)
    shell, below = Solid(), Solid()
    off, k = (0.003, 0.01, 0.03)[level], (3, 2, 1)[level]
    stripe = [skin.t(num(p, "stripe_bottom")), skin.t(num(p, "stripe_top"))]

    def on_front(points: Sequence[V2]) -> list[V2]:
        return skin.follow(points, skin.front, off)

    def on_side(points: Sequence[V2], sign: int) -> list[V2]:
        return skin.follow(points, lambda x, y: skin.side(skin.x0 + x, y, sign), off)

    # The skin with its paint: blue and black in front, steel on the cheeks.
    ring = [y for (_, y), _ in roof_ring(p, skin.hw, ROOF_STEPS[level])]
    joint = [(skin.s_joint, t) for t in (skin.t(skin.bottom), *stripe, skin.t(num(p, "window_top")), *(skin.t(y) for y in ring))]
    cheek = group(p, "cheek")
    heel = skin.follow([(num(cheek, "from"), skin.bottom), (num(cheek, "to"), skin.foot)], lambda x, y: skin.side(skin.x0 + x, y, 1), off, closed=False)
    across = lambda t, s: skin.thin([(s * (i / 20 - 1), t) for i in range(41)], off)[1:-1]  # noqa: E731
    foot = across(0.0, heel[-1][0])
    left = lambda line: [(-s, t) for s, t in reversed(line)]  # noqa: E731
    border = [*joint, *left(joint), *((-s, t) for s, t in heel), *foot, *reversed(heel)]
    drawing = Drawing(border, str(p["material_body"]))
    curve = smooth([skin.side(skin.x0 + x, y, 1) for x, y in p["front_edge"]], 8)  # type: ignore[union-attr]
    cross = [(float(np.interp(t, [q[1] for q in curve], [q[0] for q in curve])), t) for t in stripe]
    under = skin.thin([*(q for q in curve if q[1] < stripe[0]), cross[0]], off)
    over = skin.thin([cross[1], *(q for q in curve if q[1] > stripe[1])], off)
    low, high = across(stripe[0], under[-1][0]), across(stripe[1], over[0][0])
    roof = [q for q in joint if q[1] > over[-1][1] + 1e-6]
    drawing.paint([*foot, *under, *reversed(low), *((-s, t) for s, t in reversed(under))], "livery.cab_lower")
    drawing.paint([*low, under[-1], over[0], *reversed(high), (-over[0][0], stripe[1]), (-under[-1][0], stripe[0])], "livery.stripe")
    drawing.paint([*high, *over, *roof, *left(roof), *left(over)], "livery.cab_upper")

    turns = ((12, 25, 38, 52, 66, 78), (15, 32, 50, 70), (24, 48, 72))[level]
    columns = [0.0, *skin.turn(turns)]
    rows = (*((0.52, 0.8, 1.08, 1.6, 2.2, 2.55, 2.94, 3.12), (0.6, 0.98, 2.3, 2.96), (0.8, 2.3, 2.9))[level], *ring[1:-1])
    # A point of every level lies on the tip, so the car keeps its length.
    drawing.dots = [(sign * s, skin.t(y)) for y in (skin.tip, *rows) for i, s in enumerate(columns) for sign in (1, -1) if skin.crown - y > 0.03 or i % 2 == 0]

    def window(outline: list[V2]) -> None:
        drawing.hole(outline)
        pane(skin, outline, num(p, "seal_width"), num(p, "set_in"), DARK, "livery.glass", shell, drawing.dots)

    w, d = group(p, "windscreen"), group(p, "display")
    bottom, top, door, gap = num(w, "bottom"), num(w, "top"), num(w, "door_half_width"), num(w, "door_half_width") + num(w, "post")
    wide = [(gap, bottom), (num(w, "half_width_bottom"), bottom), (num(w, "half_width_top"), top), (gap, top)]
    window(on_front(places(rounded(rect(-door, door, bottom, top), num(w, "corner"), k))))
    window(on_front(places(rounded(wide, num(w, "corner"), k))))
    window(on_front(places(rounded([(-z, y) for z, y in reversed(wide)], num(w, "corner"), k))))
    window(on_front(places(rounded(rect(-num(d, "half_width"), num(d, "half_width"), num(d, "bottom"), num(d, "top")), num(d, "corner"), k))))

    c, b = group(p, "cab_door"), group(p, "cab_window")
    y0, lo, hi, inset = num(p, "stripe_bottom"), num(p, "window_bottom"), num(p, "window_top"), num(p, "window_inset")
    slant = lambda y, by=0.0: (num(b, "front") - num(b, "rake") * (y - y0) - by, y)  # noqa: E731
    for sign in (1, -1):
        drawing.paint(on_side(places(rounded([(0.0, lo), slant(lo), slant(hi), (0.0, hi)], [0.0, 0.0, num(b, "corner"), 0.0], k)), sign), DARK)
        # Over the cheek too, to the stripe of the front: with a white gap between them the two seemed to lie at different heights.
        drawing.paint(on_side([(0.0, y0), *((skin(*q)[0][0] - skin.x0, y) for q, y in zip(cross, (y0, lo))), (0.0, lo)], sign), "livery.stripe")
        window(on_side(places(rounded([(num(b, "rear"), lo + inset), slant(lo + inset, inset), slant(hi - inset, inset), (num(b, "rear"), hi - inset)], [0.02, num(b, "corner"), 0.02, 0.02], k)), sign))
        window(on_side(places(rounded(rect(*c["window"], lo + inset, hi - inset), num(b, "corner"), k)), sign))  # type: ignore[misc]
        if level == 0:
            window(on_side(rect(c["window"][0] + 0.02, c["window"][1] - 0.02, *c["step"]), sign))  # type: ignore[index,misc]
            x, (r0, r1), off = skin.x0 + num(c, "front") + 0.03, c["rail"], num(c, "rail_off")  # type: ignore[misc]
            ends = [skin(*skin.side(x, y, sign)) for y in (r0, r1)]
            bar = [ends[0][0], *(tuple(a + off * e for a, e in zip(*q)) for q in ends), ends[1][0]]
            shell.extend(tube(bar, num(c, "rail_radius"), 6, DARK, caps=False))  # type: ignore[arg-type]

    lamps(skin, drawing, group(p, "lamps"), shell, level)
    coupler(skin, drawing, group(p, "coupler"), shell, below, level)

    if level == 0:  # lines between the panels
        seam = lambda line: drawing.seam(line, num(p, "seam_width"), DARK)  # noqa: E731
        z, lintel, sill = (door + gap) / 2, num(w, "door_top"), num(group(p, "coupler"), "top")
        seam(skin.follow(places(rounded([(z, sill), (z, lintel), (-z, lintel), (-z, sill)], num(w, "corner"), 2, closed=False)), skin.front, off, closed=False))
        level_line = skin.t(num(p, "sill_seam"))
        front = float(np.interp(level_line, [t for _, t in under], [s for s, _ in under]))
        for sign in (1, -1):
            seam([(sign * s, t) for s, t in [*under, *over]])
            seam([(sign * s, t) for s, t in skin.thin([(front + (skin.s_joint - front) * i / 20, level_line) for i in range(21)], off)])
            frame = on_side(places(rounded(rect(num(c, "rear"), num(c, "front"), num(c, "bottom"), num(c, "top")), num(c, "corner"), 2)), sign)
            seam([*frame, frame[0]])
    drawing.lay(skin, shell)

    # The lower edge shows how thick the skin is.
    thick = num(cheek, "thickness")
    outer = [(place, unit((normal[0], 0.0, normal[2]))) for place, normal in (skin(*q) for q in [*((-s, t) for s, t in [joint[0], *heel]), *foot, *reversed(heel), joint[0]])]
    shell.strip([(q, (0.0, -1.0, 0.0)) for q, _ in outer], [((q[0] - thick * m[0], q[1] + 0.2 * thick, q[2] - thick * m[2]), (0.0, -1.0, 0.0)) for q, m in outer], DARK)
    back = skin.x0 + num(cheek, "from") + 0.02
    below.extend(rounded_box(back, back + 0.03, skin.foot + 0.05, skin.bottom + 0.02, -skin.foot_hw + 0.05, skin.foot_hw - 0.05, 0.0, "livery.skirt"))
    guard = group(p, "rail_guard")
    for sign in (1, -1):  # one over each rail
        z, half = sign * num(group(p, "bogie"), "gauge") / 2, num(guard, "width") / 2
        below.extend(rounded_box(skin.x0 + num(guard, "back"), skin.x0 + num(guard, "front"), num(guard, "bottom"), skin.foot + 0.05, z - half, z + half, 0.0, "livery.skirt", "y1"))
    if level < 2:
        wipers(skin, group(p, "wiper"), below, level)

    root = link(bpy.data.objects.new(part_id, None))
    mats = livery_materials(p)
    # Body and lower cab first: the extras name these two.
    add_solid(f"{part_id}-shell", shell, {token: mats[token] for token in (p["material_body"], "livery.cab_lower", *mats)}, root)
    add_solid(f"{part_id}-skirt", below, mats, root)
    # Flat, 3 mm before the glass of the display: that is round, but by no more than those 3 mm over this width.
    (half, foot_, head), before = d["sign"], num(p, "set_in") - 0.003  # type: ignore[misc]
    row = lambda y: [(q[0], q[1], z) for z in (half, -half) for q in [add(*skin(*skin.front(0.0, y)), -before)]]  # noqa: E731
    (a, b), (e, c) = row(foot_), row(head)
    sign = screen_mesh(f"{part_id}-display", ([a, b, c, e], [(0, 1, 2, 3)], [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]), interior_materials(p)["interior.display"], root)
    sign["display"] = "destination"
    sign["aspect"] = 2 * half / (head - foot_)


def lamps(skin: Skin, drawing: Drawing, q: Params, out: Solid, level: int) -> None:
    """In each upper corner a housing let into the mask, with the lenses standing in it."""
    n = (3, 2, 1)[level]
    back = skin.x0 + num(q, "back")
    lo, hi, z0, z1 = num(q, "bottom"), num(q, "top"), num(q, "inner"), num(q, "outer")
    for sign in (1, -1):
        edge = [(sign * z, y) for z, y in places(rounded([(z0, lo), (z1, lo + num(q, "rise")), (z1, hi), (z0, hi)], num(q, "corner"), n))]
        outline = skin.follow(edge, skin.front, (0.003, 0.01, 0.03)[level])
        drawing.hole(outline)
        low = rim(skin, outline, num(q, "frame"), num(q, "frame_depth"), "livery.cab_upper", out)
        mouth = [skin(*e)[0] for e in low]
        centre = (sum(m[1] for m in mouth) / len(mouth), sum(m[2] for m in mouth) / len(mouth))
        inner = [(m, unit((0.0, centre[0] - m[1], centre[1] - m[2]))) for m in mouth]
        out.strip(inner, [((back, m[1], m[2]), nn) for m, nn in inner], DARK, closed=True)  # type: ignore[arg-type]
        out.face([((back, m[1], m[2]), (1.0, 0.0, 0.0)) for m in mouth], DARK)
        for z, y, r, tag in q["lenses"]:  # type: ignore[union-attr]
            face = min(skin(*skin.front(sign * z, y + r))[0][0], skin(*skin.front(sign * (z + r), y))[0][0]) - num(q, "lens_back")
            # Dark round the light: bright metal there mirrors the ceiling, and the lamps look like white beads.
            place, m, black = (face, y, sign * z), (16, 8, 6)[level], "livery.cab_upper"
            out.extend(lathe([((r + 0.012, back - face), (1.0, 0.0)), ((r + 0.012, -0.004), (1.0, 0.0)), ((r, 0.002), (0.3, 0.95))] if level < 2 else [((r, back - face), (1.0, 0.0)), ((r, 0.0), (1.0, 0.0))], place, "x", m, black))
            core, deep = r, 0.0
            if tag == "headlight":  # a bowl round the light
                core = r * num(q, "core")
                deep = 0.6 * (r - core)
                out.extend(lathe([((r, 0.002), (-0.5, 0.87)), ((core, -deep), (-0.5, 0.87))], place, "x", m, black))
            out.extend(lathe([((core, 0.002 - deep), (0.5, 0.87)), ((0.0, 0.008 - deep), (0.0, 1.0))], place, "x", m, f"livery.{tag}"))


def coupler(skin: Skin, drawing: Drawing, q: Params, out: Solid, below: Solid, level: int) -> None:
    """The pocket in the apron and the automatic coupler in it."""
    lo, hi, half = num(q, "bottom"), num(q, "top"), num(q, "half_width")
    n = (3, 2, 1)[level]
    outline = skin.follow(places(rounded(rect(-half, half, lo, hi), num(q, "corner"), n)), skin.front, (0.003, 0.01, 0.03)[level])
    drawing.hole(outline)
    low = rim(skin, outline, num(q, "lip"), num(q, "lip"), "livery.cab_lower", out)
    mouth = [skin(*e)[0] for e in low]
    back = skin.x0 + num(q, "back")
    cy = (lo + hi) / 2
    inner = [((m[0] - 0.012, m[1], m[2]), unit((0.0, cy - m[1], -m[2]))) for m in mouth]
    below.strip(inner, [((back, m[1], m[2]), nn) for (m, nn) in inner], "livery.skirt", closed=True)  # type: ignore[arg-type]
    out.face([((back, m[1], m[2]), (1.0, 0.0, 0.0)) for m in mouth], DARK)
    y, face, head = num(q, "height"), skin.x0 + num(q, "face"), num(q, "head")
    if level == 2:  # two plain blocks: with none the pocket is a black field
        below.extend(rounded_box(face - 0.24, face, y - head / 2, y + head / 2, -head / 2 - 0.02, head / 2 + 0.02, 0.0, "livery.skirt", "x0"))
        below.extend(rounded_box(face - 0.24, face - 0.03, y - head / 2 - 0.13, y - head / 2 - 0.02, -0.2, 0.2, 0.0, "livery.skirt", "x0"))
        return
    below.extend(rounded_box(face - 0.24, face - 0.02, y - head / 2, y + head / 2, -head / 2 - 0.02, head / 2 + 0.02, 0.03, "livery.skirt"))
    below.extend(rounded_box(face - 0.03, face, y - head / 2 + 0.02, y + head / 2 - 0.02, -head / 2, head / 2, 0.012, "livery.skirt"))
    m = (12, 8)[level]
    below.extend(lathe([((0.085, back - face), (1.0, 0.0)), ((0.085, -0.2), (1.0, 0.0))], (face, y, 0.0), "x", m, "livery.skirt"))
    # The cone goes into the funnel of the other coupler; its own funnel lies beside it.
    below.extend(lathe([((0.068, 0.0), (0.95, 0.31)), ((0.044, 0.07), (0.95, 0.31)), ((0.044, 0.07), (0.3, 0.95)), ((0.0, 0.08), (0.0, 1.0))], (face, y, head / 4), "x", m, "livery.skirt"))
    out.extend(lathe([((0.07, 0.002), (0.0, 1.0)), ((0.0, 0.002), (0.0, 1.0))], (face, y, -head / 4), "x", m, DARK))
    # Box of the electric contacts under the head, with its lid.
    below.extend(rounded_box(face - 0.2, face - 0.03, y - head / 2 - 0.13, y - head / 2 - 0.02, -0.2, 0.2, 0.012, "livery.skirt"))
    if level:
        return
    for sign in (1, -1):
        below.extend(tube([(back, y + 0.02, sign * 0.3), (face - 0.3, y - 0.02, sign * 0.33), (face - 0.16, y - 0.12, sign * 0.3), (face - 0.1, y - 0.2, sign * 0.22)], 0.018, 6, "livery.skirt"))


def wipers(skin: Skin, q: Params, out: Solid, level: int) -> None:
    """Arm and blade lie on the glass and follow it, so flat that they stay behind the tip of the nose. Matt: glossy black showed a lamp as a white line."""
    for z0, y0, z1, y1, tilt, blade in q["arms"]:  # type: ignore[union-attr]  # foot, end of the arm, how far the blade leans, its length
        foot = skin(*skin.front(z0, y0))[0]
        out.extend(lathe([((0.028, -0.01), (1.0, 0.0)), ((0.028, 0.013), (1.0, 0.0)), ((0.028, 0.013), (0.0, 1.0)), ((0.0, 0.017), (0.0, 1.0))], foot, "x", (10, 6)[level], "livery.skirt"))
        n = (5, 3)[level]
        arm = [skin(*skin.front(z0 + (z1 - z0) * k / n, y0 + (y1 - y0) * k / n)) for k in range(n + 1)]
        out.extend(ribbon(arm, 0.018, 0.011, 0.005, "livery.skirt"))
        a = math.radians(tilt)
        ends = [(z1 + blade / 2 * k * math.sin(a), y1 + blade / 2 * k * math.cos(a)) for k in np.linspace(-1, 1, (7, 4)[level])]
        out.extend(ribbon([skin(*skin.front(float(z), float(y))) for z, y in ends], 0.014, 0.018, 0.001, "livery.skirt"))


def ribbon(line: Sequence[Corner], width: float, thick: float, lift: float, tag: str) -> Solid:
    """A flat bar that lies `lift` over a surface along a line on it."""
    out = Solid()
    rows: list[list[Corner]] = [[], [], [], [], [], []]
    for i, (p, n) in enumerate(line):
        a, b = line[max(i - 1, 0)][0], line[min(i + 1, len(line) - 1)][0]
        along = unit((b[0] - a[0], b[1] - a[1], b[2] - a[2]))
        side = unit((along[1] * n[2] - along[2] * n[1], along[2] * n[0] - along[0] * n[2], along[0] * n[1] - along[1] * n[0]))
        put = lambda u, h: tuple(p[k] + u * side[k] + h * n[k] for k in range(3))  # noqa: E731,B023
        back = tuple(-c for c in side)
        for row, (u, h, nn) in zip(rows, ((width / 2, lift, side), (width / 2, lift + thick, side), (width / 2, lift + thick, n), (-width / 2, lift + thick, n), (-width / 2, lift + thick, back), (-width / 2, lift, back))):
            row.append((put(u, h), nn))  # type: ignore[arg-type]
    for one, two in ((0, 1), (2, 3), (4, 5)):
        out.strip(rows[one], rows[two], tag)
    for end in (0, -1):
        a, b = line[0][0], line[1][0]
        if end:
            a, b = line[-1][0], line[-2][0]
        facing = unit((a[0] - b[0], a[1] - b[1], a[2] - b[2]))
        out.face([(rows[k][end][0], facing) for k in (0, 1, 3, 5)], tag)  # type: ignore[misc]
    return out
