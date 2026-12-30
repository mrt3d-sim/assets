"""Curves, solids and sheets for vehicles.py and people.py.

Frame: metres, +X front, +Y up, +Z the right-hand side. A finish and a part are the numbers of docs/specification.md "Vehicles".
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt

MATT, PAINT, GLASS, METAL, HEAD, TAIL, AMBER, DISPLAY, INSIDE, JACKET, TROUSERS, SHELL = range(12)
BODY, FRONT_LEFT, FRONT_RIGHT, REAR_LEFT, REAR_RIGHT, EXTRA, OTHER, STEER, DRIVER = range(9)
SIDE = {1: "right", -1: "left"}
POWER = 2.4  # of the rounding between side and outline: 2 is a circle, more starts softer

WHITE = (1.0, 1.0, 1.0)
BLACK = (0.012, 0.012, 0.013)
RUBBER = (0.018, 0.018, 0.019)
PLASTIC = (0.028, 0.029, 0.031)
TRIM = (0.05, 0.052, 0.055)
SEAM = (0.5, 0.5, 0.5)
SILVER = (0.50, 0.51, 0.53)
CLEAR = (0.95, 0.95, 0.96)  # the windscreen and the windows beside the driver
TINTED = (0.50, 0.50, 0.51)  # those behind
ORANGE = (0.60, 0.17, 0.014)
PLATE = (0.62, 0.62, 0.61)  # white, as bright as with its black characters


@dataclass(frozen=True)
class Level:
    """How fine a level is drawn: deviation of outlines, longest edge, spacing of the points between."""

    rank: int
    tol: float
    longest: float
    grid: float
    round: int  # corners of a wheel
    shine: float = 0.0  # metres of deviation that a turn of the normal by one radian counts for
    mend: float = 0.0  # square metres times the square of an error of the normal: over it a triangle breaks the light and gets a point more


LEVELS = (Level(0, 0.0017, 0.24, 0.2, 24, 0.045, 3e-5), Level(1, 0.006, 0.6, 0.4, 24, 0.03), Level(2, 0.036, 2.0, 1.2, 12))


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def swell(t, knots, slopes):
    """Height at `t` of a line that starts at 0 and has these `slopes` at the `knots`; between them its normal turns evenly, so points of the mesh at the knots give the right light."""
    knots, slopes = np.asarray(knots, float), np.asarray(slopes, float)
    long = np.diff(knots)
    start = np.r_[0, np.cumsum(long * (slopes[1:] + slopes[:-1]) / 2)]
    t = np.clip(t, knots[0], knots[-1])
    i = np.clip(np.searchsorted(knots, t) - 1, 0, len(long) - 1)
    u = t - knots[i]
    return start[i] + slopes[i] * u + (slopes[i + 1] - slopes[i]) / (2 * long[i]) * u * u


# --- curves ------------------------------------------------------------------


def spline(ctrl, t):
    """Point, first and second derivative of the clamped cubic B-spline over `ctrl` at t in 0..1."""
    p = np.vstack([ctrl[:1], ctrl[:1], ctrl, ctrl[-1:], ctrl[-1:]])
    n = len(p) - 3
    u = np.clip(t, 0, 1) * n
    i = np.minimum(u.astype(int), n - 1)
    f = (u - i)[:, None]
    a, b, c, d = p[i], p[i + 1], p[i + 2], p[i + 3]
    pos = ((1 - f) ** 3 * a + (3 * f**3 - 6 * f**2 + 4) * b + (-3 * f**3 + 3 * f**2 + 3 * f + 1) * c + f**3 * d) / 6
    vel = (-((1 - f) ** 2) * a + (3 * f**2 - 4 * f) * b + (-3 * f**2 + 2 * f + 1) * c + f**2 * d) / 2 * n
    acc = ((1 - f) * a + (3 * f - 2) * b + (1 - 3 * f) * c + f * d) * n * n
    return pos, vel, acc


def through(points, step=0.01):
    """Smooth line through the points (Catmull-Rom), about one point each `step` metres."""
    p = np.asarray(points, float)
    q = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    out = []
    for i in range(1, len(q) - 2):
        n = max(2, int(np.linalg.norm(q[i + 1] - q[i]) / step))
        f = np.linspace(0, 1, n, endpoint=False)[:, None]
        a, b, c, d = q[i - 1], q[i], q[i + 1], q[i + 2]
        out.append(0.5 * (2 * b + (c - a) * f + (2 * a - 5 * b + 4 * c - d) * f**2 + (3 * b - a - 3 * c + d) * f**3))
    return np.vstack([*out, p[-1:]])


def dense(points, step=0.01, closed=False):
    p = np.asarray(points, float)
    if closed:
        p = np.vstack([p, p[:1]])
    out = []
    for a, b in zip(p[:-1], p[1:]):
        n = max(1, int(np.linalg.norm(b - a) / step))
        out.append(a + (b - a) * np.linspace(0, 1, n, endpoint=False)[:, None])
    return np.vstack(out if closed else [*out, p[-1:]])


def rounded(corners, radius, closed=True):
    """Line through the corners with each corner rounded; `radius` one number or one for each corner."""
    p = np.asarray(corners, float)
    r = np.broadcast_to(np.asarray(radius, float), len(p))
    out = []
    for i in range(len(p)):
        a, b, c = p[i - 1], p[i], p[(i + 1) % len(p)]
        u, v = unit(a - b), unit(c - b)
        half = math.acos(float(np.clip(u @ v, -1, 1))) / 2
        if r[i] <= 0 or half > 1.55 or (not closed and i in (0, len(p) - 1)):
            out.append(b[None])
            continue
        cut = min(r[i] / math.tan(half), 0.49 * np.linalg.norm(a - b), 0.49 * np.linalg.norm(c - b))
        rr = cut * math.tan(half)
        centre = b + unit(u + v) * rr / math.sin(half)
        start, end = b + u * cut - centre, b + v * cut - centre
        turn = math.pi - 2 * half
        f = np.linspace(0, 1, max(2, int(turn / 0.12)))[:, None]
        out.append(centre + (np.sin((1 - f) * turn) * start + np.sin(f * turn) * end) / math.sin(turn))
    return np.vstack(out)


def eased(line, reach=0.05):
    """The line with its corners drawn round within `reach`; its ends stay."""
    p, w = dense(line), round(reach / 0.01)
    w = min(w, len(p) - 1)
    q = np.vstack([2 * p[0] - p[w:0:-1], p, 2 * p[-1] - p[-2 : -w - 2 : -1]])
    return np.stack([np.convolve(q[:, i], np.full(2 * w + 1, 1 / (2 * w + 1)), "valid") for i in (0, 1)], 1)


def joined(pieces):
    """One line from pieces: corners [x, y, radius] of `round`, points of the smooth curve `through`."""
    return np.vstack([rounded(np.array(p["round"])[:, :2], np.array(p["round"])[:, 2], False) if "round" in p else through(p["through"]) for p in pieces])


def inset(loop, by):
    """The closed loop moved inwards (it runs counter-clockwise) by `by`; points that would cross over are left out."""
    p = np.asarray(loop, float)
    e = unit(np.roll(p, -1, 0) - p)
    n = np.c_[-e[:, 1], e[:, 0]]
    m = np.roll(n, 1, 0)
    k = 1 + (n * m).sum(1, keepdims=True)
    q = p + (n + m) / np.maximum(k, 0.35) * by
    q = q[distance(q, [np.vstack([p, p[:1]])]) > by - 1e-5]
    return q[np.linalg.norm(q - np.roll(q, 1, 0), axis=1) > 1e-4]


def extent(loop) -> float:
    """Area of a polygon, negative when it runs clockwise."""
    p = np.asarray(loop, float)
    q = np.roll(p, -1, 0)
    return float((p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]).sum()) / 2


def ccw(loop):
    p = np.asarray(loop, float)
    return p if extent(p) > 0 else p[::-1]


def clip(loop, a, b):
    """The part of the polygon that lies left of the line from a to b."""
    p, a, b = np.asarray(loop, float), np.asarray(a, float), np.asarray(b, float)
    d = b - a
    h = d[0] * (p[:, 1] - a[1]) - d[1] * (p[:, 0] - a[0])
    out = []
    for i in range(len(p)):
        j = (i + 1) % len(p)
        if h[i] >= 0:
            out.append(p[i])
        if (h[i] >= 0) != (h[j] >= 0):
            out.append(p[i] + (p[j] - p[i]) * h[i] / (h[i] - h[j]))
    return np.array(out)


def soften(loop, radius, step=0.01):
    """Dense closed polygon with its corners rounded: moved in by the radius and out again with round joints."""
    p = inset(dense(ccw(loop), step, True), radius)
    e = unit(np.roll(p, -1, 0) - p)
    out = []
    for q, a, b in zip(p, np.roll(e, 1, 0), e):
        start = math.atan2(-a[0], a[1])
        turn = math.atan2(a[0] * b[1] - a[1] * b[0], float(a @ b))
        for f in np.linspace(0, turn, max(1, math.ceil(turn / 0.12)) + 1) if turn > 0.02 else (turn / 2,):
            out.append(q + radius * np.array([math.cos(start + f), math.sin(start + f)]))
    return np.array(out)


def corner(a, b, r):
    """Two dense lines, the second starts where the first ends, joined by a curve from `r` before to `r` after that point."""
    r = min(r, *(0.6 * np.linalg.norm(l[0] - l[-1]) for l in (a, b)))
    far = lambda l: np.linalg.norm(l - a[-1], axis=1) > r
    a1, b1 = a[far(a)], b[far(b)]
    t = np.linspace(0, 1, 16)[:, None]
    return np.vstack([a1[:-1], (1 - t) ** 2 * a1[-1] + 2 * t * (1 - t) * a[-1] + t * t * b1[0], b1[1:]])


def circle(centre, radius, n=40):
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return np.c_[centre[0] + radius * np.cos(a), centre[1] + radius * np.sin(a)]


def thin(p, tol, longest, closed=False):
    """Indices of the points that keep the line `p` within `tol` and no edge longer than `longest`, with the longest steps."""
    q = np.vstack([p, p[:1]]) if closed else p

    def fits(a, b):
        d = q[b] - q[a]
        dd = max(float(d @ d), 1e-12)
        w = q[a + 1 : b] - q[a]
        off = w - np.clip(w @ d / dd, 0, 1)[:, None] * d
        return dd <= longest * longest and (off * off).sum(1).max() <= tol * tol

    last = len(q) - 1
    keep = [0]
    while keep[-1] < last:
        b = keep[-1] + 1
        while b < last and fits(keep[-1], b + 1):
            b += 1
        keep.append(b)
    if len(keep) > 3 and keep[-1] - keep[-2] < (keep[-2] - keep[-3]) / 3:
        mid = (keep[-1] + keep[-3]) // 2
        if mid - keep[-3] > 1 and keep[-1] - mid > 1 and fits(keep[-3], mid) and fits(mid, keep[-1]):
            keep[-2] = mid
    return np.array(keep[:-1] if closed else keep)


def inside(q, loop):
    """Which points lie in the polygon."""
    a, b = loop, np.roll(loop, -1, 0)
    x, y = q[:, :1], q[:, 1:]
    over = (a[:, 1] > y) != (b[:, 1] > y)
    d = np.where(np.abs(b[:, 1] - a[:, 1]) < 1e-12, 1e-12, b[:, 1] - a[:, 1])
    return ((over & (x < a[:, 0] + (y - a[:, 1]) / d * (b[:, 0] - a[:, 0]))).sum(1) % 2).astype(bool)


def distance(q, lines):
    """Distance of each point of `q` to the nearest of the segments of `lines` (all in the plane)."""
    a = np.vstack([l[:-1] for l in lines])
    b = np.vstack([l[1:] for l in lines])
    d = b - a
    dd = np.maximum((d * d).sum(1), 1e-12)
    out = np.full(len(q), np.inf)
    for i in range(0, len(q), 2000):
        w = q[i : i + 2000, None] - a[None]
        f = np.clip((w * d).sum(2) / dd, 0, 1)
        out[i : i + 2000] = np.sqrt(((w - f[..., None] * d) ** 2).sum(2).min(1))
    return out


# --- triangles ---------------------------------------------------------------


def facet(pos, tri, crease=40.0):
    """Normals smoothed over the faces that meet within `crease` degrees: positions, normals, triangles."""
    pos, tri = np.asarray(pos, float), np.asarray(tri, int)
    key = np.round(pos * 1e5).astype(np.int64)
    _, same = np.unique(key, axis=0, return_inverse=True)
    same = same.reshape(-1)
    big = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    ok = np.linalg.norm(big, axis=1) > 1e-10
    tri, big = tri[ok], big[ok]
    flat = unit(big)
    corner = same[tri]
    faces: dict[int, list[int]] = {}
    for f, c in enumerate(corner):
        for v in c:
            faces.setdefault(int(v), []).append(f)
    limit = math.cos(math.radians(crease))
    normals = np.empty((len(tri), 3, 3))
    for v, fs in faces.items():
        near = flat[fs] @ flat[fs].T > limit
        n = unit(near @ big[fs])
        for k, f in enumerate(fs):
            normals[f, corner[f] == v] = n[k]
    return pos[tri].reshape(-1, 3), normals.reshape(-1, 3), np.arange(3 * len(tri)).reshape(-1, 3)


class Mesh:
    """All triangles of one kind. Points: position, normal, colour, part and finish."""

    def __init__(self):
        self.rows, self.tris, self.count = [], [], 0
        self.casts = True  # small parts do not darken the wide-meshed panels behind them
        self.quiet: list[np.ndarray] = []

    def add(self, pos, nrm, tri, rgb, finish, part=BODY, side=1):
        pos, nrm, tri = np.array(pos, float), np.array(nrm, float), np.asarray(tri, int).reshape(-1, 3)
        if side < 0:
            pos[:, 2] *= -1
            nrm[:, 2] *= -1
            tri = tri[:, ::-1]
        n = len(pos)
        self.rows.append(np.c_[pos, nrm, np.broadcast_to(np.asarray(rgb, float), (n, 3)), np.full(n, part), np.full(n, finish)])
        self.tris.append(tri + self.count)
        self.quiet.append(np.full(len(tri), not self.casts))
        self.count += n

    def solid(self, pos, tri, rgb, finish, part=BODY, side=1, crease=40.0):
        self.add(*facet(pos, tri, crease), rgb, finish, part, side)

    def size(self) -> list[float]:
        """Length, width and height without the parts that only some of a kind have."""
        rows = np.vstack(self.rows)
        return np.ptp(rows[~np.isin(rows[:, 9], (EXTRA, OTHER)), :3], axis=0)[[0, 2, 1]].round(3).tolist()

    def done(self):
        """Points that are the same become one."""
        rows, tri = np.vstack(self.rows), np.vstack(self.tris)
        key = np.round(rows * np.array([1e5] * 3 + [500] * 3 + [500] * 3 + [1, 1])).astype(np.int64)
        _, first, index = np.unique(key, axis=0, return_index=True, return_inverse=True)
        tri = index.reshape(-1)[tri]
        ok = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 2] != tri[:, 0])
        return rows[first], tri[ok], np.concatenate(self.quiet)[ok]


def strip(rings, closed=True, caps=(False, False)):
    """Points and triangles between rings of equally many points; a cap closes the first or the last ring."""
    r = np.asarray(rings, float)
    m, n = r.shape[:2]
    pos = r.reshape(-1, 3)
    tri = []
    for i in range(m - 1):
        for j in range(n if closed else n - 1):
            a, b = i * n + j, i * n + (j + 1) % n
            tri += [(a, b, b + n), (a, b + n, a + n)]
    for end, wanted in zip((0, m - 1), caps):
        for j in range(end * n + 1, end * n + n - 1) if wanted else ():
            tri.append((j, end * n, j + 1) if end == 0 else (j + 1, end * n, j))
    return pos, np.array(tri)


def outward(pos, tri):
    """Turns a closed solid so that its faces look outwards."""
    a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    return tri if (a * np.cross(b, c)).sum() > 0 else tri[:, ::-1]


def ring(n, half_a, half_b, power=2.0, turn=0.0):
    """Superellipse with n points: 2 is an ellipse, 4 a box with round corners."""
    t = np.linspace(0, 2 * math.pi, n, endpoint=False) + turn
    c, s = np.cos(t), np.sin(t)
    k = (np.abs(c) ** power + np.abs(s) ** power) ** (-1 / power)
    return np.c_[half_a * k * c, half_b * k * s]


def loft(path, sizes, n=8, power=2.0, up=(0, 1, 0), caps=(True, True), turn=0.0):
    """Solid along `path`: at each point a superellipse of half sizes (across, along `up`)."""
    p = np.asarray(path, float)
    t = unit(np.gradient(p, axis=0)) if len(p) > 1 else np.array([[1.0, 0, 0]])
    u = np.asarray(up, float)
    side = unit(np.cross(t, u))
    top = np.cross(side, t)
    sizes = np.broadcast_to(np.asarray(sizes, float), (len(p), 2))
    power = np.broadcast_to(np.asarray(power, float), len(p))
    rings = [p[i] + (q := ring(n, 1, 1, power[i], turn))[:, :1] * sizes[i, 0] * side[i] + q[:, 1:] * sizes[i, 1] * top[i] for i in range(len(p))]
    pos, tri = strip(rings, True, caps)
    return pos, outward(pos, tri)


def lathe(profile, n):
    """Surface round the z axis from (radius, z) pairs that run from the front (+z) over the rim to the back; the other way round it looks at the axis."""
    a = np.linspace(-0.5 * math.pi, 1.5 * math.pi, n, endpoint=False)  # one corner lies at the bottom
    return strip([np.c_[r * np.cos(a), r * np.sin(a), np.full(n, z)] for r, z in profile[::-1]])


def facing(pos, tri, way=None, c=None, away=False):
    """Turns faces towards `way`, or towards the point (or the z axis through it) `c`."""
    pos, tri = np.asarray(pos, float), np.asarray(tri, int).copy()
    f = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    look = np.broadcast_to(way, f.shape) if way is not None else (c - pos[tri].mean(1)) * [1, 1, 0 if c[2] == 0 else 1]
    wrong = (f * look).sum(1) < 0
    if away:
        wrong = ~wrong
    tri[wrong] = tri[wrong][:, ::-1]
    return tri


def blob(path, sizes, n, power, rgb, mesh, crease=60, side=1, finish=MATT, up=(0, 0, 1.0), turn=0.0, caps=(True, True)):
    pos, tri = loft(path, sizes, n, power, up=up, turn=turn, caps=caps)
    mesh.solid(pos, tri, rgb, finish, side=side, crease=crease)


# --- sheets ------------------------------------------------------------------


@dataclass
class Area:
    """Polygon on a chart with its own finish, sunk `depth` below the surface; its points on `low` lie `deep` below, or are `dim` times as bright."""

    loop: np.ndarray
    finish: int
    rgb: tuple
    depth: float = 0.0
    low: list = field(default_factory=list)
    deep: float = 0.0
    dim: float = 0.0
    wall: tuple = (MATT, BLACK)
    hole: str = ""
    grid: bool = True


class Sheet:
    """One chart of the body with its areas; later areas cover earlier ones."""

    def __init__(self, surface, normal, outline, level: Level, finish=PAINT, rgb=WHITE, depth=0.0):
        self.surface, self.normal, self.level = surface, normal, level
        self.areas = [Area(ccw(outline), finish, rgb, depth)] if len(outline) > 2 else []
        self.lines: list[np.ndarray] = []
        self.masks: list[np.ndarray] = []  # polygons that later areas will cover
        self.part = BODY

    def keep(self, q, closed=False, tol=1.0):
        """The dense line `q` with only the points that this level needs, for its place and for the shine beside it."""
        p = self.surface(q)
        return q[thin(np.c_[p, self.normal(p, q) * self.level.shine], self.level.tol * tol, self.level.longest, closed)]

    def loop(self, q, tol=1.0):
        return ccw(self.keep(dense(q, closed=True), True, tol))

    def area(self, loop, finish, rgb, **more):
        self.areas.append(Area(ccw(loop), finish, rgb, **more))
        return self.areas[-1]

    def free(self, q):
        """The pieces of the line `q` on the chart that none of the `masks` will cover; each ends at the first point under one or outside."""
        over = ~inside(q, self.areas[0].loop)
        for m in self.masks:
            over |= inside(q, m)
        turns = np.diff(np.r_[0, ~over, 0])
        return [q[max(a - 1, 0) : b + 1] for a, b in zip(np.flatnonzero(turns == 1), np.flatnonzero(turns == -1)) if b - a > 1]

    def gap(self, q, wide=0.011, dim=0.1):
        """Seam along the line `q`: painted, darker towards its middle, for a real gap of 4 mm breaks into dots from a few metres."""
        for piece in self.free(dense(q)):
            c = self.keep(piece, tol=1.3)
            d = unit(np.gradient(c, axis=0))
            n = np.c_[-d[:, 1], d[:, 0]] * wide / 2
            self.lines.append(c)
            self.area(np.vstack([c + n, (c - n)[::-1]]), self.areas[0].finish, self.areas[0].rgb, low=[c], dim=dim, grid=False)

    def pane(self, loop, seal=0.012, depth=0.014, finish=GLASS, rgb=BLACK, edge=(MATT, RUBBER), grid=False):
        """A pane or lens in a sloping seal: the glass lies `depth` behind the surface."""
        out = self.loop(loop)
        inner = inset(out, seal)
        self.area(out, *edge, low=[np.vstack([inner, inner[:1]])], deep=depth, grid=False)
        return self.area(inner, finish, rgb, depth=depth, grid=grid)

    def line(self, q):
        """An edge of the mesh that carries no area: both flanks of a crease."""
        self.lines.append(self.keep(dense(q)))

    def cut(self, points, mend=0):
        """Triangles of the chart with the area of each, with more points where the normal between the corners is off (Level.mend)."""
        q, tri, area = self._cut(points, more := np.zeros((0, 2)))
        for _ in range(5 if mend else 0):
            t = tri[np.array([a.grid and not a.hole for a in self.areas])[area]]
            used = np.unique(t)
            p, n = np.zeros((2, len(q), 3))
            p[used] = self.surface(q[used])
            n[used] = self.normal(p[used], q[used])
            c = q[t].mean(1)
            off = np.linalg.norm(unit(n[t].mean(1)) - self.normal(self.surface(c), c), axis=1)
            size = np.linalg.norm(np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]]), axis=1) / 2
            more = np.vstack([more, c[off**2 * size > mend]])
            q, tri, area = self._cut(points, more)
        return q, tri, area

    def _cut(self, points, more):
        verts, edges, faces = [], [], []
        for a in self.areas:
            faces.append(list(range(len(verts), len(verts) + len(a.loop))))
            verts += a.loop.tolist()
        for l in self.lines:
            i = len(verts)
            verts += l.tolist()
            edges += [(i + j, i + j + 1) for j in range(len(l) - 1)]
        rim = [np.vstack([a.loop, a.loop[:1]]) for a in self.areas] + self.lines
        if len(points):
            keep = distance(points, rim) > 0.36 * min(self.level.grid, 0.2 if self.level.rank == 0 else 1.0)
            for a in self.areas:
                if not a.grid:
                    keep &= ~inside(points, a.loop)
            verts += points[keep].tolist()
        verts += more.tolist()
        out = delaunay_2d_cdt([Vector(v) for v in verts], edges, faces, 1, 1e-6, True)
        q = np.array([tuple(v) for v in out[0]])
        tri, area = [], []
        for f, own in zip(out[2], out[5]):
            if 0 in own:
                tri.append(f)
                area.append(max(own))
        return q, np.array(tri, int), np.array(area, int)

    def draw(self, mesh: Mesh, points=(), side=1, inwards=False, mend=0):
        q, tri, area = self.cut(points, mend)
        used = np.unique(tri)
        p, n = np.zeros((len(q), 3)), np.zeros((len(q), 3))
        p[used] = self.surface(q[used])
        n[used] = self.normal(p[used], q[used])
        self._straighten(q, p)
        flat = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
        turn = (flat * n[tri].mean(1)).sum(1) < 0
        tri[turn] = tri[turn][:, ::-1]
        if self.level.rank == 2:  # the mean over the faces round a point, or so few points give spots of light
            c, mean = q[tri].mean(1), np.zeros((len(q), 3))
            np.add.at(mean, tri, (self.normal(self.surface(c), c) * np.linalg.norm(flat, axis=1, keepdims=True))[:, None])
            mean[np.abs(p[:, 2]) < 1e-6, 2] = 0  # on the middle line both halves have the same
            n[used] = unit(mean[used])
        depth = {}
        for i, a in enumerate(self.areas):
            v = np.unique(tri[area == i])
            d = np.full(len(q), a.depth)
            if a.low and len(v):  # a slope from the edge down to `low`, also at the points that lie between the two
                ring = np.vstack([a.loop, a.loop[:1]])
                up = distance(ring, a.low) > 2e-4
                low, high = distance(q[v], a.low), distance(q[v], [ring[i : i + 2] for i in np.flatnonzero(up[1:] & up[:-1])])
                d[v] = np.where(low < 2e-4, a.deep, a.depth + (a.deep - a.depth) * high / np.maximum(high + low, 1e-9))
            depth[i] = d
            if a.hole or not len(v):
                continue
            put = np.zeros(len(q), int)
            put[v] = np.arange(len(v))
            t = put[tri[area == i]]
            pos = p[v] - n[v] * d[v, None]
            if a.dim:
                mesh.add(pos, n[v] * (-1 if inwards else 1), t, np.asarray(a.rgb) * np.where(distance(q[v], a.low) < 2e-4, a.dim, 1)[:, None], a.finish, self.part, side)
            elif a.low:
                mesh.solid(pos, t, a.rgb, a.finish, self.part, side, 30)
            elif inwards:
                mesh.add(pos, -n[v], t[:, ::-1], a.rgb, a.finish, self.part, side)
            else:
                mesh.add(pos, n[v], t, a.rgb, a.finish, self.part, side)
        self.rims: dict[str, list] = {}
        self.foot: list[tuple[float, np.ndarray]] = []
        self.walls: dict[tuple, list] = {}
        seen: dict[tuple[int, int], tuple[int, int, int]] = {}
        for f, t in enumerate(tri):
            for i, j in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                key = (min(i, j), max(i, j))
                if key not in seen:
                    seen[key] = (int(area[f]), int(i), int(j))
                    continue
                a, u, v = seen.pop(key)
                b = int(area[f])
                if a != b:
                    self._step(p, n, depth, a, b, u, v)
        for (finish, rgb), quads in self.walls.items():
            mesh.solid(np.vstack(quads), [(i + k, i + l, i + m) for i in range(0, 4 * len(quads), 4) for k, l, m in ((0, 1, 2), (0, 2, 3))], rgb, finish, self.part, side)
        for (a, i, j) in seen.values():
            if not self.areas[a].hole:
                self.foot += [(q[i], p[i] - n[i] * depth[a][i]), (q[j], p[j] - n[j] * depth[a][j])]

    def _straighten(self, q, p):
        """Points that seams and lamps add on the outline go onto its straight edges: the sheet beside it lacks them, and a crack would open. On the middle line the other half has them too."""
        a = self.areas[0].loop
        d, ends = np.roll(a, -1, 0) - a, self.surface(a)
        rel, long = q[:, None] - a, np.maximum(np.linalg.norm(d, axis=1), 1e-9)
        u = (rel * d).sum(2) / long**2
        off = np.abs(rel[:, :, 0] * d[:, 1] - rel[:, :, 1] * d[:, 0]) / long
        mid = np.abs(ends[:, 2]) < 1e-6
        i, j = np.nonzero((off < 5e-6) & (u > 1e-5) & (u < 1 - 1e-5) & ~(mid & np.roll(mid, -1)))
        p[i] = ends[j] + (np.roll(ends, -1, 0)[j] - ends[j]) * u[i, j, None]

    def _step(self, p, n, depth, a, b, i, j):
        """Wall between two areas along the edge i-j, which runs counter-clockwise round `a`."""
        A, B = self.areas[a], self.areas[b]
        if A.hole or B.hole:
            if A.hole and B.hole:
                return
            if A.hole:
                a, b, A, B, i, j = b, a, B, A, j, i
            self.rims.setdefault(B.hole, []).append((p[i] - n[i] * depth[a][i], p[j] - n[j] * depth[a][j]))
            return
        di, dj = depth[b][i] - depth[a][i], depth[b][j] - depth[a][j]
        if abs(di) < 2e-4 and abs(dj) < 2e-4:
            return
        if di + dj < 0:
            a, b, B, i, j = b, a, A, j, i
        quad = np.array([p[i] - n[i] * depth[a][i], p[i] - n[i] * depth[b][i], p[j] - n[j] * depth[b][j], p[j] - n[j] * depth[a][j]])
        if quad[:, 1].max() < 1.2 and unit(np.cross(quad[2] - quad[0], quad[3] - quad[1]))[1] < -0.6:  # looks at the road, below every eye
            return
        self.walls.setdefault((B.wall[0], tuple(B.wall[1])), []).append(quad)


def table(rows):
    """Smooth functions of the first column of the rows, which rises or falls all the way."""
    d = through(rows, 0.004)
    d = d[np.argsort(d[:, 0])]
    return lambda t: [np.interp(t, d[:, 0], d[:, i]) for i in range(1, d.shape[1])]


class Patch:
    """Right half of a shell, given by a formula `at` that takes chart points in metres to places. At the chart point `q` it looks `way`."""

    def __init__(self, at, q, way):
        self.at, self.sign = at, 1.0
        self.sign = 1.0 if float((self.normal(None, q)[0] * way).sum()) > 0 else -1.0

    def normal(self, _p, q):
        h = 1e-3
        a = self.at(q + [h, 0]) - self.at(q - [h, 0])
        b = self.at(q + [0, h]) - self.at(q - [0, h])
        return unit(np.cross(a, b)) * self.sign
