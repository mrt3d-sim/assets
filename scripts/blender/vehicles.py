"""Cars, a bus and a scooter for the road before the start view."""

from __future__ import annotations

import json
import math
import struct
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import delaunay_2d_cdt, tessellate_polygon

MATT, PAINT, GLASS, METAL, HEAD, TAIL, AMBER, DISPLAY = range(8)
BODY, FRONT_LEFT, FRONT_RIGHT, REAR_LEFT, REAR_RIGHT, EXTRA, OTHER, STEER = range(8)
POWER = 2.4  # of the rounding between side and outline: 2 is a circle, more starts softer

WHITE = (1.0, 1.0, 1.0)
BLACK = (0.012, 0.012, 0.013)
RUBBER = (0.018, 0.018, 0.019)
PLASTIC = (0.028, 0.029, 0.031)
TRIM = (0.05, 0.052, 0.055)
SEAM = (0.5, 0.5, 0.5)


@dataclass(frozen=True)
class Level:
    """How fine a level is drawn: deviation of outlines, longest edge, spacing of the points between."""

    rank: int
    tol: float
    longest: float
    grid: float
    round: int  # corners of a wheel
    shine: float = 0.0  # metres of deviation that a turn of the normal by one radian counts for


LEVELS = (Level(0, 0.0014, 0.24, 0.145, 22, 0.045), Level(1, 0.006, 0.6, 0.4, 13, 0.03), Level(2, 0.036, 2.0, 1.2, 8))


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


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


def ccw(loop):
    p = np.asarray(loop, float)
    q = np.roll(p, -1, 0)
    return p if (p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]).sum() > 0 else p[::-1]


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
    """Surface round the z axis from (radius, z) pairs that run from the front (+z) over the rim to the back."""
    a = np.linspace(-0.5 * math.pi, 1.5 * math.pi, n, endpoint=False)  # one corner lies at the bottom
    return strip([np.c_[r * np.cos(a), r * np.sin(a), np.full(n, z)] for r, z in profile[::-1]])


# --- the body ----------------------------------------------------------------


class Body:
    """Right half of a body: the side z = half(x, y) and the outline seen from the side, joined by a rounded edge.

    The outline is a spline of rows (x, y, crown, round): `crown` z^2 is how far it lies further in at z from the
    middle, `round` the radius of the edge to the side. Two charts cover the body. The wall is seen along level rays
    (front, corner, side, corner, rear; s runs along it), the lid from above (bonnet, windscreen, roof).
    """

    def __init__(self, k: dict):
        self.k = k
        self.ctrl = np.asarray(k["outline"], float)
        self.t = np.linspace(0.002, 0.998, 1400)
        self.p, self.v, _ = spline(self.ctrl, self.t)
        self.arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(self.p[:, :2], axis=0), axis=1))]
        sec, _, _ = spline(np.asarray(k["section"], float), np.linspace(0, 1, 3000))
        self.section = sec
        front, rear = self.p[:, 0].max(), self.p[:, 0].min()
        self.front, self.rear = front, rear
        c = k.get("corner", 0.5)
        self.zc = float(sec[:, 1].max()) - c
        self.xf, self.xr = front - c, rear + c
        self.radius = c
        self.s1 = self.zc
        self.s2 = self.s1 + c * math.pi / 2
        self.s3 = self.s2 + self.xf - self.xr
        self.s4 = self.s3 + c * math.pi / 2
        self.s5 = self.s4 + self.zc
        n = unit(np.c_[self.v[:, 1], -self.v[:, 0]])
        lean = np.degrees(np.arctan2(n[:, 1], n[:, 0]))
        self.t0 = float(np.interp(self.arc[np.argmax(lean > k.get("nose", 48))], self.arc, self.t))
        back = np.argmax((lean > 180 - k.get("tail", 48)) & (self.p[:, 0] < 0))
        self.t1 = float(self.t[back])
        self._tables()

    # side ------------------------------------------------------------

    def half(self, x, y):
        k = self.k
        belt = k["belt"]
        rise = np.interp(x, [r[0] for r in belt], [r[1] for r in belt]) * smooth((y - 0.35) / 0.5)
        w = np.interp(y - rise, self.section[:, 0], self.section[:, 1])
        a, reach, power, low, high = k["front"]
        w = w - np.interp(y, [0.6, 1.2], [low, high]) * np.clip((x - a) / reach, 0, None) ** power
        a, reach, power, low, high = k["back"]
        w = w - (low + (high - low) * smooth((y - 0.85) / 0.45)) * np.clip((a - x) / reach, 0, None) ** power
        for xa, ya, xb, yb, h, below, above, fade in k["creases"]:
            d = y - (ya + (x - xa) * (yb - ya) / (xb - xa))
            e = np.sqrt(d * d + 0.004**2) - 0.004
            here = smooth((xa - x) / fade) * smooth((x - xb) / fade)
            w = w + h * here * np.exp(-e / np.where(d < 0, below, above))
        r = k["arch"]
        for ax in k["axles"]:
            rho = np.hypot(x - ax, y - k["tyre"][0] - k["arch_up"])
            lip = np.clip(rho - r, 0, None)
            w = w + k["flare"] * np.exp(-((lip / k["flare_wide"]) ** 2)) + k["lip"] * smooth((0.030 - lip) / 0.008)
        return w

    # outline ---------------------------------------------------------

    def foot(self, x, y, t=None):
        """Distance to the outline, crown, round and parameter of the nearest place on it; `t` is where to look."""
        q = np.c_[x, y]
        if t is None:
            t = np.empty(len(q))
            sample = self.p[:, :2]
            for i in range(0, len(q), 3000):
                w = q[i : i + 3000]
                d = (w**2).sum(1)[:, None] - 2 * w @ sample.T + (sample**2).sum(1)[None]
                t[i : i + 3000] = self.t[np.argmin(d, 1)]
        for _ in range(4):
            p, v, a = spline(self.ctrl, t)
            d = p[:, :2] - q
            slope = (d * v[:, :2]).sum(1)
            bend = (v[:, :2] ** 2).sum(1) + (d * a[:, :2]).sum(1)
            t = np.clip(t - np.clip(slope / np.where(np.abs(bend) < 1e-9, 1e-9, bend), -0.002, 0.002), 0.002, 0.998)
        p, v, _ = spline(self.ctrl, t)
        n = unit(np.c_[v[:, 1], -v[:, 0]])
        return ((q - p[:, :2]) * n).sum(1), p[:, 2], p[:, 3], t

    def field(self, p, t=None):
        x, y, z = p[:, 0], p[:, 1], np.abs(p[:, 2])
        d, crown, r, t = self.foot(x, y, t)
        g = d + crown * z * z - self.dome(t, z)
        h = z - self.half(x, y)
        u, v = np.maximum(1 + h / r, 0), np.maximum(1 + g / r, 0)
        return np.where((u > 0) & (v > 0), r * ((u**POWER + v**POWER) ** (1 / POWER) - 1), np.maximum(h, g))

    def dome(self, t, z):
        """Folds of the bonnet: raised middle with a soft edge that runs back and outwards."""
        out = np.zeros_like(z)
        for x0, z0, x1, z1, h, wide in self.k.get("folds", []):
            x = np.interp(t, self.t, self.p[:, 0])
            f = np.clip((x - x0) / (x1 - x0), 0, 1)
            here = smooth((x - x1 + 0.12) / 0.24) * smooth((x0 + 0.05 - x) / 0.2)
            out = out + h * here * smooth((z0 + (z1 - z0) * f + wide / 2 - z) / wide)
        return out

    def normal(self, p, _q=None):
        h = 4e-4
        g = np.empty_like(p)
        t = self.foot(p[:, 0], p[:, 1])[3]
        for i in range(3):
            e = np.zeros(3)
            e[i] = h
            g[:, i] = self.field(p + e, t) - self.field(p - e, t)
        return unit(g)

    # charts ----------------------------------------------------------

    def ray(self, s):
        o, d = np.zeros((len(s), 2)), np.zeros((len(s), 2))  # x, z
        f, a, b, c = s < self.s1, s < self.s2, s < self.s3, s < self.s4
        a &= ~f
        b &= ~(f | a)
        c &= ~(f | a | b)
        r = ~(f | a | b | c)
        o[f], d[f] = np.c_[np.zeros(f.sum()), s[f]], (1, 0)
        q = (s[a] - self.s1) / self.radius
        o[a], d[a] = (self.xf, self.zc), np.c_[np.cos(q), np.sin(q)]
        o[b], d[b] = np.c_[self.xf - (s[b] - self.s2), np.zeros(b.sum())], (0, 1)
        q = (s[c] - self.s3) / self.radius
        o[c], d[c] = (self.xr, self.zc), np.c_[-np.sin(q), np.cos(q)]
        o[r], d[r] = np.c_[np.zeros(r.sum()), self.s5 - s[r]], (-1, 0)
        return o, d

    def wall(self, q):
        """Points on the body for chart points (s, y)."""
        s, y = q[:, 0], q[:, 1]
        o, d = self.ray(s)
        low, high = np.zeros(len(s)), np.full(len(s), self.front + 0.6)
        at = lambda h: np.c_[o[:, 0] + d[:, 0] * h, y, o[:, 1] + d[:, 1] * h]
        for _ in range(26):
            mid = (low + high) / 2
            out = self.field(at(mid)) > 0
            high = np.where(out, mid, high)
            low = np.where(out, low, mid)
        return at((low + high) / 2)

    def lid(self, q):
        """Points on the body for chart points (length along the outline, z)."""
        t = np.interp(q[:, 0], self.arc, self.t)
        z = np.abs(q[:, 1])
        c, v, _ = spline(self.ctrl, t)
        n = unit(np.c_[v[:, 1], -v[:, 0]])
        crown, r = c[:, 2], c[:, 3]
        lift = self.dome(t, z)
        h = crown * z * z - lift
        for _ in range(40):
            p = c[:, :2] - n * h[:, None]
            u = np.clip(1 + (z - self.half(p[:, 0], p[:, 1])) / r, 0, 0.98)
            h = crown * z * z - lift + r * (1 - (1 - u**POWER) ** (1 / POWER))
        return np.c_[p, z]

    def edge(self, t):
        """Where lid and wall meet at `t`: the middle of the rounded edge."""
        c, v, _ = spline(self.ctrl, t)
        n = unit(np.c_[v[:, 1], -v[:, 0]])
        g = c[:, 3] * (2 ** (-1 / POWER) - 1)
        z = np.full(len(t), 0.6)
        for _ in range(40):
            p = c[:, :2] + n * (g - c[:, 2] * z * z + self.dome(t, z))[:, None]
            z = self.half(p[:, 0], p[:, 1]) + g
        return np.c_[p, z]

    def chart_s(self, p):
        """Place along the wall of points on it."""
        x, z = p[:, 0], p[:, 2]
        s = self.s2 + self.xf - x
        s = np.where(x > self.xf, np.where(z < self.zc, z, self.s1 + self.radius * np.arctan2(z - self.zc, x - self.xf)), s)
        return np.where(x < self.xr, np.where(z < self.zc, self.s5 - z, self.s3 + self.radius * np.arctan2(self.xr - x, z - self.zc)), s)

    def bottom(self, s):
        """Height of the lower edge along the wall."""
        side, front, rear = self.k["bottom"]
        s = np.asarray(s, float)
        return side + (front - side) * smooth((self.s2 - s) / 0.35) + (rear - side) * smooth((s - self.s3) / 0.35)

    def _tables(self):
        self.ts = np.linspace(0, self.s5, 240)
        self.ty = np.linspace(0.12, self.p[:, 1].max(), 48)
        s, y = np.meshgrid(self.ts, self.ty)
        w = self.wall(np.c_[s.ravel(), y.ravel()])
        self.tx, self.tz = w[:, 0].reshape(s.shape), w[:, 2].reshape(s.shape)

    def _row(self, table, y):
        f = np.interp(y, self.ty, np.arange(len(self.ty)))
        i = min(int(f), len(self.ty) - 2)
        return table[i] + (table[i + 1] - table[i]) * (f - i)

    def s_of(self, points):
        """Chart points from (view, a, y): 'f' and 'r' take z as seen from the front or the rear, 's' x as seen from the side."""
        out = []
        for view, a, y in points:
            if view == "s":
                if self.xr <= a <= self.xf:
                    s = self.s2 + self.xf - a
                else:
                    s = float(np.interp(-a, -self._row(self.tx, y), self.ts))
            else:
                z = self._row(self.tz, y)
                half = self.ts < (self.s2 + self.s3) / 2
                if view == "f":
                    s = a if a <= self.zc else float(np.interp(a, z[half], self.ts[half]))
                else:
                    s = self.s5 - a if a <= self.zc else float(np.interp(-a, -z[~half], self.ts[~half]))
            out.append((s, y))
        return np.array(out)

    def along(self, x):
        """Length along the outline where the lid passes x."""
        on = (self.t >= self.t0) & (self.t <= self.t1)
        return np.interp(-np.asarray(x, float), -self.p[on, 0], self.arc[on])


@dataclass
class Area:
    """Polygon on a chart with its own finish, sunk `depth` below the surface; its points on `low` lie `deep` below."""

    loop: np.ndarray
    finish: int
    rgb: tuple
    depth: float = 0.0
    low: list = field(default_factory=list)
    deep: float = 0.0
    wall: tuple = (MATT, BLACK)
    hole: str = ""
    grid: bool = True


class Sheet:
    """One chart of the body with its areas; later areas cover earlier ones."""

    def __init__(self, surface, normal, outline, level: Level, finish=PAINT, rgb=WHITE, depth=0.0):
        self.surface, self.normal, self.level = surface, normal, level
        self.areas = [Area(ccw(outline), finish, rgb, depth)] if len(outline) > 2 else []
        self.lines: list[np.ndarray] = []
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

    def gap(self, q, wide=0.005, deep=0.009, rgb=BLACK, finish=MATT):
        """Seam along the line `q`: two flanks with a dark bottom."""
        c = self.keep(dense(q), tol=1.3)
        d = unit(np.gradient(c, axis=0))
        n = np.c_[-d[:, 1], d[:, 0]] * wide / 2
        self.lines.append(c)
        self.area(np.vstack([c + n, (c - n)[::-1]]), finish, rgb, low=[c], deep=deep, grid=False)

    def pane(self, loop, seal=0.012, depth=0.014, finish=GLASS, rgb=BLACK, edge=(MATT, RUBBER), grid=False):
        """A pane or lens in a sloping seal: the glass lies `depth` behind the surface."""
        out = self.loop(loop)
        inner = inset(out, seal)
        self.area(out, *edge, low=[np.vstack([inner, inner[:1]])], deep=depth, grid=False)
        return self.area(inner, finish, rgb, depth=depth, grid=grid)

    def line(self, q):
        """An edge of the mesh that carries no area: both flanks of a crease."""
        self.lines.append(self.keep(dense(q)))

    def cut(self, points):
        """Triangles of the chart with the area of each."""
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
        out = delaunay_2d_cdt([Vector(v) for v in verts], edges, faces, 1, 1e-6, True)
        q = np.array([tuple(v) for v in out[0]])
        tri, area = [], []
        for f, own in zip(out[2], out[5]):
            if 0 in own:
                tri.append(f)
                area.append(max(own))
        return q, np.array(tri, int), np.array(area, int)

    def draw(self, mesh: Mesh, points=(), side=1, inwards=False):
        q, tri, area = self.cut(points)
        used = np.unique(tri)
        p, n = np.zeros((len(q), 3)), np.zeros((len(q), 3))
        p[used] = self.surface(q[used])
        n[used] = self.normal(p[used], q[used])
        flat = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
        turn = (flat * n[tri].mean(1)).sum(1) < 0
        tri[turn] = tri[turn][:, ::-1]
        depth = {}
        for i, a in enumerate(self.areas):
            v = np.unique(tri[area == i])
            d = np.full(len(q), a.depth)
            if a.low and len(v):
                d[v] = np.where(distance(q[v], a.low) < 2e-4, a.deep, a.depth)
            depth[i] = d
            if a.hole or not len(v):
                continue
            put = np.zeros(len(q), int)
            put[v] = np.arange(len(v))
            t = put[tri[area == i]]
            pos = p[v] - n[v] * d[v, None]
            if a.low:
                mesh.solid(pos, t, a.rgb, a.finish, self.part, side, 30)
            elif inwards:
                mesh.add(pos, -n[v], t[:, ::-1], a.rgb, a.finish, self.part, side)
            else:
                mesh.add(pos, n[v], t, a.rgb, a.finish, self.part, side)
        self.rims: dict[str, list] = {}
        self.foot: list[tuple[float, np.ndarray]] = []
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
                    self._step(mesh, p, n, depth, a, b, u, v, side)
        for (a, i, j) in seen.values():
            if not self.areas[a].hole:
                self.foot += [(q[i], p[i] - n[i] * depth[a][i]), (q[j], p[j] - n[j] * depth[a][j])]

    def _step(self, mesh, p, n, depth, a, b, i, j, side):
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
        mesh.solid(quad, [(0, 1, 2), (0, 2, 3)], B.wall[1], B.wall[0], self.part, side)


# --- cars --------------------------------------------------------------------


class Car:
    """One car from its measures `k`: the body with all that is cut into it, then the parts that stand on it."""

    def __init__(self, mesh: Mesh, level: Level, k: dict):
        self.mesh, self.k = mesh, k
        self.level = level = replace(level, **k.get("level", {}).get(level.rank, {}))
        self.body = b = Body(k)
        self.fine, self.far = level.rank == 0, level.rank == 2
        t = np.linspace(b.t0, b.t1, 900)
        self.edge = b.edge(t)
        self.edge_arc = np.interp(t, b.t, b.arc)
        self.panes = self._panes()

    # places ----------------------------------------------------------

    def view(self, v: str, points):
        """Chart points from (z, y) seen from the front or the rear, or (x, y) seen from the side."""
        return self.body.s_of([(v, a, y) for a, y in points])

    def mixed(self, points):
        return self.body.s_of(points)

    def both(self, v: str, points):
        """The same for a polygon that runs across the middle: its right half is given from top to bottom."""
        q = self.mixed([p if len(p) == 3 else (v, *p) for p in points])
        c = 0 if v == "f" else self.body.s5
        return np.vstack([q, (q * [-1, 1] + [2 * c, 0])[::-1]])

    def lid_edge(self, a):
        return np.interp(a, self.edge_arc, self.edge[:, 2])

    def across(self, x0, x1, margin, n=40):
        """Polygon on the lid from x0 back to x1 over the whole width, `margin` inside the edge."""
        a = np.linspace(self.body.along(x0), self.body.along(x1), n)
        z = self.lid_edge(a) - margin
        return np.vstack([np.c_[a, z], np.c_[a, -z][::-1]])

    # areas -----------------------------------------------------------

    def _panes(self):
        """The dark band of the side windows and the panes that its pillars leave, seen from the side."""
        w = self.k["windows"]
        line = self.edge[:, :2]
        d = unit(np.gradient(line, axis=0))
        n = np.c_[-d[:, 1], d[:, 0]]
        n = np.where(n[:, 1:] > 0, -n, n)
        top = line + n * w["margin"]
        (x0, y0), (x1, y1) = w["belt"]
        belt = lambda x: y0 + (x - x0) * (y1 - y0) / (x1 - x0) + w.get("sag", 0) * 4 * (x - x0) * (x - x1) / (x1 - x0) ** 2
        self.belt = belt
        on = (top[:, 1] > belt(top[:, 0])) & (top[:, 0] > w["top"]) & (top[:, 0] < x1)
        top = top[on]
        x = np.linspace(x0, top[0, 0], 60)
        self.band = soften(np.vstack([np.c_[x, belt(x)], top[1:]]), w.get("round", 0.03))
        inner = inset(self.band, w.get("border", 0.012))
        out = []
        for a, b in w["panes"]:
            p = clip(inner, (a[0], 1.0), (a[1], 1.5))
            p = clip(p, (b[1], 1.5), (b[0], 1.0))
            out.append(soften(p, 0.028))
        return out

    def side(self, w: Sheet, side: int) -> None:
        k, S = self.k, lambda p: self.view("s", p)
        if not self.far:
            for line in k["doors"]:
                self.seam(w, S(line))
        if not self.far:
            self.folds(w)
        if self.fine:
            if side < 0 and k.get("flap"):
                x, y = k["flap"]
                q = rounded([(x - 0.085, y - 0.08), (x + 0.085, y - 0.08), (x + 0.08, y + 0.08), (x - 0.08, y + 0.08)], 0.035)
                self.seam(w, S(np.vstack([q, q[:1]])), 0.004)
            for x, y in k["handles"]:
                cup = ccw(S(circle((0, 0), 1, 12) * [0.064, 0.037] + [x + 0.035, y]))
                floor = inset(cup, 0.016)
                w.area(cup, PAINT, WHITE, low=[np.vstack([floor, floor[:1]])], deep=0.015, grid=False)
                w.area(floor, PAINT, WHITE, depth=0.015)
        if k.get("sill") and (not self.far or k.get("cladding")):
            (f, b), r = k["axles"], k["arch"]
            w.area(w.loop(S([(f - r, k["sill"]), (b + r, k["sill"]), (b + r, 0.1), (f - r, 0.1)])), MATT, TRIM, depth=-0.006 if self.fine else 0, wall=(MATT, TRIM), grid=False)
        if not self.far:
            for q in k.get("panels", []):
                q = soften(q, 0.07)
                floor = w.loop(S(inset(q, 0.022)))
                w.area(w.loop(S(q)), PAINT, WHITE, low=[np.vstack([floor, floor[:1]])], deep=0.009 if self.fine else 0.0, grid=False)
                w.area(floor, PAINT, WHITE, depth=0.009 if self.fine else 0)
            if k.get("rail"):
                x0, x1, y = k["rail"]
                w.area(w.loop(S([(x0, y - 0.011), (x1, y - 0.011), (x1, y + 0.011), (x0, y + 0.011)])), MATT, BLACK, depth=0.012 if self.fine else 0, grid=False)
        if self.far:
            w.area(w.loop(S(self.band), 0.6), GLASS, BLACK)
        elif k["windows"]["panes"]:
            w.area(w.loop(S(self.band)), MATT, BLACK)
            if self.fine and k["windows"].get("bright"):
                (x0, _), (x1, _) = k["windows"]["belt"]
                low = self.band[np.argsort(self.band[:, 0])]
                low = np.array([(x, self.belt(x) + 0.0015) for x in np.linspace(x0 + 0.04, self.band[:, 0].max() - 0.05, 40)])
                w.area(w.loop(S(np.vstack([low, (low + [0, 0.011])[::-1]]))), METAL, (0.60, 0.61, 0.63), grid=False)
            for p in self.panes:
                self.pane(w, S(p))

    def folds(self, w: Sheet) -> None:
        """Both flanks of each crease become edges of the mesh, so that the light breaks on a clean line."""
        for row in self.k["creases"]:
            x = np.linspace(row[0] - 0.25 * row[7], row[2] + 0.25 * row[7], 80)
            for d in (-0.011, 0.011):
                w.line(self.view("s", np.c_[x, crease_line(row, x) + d]))

    def seam(self, sheet: Sheet, q, wide=0.005):
        if self.fine:
            sheet.gap(q, wide)
        else:
            c = sheet.keep(dense(q))
            d = unit(np.gradient(c, axis=0))
            n = np.c_[-d[:, 1], d[:, 0]] * wide / 2
            sheet.area(np.vstack([c + n * 2.2, (c - n * 2.2)[::-1]]), PAINT, SEAM, grid=False)  # wider and lighter, or it breaks into dots

    def pane(self, sheet: Sheet, q, seal=0.012, depth=0.014, border=0.0):
        """A pane in its seal; `border` is the black print behind the edge of a glued pane."""
        if not self.fine:
            sheet.area(inset(sheet.loop(q), seal), GLASS, BLACK)
            return
        glass = sheet.pane(q, seal, depth, grid=border > 0)
        if border:
            self.after.append((sheet, glass.loop, border, depth + 0.004))

    def front(self, w: Sheet) -> None:
        k = self.k["front_end"]
        if k.get("valance") and (not self.far or k.get("bumper")):
            w.area(w.loop(self.both("f", k["valance"])), MATT, PLASTIC, grid=False)
        high = lambda g: np.ptp([p[-1] for p in g["loop"]])
        for g in [max(k["grilles"], key=high)] if self.far else k["grilles"]:
            self.grille(w, "f", g)
        if self.fine:
            for line in k["seams"]:
                w.gap(self.mixed(line))
        for f in k.get("fogs", []) if not self.far else []:
            loop = soften(self.mixed(f["loop"]), 0.018)
            w.area(w.loop(loop), MATT, PLASTIC, depth=0.028 if self.fine else 0, wall=(MATT, PLASTIC))
            if not self.far:
                self.units.append((*f["lamp"], 0.012, HEAD))
        self.lamp(w, k["lamp"])

    def grille(self, w: Sheet, v: str, g: dict) -> None:
        """Dark opening with level slats; `metal` slats are bright."""
        loop = soften(self.both(v, g["loop"]), g.get("round", 0.03))
        w.area(w.loop(loop), MATT, BLACK, depth=g["depth"] if self.fine else 0)
        if self.far:
            return
        for y, half, high, metal in g["slats"]:
            q = self.both(v, [(half, y + high / 2), (half + g.get("slant", 0) * high, y - high / 2)])
            q = w.loop(q)
            w.area(q, METAL if metal else MATT, (0.55, 0.56, 0.58) if metal else TRIM, depth=0.008 if self.fine else 0, wall=(MATT, PLASTIC), grid=False)

    def lamp(self, w: Sheet, l: dict) -> None:
        """Headlamp: a dark housing under a clear cover with bright bowls, a light strip and an indicator."""
        loop = w.loop(soften(self.mixed(l["loop"]), l.get("round", 0.02)), 1.6 if self.far else 1)
        if not self.fine:
            w.area(loop, *((HEAD, (0.08, 0.082, 0.087)) if self.far else (METAL, (0.30, 0.31, 0.33))), grid=False)
            if not self.far:
                self.units += [(*x, HEAD) for x in l["bowls"]]
            return
        w.area(loop, METAL, (0.42, 0.43, 0.45), depth=l["depth"], wall=(MATT, BLACK), grid=False)
        for strip in l["strips"]:
            w.area(w.loop(self.mixed(strip)), HEAD, WHITE, depth=l["depth"] - 0.014, wall=(METAL, (0.5, 0.5, 0.52)), grid=False)
        if l.get("amber"):
            w.area(w.loop(soften(self.mixed(l["amber"]), 0.008)), AMBER, (0.80, 0.26, 0.02), depth=l["depth"] - 0.010, grid=False)
        for x in l["bowls"]:
            self.units.append((*x, HEAD))
        self.covers.append((w, loop))

    def rear(self, w: Sheet) -> None:
        k = self.k["rear_end"]
        if k.get("valance") and (not self.far or k.get("bumper")):
            w.area(w.loop(self.both("r", k["valance"])), MATT, PLASTIC, grid=False)
        for line in k["seams"][: 9 if self.fine else 0 if self.far else 1]:
            self.seam(w, self.mixed(line))
        if k.get("recess") and self.fine:
            w.area(w.loop(soften(self.both("r", k["recess"]), 0.02)), PAINT, WHITE, depth=0.018 if self.fine else 0, wall=(PAINT, WHITE))
        for loop in k.get("reflectors", []) if self.fine else []:
            q = w.loop(soften(self.mixed(loop), 0.01))
            w.area(q, MATT, PLASTIC, grid=False)
            if not self.far:
                w.area(inset(q, 0.012), MATT, (0.30, 0.012, 0.012), depth=0.004 if self.fine else 0, grid=False)
        if k.get("window"):
            self.pane(w, soften(self.both("r", k["window"]), 0.05), 0.010, 0.006, 0.035)
        t = k["lamp"]
        loop = w.loop(soften(self.mixed(t["loop"]), t.get("round", 0.015)))
        w.area(loop, TAIL, (0.22, 0.006, 0.008), depth=0.012 if self.fine else 0, wall=(MATT, BLACK), grid=False)
        if self.far:
            return
        for q in t["bars"]:
            w.area(w.loop(self.mixed(q)), TAIL, (0.55, 0.012, 0.014), depth=0.003 if self.fine else 0, wall=(TAIL, (0.30, 0.008, 0.01)), grid=False)
        for q, finish, rgb in ((t.get("clear"), METAL, (0.62, 0.63, 0.66)), (t.get("amber"), AMBER, (0.62, 0.17, 0.015))):
            if q:
                w.area(w.loop(soften(self.mixed(q), 0.006)), finish, rgb, depth=0.006 if self.fine else 0, grid=False)

    def top(self, l: Sheet) -> None:
        k = self.k["top"]
        along = self.body.along
        if not self.far:
            a = np.linspace(along(k["bonnet"][0]), along(k["bonnet"][1]), 60)
            z = self.lid_edge(a) - k["bonnet"][2]
            self.seam(l, corner(np.c_[a, z], np.c_[np.full(60, a[-1]), np.linspace(z[-1], -0.05, 60)], 0.2))
        low, high, margin = k["windscreen"]
        if not self.far:
            cowl = self.across(k["bonnet"][0], low - 0.012, k["bonnet"][2] + 0.004)
            q = l.loop(cowl)
            front = np.abs(q[:, 0] - q[:, 0].min()) < 0.02
            l.area(q, MATT, PLASTIC, low=[q[front]], deep=0.022 if self.fine else 0)
        self.pane(l, soften(self.across(low, high, margin), 0.06), 0.008, 0.004, 0.045)
        if k.get("back"):
            low, high, margin = k["back"]
            self.pane(l, soften(self.across(high, low, margin), 0.06), 0.008, 0.004, 0.04)
        if self.fine:
            for x0, x1, m in k.get("ditches", []):
                a = np.linspace(along(x0), along(x1), 40)
                l.gap(np.c_[a, self.lid_edge(a) - m], 0.014, 0.007, RUBBER)
            for line in k.get("seams", []):
                l.gap(np.array([(along(x), z) for x, z in line]))

    # the whole car ----------------------------------------------------

    def draw(self) -> dict:
        k, body, mesh, level = self.k, self.body, self.mesh, self.level
        wall, lid, top, arc = outlines(body, level)
        for side in (1, -1):
            self.after, self.covers, self.units, self.flats = [], [], [], []
            w = Sheet(body.wall, body.normal, wall, level)
            l = Sheet(body.lid, body.normal, lid, level)
            self.side(w, side)
            self.front(w)
            self.rear(w)
            self.top(l)
            self.arch_holes(w)
            w.draw(mesh, wall_points(body, level), side)
            l.draw(mesh, lid_points(body, level), side)
            for q, finish, rgb in self.flats:
                p = body.wall(q)
                n = body.normal(p)
                p = p + n * 0.012
                mesh.solid(p, facing(p, np.array([(0, i, i + 1) for i in range(1, len(q) - 1)]), n.mean(0)), rgb, finish, side=side)
            if not self.far:
                arches(mesh, body, w, level, side)
            for sheet, loop, border, depth in self.after:
                half = self.half(sheet, loop)
                s = Sheet(sheet.surface, sheet.normal, half, level, MATT, BLACK, depth)
                s.area(s.loop(inset(dense(loop, closed=True), border)), MATT, BLACK, hole="print")
                s.draw(mesh, side=side)
            for sheet, loop in self.covers:
                Sheet(sheet.surface, sheet.normal, loop[thin(sheet.surface(loop), 0.003, 0.4, True)], level, GLASS, WHITE, 0.0015).draw(mesh, side=side)
            for v, a, y, r, deep, finish in self.units:
                self.bowl(v, a, y, r, deep, finish, side)
            mesh.casts = False
            self.mirror(side)
            if self.fine:
                for x, y in k["handles"]:
                    self.handle(x, y, side)
            mesh.casts = True
        if self.fine:
            self.cabin()
            mesh.casts = False
            self.wipers()
        self.tail()
        self.plates()
        if k.get("roof_lamp"):
            self.roof_lamp()
        mesh.casts = True
        r = k["tyre"][0]
        rear = {"tyre": k["tyre"], "rim": k["rim"], "track": k["track"], **k.get("rear_wheels", {})}
        wheels = []
        for x, w in zip(k["axles"], (k, rear)):
            for side in (-1, 1):
                wheels.append((x, r, side * w["track"]))
                proud = float(body.half(np.array([x]), np.array([r + 0.1]))[0]) + 0.012 - w["track"]
                wheel(mesh, wheels[-1], len(wheels), w["tyre"], w["rim"], level, side, proud)
        return {"wheels": [[*map(float, at), r] for at in wheels], "pipe": k["pipe"]}

    def half(self, sheet, loop):
        """The part of a polygon that lies on this half of the body."""
        if sheet.surface == self.body.lid:
            return clip(ccw(loop), (0, 0), (1, 0))
        if loop[:, 0].min() < 0:
            return clip(ccw(loop), (0, 1), (0, 0))
        if loop[:, 0].max() > self.body.s5:
            return clip(ccw(loop), (self.body.s5, 0), (self.body.s5, 1))
        return loop

    def arch_holes(self, w: Sheet) -> None:
        k = self.k
        r, y = k["arch"], k["tyre"][0] + k["arch_up"]
        a = np.linspace(-0.5, math.pi + 0.5, 90)
        for name, ax in zip(("front", "rear"), k["axles"]):
            if self.far:
                wide, c = r * 1.03 + k.get("cladding", 0), np.linspace(0, math.pi, 5)
                q = np.vstack([[(ax + wide, 0.1)], np.c_[ax + wide * np.cos(c), y + wide * np.sin(c)], [(ax - wide, 0.1)]])
                w.area(self.view("s", q), MATT, PLASTIC if k.get("cladding") else BLACK)
                continue
            if k.get("cladding"):
                wide = r + k["cladding"]
                q = self.view("s", np.c_[ax + wide * np.cos(a), y + wide * np.sin(a)])
                w.area(w.loop(np.vstack([q, [q[-1, 0], 0.05], [q[0, 0], 0.05]])), MATT, TRIM, depth=-0.006 if self.fine else 0, wall=(MATT, TRIM), grid=False)
            q = self.view("s", np.c_[ax + r * np.cos(a), y + r * np.sin(a)])
            w.area(w.loop(np.vstack([q, [q[-1, 0], 0.05], [q[0, 0], 0.05]]), 1.4), MATT, BLACK, hole=name)

    # parts on the body -------------------------------------------------

    def place(self, v, a, y):
        """Point on the wall and the direction out of it."""
        p = self.body.wall(self.mixed([(v, a, y)]))
        return p[0], self.body.normal(p)[0]

    def bowl(self, v, a, y, r, deep, finish, side) -> None:
        """Round lamp that looks ahead: bright ring, bowl and a lens in it."""
        p, n = self.place(v, a, y)
        ahead = unit(np.array([n[0], 0, n[2]]) * [1, 1, 0.45]) if v != "r" else unit(np.array([n[0], 0, n[2]]) * [1, 1, 0.45])
        x = unit(np.cross([0, 1, 0], ahead))
        turn = np.stack([x, np.cross(ahead, x), ahead])
        c = p - n * deep
        if not self.fine:
            pos, tri = lathe([(0, 0.0), (r, 0.0)], 8 if self.far else 10)
            self.mesh.solid(pos @ turn + p + n * 0.003, tri, WHITE, finish, side=side)
            return
        pos, tri = lathe([(r, 0.010), (r * 0.62, -0.010)], 8)
        self.mesh.solid(pos @ turn + c, tri, (0.72, 0.73, 0.75), METAL, side=side, crease=50)
        pos, tri = lathe([(0, 0.004), (r * 0.42, 0.001), (r * 0.64, -0.010)], 8)
        self.mesh.solid(pos @ turn + c, tri, (0.92, 0.93, 0.95), finish, side=side, crease=60)

    def handle(self, x, y, side) -> None:
        f = np.array([0, 0.12, 0.5, 0.88, 1])
        q = self.view("s", np.c_[x + 0.105 - 0.21 * f, np.full(5, y + 0.004)])
        p = self.body.wall(q)
        n = self.body.normal(p)
        path = p + n * np.array([-0.002, 0.020, 0.030, 0.022, -0.002])[:, None]
        pos, tri = loft(path, [(0.006, 0.010), (0.007, 0.0125), (0.007, 0.013), (0.007, 0.0125), (0.006, 0.010)], 6, 2.6, caps=(False, False))
        dark = self.k.get("dark_handles")
        self.mesh.solid(pos, tri, PLASTIC if dark else WHITE, MATT if dark else PAINT, side=side, crease=70)

    def mirror(self, side) -> None:
        """Housing with a full nose and a flat back, the glass in it, on a dark foot."""
        x, y = self.k["mirror"]
        p, _ = self.place("s", x, y - 0.07)
        z0 = p[2] + 0.05
        y += 0.035
        if self.far:
            pos, tri = loft([(x, y, z0), (x - 0.03, y + 0.01, z0 + 0.188)], (0.070, 0.056), 4, 40, up=(0, 1, 0), turn=math.pi / 4, caps=(False, True))
            self.mesh.solid(pos, tri, PLASTIC if self.k.get("dark_mirror") else SEAM, MATT if self.k.get("dark_mirror") else PAINT, side=side)
            return
        n = 8 if self.fine else 6
        rows = [(0.0, 0.42, 0.50), (0.022, 0.76, 0.80), (0.085, 1.0, 1.0), (0.155, 0.90, 0.92), (0.190, 0.62, 0.66), (0.203, 0.30, 0.34)]
        if not self.fine:
            rows = [rows[0], rows[2], (0.203, 0.62, 0.66)]
        rings = []
        for dz, deep, high in rows:
            q = ring(n, 0.092 * deep, 0.076 * high, 2.3, math.pi / n)
            rings.append(np.c_[x + np.maximum(q[:, 0], -0.024) - 0.16 * dz, y + q[:, 1] + 0.06 * dz, np.full(n, z0 + dz)])
        pos, tri = strip(rings, True, (True, True))
        tri = outward(pos, tri)
        under = np.isin(tri % n, [i for i in range(n) if q[i, 1] < -0.5 * abs(q[:, 1]).max()]).all(1)
        if self.k.get("dark_mirror"):
            under[:] = True
        self.mesh.solid(pos, tri[~under], WHITE, PAINT, side=side, crease=70)
        if under.any():
            self.mesh.solid(pos, tri[under], PLASTIC, MATT, side=side, crease=70)
        if not self.fine:
            return
        glass = np.array([(-0.050, 0.030), (0.050, 0.022), (0.058, 0.090), (0.050, 0.158), (0.0, 0.172), (-0.040, 0.160), (-0.052, 0.10)])
        back = np.array([[x - 0.0265 - 0.16 * b, y + a + 0.06 * b, z0 + b] for a, b in glass])
        t = facing(back, np.array([(0, i, i + 1) for i in range(1, len(back) - 1)]), np.array([-1.0, 0, 0]))
        self.mesh.solid(back, t, (0.55, 0.57, 0.60), METAL, side=side)
        a = np.array([x + 0.005, y - 0.090, p[2] - 0.02])
        b = np.array([x - 0.004, y - 0.050, z0 + 0.055])
        pos, tri = loft([a, b], [(0.034, 0.016), (0.036, 0.018)], 6, 2.5, up=(0, 1, 0), caps=(False, False))
        self.mesh.solid(pos, tri, PLASTIC, MATT, side=side, crease=60)

    def wipers(self) -> None:
        low = self.body.along(self.k["top"]["windscreen"][0])
        lid = lambda a, z: self.body.lid(np.array([[a, z]]))[0] * [1, 1, 0] + [0, 0, z]
        for pivot, z0, z1 in self.k["wipers"]:
            ends = [lid(low + 0.045, z0), lid(low + 0.050, (z0 + z1) / 2), lid(low + 0.060, z1)]
            n = self.body.normal(np.array(ends))
            self.rod(np.array(ends) + n * 0.012, (0.006, 0.011), BLACK, up=n[1])
            s = lid(low - 0.045, pivot)
            self.rod([s + [0, 0.010, 0], s * 0.4 + ends[1] * 0.6 + [0, 0.036, 0], ends[1] + n[1] * 0.024], [(0.011, 0.008), (0.008, 0.006), (0.006, 0.005)], BLACK, up=n[1])

    def rod(self, path, sizes, rgb, up=(0, 1, 0), finish=MATT, side=1, caps=(True, True)) -> None:
        pos, tri = loft(path, sizes, 4, 2, up=up, turn=math.pi / 4, caps=caps)
        self.mesh.solid(pos, tri, rgb, finish, side=side)

    def tail(self) -> None:
        """Spoiler over the rear window with the third brake light, wiper and aerial."""
        k = self.k.get("tail_parts", {})
        body, mesh = self.body, self.mesh
        end = self.edge_arc[-1]
        if k.get("spoiler") and self.fine:
            deep, drop, half = k["spoiler"]
            f = np.array([-1, -0.96, -0.80, -0.4, 0, 0.4, 0.80, 0.96, 1])
            z = f * half
            at = lambda back: body.lid(np.c_[np.full(9, end - back), np.abs(z)]) * [1, 1, 0] + np.c_[np.zeros((9, 2)), z]
            top, lip = at(0.13), at(0.0)
            out = unit(lip.mean(0) - top.mean(0)) * [1, 1, 0]
            far = lip + (out * deep + [0, drop, 0]) * np.array([0.25, 0.72, 1, 1, 1, 1, 1, 0.72, 0.25])[:, None]
            rows = [top - [0, 0.003, 0], (top + lip) / 2 + [0, 0.007, 0], far, far - [-0.006, 0.022, 0], lip - [-0.01, 0.055, 0]]
            pos, tri = strip(np.stack(rows, 1), True, (True, True))
            tri = outward(pos, tri)
            under = np.isin(tri % 5, (3, 4)).all(1) & (tri.max(1) < 45)
            mesh.solid(pos, tri[~under], WHITE, PAINT, crease=50)
            mesh.solid(pos, tri[under], PLASTIC, MATT)
            q = np.array([far[3], far[5], far[5], far[3]]) - np.array([(-0.0015, 0.005, 0), (-0.0015, 0.005, 0), (-0.0045, 0.018, 0), (-0.0045, 0.018, 0)]) - [0.003, 0, 0]
            mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([-1.0, 0, 0])), (0.40, 0.01, 0.012), TAIL)
        if self.k.get("rails") and not self.far:
            x = np.linspace(*self.k["rails"], 7)
            a = body.along(x)
            z = self.lid_edge(a) - 0.055
            p = body.lid(np.c_[a, z]) + np.array([0.0, 1, 0]) * (np.array([0.0, 0.034, 0.040, 0.041, 0.040, 0.034, 0.0]) - 0.002)[:, None]
            for side in (1, -1):
                self.rod(p if self.fine else p[[0, 1, 5, 6]], (0.017, 0.014), (0.36, 0.365, 0.375), side=side, caps=(False, False))
        if k.get("wiper") and self.fine:
            z0, y0, z1, y1 = k["wiper"]
            p = body.wall(self.view("r", [(z0, y0), (z1, y1)]))
            q = np.array([p[0] + [-0.018, 0, 0], p[1] * 0.7 + p[0] * 0.3 + [-0.034, 0, 0], p[1] + [-0.012, 0, 0]])
            self.rod(q, [(0.020, 0.012), (0.009, 0.010), (0.006, 0.006)], BLACK)
        if k.get("aerial"):
            p = body.lid(np.array([[body.along(k["aerial"]), 0.0]]))[0]
            fin = [p + [0.07 - 0.13 * f, 0.058 * f**1.4 - 0.004, 0] for f in (0, 0.4, 0.8, 1)]
            if not self.fine:
                q = np.array([fin[0], fin[3], fin[3] * [1, 0, 1] + [0, p[1] - 0.004, 0]])
                for way in (1.0, -1.0):
                    mesh.solid(q, facing(q, np.array([(0, 1, 2)]), np.array([0, 0, way])), WHITE, PAINT)
                return
            pos = np.vstack([[q + [0, 0, 0] for q in fin], [[q[0], p[1] - 0.004, w] for q, w in zip(fin, (0.004, 0.018, 0.020, 0.014))]])
            t = [(i, i + 1, 4 + i + 1) for i in range(3)] + [(i, 4 + i + 1, 4 + i) for i in range(3)]
            for side in (1, -1):
                mesh.solid(pos, facing(pos, np.array(t), np.array([0, 0.3, 1.0])), WHITE, PAINT, side=side, crease=70)
                back = np.array([fin[3], pos[7], pos[7] * [1, 1, 0]])
                mesh.solid(back, facing(back, np.array([(0, 1, 2)]), np.array([-1.0, 0, 0])), WHITE, PAINT, side=side)

    def roof_lamp(self) -> None:
        """Plain white lamp of a taxi, with round edges, on a dark foot."""
        x, half, deep, high = self.k["roof_lamp"]
        y = self.body.lid(np.array([[self.body.along(x), 0.0]]))[0, 1]
        n = 12 if self.fine else 8 if not self.far else 4
        rows = [(-0.01, 1.0, 1.0), (0.018, 1.0, 1.0), (0.022, 0.96, 0.92), (high * 0.72, 0.90, 0.72), (high * 0.93, 0.80, 0.50), (high, 0.60, 0.22)]
        if not self.fine:
            rows = [(-0.03, 1.0, 1.0), (high * 0.95, 0.80, 0.60)] if self.far else [rows[0], rows[3], rows[5]]
        rings = [np.c_[(q := ring(n, half * a, deep * b, 40 if self.far else 3.2, math.pi / n))[:, 1] + x, np.full(n, y + h), q[:, 0]] for h, a, b in rows]
        pos, tri = strip(rings, True, (False, True))
        foot = tri.max(1) < 2 * n if self.fine else np.zeros(len(tri), bool)
        tri = facing(pos, tri, None, c=np.array([x, y + high * 0.3, 1e-6]), away=True)
        self.mesh.solid(pos, tri[~foot], (0.80, 0.80, 0.78), MATT, EXTRA, crease=50)
        if foot.any():
            self.mesh.solid(pos, tri[foot], PLASTIC, MATT, EXTRA, crease=50)

    def plates(self) -> None:
        """Blank plates in black frames."""
        for v, y, out, lean in self.k["plates"]:
            p, _ = self.place(v, 0.0, y)
            d = 1 if v == "f" else -1
            if not self.fine:  # the coarse body lies up to `tol` beside the formula
                tree = BVHTree.FromPolygons(np.vstack(self.mesh.rows)[:, :3].tolist(), np.vstack(self.mesh.tris).tolist())
                hits = [tree.ray_cast(Vector((p[0] + d, y + b, a)), Vector((-d, 0, 0)), 2)[0] for a in (0, 0.11, 0.215) for b in (-0.0675, 0, 0.0675)]
                out = max(out, *(d * (c.x - p[0]) + lean * (c.y - y) + 0.002 for c in hits if c))
            for half, high, off, rgb in ((0.225, 0.0775, 0.0, BLACK), (0.215, 0.0675, 0.003, (0.78, 0.78, 0.77))):
                if self.far and not off:
                    continue
                q = np.array([(-half, -high), (half, -high), (half, high), (-half, high)])
                if self.fine:
                    cut = 0.006
                    q = np.vstack([[c - np.sign(c) * [cut, 0], c - np.sign(c) * [0, cut]][:: 1 if c[0] * c[1] > 0 else -1] for c in q])
                    q = ccw(q[np.argsort(np.arctan2(q[:, 1] * half / high, q[:, 0]))])
                face = np.c_[p[0] + d * (out + off) - d * lean * q[:, 1], y + q[:, 1], q[:, 0]]
                t = np.array([(0, i, i + 1) for i in range(1, len(q) - 1)])
                self.mesh.solid(face, facing(face, t, np.array([d, 0, 0.0])), rgb, MATT)
                if self.fine and not off:
                    pos, tri = strip([face, face - [d * 0.02, 0, 0]])
                    self.mesh.solid(pos, facing(pos, tri, None, c=face.mean(0)), rgb, MATT)

    # inside --------------------------------------------------------------

    def cabin(self) -> None:
        """What one sees through the glass: lining, dashboard, wheel, seats and the driver on the right."""
        k, body, mesh = self.k, self.body, self.mesh
        c = k["cabin"]
        grey, dark = (0.055, 0.053, 0.050), (0.022, 0.022, 0.023)
        rough = Level(0, 0.012, 0.6, 0.4, 8)
        x0, x1 = c["from"], c["to"]
        a = self.view("s", [(x1, 0.45), (x0, 0.45)])
        on = (self.edge[:, 0] < x1 + 0.12) & (self.edge[:, 0] > x0)
        top3 = self.edge[on]
        q = np.c_[body.chart_s(top3), top3[:, 1]]
        loop = np.vstack([a, q[::-1]])
        keep = thin(body.wall(loop), 0.01, 0.5, True)
        arc = self.edge_arc[on]
        for side in (1, -1):
            s = Sheet(body.wall, body.normal, loop[keep], rough, MATT, grey, 0.03)
            for p in self.panes:
                s.area(s.loop(self.view("s", p)), MATT, grey, hole="pane")
            s.draw(mesh, side=side, inwards=True)
            roof = np.vstack([np.c_[arc, top3[:, 2]], [[arc[-1], 0], [arc[0], 0]]])
            s = Sheet(body.lid, body.normal, roof[thin(body.lid(roof), 0.01, 0.5, True)], rough, MATT, (0.20, 0.195, 0.185), 0.03)
            low, high, margin = k["top"]["windscreen"]
            s.area(s.loop(self.half(s, soften(self.across(low, high, margin + 0.03), 0.06))), MATT, grey, hole="pane")
            s.draw(mesh, side=side, inwards=True)
        w = c["half"]
        floor = np.array([(x0, 0.36, -w), (x1 + 0.2, 0.36, -w), (x1 + 0.2, 0.36, w), (x0, 0.36, w)])
        mesh.solid(floor, facing(floor, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 1.0, 0])), dark, MATT)
        dash = np.array(c["dash"])
        half = np.array([1, 1, 1, 1, 1, 1.0]) * (w - 0.03)
        pos, tri = strip([np.c_[dash, -half[: len(dash)]], np.c_[dash, half[: len(dash)]]], closed=False)
        mesh.solid(pos, facing(pos, tri, None, c=np.array([dash[:, 0].max(), dash[:, 1].min(), 0]), away=True), dark, MATT, crease=60)
        for a, b, y in [c["shelf"]] if c.get("shelf") else []:
            q = np.array([(a, y, -w + 0.1), (b, y, -w + 0.1), (b, y, w - 0.1), (a, y, w - 0.1)])
            mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 1.0, 0])), dark, MATT)
        if c.get("back"):
            q = np.array([(c["back"], 0.36, -w - 0.05), (c["back"], 0.36, w + 0.05), (c["back"], 1.80, w - 0.08), (c["back"], 1.80, -w + 0.08)])
            mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([1.0, 0, 0])), grey, MATT)
        for x, y, z, wide, lean in c["seats"]:
            seat(mesh, x, y, z, wide, lean)
        x, y, z, wide, lean = c["seats"][0]
        steering_wheel(mesh, *c["wheel"], z)
        driver(mesh, x, y, z, lean, c["wheel"])


def outlines(body: Body, level: Level):
    """Outlines of both charts of the right half. They share the points of their common edge."""
    d = np.linspace(body.t0, body.t1, 900)
    seam3 = body.edge(d)
    arc = np.interp(d, body.t, body.arc)
    end = lambda a, z: np.c_[np.full(120, a), np.linspace(0, z, 120)]
    rim = corner(end(arc[0], seam3[0, 2]), np.c_[arc, seam3[:, 2]], body.k.get("round_front", 0.18))
    rim = corner(rim, end(arc[-1], seam3[-1, 2])[::-1], 0.06)
    top3 = body.lid(rim)
    keep = thin(np.c_[top3, body.normal(top3) * level.shine], level.tol, level.longest)
    mid = np.c_[np.linspace(arc[-1], arc[0], 300), np.zeros(300)]
    mid = mid[thin(body.lid(mid), level.tol, level.longest)]
    lid = np.vstack([rim[keep], mid[1:-1]])
    top3 = top3[keep]
    top = np.c_[body.chart_s(top3), top3[:, 1]]
    s = np.linspace(0, body.s5, 900)
    low = np.c_[s, body.bottom(s)]
    low = low[thin(body.wall(low), level.tol * 1.5, level.longest)]

    def middle(s, y0, y1):
        q = np.c_[np.full(200, s), np.linspace(y0, y1, 200)]
        return q[thin(body.wall(q), level.tol / 2, level.longest)][1:-1]

    wall = np.vstack([low, middle(body.s5, low[-1, 1], top[-1, 1]), top[::-1], middle(0.0, top[0, 1], low[0, 1])])
    return wall, lid, top, arc


def crease_line(row, x):
    xa, ya, xb, yb = row[:4]
    return ya + (np.asarray(x, float) - xa) * (yb - ya) / (xb - xa)


def wall_points(body: Body, level: Level) -> np.ndarray:
    """Points between the outlines: closer where the plan or the section bends; the rows run along the creases."""
    s = np.linspace(0, body.s5, 700)
    plan = body.wall(np.c_[s, np.full(700, 0.62)])
    pick = thin(plan, level.tol * 2, level.grid * 1.2)
    mid = -0.1
    y = np.linspace(0.16, body.p[:, 1].max(), 500)
    rows = y[thin(np.c_[y, body.half(np.full(500, mid), y), np.zeros(500)], level.tol, level.grid * 1.1)]
    lines = sorted(body.k["creases"], key=lambda r: crease_line(r, mid))
    if level.rank == 2:
        rows = np.array([0.74])  # one row at the widest place of a car
    if level.rank == 0:
        near = np.concatenate([crease_line(r, mid) + np.array([-0.055, 0.045]) for r in lines]) if lines else rows[:0]
        rows = np.sort(np.r_[rows[np.abs(rows[:, None] - near[None]).min(1) > 0.03] if lines else rows, near])
    anchors = [body.section[0, 0], *(crease_line(r, mid) for r in lines), 1.75]
    out = []
    for c, x in zip(s[pick], plan[pick, 0]):
        move = [0, *(crease_line(r, np.clip(x, min(r[0], r[2]) - 0.3, max(r[0], r[2]) + 0.3)) - crease_line(r, mid) for r in lines), 0]
        out.append(np.c_[np.full(len(rows), c), rows + np.interp(rows, anchors, move)])
    return np.vstack(out)


def lid_points(body: Body, level: Level) -> np.ndarray:
    on = (body.t >= body.t0) & (body.t <= body.t1)
    cols = body.arc[on][thin(body.p[on, :2], level.tol * 1.5, level.grid * 1.4)]
    n = max(2, round(0.85 / (level.grid * 1.2)))
    a, b = np.meshgrid(cols, np.arange(1, n + 1) * 0.85 / n)
    return np.c_[a.ravel(), b.ravel()]


def arches(mesh: Mesh, body: Body, w: Sheet, level: Level, side: int) -> None:
    """Lip and dark liner of each wheel arch, then the closed underside of this half."""
    k = body.k
    y0 = k["tyre"][0] + k["arch_up"]
    feet = []
    for name, ax in zip(("front", "rear"), k["axles"]):
        pts = np.array(list({tuple(np.round(p, 5)): p for e in w.rims[name] for p in e}.values()))
        ang = np.arctan2(pts[:, 1] - y0, pts[:, 0] - ax)
        a = pts[np.argsort(np.where(ang < -math.pi / 2, ang + 2 * math.pi, ang))]
        axis = np.array([ax, y0, 0])
        out = a
        if level.rank == 0:
            lip = a - [0, 0, k["lip_deep"]]
            pos, tri = strip([a, lip], closed=False)
            mesh.solid(pos, facing(pos, tri, None, c=axis), TRIM if k.get("cladding") else WHITE, MATT if k.get("cladding") else PAINT, side=side, crease=50)
            out = lip + unit((lip - axis) * [1, 1, 0]) * 0.010
        well = np.c_[out[:, :2], np.full(len(out), k["well"])]
        pos, tri = strip([out, well], closed=False)
        mesh.solid(pos, facing(pos, tri, None, c=axis), BLACK, MATT, side=side, crease=50)
        n = len(well)
        cap = np.vstack([well, [[ax, well[:, 1].min(), k["well"]]]])
        mesh.add(cap, np.tile([0, 0, 1.0], (n + 1, 1)), [(n, i, i + 1) for i in range(n - 1)], BLACK, MATT, side=side)
        feet.append([out[0], well[0], well[-1], out[-1]])
    low = {tuple(np.round(q, 5)): p for q, p in w.foot if 0 <= q[0] <= body.s5 and abs(q[1] - body.bottom(q[:1])[0]) < 0.004}
    line = [p for _, p in sorted(low.items(), key=lambda i: i[0])]
    under = [line[0] * [1, 1, 0], *line, line[-1] * [1, 1, 0]]
    for foot, ax in zip(feet, k["axles"]):
        i = next(i for i, p in enumerate(under) if i and p[0] < ax and p[2] > 0.3)
        under[i:i] = foot
    pts = np.array(under)
    tri = np.array(tessellate_polygon([[Vector((p[0], p[2], 0)) for p in pts]]))
    mesh.add(pts, np.tile([0, -1.0, 0], (len(pts), 1)), facing(pts, tri, np.array([0, -1.0, 0])), BLACK, MATT, side=side)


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


# --- wheels, seats, people ----------------------------------------------------


def wheel(mesh: Mesh, at, part: int, tyre, style, level: Level, side: int, proud: float) -> None:
    """Tyre, rim with spokes, disc; built with its outer face to +z. The coarsest one stands `proud` of its middle, in front of the dark arch."""
    r, w, rim = tyre
    h = w / 2
    n = level.round
    centre = np.array([at[0], at[1], abs(at[2])])

    def put(pos, tri, rgb, finish, crease=40.0):
        mesh.solid(np.asarray(pos) + centre, tri, rgb, finish, part, side, crease)

    mean = {"steel": 0.15, "hub": 0.25, "dish": 0.18}.get(style, 0.16) * np.array([1, 1.01, 1.05])  # colour of the whole rim from afar
    if level.rank < 2:  # one sees the back of the wheels under the bumpers
        pos, tri = lathe([(r, -h * 0.85), (0, -h * 0.8)], n)
        put(pos, tri, BLACK, MATT)
    if level.rank == 1:
        pos, tri = lathe([(rim, h * 0.9), (r, h * 0.7), (r, -h * 0.85)], n)
        put(pos, tri, RUBBER, MATT)
        if isinstance(style, str):
            pos, tri = lathe([(0, h * (0.5 if style == "dish" else 0.9)), (rim, h * 0.9)], n)
            put(pos, tri, mean, MATT)
            return
        pos, tri = lathe([(0, h * 0.55), (rim, h * 0.9)], n)
        put(pos, tri, (0.05, 0.05, 0.052), MATT)
        for a, b in spoke_lines(style, rim):
            s = unit(np.array([a[1] - b[1], b[0] - a[0]]))
            thin_, wide = style[3]
            q = np.array([(*(c + s * o), h * z) for c, z, o in ((a, 0.80, -thin_), (b, 0.93, -wide), (b, 0.93, wide), (a, 0.80, thin_))])
            put(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 0, 1.0])), (0.44, 0.45, 0.47), MATT)
        return
    if level.rank == 2:
        pos, tri = lathe([(r, proud), (r, -h)], n)
        put(pos, tri, RUBBER, MATT)
        for radius, m, z, rgb in ((r, n, proud, RUBBER), (rim * 1.06, 6, proud + 0.01, mean)):
            q = np.c_[circle((0, 0), radius, m) @ np.array([[0, -1.0], [1.0, 0]]), np.full(m, z)]
            put(q, facing(q, np.array([(0, i, i + 1) for i in range(1, m - 1)]), np.array([0, 0, 1.0])), rgb, MATT)
        return
    pos, tri = lathe([(rim + 0.004, h * 0.76), (rim + 0.022, h * 0.96), (r - 0.040, h), (r - 0.008, h * 0.88), (r, h * 0.62), (r, -h * 0.85)], n)
    put(pos, tri, RUBBER, MATT, 60)
    pos, tri = lathe([(rim + 0.006, h * 0.74), (rim - 0.004, h * 0.82), (rim - 0.013, h * 0.72)], n)
    put(pos, tri, (0.62, 0.63, 0.65), METAL, 60)
    if style in ("hub", "dish"):
        truck_rim(put, rim, h, style == "dish")
        return
    pos, tri = lathe([(rim - 0.013, h * 0.72), (rim - 0.022, h * 0.0)], n)
    put(pos, tri, (0.06, 0.06, 0.063), METAL)
    pos, tri = lathe([(0, h * 0.12), (rim * 0.70, h * 0.12)], 14)
    put(pos, tri, (0.20, 0.20, 0.21), METAL, 30)
    pos, tri = lathe([(rim * 0.70, h * 0.0), (rim - 0.010, h * 0.0)], 14)
    put(pos, tri, BLACK, MATT)
    spokes(put, rim, h, style)


def spoke_lines(style, rim):
    """Inner and outer end of each spoke; `near` and `far` spread the two of a pair at the hub and at the rim."""
    count, near, far, _ = style
    for i in range(count):
        t = 2 * math.pi * i / count if not near and not far else 2 * math.pi * (i // 2) / (count // 2)
        turn = 1 if i % 2 else -1
        a, b = t + turn * near, t + turn * far
        yield np.array([math.cos(a), math.sin(a)]) * 0.050, np.array([math.cos(b), math.sin(b)]) * (rim - 0.010)


def spokes(put, rim, h, style) -> None:
    """Hub with five nuts and either spokes with a bright face and dark flanks, or a pressed steel disc with holes."""
    silver, flank = (0.46, 0.47, 0.49), (0.045, 0.046, 0.049)
    if style == "steel":
        pos, tri = lathe([(0, h * 0.62), (0.050, h * 0.60), (0.075, h * 0.40), (rim * 0.62, h * 0.52), (rim * 0.86, h * 0.44), (rim - 0.012, h * 0.60)], 16)
        put(pos, tri, (0.20, 0.205, 0.215), MATT, 50)
        for i in range(10):
            a = 2 * math.pi * i / 10
            q = circle((0, 0), 1, 6) * [0.011, 0.017]
            c, d = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
            face = np.array([[*(c * (rim * 0.78 + u) + d * v), h * 0.485 - 0.35 * u] for u, v in q])
            put(face, facing(face, np.array([(0, k, k + 1) for k in range(1, 5)]), np.array([0, 0, 1.0])), BLACK, MATT)
    else:
        thin_, wide = style[3]
        for inner, outer in spoke_lines(style, rim):
            s = unit(np.array([inner[1] - outer[1], outer[0] - inner[0]]))
            rows = []
            for c, half, z in ((inner, thin_, 0.62), (outer, wide, 0.74)):
                rows.append([(*(c + s * o), h * (z - d)) for o, d in ((half + 0.008, 0.36), (half, 0), (-half, 0), (-half - 0.008, 0.36))])
            pos, tri = strip(rows, closed=False)
            tri = facing(pos, tri, np.array([0, 0, 1.0]))
            face = np.isin(tri % 4, (1, 2)).all(1)
            put(pos, tri[face], silver, MATT)
            put(pos, tri[~face], flank, METAL)
        pos, tri = lathe([(0, h * 0.74), (0.027, h * 0.72), (0.033, h * 0.64), (0.062, h * 0.58)], 10)
        put(pos, tri, (0.34, 0.345, 0.355), MATT, 35)
    for i in range(5):
        a = 2 * math.pi * (i + 0.5) / 5
        pos, tri = lathe([(0, h * 0.68), (0.009, h * 0.60)], 5)
        put(pos + [0.046 * math.cos(a), 0.046 * math.sin(a), 0], tri, (0.03, 0.03, 0.032), METAL, 30)


def truck_rim(put, rim, h, deep: bool) -> None:
    """Closed steel rim with ten nuts: the hub stands out in front and lies deep in the twin wheels at the rear."""
    profile = [(0, 1.02), (0.085, 1.0), (0.100, 0.80), (0.175, 0.72), (0.190, 0.50), (0.225, 0.56), (0.262, 0.86), (rim - 0.012, 0.92)]
    if deep:
        profile = [(0, 0.52), (0.095, 0.50), (0.112, 0.30), (0.180, 0.26), (0.252, 0.40), (0.264, 0.90), (rim - 0.012, 0.93)]
    pos, tri = lathe([(r, h * z) for r, z in profile], 16)
    put(pos, tri, (0.30, 0.305, 0.315), MATT, 40)
    for i in range(10):
        a = 2 * math.pi * (i + 0.5) / 10
        pos, tri = lathe([(0, 0.032), (0.016, 0.0)], 4)
        put(pos + [0.142 * math.cos(a), 0.142 * math.sin(a), h * (0.28 if deep else 0.755)], tri, (0.10, 0.10, 0.105), METAL, 30)


def blob(path, sizes, n, power, rgb, mesh, crease=60, side=1, finish=MATT, up=(0, 0, 1.0), turn=0.0, caps=(True, True)):
    pos, tri = loft(path, sizes, n, power, up=up, turn=turn, caps=caps)
    mesh.solid(pos, tri, rgb, finish, side=side, crease=crease)


def seat(mesh: Mesh, x, y, z, wide, lean) -> None:
    """Seat with its hip point at (x, y, z) and `wide` half the width; a bench has two headrests."""
    cloth = (0.030, 0.029, 0.029)
    blob([(x - 0.08, y - 0.10, z), (x + 0.32, y - 0.06, z)], [(0.075, wide), (0.060, wide * 0.95)], 6, 3.5, cloth, mesh)
    back = [(x - 0.10 - lean * h, y - 0.08 + h, z) for h in (0, 0.42, 0.60)]
    blob(back, [(0.060, wide * 0.95), (0.060, wide), (0.035, wide * 0.70)], 8, 3.5, cloth, mesh)
    for o in (0,) if wide < 0.35 else (-wide * 0.55, wide * 0.55):
        head = [(x - 0.10 - lean * h, y - 0.08 + h, z + o) for h in (0.63, 0.69, 0.78, 0.82)]
        blob(head, [(0.028, 0.09), (0.046, 0.13), (0.046, 0.125), (0.022, 0.085)], 6, 2.6, cloth, mesh, turn=math.pi / 6)


def steering_wheel(mesh: Mesh, x, y, r, tilt, z) -> None:
    d = np.array([math.cos(tilt), -math.sin(tilt), 0])
    u = np.array([math.sin(tilt), math.cos(tilt), 0])
    a = np.linspace(0, 2 * math.pi, 12, endpoint=False)
    mid = np.array([x, y, z])
    rings = []
    for t in np.linspace(0, 2 * math.pi, 3, endpoint=False):
        rr = r + 0.013 * math.cos(t)
        rings.append(mid + rr * (np.cos(a)[:, None] * u + np.sin(a)[:, None] * [0, 0, 1.0]) + d * 0.013 * math.sin(t))
    pos, tri = strip([*rings, rings[0]])
    mesh.solid(pos, tri if (np.cross(pos[tri[0, 1]] - pos[tri[0, 0]], pos[tri[0, 2]] - pos[tri[0, 0]]) @ (pos[tri[0]].mean(0) - mid - unit(pos[0] - mid) * r)) > 0 else tri[:, ::-1], RUBBER, MATT, crease=100)
    blob([mid - [0, 0, r * 0.95], mid, mid + [0, 0, r * 0.95]], [(0.010, 0.022), (0.022, 0.065), (0.010, 0.022)], 6, 2.5, RUBBER, mesh, up=u)


def driver(mesh: Mesh, x, y, z, lean, wheel_) -> None:
    """Person at the wheel, hip at (x, y, z)."""
    shirt, skin, hair = (0.085, 0.092, 0.110), (0.23, 0.125, 0.075), (0.010, 0.009, 0.008)
    at = lambda h, f=0.0: np.array([x + 0.03 - lean * h * 0.8 + f, y + h, z])
    blob([at(0.05), at(0.32), at(0.45), at(0.53)], [(0.115, 0.165), (0.125, 0.20), (0.095, 0.200), (0.050, 0.080)], 8, 2.4, shirt, mesh, 80)
    blob([at(0.50, 0.01), at(0.60, 0.02)], [(0.052, 0.05), (0.05, 0.047)], 6, 2, skin, mesh, 80)
    head = at(0.69, 0.035)
    rows = [(-0.118, 0.050, 0.040), (-0.095, 0.074, 0.056), (-0.045, 0.092, 0.070), (0.005, 0.099, 0.076), (0.060, 0.096, 0.074), (0.105, 0.070, 0.054), (0.128, 0.030, 0.024)]
    n = 10
    pos, tri = loft([head + [0, h, 0] for h, _, _ in rows], [(a, b) for _, a, b in rows], n, 2.1, up=(0, 0, 1.0))
    ahead = int(np.argmax(pos[:n, 0]))
    pos[[2 * n + ahead, 3 * n + ahead]] += [(0.026, 0.004, 0), (0.004, 0, 0)]  # nose and brow
    m = pos[tri].mean(1) - head
    top = (m[:, 1] > 0.062) | (m[:, 0] < -0.022 + 0.55 * np.clip(m[:, 1], -0.03, 0.06)) & (m[:, 1] > -0.085)
    mesh.solid(pos, tri[~top], skin, MATT, crease=90)
    mesh.solid(pos + unit(pos - head) * 0.007, tri[top], hair, MATT, crease=90)
    wx, wy, r, tilt = wheel_
    for s in (-1, 1):
        hand = np.array([wx + math.sin(tilt) * r * 0.35, wy + math.cos(tilt) * r * 0.35, z + s * r * 0.93])
        shoulder = at(0.45, 0.0) + [0, 0, s * 0.185]
        elbow = (shoulder * 0.45 + hand * 0.55) + [-0.03, -0.13, s * 0.05]
        blob([shoulder, elbow], [(0.055, 0.055), (0.040, 0.040)], 6, 2, shirt, mesh, 90, up=(0, 0.3, 1))
        blob([elbow, hand + (hand - elbow) * 0.12], [(0.038, 0.038), (0.030, 0.026)], 6, 2, skin, mesh, 90, up=(0, 0.3, 1))


FONT = {
    "A": "01110 10001 10001 11111 10001 10001 10001",
    "B": "11110 10001 10001 11110 10001 10001 11110",
    "K": "10001 10010 10100 11000 10100 10010 10001",
    "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110",
    "T": "11111 00100 00100 00100 00100 00100 00100",
}
STROKES = {
    "A": [(0, 0, 0, 5), (0.5, 6, 3.5, 6), (4, 5, 4, 0), (0, 3, 4, 3)],
    "B": [(0, 0, 0, 6), (0, 6, 3.5, 6), (0, 3, 3.5, 3), (0, 0, 3.5, 0), (4, 5, 4, 4), (4, 2, 4, 1)],
    "K": [(0, 0, 0, 6), (0.5, 2.8, 4, 6), (0.5, 3.2, 4, 0)],
    "L": [(0, 0, 0, 6), (0, 0, 4, 0)],
    "M": [(0, 0, 0, 6), (4, 0, 4, 6), (0, 6, 2, 3), (4, 6, 2, 3)],
    "O": [(0, 1, 0, 5), (4, 1, 4, 5), (0.5, 6, 3.5, 6), (0.5, 0, 3.5, 0)],
    "T": [(0, 6, 4, 6), (2, 0, 2, 6)],
}


def letters(text: str, rank: int) -> tuple[list[np.ndarray], float]:
    """Quads of a line of text in units of one dot of the display, five by seven dots a letter, and its width.

    The finest level has every dot, the next one strokes, the coarsest one dim bar for the whole line.
    """
    if rank == 2:
        wide = sum(6 if c != " " else 4 for c in text) - 2
        return [np.array([(-0.4, -0.4), (wide + 0.4, -0.4), (wide + 0.4, 6.4), (-0.4, 6.4)])], wide
    out, x = [], 0.0
    for c in text:
        if c != " " and rank == 0:
            for row, line in enumerate(FONT[c].split()):
                out += [np.array([(x + i - 0.42, 5.58 - row), (x + i + 0.42, 5.58 - row), (x + i + 0.42, 6.42 - row), (x + i - 0.42, 6.42 - row)]) for i, on in enumerate(line) if on == "1"]
        elif c != " ":
            for x0, y0, x1, y1 in STROKES[c]:
                a, b = np.array([x + x0, y0]), np.array([x + x1, y1])
                d = unit(b - a) * 0.42
                n = np.array([-d[1], d[0]])
                out.append(np.array([a - d - n, b + d - n, b + d + n, a - d + n]))
        x += 6 if c != " " else 4
    return out, x - 2


class Bus(Car):
    """City bus with doors for the raised platform on the right and one for the kerb on the left."""

    def pick(self, *by_level):
        return by_level[self.level.rank]

    def _panes(self):
        return []

    def rect(self, x0, x1, y0, y1, radius=0.03):
        return self.view("s", soften([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], radius))

    def skin(self, z, y, off=0.0):
        """Point in front of the wall at the front, `z` with its sign."""
        p, n = self.place("f", abs(z), y)
        return (p + n * off) * [1, 1, 1 if z >= 0 else -1]

    def side(self, w: Sheet, side: int) -> None:
        k, S = self.k, lambda p: self.view("s", p)
        doors, panes = k["doors"][side], k["panes"][side]
        b = self.body
        for start in (b.s1, b.s3):
            for f in self.pick((0.25, 0.50, 0.75), (0.3, 0.65), (0.5,)):
                w.line([(start + f * b.radius * math.pi / 2, 0.34), (start + f * b.radius * math.pi / 2, 2.90)])  # the corners stay round between the windows and the lamps
        for y in k["rows"] if self.fine else []:
            w.line([(b.s3, y), (b.s5, y)])  # the bend to the roof at the rear needs points in rows, or its edge is wavy
        x0, x1, y0, y1 = k["skirt"]
        w.area(w.loop(S([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])), MATT, TRIM, grid=False)
        for a, b, low, high in k["band"]:
            w.area(w.loop(self.rect(a, b, low, high, 0.04)), GLASS if self.far else MATT, BLACK, grid=False)
        if self.fine:
            for line in k["panels"]:
                self.seam(w, S(line))
        if not self.far:
            for x, y in k["markers"]:
                w.area(w.loop(self.rect(x - 0.05, x + 0.05, y - 0.024, y + 0.024, 0.01)), AMBER, (0.80, 0.24, 0.02), grid=False)
        x0, x1, y0, y1 = k["louvre"]
        if self.far:  # on the wall instead of cut into it: half the triangles
            self.flats.append((S([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]), MATT, (0.02, 0.02, 0.021)))
            self.flats += [(S([(a, low), (b, low), (b, 1.62), (a, 1.62)]), GLASS, BLACK) for a, b, low, _ in doors]
            return
        w.area(w.loop(self.rect(x0, x1, y0, y1)), MATT, BLACK, depth=0.03 if self.fine else 0, grid=False)
        if self.fine:
            for y in np.arange(y0 + 0.05, y1 - 0.06, 0.110):
                w.area(w.loop(S([(x0 - 0.015, y), (x1 + 0.015, y), (x1 + 0.015, y + 0.065), (x0 - 0.015, y + 0.065)])), MATT, TRIM, depth=0.012, wall=(MATT, BLACK), grid=False)
        for a, b, low, high in doors:
            w.area(w.loop(self.rect(a, b, low, high, 0.02)), MATT, PLASTIC, grid=False)
            if self.fine:
                self.seam(w, S([(a, low), (b, low), (b, high), (a, high), (a, low)]), 0.012)
                self.seam(w, S([((a + b) / 2, low), ((a + b) / 2, high)]), 0.012)
            for c, d in ((a, (a + b) / 2), ((a + b) / 2, b)):
                self.pane(w, self.rect(c - 0.055, d + 0.055, low + 0.10, high - 0.09))
        for a, b, low, high in panes:
            self.pane(w, self.rect(a, b, low, high, 0.05), 0.010, 0.008)
            if self.fine:
                w.area(w.loop(S([(a - 0.012, high - 0.34), (b + 0.012, high - 0.34), (b + 0.012, high - 0.318), (a - 0.012, high - 0.318)])), MATT, BLACK, depth=0.008, grid=False)

    def front(self, w: Sheet) -> None:
        k = self.k["front_end"]
        w.area(w.loop(self.both("f", k["black"]), self.pick(1, 1, 2)), GLASS if self.far else MATT, BLACK, grid=False)
        if self.far:
            self.lamp(w, k["lamp"])
            return
        self.pane(w, soften(self.both("f", k["windscreen"]), 0.06), 0.010, 0.006, 0.05)
        if self.fine:
            w.area(w.loop(soften(self.both("f", k["display"]), 0.02)), MATT, BLACK, depth=0.030, grid=False)
        w.area(w.loop(soften(self.both("f", k["panel"]), 0.05)), MATT, (0.075, 0.077, 0.082), depth=0.010 if self.fine else 0, wall=(MATT, BLACK), grid=False)
        for g in k["grilles"]:
            self.grille(w, "f", g)
        self.seam(w, self.both("f", k["seam"])[: len(k["seam"])], 0.008)
        w.area(w.loop(soften(self.mixed(k["marker"]), 0.012)), AMBER, (0.80, 0.24, 0.02), depth=-0.010 if self.fine else 0, wall=(MATT, BLACK), grid=False)
        self.lamp(w, k["lamp"])

    def rear(self, w: Sheet) -> None:
        k = self.k["rear_end"]
        self.pane(w, soften(self.both("r", k["window"]), 0.05), 0.012, 0.008, 0.04)
        if self.far:
            w.area(w.loop(self.both("r", k["bumper"]), 2), MATT, TRIM, grid=False)
            (_, top), (half, low) = k["grille"]["loop"][0], k["grille"]["loop"][-1]
            self.flats.append((self.view("r", [(0, top), (half, top), (half, low), (0, low)]), MATT, (0.02, 0.02, 0.021)))
            self.flats.append((self.mixed(k["lamp"]["loop"]), TAIL, (0.10, 0.012, 0.012)))
            return
        for line in k["seams"]:
            self.seam(w, self.mixed(line), 0.008)
        self.grille(w, "r", k["grille"])
        w.area(w.loop(self.both("r", k["bumper"])), MATT, TRIM, grid=False)
        w.area(w.loop(soften(self.mixed(k["lamp"]["loop"]), 0.03)), MATT, BLACK, depth=0.012 if self.fine else 0, grid=False)
        for z, y, r, finish in k["lamp"]["bowls"]:
            q = self.mixed([("r", z + r * math.cos(a), y + r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 12 if self.fine else 6, endpoint=False)])
            w.area(ccw(q), finish, {TAIL: (0.50, 0.010, 0.012), AMBER: (0.80, 0.24, 0.02), METAL: (0.62, 0.63, 0.66)}[finish], depth=0.002 if self.fine else 0, grid=False)

    def top(self, l: Sheet) -> None:
        for a in self.body.along(self.k["cols"]) if self.fine else []:
            l.line([(a, 0.0), (a, float(self.lid_edge(a)))])

    def draw(self) -> dict:
        extras = super().draw()
        for x0, x1, half, high, power in self.k["roof"][: 1 if self.far else 3]:
            self.hump(x0, x1, half, high, power)
        for part, text in ((EXTRA, "KOTA"), (OTHER, "BLOK M")):
            self.text(part, text)
        return extras

    def hump(self, x0, x1, half, high, power) -> None:
        """Unit on the roof: a flat box with round edges."""
        n = self.pick(12 if half > 0.5 else 8, 8, 4)
        y = self.body.lid(np.array([[self.body.along((x0 + x1) / 2), 0.0]]))[0, 1]
        rows = [(-0.05, 1.0), (high * 0.60, 0.985), (high * 0.90, 0.95), (high, 0.89)] if self.fine else [(-0.05, 1.0), (high, 0.93)]
        rings = [np.c_[(q := ring(n, (x0 - x1) / 2, half, power, math.pi / n) - np.sign(ring(n, 1, 1, power, math.pi / n)) * (1 - f) * half)[:, 0] + (x0 + x1) / 2, np.full(n, y + h), q[:, 1]] for h, f in rows]
        pos, tri = strip(rings, True, (False, True))
        self.mesh.solid(pos, outward(pos, tri), WHITE, PAINT, crease=50)

    def text(self, part: int, line: str) -> None:
        """Lit letters in the display over the windscreen, read from the front."""
        dot, low = self.k["text"]
        quads, wide = letters(line, self.level.rank)
        rgb = np.array([0.95, 0.62, 0.05]) * (0.27 if self.far else 1)  # a bar as bright as its letters
        for q in quads:
            p = [self.skin((wide / 2 - x) * dot, low + y * dot, -0.020 if self.fine else 0.006) for x, y in q]
            self.mesh.solid(p, facing(p, np.array([(0, 1, 2), (0, 2, 3)]), np.array([1.0, 0, 0])), rgb, DISPLAY, part)

    def mirror(self, side) -> None:
        """Mirror that hangs from a bent arm at the upper corner."""
        arm = np.array([(5.62, 2.80, 1.10), (5.92, 2.93, 1.24), (6.14, 2.86, 1.35), (6.19, 2.62, 1.38)])
        arm = through(arm, 0.15) if self.fine else arm[self.pick([], [0, 1, 2, 3], [0, 2])]
        self.rod(arm, self.pick((0.030, 0.026), (0.035, 0.035), (0.05, 0.05)), PLASTIC, side=side, caps=(False, False), up=(0, 0, 1.0))
        rows = [(2.66, 0.5, 0.55), (2.62, 0.92, 0.94), (2.44, 1.0, 1.0), (2.18, 0.95, 0.98), (2.13, 0.55, 0.62)]
        if not self.fine:
            rows = [(2.66, 0.9, 0.95), (2.13, 0.9, 0.95)]
        n = 8 if self.fine else 4
        pos, tri = loft([(6.19, y, 1.38) for y, _, _ in rows], [(0.055 * a, 0.115 * b) for _, a, b in rows], n, 3.2 if self.fine else 40, up=(0, 0, 1.0), turn=math.pi / n, caps=(not self.far, not self.far))
        self.mesh.solid(pos, tri, PLASTIC, MATT, side=side, crease=50)
        if self.fine:
            q = np.array([(6.133, y, z) for y, z in ((2.19, 1.285), (2.19, 1.475), (2.60, 1.475), (2.60, 1.285))])
            self.mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([-1.0, 0, 0])), (0.55, 0.57, 0.60), METAL, side=side)

    def wipers(self) -> None:
        for pivot, a, b in self.k["wipers"]:
            blade = np.array([self.skin(*a, 0.022), self.skin((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 0.024), self.skin(*b, 0.022)])
            self.rod(blade, (0.008, 0.012), BLACK, up=(1.0, 0, 0))
            self.rod([self.skin(*pivot, 0.012), (self.skin(*pivot, 0.05) + blade[1]) / 2 + [0.02, 0, 0], blade[1] + [0.014, 0, 0]], [(0.018, 0.012), (0.012, 0.010), (0.008, 0.008)], BLACK, up=(1.0, 0, 0))

    def tail(self) -> None:
        pass

    def cabin(self) -> None:
        """Lining, floor with the steps at the kerb, seats, poles, and the driver at the front on the right."""
        k, body, mesh = self.k, self.body, self.mesh
        c = k["cabin"]
        rough = Level(0, 0.02, 3.0, 3.0, 8)
        wider = lambda a, b, low, high: (a + 0.02, b - 0.02, low - 0.02, high + 0.02)
        wall, cloth, steel = (0.20, 0.20, 0.195), (0.018, 0.034, 0.075), (0.42, 0.27, 0.02)
        for side in (1, -1):
            loop = self.view("s", dense(c["lining"][side], 0.05, True))
            s = Sheet(body.wall, body.normal, loop[thin(body.wall(loop), 0.02, 3.0, True)], rough, MATT, wall, 0.045)
            for q in [self.rect(*wider(*p)) for p in k["panes"][side]] + [self.rect(*d) for d in k["doors"][side]]:
                s.area(s.loop(q), MATT, wall, hole="pane")
            s.draw(mesh, side=side, inwards=True)

        def plane(corners, way, rgb):
            q = np.array(corners, float)
            mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array(way, float)), rgb, MATT)

        for x0, x1, z0, z1, y, up, rgb in c["planes"]:
            plane([(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)], (0, up, 0), rgb)
        for x, z0, z1, y0, y1, ahead, rgb in c["cross"]:
            plane([(x, y0, z0), (x, y0, z1), (x, y1, z1), (x, y1, z0)], (ahead, 0, 0), rgb)
        for x0, x1, z, y0, y1, rgb in c["risers"]:
            plane([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)], (0, 0, -1), rgb)
        for x, z in c["seats"]:
            blob([(x - 0.20, 1.52, z), (x + 0.21, 1.545, z)], (0.032, 0.205), 4, 40, cloth, mesh, turn=math.pi / 4, caps=(False, True))
            blob([(x - 0.17, 1.54, z), (x - 0.29, 2.12, z)], [(0.036, 0.205), (0.024, 0.170)], 4, 40, cloth, mesh, turn=math.pi / 4, caps=(False, True))
        for x, z in c["poles"]:
            self.rod([(x, 1.10, z), (x, 2.93, z)], (0.022, 0.022), steel, up=(1.0, 0, 0), caps=(False, False))
        for z in (-0.52, 0.52):
            self.rod([(3.7, 2.62, z), (-5.4, 2.62, z)], (0.020, 0.020), steel, caps=(False, False))
        x, y, z, wide, lean = c["driver"]
        seat(mesh, x, y, z, wide, lean)
        steering_wheel(mesh, *c["wheel"], z)
        driver(mesh, x, y, z, lean, c["wheel"])


class Patch:
    """Right half of a shell, given by a formula `at` that takes chart points in metres to places."""

    def __init__(self, at):
        self.at = at
        q = np.array([[0.02, 0.0]])
        self.sign = 1.0
        self.probe = q

    def table(rows):
        """Smooth functions of the first column of the rows, which rises or falls all the way."""
        d = through(rows, 0.004)
        d = d[np.argsort(d[:, 0])]
        return lambda t: [np.interp(t, d[:, 0], d[:, i]) for i in range(1, d.shape[1])]

    def normal(self, p, q):
        h = 1e-3
        a = self.at(q + [h, 0]) - self.at(q - [h, 0])
        b = self.at(q + [0, h]) - self.at(q - [0, h])
        return unit(np.cross(a, b)) * self.sign


class Scooter:
    """Scooter with a flat footboard. The rider sits over the origin."""

    def __init__(self, mesh: Mesh, level: Level, k: dict):
        self.mesh, self.k = mesh, k
        self.level = replace(level, **k["level"].get(level.rank, {}))
        self.fine, self.far = level.rank == 0, level.rank == 2

    # helpers -----------------------------------------------------------

    def pick(self, *by_level):
        return by_level[self.level.rank]

    def tube(self, path, r, rgb, finish=MATT, part=BODY, side=1, n=None, caps=(False, False), step=0.03):
        """Round bar along a smooth line; at the coarser levels with fewer corners and points."""
        line = through(path, step) if len(path) > 2 and not self.far else np.asarray(path, float)
        if not self.fine and len(path) > 2:
            line = line[thin(line, self.pick(0, 0.006, 0.03), 9)]
        n = n or self.pick(6, 4, 3)
        t = line[-1] - line[0]
        up = (0, 0, 1.0) if abs(unit(t)[2]) < 0.8 else (0, 1.0, 0)
        pos, tri = loft(line, (r, r), n, 2, up=up, caps=caps)
        self.mesh.solid(pos, tri, rgb, finish, part, side, 60)

    def lump(self, path, sizes, rgb, finish=MATT, part=BODY, side=1, n=None, power=2.6, crease=50, up=(0, 1, 0), caps=(True, True)):
        """Solid through superelliptic sections of half sizes (across, along `up`)."""
        n = n or self.pick(12, 8, 4)
        pos, tri = loft(path, sizes, n, power, up=up, caps=caps, turn=math.pi / n)
        self.mesh.solid(pos, tri, rgb, finish, part, side, crease)

    def shell(self, at, outline, way, build, part=BODY, finish=PAINT, rgb=WHITE, thick=0.004, inner=True, points=True):
        """Both halves of a shell of the chart polygon `outline`; `build` cuts its areas. Its edges are thick, its inside dark."""
        patch = Patch(at)
        q = np.asarray(outline, float)
        mid = q.mean(0, keepdims=True)
        patch.sign = 1.0 if float((patch.normal(None, mid)[0] * way).sum()) > 0 else -1.0
        g = self.level.grid
        x, y = np.meshgrid(np.arange(q[:, 0].min() + g / 2, q[:, 0].max(), g), np.arange(q[:, 1].min() + g / 2, q[:, 1].max(), g))
        grid = np.c_[x.ravel(), y.ravel()] if points else np.zeros((0, 2))
        for side in (1, -1):
            s = Sheet(at, patch.normal, q[:1], self.level, finish, rgb)
            s.areas = [Area(s.loop(q), finish, rgb)]
            if build:
                build(s, side)
            s.part = part
            s.draw(self.mesh, grid, side)
            if self.fine and thick:
                for (qi, pi), (qj, pj) in zip(s.foot[::2], s.foot[1::2]):
                    if abs(pi[2]) < 1e-4 and abs(pj[2]) < 1e-4:
                        continue
                    n = patch.normal(None, np.array([qi, qj]))
                    f = np.array([pi, pi - n[0] * thick, pj - n[1] * thick, pj])
                    self.mesh.solid(f, facing(f, np.array([(0, 1, 2), (0, 2, 3)]), np.cross(pj - pi, n[0])), BLACK if inner else rgb, MATT if inner else finish, part, side)
            if inner and not self.far:
                b = Sheet(at, patch.normal, q[:1], replace(self.level, tol=self.level.tol * 2.5, shine=0.0), MATT, BLACK, thick)
                b.areas = [Area(b.loop(q), MATT, BLACK, thick)]
                b.part = part
                b.draw(self.mesh, (), side, inwards=True)

    # the whole scooter ---------------------------------------------------

    def draw(self) -> dict:
        k = self.k
        self.wheel(k["front"], FRONT_LEFT, disc=True)
        self.wheel(k["rear"], REAR_LEFT, disc=False)
        self.shield()
        self.floor()
        self.tail()
        self.seat()
        self.engine()
        self.steering()
        self.box()
        (fx, fr, _, _), (rx, rr, _, _) = k["front"], k["rear"]
        turn = math.radians(k["rake"])
        return {
            "wheels": [[fx, fr, 0.0, fr], [rx, rr, 0.0, rr]],
            "pipe": k["pipe"],
            "steer": {"at": [fx - k["offset"], fr, 0.0], "axis": [round(-math.sin(turn), 4), round(math.cos(turn), 4), 0.0]},
            "seat": k["seat"],
            "bars": k["bars"],
            "feet": k["feet"],
        }

    def axis(self, y):
        """Place of the steering axis at the height y."""
        x, r, _, _ = self.k["front"]
        return x - self.k["offset"] - math.tan(math.radians(self.k["rake"])) * (y - r)

    def wheel(self, w, part, disc) -> None:
        """Thin cast wheel with five pairs of spokes that reach the rim like a Y."""
        x, r, half, rim = w
        n = self.pick(28, 14, 8)
        put = lambda pos, tri, rgb, finish, crease=50.0, side=1: self.mesh.solid(np.asarray(pos) + [x, r, 0], tri, rgb, finish, part, side, crease)
        if self.far:
            pos, tri = lathe([(r, half * 0.8), (r, -half * 0.8)], n)
            put(pos, tri, RUBBER, MATT)
            for radius, m, z, rgb in ((r, n, half * 0.8, RUBBER), (rim * 1.06, 6, half * 0.8 + 0.004, (0.028, 0.028, 0.030))):
                q = np.c_[circle((0, 0), radius, m) @ np.array([[0, -1.0], [1.0, 0]]), np.full(m, z)]
                for side in (1, -1):
                    put(q, facing(q, np.array([(0, i, i + 1) for i in range(1, m - 1)]), np.array([0, 0, 1.0])), rgb, MATT, side=side)
            return
        tyre = [(rim, 0.62), (rim + (r - rim) * 0.34, 0.98), (rim + (r - rim) * 0.62, 0.97), (rim + (r - rim) * 0.88, 0.62), (r, 0.0)]
        if not self.fine:
            tyre = [tyre[0], tyre[2], tyre[4]]
        line = [(a, half * b) for a, b in tyre] + [(a, -half * b) for a, b in tyre[-2::-1]]
        pos, tri = lathe(line, n)
        put(pos, tri, RUBBER, MATT, 70)
        dark, bright = (0.035, 0.035, 0.037), (0.33, 0.335, 0.345)
        rims = [(rim + 0.001, 0.62), (rim - 0.008, 0.66), (rim - 0.016, 0.40), (rim - 0.016, -0.40), (rim - 0.008, -0.66), (rim + 0.001, -0.62)]
        pos, tri = lathe([(a, half * b) for a, b in (rims if self.fine else [rims[0], rims[2], rims[3], rims[5]])], n)
        put(pos, tri, dark, METAL, 40)
        for i in range(5):
            for turn in (-1, 1) if self.fine else (0,):
                a, b = 2 * math.pi * i / 5 + 0.10 * turn, 2 * math.pi * i / 5 + 0.17 * turn
                p0, p1 = np.array([math.cos(a), math.sin(a), 0]) * 0.026, np.array([math.cos(b), math.sin(b), 0]) * (rim - 0.012)
                pos, tri = loft([p0, p0 * 0.45 + p1 * 0.55, p1] if self.fine else [p0, p1], [(0.007, 0.013), (0.0055, 0.010), (0.0075, 0.012)] if self.fine else (0.012, 0.012), 4, 6, up=(0, 0, 1.0), turn=math.pi / 4, caps=(False, False))
                put(pos, tri, dark, METAL, 40)
        hub = [(0, 1.05), (0.012, 1.0), (0.030, 0.72), (0.034, 0.5), (0.034, -0.5), (0.030, -0.72), (0.012, -1.0), (0, -1.05)]
        pos, tri = lathe([(a, half * b) for a, b in (hub if self.fine else hub[1:-1:2] + [hub[-1]])], self.pick(12, 6, 4))
        put(pos, tri, bright, METAL, 40)
        z = -half - 0.004
        if disc:
            pos, tri = lathe([(0.050, z + 0.002), (0.095, z + 0.002), (0.095, z - 0.002), (0.050, z - 0.002)], self.pick(24, 12, 8))
            put(pos, tri, (0.42, 0.425, 0.435), METAL, 30)
            for i in range(20 if self.fine else 0):
                a, d = 2 * math.pi * i / 20, 0.066 if i % 2 else 0.082
                c = np.c_[circle((d * math.cos(a), d * math.sin(a)), 0.0042, 4), np.full(4, z - 0.0026)]
                put(c, facing(c, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 0, -1.0])), BLACK, MATT)
        else:
            pos, tri = lathe([(0.034, z), (0.068, z), (0.074, z + 0.03)][::-1], self.pick(18, 8, 6))
            put(pos, tri, (0.09, 0.09, 0.095), METAL, 40)

    def shield(self) -> None:
        """Front shield with a pointed nose over the lamp, open below for the wheel, and the dark inner side."""
        rows = Patch.table(self.k["shield"])
        wide = 0.40

        def at(q):
            xf, xr, zw, rise, power = rows(q[:, 1])
            u = q[:, 0] / wide * math.pi / 2
            c, z = np.abs(np.cos(u)), np.abs(np.sin(u))
            f = (c**power + z**power) ** (-1 / power)
            return np.c_[xr + (xf - xr) * f * c, q[:, 1] + rise * (q[:, 0] / wide) ** 2, np.sign(q[:, 0]) * zw * f * z]

        def cuts(s, side):
            lamp = self.k["headlamp"]
            loop = s.loop(soften(lamp["loop"], 0.010, 0.004))
            loop = np.c_[np.maximum(loop[:, 0], 0.0), loop[:, 1]]
            if self.fine:
                s.area(loop, METAL, (0.40, 0.41, 0.43), depth=0.026, wall=(MATT, BLACK), grid=False)
                self.cover = loop
                for q, finish, rgb in ((lamp["strip"], HEAD, WHITE), (lamp["amber"], AMBER, (0.80, 0.26, 0.02))):
                    s.area(s.loop(q), finish, rgb, depth=0.003, grid=False)
                for line in lamp["seams"]:
                    s.gap(line, 0.004, 0.006)
            else:
                s.area(loop, HEAD, (0.17, 0.175, 0.185), grid=False)
            s.area(s.loop(self.k["shield_trim"]), MATT, TRIM, grid=False)

        self.shell(at, self.k["shield_outline"], np.array([0.6, 0, 0.8]), cuts)
        patch = Patch(at)
        patch.sign = 1.0 if patch.normal(None, np.array([[0.2, 0.7]]))[0, 2] > 0 else -1.0
        if self.fine:
            for side in (1, -1):
                Sheet(at, patch.normal, self.cover, replace(self.level, tol=0.003), GLASS, WHITE, 0.001).draw(self.mesh, side=side)
                look = np.array([[0, 0, -1.0], [0, 1, 0], [1.0, 0, 0]])
                for bowl in self.k["headlamp"]["bowls"]:
                    p = at(np.array([bowl]))[0] - [0.032, 0, 0]
                    pos, tri = lathe([(0.026, 0.012), (0.016, 0.0)], 12)
                    self.mesh.solid(pos @ look + p, tri, (0.72, 0.73, 0.75), METAL, side=side, crease=50)
                    pos, tri = lathe([(0, 0.008), (0.012, 0.005), (0.018, -0.002)], 12)
                    self.mesh.solid(pos @ look + p, tri, (0.92, 0.93, 0.95), HEAD, side=side, crease=60)
        y = self.k["front_plate"]
        a, b = at(np.array([[0.0, y - 0.03], [0.0, y + 0.03]]))
        d = unit(unit(b - a) + [0, 0.9, 0])
        rest = [at(np.array([[0.0, y + v * 0.04 * d[1]]]))[0, 0] - v * 0.04 * d[0] for v in (-1, 0, 1)]
        self.plate(np.array([max(rest) - 0.004, y, 0]), d, np.array([1.0, 0, 0]), 0.110, 0.040)

        inside = Patch.table(self.k["inner"])

        def behind(q):
            x, z = inside(q[:, 1])
            f = q[:, 0] / 0.2
            return np.c_[x + 0.030 * np.abs(f) ** 3, q[:, 1], z * f]

        def pockets(s, side):
            if self.fine:
                pocket = soften([(0.045, 0.735), (0.152, 0.745), (0.150, 0.835), (0.045, 0.825)], 0.015, 0.005)
                if side < 0:  # open on the left, a lid and the lock on the right
                    s.area(s.loop(pocket), MATT, BLACK, depth=0.035, wall=(MATT, BLACK), grid=False)
                else:
                    s.gap(np.vstack([pocket, pocket[:1]]), 0.004, 0.006)
                s.gap([(0.0, 0.700), (0.185, 0.712)], 0.004, 0.006)

        y0, y1 = self.k["inner"][-1][0], self.k["inner"][0][0]
        self.shell(behind, [(0, y0), (0.2, y0), (0.2, y1), (0, y1)], np.array([-1.0, 0, 0]), pockets, finish=MATT, rgb=TRIM, inner=False)
        if self.fine:
            pos, tri = lathe([(0, -0.012), (0.014, -0.012), (0.017, 0.0), (0.017, 0.02)][::-1], 10)
            pos = pos @ np.array([[0, 0, -1.0], [0, 1.0, 0], [1.0, 0, 0]]) + behind(np.array([[0.060, 0.872]]))[0]
            self.mesh.solid(pos, tri, (0.20, 0.20, 0.205), METAL, crease=35)

    def floor(self) -> None:
        """Flat footboard with ribs between raised sills, and the closed belly under it."""
        k = self.k["floor"]
        x0, x1, y, z = k["plate"]
        q = np.array([(x0, y, -z), (x1, y, -z), (x1, y, z), (x0, y, z)])
        up = np.array([0, 1.0, 0])
        two = np.array([(0, 1, 2), (0, 2, 3)])
        self.mesh.solid(q, facing(q, two, up), TRIM, MATT)
        if self.fine:
            for i in range(7):
                c = -0.114 + 0.038 * i
                pos, tri = loft([(x0 - 0.03, y + 0.001, c), (x1 + 0.05, y + 0.001, c)], (0.006, 0.0035), 4, 2, caps=(True, True))
                self.mesh.solid(pos, tri, RUBBER, MATT)
        rows = [k["sill"][i] for i in self.pick(range(6), (1, 3, 5), (1, 5))]
        for side in (1, -1):
            self.lump([p[:3] for p in rows], [p[3:] for p in rows], PLASTIC, side=side, n=self.pick(10, 6, 4), power=self.pick(3.2, 3.2, 40), caps=(not self.far, not self.far))
        rows = [k["belly"][i] for i in self.pick(range(4), (0, 1, 2, 3), (0, 3))]
        self.lump([p[:3] for p in rows], [p[3:] for p in rows], BLACK, n=self.pick(10, 6, 4), power=self.pick(4, 4, 40), caps=(not self.far, not self.far))

    def tail(self) -> None:
        """Body under the seat that rises to the tail, with its lamp, mudguard, plate and grab rail."""
        k = self.k["tail"]
        top, low = Patch.table([(f, x, y) for f, x, y, *_ in k["rows"]]), Patch.table([(r[0], r[3], r[4]) for r in k["rows"]])
        wide = Patch.table([(r[0], r[5]) for r in k["rows"]])
        long, high = k["chart"]
        bulge = Patch.table(k["bulge"])

        def at(q):
            f, v = q[:, 0] / long, q[:, 1] / high
            ux, uy = top(np.abs(f))
            lx, ly = low(np.abs(f))
            (w,), (b,) = wide(np.abs(f)), bulge(np.clip(v, 0, 1))
            front = np.sqrt(np.clip(1 - np.clip(1 - np.abs(f) / 0.09, 0, 1) ** 2, 0, 1))
            return np.c_[ux + (lx - ux) * v, uy + (ly - uy) * v, np.sign(f) * w * b * front]

        def cuts(s, side):
            s.area(s.loop(k["dark"]), MATT, PLASTIC, grid=True)
            if self.fine:
                for line in k["seams"]:
                    s.gap(line, 0.004, 0.006)

        self.shell(at, [(0, 0), (long, 0), (long, high), (0, high)], np.array([0, 0, 1.0]), cuts)
        rows = []
        for f in self.pick((0.36, 0.50, 0.64, 0.76, 0.88, 1.0), (0.36, 0.64, 1.0), (0.36, 1.0)):  # cover behind the seat
            (x, y), (w,) = top(f), wide(f)
            rows.append([(x, y - 0.002, -0.84 * w), (x, y + 0.010, 0.0), (x, y - 0.002, 0.84 * w)])
        pos, tri = strip(rows, closed=False)
        self.mesh.solid(pos, facing(pos, tri, np.array([0, 1.0, 0])), PLASTIC, MATT, crease=80)
        end = at(np.array([(long, 0.0), (long, high * 0.33), (long, high * 0.66), (long, high)]))[:: 1 if not self.far else 3]
        for side in (1, -1):
            rows = [np.vstack([e * [1, 1, 0] - [0.026, 0, 0], e * [1, 1, 0.55] - [0.020, 0, 0], e][:: 1 if not self.far else 2]) for e in end]
            pos, tri = strip(rows, closed=False)
            tri = facing(pos, tri, np.array([-1.0, 0, 0]))
            lit = tri.max(1) < self.pick(9, 9, 4)
            self.mesh.solid(pos, tri[lit], (0.45, 0.010, 0.012), TAIL, side=side)
            self.mesh.solid(pos, tri[~lit], PLASTIC, MATT, side=side)
            x, y, z = k["amber"]
            if not self.far:
                self.lump([(x + 0.045, y, z - 0.03), (x, y + 0.004, z)], [(0.018, 0.018), (0.016, 0.014)], (0.75, 0.22, 0.015), AMBER, side=side, n=self.pick(8, 4, 4), up=(0, 1, 0))
            rail = np.array(k["rail"])[:: len(k["rail"]) - 1 if self.far else 1]
            self.tube(rail, 0.0125, (0.36, 0.365, 0.375), METAL, side=side, n=self.pick(8, 5, 3))
        line = through(k["mudguard"], 0.05) if self.fine else np.array(k["mudguard"])[:: self.pick(1, 1, 3)]
        self.lump(line, [(0.075 - 0.012 * i / (len(line) - 1), 0.005) for i in range(len(line))], PLASTIC, n=4, power=40, up=(0.6, 0.8, 0))
        a, b = np.array(k["mudguard"][1]), np.array(k["mudguard"][2])
        self.plate(a * 0.35 + b * 0.65, unit(b - a), np.array([-1.0, 0, 0]), 0.1375, 0.055)

    def plate(self, c, d, way, wide, high) -> None:
        """Blank plate in a black frame at `c`; `d` runs up or down its face, which looks towards `way`."""
        out = np.array([-d[1], d[0], 0])
        out = out if out @ way > 0 else -out
        two = np.array([(0, 1, 2), (0, 2, 3)])
        for more, off, rgb in ((0.005, 0.010, BLACK), (0.0, 0.012, (0.78, 0.78, 0.77))):
            if self.far and more:
                continue
            q = np.array([c + d * v * (high + more) + out * off + [0, 0, u * (wide + more)] for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
            self.mesh.solid(q, facing(q, two, out), rgb, MATT)
            if more and self.fine:
                self.mesh.solid(q, facing(q, two, -out), BLACK, MATT)

    def seat(self) -> None:
        rows = np.array(self.k["cushion"])
        if self.fine:
            rows = through(rows, 0.045)
        elif self.far:
            rows = rows[[1, 4, 8]]
        n = self.pick(14, 8, 4)
        pos, tri = loft(np.c_[rows[:, :2], np.zeros(len(rows))], rows[:, 2:], n, self.pick(3.0, 3.0, 40), turn=math.pi / n)
        self.mesh.solid(pos, tri, (0.020, 0.020, 0.021), MATT, crease=60)

    def engine(self) -> None:
        """Belt cover and air box on the left, fan cover and exhaust on the right, spring strut and stands."""
        k = self.k["engine"]
        grey = (0.085, 0.086, 0.090)
        cut = lambda rows: rows if self.fine else [rows[0], rows[-1]] if len(rows) < 5 else [rows[i] for i in self.pick((), (0, 2, 4), (1, 3))]
        for name, rgb, finish in (("belt", grey, METAL), ("filter", PLASTIC, MATT), ("block", (0.06, 0.06, 0.063), METAL), ("muffler", (0.030, 0.030, 0.032), METAL)):
            rows = cut(k[name])
            if self.far and name in ("filter", "block"):
                continue
            self.lump([r[:3] for r in rows], [r[3:] for r in rows], rgb, finish, n=self.pick(12, 6, 4), power=3.0 if name != "muffler" else 2.5)
        if self.far:
            return
        self.tube(k["header"], 0.015, (0.20, 0.19, 0.18), METAL)
        rows = cut(k["guard"])
        self.lump([r[:3] for r in rows], [r[3:] for r in rows], (0.33, 0.335, 0.345), METAL, n=self.pick(8, 4, 4), power=4)
        if not self.fine:
            return
        x, y, z = k["pipe_end"]
        d = unit(np.array(k["muffler"][-1][:3]) - np.array(k["muffler"][-2][:3]))
        self.tube([np.array([x, y, z]) - d * 0.05, np.array([x, y, z])], 0.015, (0.10, 0.10, 0.10), METAL, n=8, caps=(False, True))
        x, y, z, r = k["fan"]
        pos, tri = lathe([(0, 0.010), (r * 0.30, 0.012), (r * 0.36, 0.004), (r * 0.92, 0.004), (r, 0.014), (r * 1.08, 0.0), (r * 1.10, -0.05)], 20)
        self.mesh.solid(pos + [x, y, z], tri, PLASTIC, MATT, crease=35)
        for i in range(10):
            a = 2 * math.pi * i / 10
            pos, tri = loft([(x + r * 0.34 * math.cos(a), y + r * 0.34 * math.sin(a), z + 0.008), (x + r * 0.95 * math.cos(a), y + r * 0.95 * math.sin(a), z + 0.010)], (0.004, 0.006), 4, 2, up=(0, 0, 1), caps=(False, False))
            self.mesh.solid(pos, tri, TRIM, MATT)
        for x, y, z, r in k["bolts"]:
            pos, tri = lathe([(0, -0.012), (r * 0.8, -0.012), (r, -0.004), (r, 0.02)][::-1], 10)
            self.mesh.solid(pos + [x, y, z], tri, (0.16, 0.16, 0.165), METAL, crease=35)
        a, b = np.array(k["strut"][0]), np.array(k["strut"][1])
        self.tube([a, b], 0.012, (0.30, 0.30, 0.31), METAL, n=8)
        t = np.linspace(0.06, 0.94, 8 * 8 + 1)
        d = unit(b - a)
        u = unit(np.cross(d, [0, 0, 1.0]))
        w = np.cross(d, u)
        turn = t * 2 * math.pi * 8
        coil = a + (b - a) * t[:, None] + 0.024 * (np.cos(turn)[:, None] * u + np.sin(turn)[:, None] * w)
        pos, tri = loft(coil, (0.0048, 0.0048), 3, 2, up=d, caps=(True, True))
        self.mesh.solid(pos, tri, (0.05, 0.05, 0.052), METAL, crease=80)
        for path, r in k["stands"]:
            self.tube(path, r, (0.045, 0.045, 0.048), METAL, n=5, caps=(True, True))

    def steering(self) -> None:
        """All that turns with the handlebar: fork, mudguard, cowl, grips, levers and mirrors."""
        k, mesh = self.k["steering"], self.mesh
        x, r, half, _ = self.k["front"]
        turn = math.radians(self.k["rake"])
        up = np.array([-math.sin(turn), math.cos(turn), 0])
        foot = np.array([x, r, 0])
        for side in (1, -1):
            z = np.array([0, 0, k["fork"]])
            self.tube([foot + z - up * 0.03, foot + z + up * (0.44 if self.far else 0.27)], 0.019, (0.035, 0.035, 0.037), METAL, STEER, side, n=self.pick(10, 5, 3), caps=(self.fine, self.fine))
            if not self.far:
                self.tube([foot + z + up * 0.26, foot + z + up * 0.46], 0.0135, (0.55, 0.555, 0.565), METAL, STEER, side, n=self.pick(8, 5, 3))
        if self.fine:
            self.lump([foot + [-0.066, 0.030, -k["fork"] + 0.004], foot + [-0.078, 0.098, -k["fork"] + 0.004]], [(0.018, 0.022), (0.016, 0.018)], (0.05, 0.05, 0.052), METAL, STEER, n=8, up=(1, 0, 0))
            pos, tri = lathe([(0, 0.012), (0.011, 0.010), (0.012, 0.0)], 6)
            mesh.solid(pos + foot + [0, 0, k["fork"] + 0.016], tri, (0.42, 0.425, 0.435), METAL, STEER, crease=30)

        self.tube([(self.axis(0.86), 0.86, 0), (self.axis(0.975), 0.975, 0)], 0.046, BLACK, MATT, STEER, n=self.pick(10, 6, 4))
        big, inner, wide, chart = k["guard"]

        def at(q):
            a, t = q[:, 0] / chart * math.pi / 2, q[:, 1]
            c, z = np.abs(np.cos(a)), np.abs(np.sin(a))
            f = (c**2.6 + z**2.6) ** (-1 / 2.6)
            rr = inner + (big - inner) * f * c
            phi = t / big
            return np.c_[x + rr * np.cos(phi), r + rr * np.sin(phi), np.sign(q[:, 0]) * wide * f * z]

        self.shell(at, k["guard_outline"], np.array([0, 0.8, 0.6]), None, STEER, thick=0.003)

        c = np.array(k["cowl"])
        n = self.pick(14, 8, 4)
        rows = through(c, 0.03) if self.fine else c[:: self.pick(1, 1, 3)]
        pts = []
        for z, xx, yy, hx, hy in np.vstack([rows[::-1] * [-1, 1, 1, 1, 1], rows[1:]]) if rows[0, 0] == 0 else rows:
            q = ring(n, hx, hy, 2.3, math.pi / n)
            pts.append(np.c_[xx + q[:, 0] - 0.35 * q[:, 1], yy + q[:, 1], np.full(n, z)])
        pos, tri = strip(pts, True, (True, True))
        tri = outward(pos, tri)
        i = tri % n
        angle = (i + 0.5) * 360 / n
        back = ((angle > 95) & (angle < 215)).all(1) & (tri.max(1) < n * len(pts)) if not self.far else np.zeros(len(tri), bool)
        mesh.solid(pos, tri[~back], WHITE, PAINT, STEER, crease=60)
        mesh.solid(pos, tri[back], PLASTIC, MATT, STEER, crease=60)
        gx, gy, gz = self.k["bars"]
        for side in (1, -1):
            if not self.far:
                self.tube([(gx + 0.026, gy + 0.004, 0.12), (gx + 0.012, gy + 0.002, gz - 0.06)], 0.012, (0.05, 0.05, 0.052), METAL, STEER, side)
            self.lump([(gx + 0.011, gy + 0.002, gz - 0.062), (gx + 0.009, gy + 0.001, gz - 0.056), (gx - 0.009, gy - 0.001, gz + 0.056), (gx - 0.011, gy - 0.001, gz + 0.064)] if self.fine else [(gx + 0.011, gy, gz - 0.06), (gx - 0.011, gy, gz + 0.064)], [(0.021, 0.021), (0.0165, 0.0165), (0.0165, 0.0165), (0.019, 0.019)] if self.fine else (0.018, 0.018), RUBBER, MATT, STEER, side, n=self.pick(10, 5, 3), power=2)
            m = np.array(k["mirror"])
            stalk = [np.array(p) for p in k["stalk"]]
            self.tube(stalk[:: 3 if self.far else 1], 0.006 if self.fine else 0.008, BLACK, MATT, STEER, side, n=self.pick(6, 3, 3))
            rows = [(0.020, 0.30, 0.30), (0.017, 0.62, 0.62), (0.004, 0.96, 0.96), (-0.008, 1.0, 1.0), (-0.012, 0.95, 0.94)] if self.fine else [(0.018, 0.45, 0.45), (-0.012, 1.04, 1.04)]
            if self.far:
                a, b = 0.063, 0.040
                q = np.array([m + [0, v * b + 0.14 * u * a, u * a] for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
                for way, rgb, finish in ((1.0, PLASTIC, MATT), (-1.0, (0.55, 0.57, 0.60), METAL)):
                    mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([way, 0, 0])), rgb, finish, STEER, side)
                continue
            nn = 12 if self.fine else 6
            pos, tri = strip([np.c_[np.full(nn, m[0] + dx), (q := ring(nn, 0.064 * a, 0.044 * b, 2.6, math.pi / nn))[:, 1] + m[1] + 0.14 * q[:, 0], q[:, 0] + m[2]] for dx, a, b in rows], True, (True, False))
            mesh.solid(pos, outward(pos, tri) if self.fine else facing(pos, tri, None, c=m, away=True), PLASTIC, MATT, STEER, side, 60)
            face = pos[(len(rows) - 1) * nn : len(rows) * nn]
            mesh.solid(face, facing(face, np.array([(0, i, i + 1) for i in range(1, nn - 1)]), np.array([-1.0, 0, 0])), (0.55, 0.57, 0.60), METAL, STEER, side)
            if self.fine:
                self.tube([(gx + 0.045, gy + 0.004, gz - 0.075), (gx + 0.066, gy - 0.004, gz - 0.02), (gx + 0.052, gy - 0.012, gz + 0.055)], 0.005, (0.42, 0.425, 0.435), METAL, STEER, side, n=5, caps=(True, True))
                self.lump([(gx + 0.018, gy + 0.004, gz - 0.105), (gx + 0.014, gy + 0.003, gz - 0.066)], (0.022, 0.024), PLASTIC, MATT, STEER, side, n=8)

    def box(self) -> None:
        """Plain box behind the seat, on its rack."""
        x, y, z, long, wide, high = self.k["box"]
        corner_ = rounded([(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)], self.pick(0.18, 0.14, 0))
        plan = corner_[:: 3] if self.fine else corner_[thin(corner_, 0.03, 2.0, True)] if not self.far else corner_
        rows = [(0.0, 0.88), (0.03, 0.97), (high * 0.62, 1.0), (high * 0.635, 0.985), (high * 0.65, 1.0), (high * 0.88, 0.97), (high * 0.98, 0.86), (high, 0.72)]
        if not self.fine:
            rows = [rows[0], rows[2], rows[5], rows[7]] if not self.far else [(0.0, 0.95), (high, 0.85)]
        rings = [np.c_[plan[:, 0] * long * f + x, np.full(len(plan), y + h), plan[:, 1] * wide * f] for h, f in rows]
        pos, tri = strip(rings, True, (True, True))
        self.mesh.solid(pos, outward(pos, tri), (0.030, 0.031, 0.034), MATT, EXTRA, crease=45)
        if self.fine:
            for side in (1, -1):
                self.tube([(x + long * 0.3, y - 0.004, 0.09), (x - long * 0.3, y - 0.004, 0.09)], 0.008, BLACK, METAL, EXTRA, side)


SHAPES: dict[str, dict] = {}

SHAPES["van"] = {
    "outline": [
        (2.03, -0.02, 0.20, 0.24), (2.09, 0.07, 0.20, 0.24), (2.145, 0.17, 0.20, 0.24), (2.182, 0.27, 0.20, 0.24), (2.199, 0.38, 0.20, 0.24), (2.203, 0.50, 0.20, 0.24),
        (2.198, 0.64, 0.21, 0.24), (2.185, 0.76, 0.22, 0.22), (2.165, 0.865, 0.21, 0.17), (2.085, 0.930, 0.15, 0.12), (1.90, 0.972, 0.07, 0.10),
        (1.65, 1.017, 0.055, 0.09), (1.40, 1.058, 0.065, 0.085), (1.21, 1.085, 0.11, 0.08), (1.10, 1.110, 0.15, 0.075), (0.95, 1.205, 0.16, 0.07),
        (0.75, 1.340, 0.16, 0.07), (0.55, 1.472, 0.15, 0.07), (0.38, 1.575, 0.14, 0.075), (0.20, 1.644, 0.12, 0.085), (-0.07, 1.682, 0.11, 0.09),
        (-0.47, 1.702, 0.10, 0.095), (-0.97, 1.703, 0.10, 0.10), (-1.45, 1.686, 0.10, 0.10), (-1.80, 1.662, 0.10, 0.10), (-1.98, 1.640, 0.10, 0.10),
        (-2.035, 1.59, 0.11, 0.11), (-2.055, 1.48, 0.11, 0.12), (-2.09, 1.29, 0.11, 0.13), (-2.12, 1.10, 0.11, 0.15), (-2.138, 0.93, 0.12, 0.17),
        (-2.148, 0.77, 0.13, 0.19), (-2.18, 0.66, 0.15, 0.22), (-2.203, 0.55, 0.16, 0.24), (-2.200, 0.42, 0.16, 0.24), (-2.178, 0.31, 0.16, 0.24), (-2.135, 0.20, 0.16, 0.24), (-2.07, 0.08, 0.16, 0.24), (-2.02, 0.0, 0.16, 0.24),
    ],
    "nose": 68,
    "tail": 50,
    "corner": 0.46,
    "section": [
        (0.12, 0.70), (0.17, 0.775), (0.21, 0.812), (0.27, 0.832), (0.38, 0.843), (0.52, 0.850), (0.68, 0.855), (0.82, 0.856), (0.92, 0.853), (1.00, 0.842),
        (1.06, 0.826), (1.15, 0.798), (1.30, 0.752), (1.45, 0.700), (1.58, 0.650), (1.70, 0.595), (1.85, 0.51),
    ],
    "belt": [(-2.2, 0.045), (-1.0, 0.02), (0.9, 0.0), (2.2, -0.05)],
    "front": (1.15, 1.0, 2.4, 0.13, 0.10),
    "back": (-1.0, 1.2, 2.2, 0.055, 0.13),
    "creases": [(1.75, 0.865, -2.05, 0.955, 0.010, 0.13, 0.045, 0.35), (0.80, 0.40, -1.05, 0.56, 0.012, 0.05, 0.13, 0.45)],
    "folds": [(2.10, 0.50, 1.20, 0.62, 0.010, 0.10)],
    "axles": (1.365, -1.385),
    "tyre": (0.31, 0.19, 0.208),
    "rim": (10, 0.20, 0.27, (0.0135, 0.0165)),
    "track": 0.745,
    "arch": 0.355,
    "arch_up": 0.012,
    "flare": 0.012,
    "flare_wide": 0.085,
    "lip": 0.0,
    "lip_deep": 0.022,
    "well": 0.60,
    "bottom": (0.215, 0.215, 0.255),
    "pipe": [-2.12, 0.27, -0.45],
    "windows": {
        "margin": 0.047,
        "belt": [(-1.74, 1.112), (1.05, 1.030)],
        "top": -1.50,
        "panes": [((0.70, 0.62), (-0.135, -0.165)), ((-0.215, -0.245), (-1.115, -1.09)), ((-1.195, -1.17), (-3, -3))],
    },
    "doors": [
        rounded([(0.97, 1.10), (0.90, 0.95), (0.845, 0.62), (0.815, 0.262), (-0.172, 0.262), (-0.178, 0.62), (-0.168, 1.10)], [0, 0.2, 0.5, 0.05, 0.035, 0.3, 0], False),
        np.vstack([rounded([(-0.172, 0.262), (-0.955, 0.262), (-0.970, 0.33)], [0, 0.04, 0], False), through([(-0.970, 0.33), (-0.995, 0.464), (-1.067, 0.589), (-1.165, 0.685), (-1.215, 0.81), (-1.235, 1.0), (-1.24, 1.12)])]),
    ],
    "handles": [(-0.045, 0.925), (-1.10, 0.935)],
    "flap": (-1.56, 0.86),
    "mirror": (0.80, 1.06),
    "front_end": {
        "valance": [("f", 0.60, 0.262), ("s", 1.68, 0.262), ("s", 1.68, 0.10)],
        "grilles": [
            {"loop": [(0.45, 0.842), (0.47, 0.800)], "depth": 0.018, "round": 0.012, "slats": [(0.821, 0.46, 0.010, True)]},
            {"loop": [(0.42, 0.735), (0.53, 0.63), (0.47, 0.40)], "depth": 0.045, "slats": [(0.690, 0.445, 0.022, False), (0.640, 0.495, 0.022, False), (0.590, 0.500, 0.022, False), (0.540, 0.490, 0.022, False), (0.490, 0.478, 0.022, False), (0.440, 0.465, 0.022, False)]},
        ],
        "seams": [[("s", 1.72, 0.50), ("s", 1.79, 0.68), ("s", 1.86, 0.80)]],
        "fogs": [{"loop": [("f", 0.60, 0.615), ("f", 0.70, 0.655), ("f", 0.735, 0.50), ("f", 0.66, 0.43), ("f", 0.575, 0.47)], "lamp": ("f", 0.665, 0.535, 0.040)}],
        "lamp": {
            "loop": [("f", 0.485, 0.775), ("f", 0.465, 0.845), ("f", 0.60, 0.846), ("f", 0.70, 0.845), ("s", 1.88, 0.862), ("s", 1.72, 0.885), ("s", 1.86, 0.805), ("f", 0.70, 0.765), ("f", 0.60, 0.762)],
            "depth": 0.030,
            "strips": [[("f", 0.505, 0.779), ("f", 0.60, 0.771), ("f", 0.70, 0.774), ("s", 1.89, 0.806), ("s", 1.86, 0.822), ("f", 0.70, 0.788), ("f", 0.60, 0.785), ("f", 0.50, 0.793)]],
            "bowls": [("f", 0.545, 0.815, 0.026, 0.016), ("f", 0.640, 0.815, 0.026, 0.016)],
            "amber": [("s", 1.90, 0.835), ("s", 1.80, 0.855), ("s", 1.79, 0.872), ("s", 1.90, 0.856)],
        },
    },
    "rear_end": {
        "valance": [("r", 0.50, 0.350), ("r", 0.56, 0.300), ("s", -1.72, 0.300), ("s", -1.72, 0.10)],
        "seams": [
            [("r", 0.565, 1.585), ("r", 0.605, 1.45), ("r", 0.625, 1.20), ("r", 0.635, 1.04), ("r", 0.60, 0.88), ("r", 0.585, 0.70), ("r", 0.565, 0.652), ("r", 0.50, 0.643), ("r", -0.02, 0.638)],
            [("s", -1.735, 0.50), ("s", -1.80, 0.62), ("s", -1.96, 0.70), ("r", 0.66, 0.735), ("r", 0.592, 0.74)],
        ],
        "recess": [(0.265, 0.865), (0.285, 0.70)],
        "reflectors": [[("r", 0.52, 0.415), ("r", 0.66, 0.43), ("r", 0.665, 0.475), ("r", 0.50, 0.455)]],
        "window": [(0.52, 1.525), (0.575, 1.18), (0.54, 1.135)],
        "lamp": {
            "loop": [("r", 0.44, 1.005), ("r", 0.60, 1.045), ("s", -1.92, 1.050), ("s", -1.79, 1.030), ("s", -1.93, 0.905), ("r", 0.62, 0.895), ("r", 0.50, 0.925)],
            "bars": [[("r", 0.47, 0.990), ("r", 0.60, 1.022), ("s", -1.95, 1.030), ("s", -1.95, 1.012), ("r", 0.60, 1.002), ("r", 0.50, 0.974)], [("r", 0.60, 0.925), ("s", -1.99, 0.928), ("s", -1.97, 0.946), ("r", 0.60, 0.943)]],
            "clear": [("r", 0.545, 0.945), ("r", 0.625, 0.955), ("r", 0.62, 0.985), ("r", 0.545, 0.972)],
            "amber": [("s", -1.985, 0.955), ("s", -1.90, 0.960), ("s", -1.87, 0.998), ("s", -1.975, 0.995)],
        },
    },
    "top": {
        "bonnet": (1.225, 2.045, 0.045),
        "windscreen": (1.075, 0.36, 0.042),
        "ditches": [(0.28, -1.90, 0.060)],
    },
    "wipers": [(0.10, 0.04, 0.62), (-0.48, -0.60, -0.06)],
    "tail_parts": {"spoiler": (0.085, -0.004, 0.52), "wiper": (0.0, 1.145, 0.33, 1.185), "aerial": -1.70},
    "plates": [("f", 0.545, 0.012, 0.0), ("r", 0.785, 0.004, 0.02)],
    "cabin": {
        "from": -1.95,
        "to": 0.95,
        "half": 0.70,
        "dash": [(1.02, 1.05), (0.84, 1.045), (0.70, 1.02), (0.655, 0.95), (0.70, 0.74), (0.80, 0.40)],
        "wheel": (0.545, 0.955, 0.180, 0.42),
        "seats": [(0.09, 0.66, 0.365, 0.25, 0.32), (0.09, 0.66, -0.365, 0.25, 0.32), (-0.80, 0.68, 0.0, 0.60, 0.34), (-1.50, 0.72, 0.0, 0.52, 0.30)],
    },
}

SHAPES["hatch"] = {
    "outline": [
        (1.73, -0.03, 0.21, 0.24), (1.79, 0.06, 0.21, 0.24), (1.845, 0.155, 0.21, 0.24), (1.883, 0.255, 0.21, 0.24), (1.900, 0.36, 0.21, 0.24), (1.903, 0.46, 0.21, 0.24),
        (1.898, 0.58, 0.22, 0.24), (1.882, 0.69, 0.23, 0.22), (1.850, 0.785, 0.22, 0.17), (1.770, 0.852, 0.16, 0.12), (1.60, 0.905, 0.09, 0.10),
        (1.38, 0.955, 0.07, 0.09), (1.17, 0.998, 0.08, 0.085), (1.02, 1.030, 0.12, 0.08), (0.92, 1.060, 0.15, 0.075), (0.77, 1.145, 0.17, 0.07),
        (0.59, 1.250, 0.17, 0.07), (0.41, 1.350, 0.16, 0.07), (0.25, 1.424, 0.14, 0.075), (0.07, 1.470, 0.12, 0.085), (-0.18, 1.492, 0.11, 0.09),
        (-0.50, 1.490, 0.11, 0.095), (-0.85, 1.466, 0.11, 0.10), (-1.16, 1.432, 0.11, 0.10), (-1.38, 1.400, 0.11, 0.10), (-1.50, 1.375, 0.12, 0.11),
        (-1.56, 1.325, 0.13, 0.12), (-1.61, 1.22, 0.14, 0.13), (-1.695, 1.06, 0.14, 0.15), (-1.765, 0.92, 0.14, 0.17), (-1.80, 0.80, 0.14, 0.19),
        (-1.825, 0.69, 0.16, 0.21), (-1.870, 0.60, 0.18, 0.24), (-1.902, 0.50, 0.18, 0.25), (-1.898, 0.385, 0.18, 0.25), (-1.876, 0.28, 0.18, 0.25), (-1.835, 0.17, 0.18, 0.25), (-1.77, 0.06, 0.18, 0.25), (-1.72, -0.02, 0.18, 0.25),
    ],
    "nose": 66,
    "tail": 50,
    "corner": 0.46,
    "section": [
        (0.12, 0.68), (0.165, 0.752), (0.205, 0.790), (0.26, 0.812), (0.36, 0.825), (0.48, 0.833), (0.62, 0.838), (0.74, 0.838), (0.84, 0.832), (0.92, 0.818),
        (0.98, 0.800), (1.07, 0.766), (1.18, 0.722), (1.30, 0.672), (1.40, 0.622), (1.50, 0.560), (1.65, 0.45),
    ],
    "belt": [(-1.9, 0.11), (-1.2, 0.065), (-0.3, 0.015), (0.9, -0.03), (1.9, -0.10)],
    "front": (0.90, 1.0, 2.4, 0.13, 0.10),
    "back": (-0.75, 1.15, 2.1, 0.075, 0.20),
    "creases": [(1.45, 0.755, -1.72, 0.905, 0.010, 0.13, 0.045, 0.35), (0.72, 0.35, -0.95, 0.47, 0.011, 0.05, 0.12, 0.40)],
    "folds": [(1.80, 0.46, 1.00, 0.58, 0.010, 0.10)],
    "axles": (1.115, -1.325),
    "tyre": (0.29, 0.175, 0.193),
    "rim": (5, 0.0, 0.0, (0.020, 0.034)),
    "track": 0.735,
    "arch": 0.332,
    "arch_up": 0.012,
    "flare": 0.012,
    "flare_wide": 0.085,
    "lip": 0.0,
    "lip_deep": 0.022,
    "well": 0.58,
    "bottom": (0.205, 0.205, 0.245),
    "pipe": [-1.86, 0.25, -0.42],
    "windows": {
        "margin": 0.045,
        "belt": [(-1.27, 1.062), (0.93, 0.948)],
        "top": -0.98,
        "round": 0.025,
        "panes": [((0.575, 0.48), (-0.265, -0.30)), ((-0.345, -0.38), (-1.045, -0.93))],
    },
    "doors": [
        rounded([(0.88, 1.00), (0.815, 0.86), (0.765, 0.56), (0.74, 0.250), (-0.300, 0.250), (-0.310, 0.60), (-0.300, 1.04)], [0, 0.2, 0.5, 0.05, 0.035, 0.3, 0], False),
        np.vstack([rounded([(-0.300, 0.250), (-0.92, 0.250), (-0.935, 0.31)], [0, 0.04, 0], False), through([(-0.935, 0.31), (-0.965, 0.45), (-1.04, 0.575), (-1.14, 0.670), (-1.205, 0.79), (-1.235, 0.93), (-1.20, 1.09)])]),
    ],
    "handles": [(-0.165, 0.835), (-1.06, 0.865)],
    "flap": (-1.45, 0.76),
    "mirror": (0.67, 0.985),
    "front_end": {
        "valance": [("f", 0.56, 0.250), ("s", 1.42, 0.250), ("s", 1.42, 0.10)],
        "grilles": [
            {"loop": [(0.40, 0.735), (0.415, 0.672)], "depth": 0.022, "round": 0.012, "slats": [(0.716, 0.42, 0.010, True), (0.690, 0.42, 0.010, False)]},
            {"loop": [(0.40, 0.545), (0.52, 0.42), (0.47, 0.305)], "depth": 0.045, "slats": [(0.505, 0.44, 0.018, False), (0.455, 0.485, 0.018, False), (0.405, 0.505, 0.018, False), (0.355, 0.490, 0.018, False)]},
        ],
        "seams": [[("s", 1.455, 0.46), ("s", 1.52, 0.60), ("s", 1.60, 0.70)]],
        "fogs": [{"loop": [("f", 0.585, 0.50), ("f", 0.70, 0.555), ("f", 0.715, 0.43), ("f", 0.64, 0.34), ("f", 0.56, 0.355)], "lamp": ("f", 0.645, 0.435, 0.040)}],
        "lamp": {
            "loop": [("f", 0.425, 0.665), ("f", 0.405, 0.742), ("f", 0.55, 0.768), ("f", 0.68, 0.775), ("s", 1.62, 0.795), ("s", 1.40, 0.835), ("s", 1.585, 0.725), ("f", 0.70, 0.660), ("f", 0.57, 0.648)],
            "depth": 0.032,
            "strips": [[("f", 0.445, 0.671), ("f", 0.57, 0.658), ("f", 0.70, 0.671), ("s", 1.61, 0.726), ("s", 1.60, 0.742), ("f", 0.70, 0.685), ("f", 0.57, 0.672), ("f", 0.44, 0.685)]],
            "bowls": [("f", 0.500, 0.718, 0.028, 0.016), ("f", 0.605, 0.722, 0.034, 0.016)],
            "amber": [("s", 1.66, 0.755), ("s", 1.54, 0.785), ("s", 1.53, 0.805), ("s", 1.66, 0.780)],
        },
    },
    "rear_end": {
        "valance": [("r", 0.48, 0.365), ("r", 0.55, 0.292), ("s", -1.64, 0.292), ("s", -1.64, 0.10)],
        "seams": [
            [("r", 0.525, 1.345), ("r", 0.565, 1.20), ("r", 0.590, 1.03), ("r", 0.560, 0.86), ("r", 0.545, 0.70), ("r", 0.525, 0.655), ("r", 0.46, 0.645), ("r", -0.02, 0.640)],
            [("s", -1.66, 0.46), ("s", -1.70, 0.58), ("r", 0.68, 0.68), ("r", 0.555, 0.735)],
        ],
        "recess": [(0.262, 0.585), (0.280, 0.42)],
        "reflectors": [],
        "window": [(0.46, 1.318), (0.525, 1.075), (0.49, 1.020)],
        "lamp": {
            "loop": [("r", 0.485, 0.790), ("r", 0.555, 0.955), ("r", 0.66, 0.985), ("s", -1.56, 0.985), ("s", -1.45, 0.945), ("s", -1.63, 0.800), ("r", 0.62, 0.765)],
            "bars": [[("r", 0.575, 0.945), ("r", 0.66, 0.968), ("s", -1.57, 0.965), ("s", -1.565, 0.945), ("r", 0.66, 0.945), ("r", 0.565, 0.922)], [("r", 0.505, 0.800), ("r", 0.62, 0.780), ("s", -1.67, 0.810), ("s", -1.655, 0.830), ("r", 0.62, 0.800), ("r", 0.515, 0.820)]],
            "clear": [("r", 0.545, 0.845), ("r", 0.645, 0.850), ("r", 0.650, 0.888), ("r", 0.560, 0.885)],
            "amber": [("s", -1.665, 0.860), ("s", -1.57, 0.880), ("s", -1.56, 0.915), ("s", -1.655, 0.905)],
        },
    },
    "top": {"bonnet": (1.045, 1.735, 0.045), "windscreen": (0.905, 0.235, 0.040), "ditches": [(0.14, -1.42, 0.058)]},
    "wipers": [(0.10, 0.04, 0.60), (-0.46, -0.57, -0.06)],
    "tail_parts": {"spoiler": (0.075, -0.012, 0.47), "wiper": (0.0, 1.030, 0.30, 1.075)},
    "plates": [("f", 0.425, 0.012, 0.0), ("r", 0.505, 0.004, 0.0)],
    "cabin": {
        "from": -1.50,
        "to": 0.80,
        "half": 0.68,
        "dash": [(0.84, 0.985), (0.68, 0.985), (0.555, 0.955), (0.51, 0.885), (0.555, 0.68), (0.65, 0.36)],
        "wheel": (0.405, 0.885, 0.180, 0.42),
        "seats": [(-0.045, 0.555, 0.355, 0.24, 0.36), (-0.045, 0.555, -0.355, 0.24, 0.36), (-0.86, 0.60, 0.0, 0.57, 0.36)],
    },
}

SHAPES["suv"] = {
    "level": {1: {"tol": 0.0075}, 2: {"tol": 0.05}},
    "outline": [
        (2.10, 0.02, 0.20, 0.24), (2.17, 0.12, 0.20, 0.24), (2.235, 0.225, 0.20, 0.24), (2.277, 0.33, 0.20, 0.24), (2.297, 0.45, 0.20, 0.24), (2.303, 0.58, 0.20, 0.24),
        (2.298, 0.73, 0.21, 0.24), (2.285, 0.87, 0.22, 0.22), (2.255, 0.970, 0.21, 0.16), (2.165, 1.030, 0.14, 0.11), (1.95, 1.064, 0.07, 0.10),
        (1.70, 1.093, 0.055, 0.09), (1.45, 1.120, 0.065, 0.085), (1.26, 1.142, 0.11, 0.08), (1.13, 1.168, 0.15, 0.075), (0.97, 1.250, 0.16, 0.07),
        (0.76, 1.365, 0.16, 0.07), (0.55, 1.478, 0.15, 0.07), (0.37, 1.566, 0.14, 0.075), (0.18, 1.635, 0.12, 0.085), (-0.09, 1.690, 0.11, 0.09),
        (-0.47, 1.720, 0.10, 0.095), (-0.92, 1.722, 0.10, 0.10), (-1.36, 1.698, 0.10, 0.10), (-1.72, 1.660, 0.10, 0.10), (-1.93, 1.625, 0.11, 0.11),
        (-1.995, 1.57, 0.12, 0.12), (-2.03, 1.47, 0.12, 0.13), (-2.095, 1.31, 0.12, 0.14), (-2.155, 1.16, 0.12, 0.16), (-2.195, 1.02, 0.12, 0.18),
        (-2.210, 0.89, 0.13, 0.20), (-2.240, 0.77, 0.15, 0.22), (-2.285, 0.67, 0.17, 0.25), (-2.303, 0.55, 0.17, 0.26), (-2.296, 0.435, 0.17, 0.26), (-2.268, 0.33, 0.17, 0.26), (-2.22, 0.22, 0.17, 0.26), (-2.15, 0.11, 0.17, 0.26), (-2.09, 0.02, 0.17, 0.26),
    ],
    "nose": 68,
    "tail": 50,
    "corner": 0.49,
    "section": [
        (0.17, 0.75), (0.22, 0.820), (0.26, 0.852), (0.33, 0.872), (0.45, 0.886), (0.60, 0.897), (0.76, 0.904), (0.90, 0.905), (0.99, 0.900), (1.06, 0.887),
        (1.12, 0.866), (1.21, 0.832), (1.35, 0.778), (1.48, 0.725), (1.60, 0.670), (1.72, 0.605), (1.88, 0.51),
    ],
    "belt": [(-2.3, 0.07), (-1.3, 0.04), (0.9, 0.0), (2.3, -0.05)],
    "front": (1.20, 1.0, 2.4, 0.14, 0.11),
    "back": (-0.95, 1.3, 2.2, 0.065, 0.18),
    "creases": [(1.85, 0.945, -2.10, 1.045, 0.012, 0.14, 0.050, 0.35), (0.80, 0.49, -0.98, 0.62, 0.013, 0.06, 0.15, 0.45)],
    "folds": [(2.18, 0.52, 1.25, 0.66, 0.013, 0.11)],
    "axles": (1.365, -1.325),
    "tyre": (0.358, 0.225, 0.235),
    "rim": (5, 0.0, 0.0, (0.024, 0.040)),
    "track": 0.785,
    "arch": 0.405,
    "arch_up": 0.018,
    "flare": 0.020,
    "flare_wide": 0.11,
    "lip": 0.0,
    "lip_deep": 0.024,
    "well": 0.62,
    "bottom": (0.265, 0.275, 0.315),
    "pipe": [-2.24, 0.33, -0.55],
    "cladding": 0.062,
    "sill": 0.385,
    "windows": {
        "margin": 0.050,
        "belt": [(-1.80, 1.215), (1.05, 1.105)],
        "top": -1.42,
        "bright": True,
        "panes": [((0.70, 0.61), (-0.190, -0.225)), ((-0.275, -0.31), (-1.080, -1.03)), ((-1.165, -1.115), (-3, -3))],
    },
    "doors": [
        rounded([(0.99, 1.17), (0.92, 1.02), (0.865, 0.70), (0.835, 0.345), (-0.225, 0.345), (-0.235, 0.72), (-0.225, 1.20)], [0, 0.2, 0.5, 0.05, 0.035, 0.3, 0], False),
        np.vstack([rounded([(-0.225, 0.345), (-0.845, 0.345), (-0.855, 0.40)], [0, 0.04, 0], False), through([(-0.855, 0.40), (-0.885, 0.56), (-0.965, 0.70), (-1.07, 0.80), (-1.13, 0.92), (-1.155, 1.08), (-1.14, 1.22)])]),
    ],
    "handles": [(-0.09, 1.000), (-1.01, 1.025)],
    "flap": (-1.62, 0.96),
    "mirror": (0.80, 1.135),
    "front_end": {
        "bumper": True,
        "valance": [("f", 0.50, 0.405), ("f", 0.70, 0.430), ("s", 1.72, 0.47), ("s", 1.72, 0.10)],
        "grilles": [
            {"loop": [(0.50, 0.905), (0.56, 0.80), (0.42, 0.63)], "depth": 0.045, "round": 0.035, "slats": [(0.862, 0.505, 0.020, True), (0.812, 0.520, 0.018, False), (0.765, 0.485, 0.018, False), (0.718, 0.450, 0.018, False), (0.672, 0.412, 0.018, False)]},
            {"loop": [(0.50, 0.520), (0.46, 0.425)], "depth": 0.040, "round": 0.02, "slats": [(0.472, 0.46, 0.018, False)]},
        ],
        "seams": [[("s", 1.805, 0.62), ("s", 1.85, 0.75), ("s", 1.92, 0.86)]],
        "fogs": [{"loop": [("f", 0.60, 0.555), ("f", 0.76, 0.600), ("f", 0.79, 0.505), ("f", 0.70, 0.455), ("f", 0.585, 0.470)], "lamp": ("f", 0.690, 0.525, 0.038)}],
        "lamp": {
            "loop": [("f", 0.590, 0.815), ("f", 0.545, 0.895), ("f", 0.66, 0.910), ("f", 0.76, 0.918), ("s", 1.90, 0.945), ("s", 1.74, 0.965), ("s", 1.90, 0.870), ("f", 0.76, 0.818), ("f", 0.68, 0.808)],
            "depth": 0.032,
            "strips": [[("f", 0.565, 0.888), ("f", 0.66, 0.899), ("f", 0.76, 0.905), ("s", 1.92, 0.928), ("s", 1.92, 0.914), ("f", 0.76, 0.890), ("f", 0.66, 0.885), ("f", 0.572, 0.874)]],
            "bowls": [("f", 0.640, 0.850, 0.027, 0.016), ("f", 0.730, 0.853, 0.027, 0.016)],
            "amber": [("s", 1.95, 0.875), ("s", 1.87, 0.900), ("s", 1.86, 0.915), ("s", 1.95, 0.895)],
        },
    },
    "rear_end": {
        "bumper": True,
        "valance": [("r", 0.50, 0.460), ("r", 0.72, 0.475), ("s", -1.70, 0.50), ("s", -1.70, 0.10)],
        "seams": [
            [("r", 0.535, 1.605), ("r", 0.585, 1.47), ("r", 0.635, 1.24), ("r", 0.645, 1.08), ("r", 0.63, 0.90), ("r", 0.61, 0.76), ("r", 0.59, 0.715), ("r", 0.52, 0.705), ("r", -0.02, 0.700)],
            [("s", -1.81, 0.62), ("s", -1.90, 0.70), ("r", 0.74, 0.78), ("r", 0.615, 0.79)],
        ],
        "recess": [(0.275, 0.945), (0.30, 0.775)],
        "reflectors": [[("r", 0.60, 0.545), ("r", 0.74, 0.555), ("r", 0.74, 0.590), ("r", 0.60, 0.580)]],
        "window": [(0.53, 1.545), (0.600, 1.265), (0.565, 1.205)],
        "lamp": {
            "loop": [("r", 0.44, 1.030), ("r", 0.46, 1.075), ("r", 0.64, 1.115), ("s", -1.95, 1.120), ("s", -1.82, 1.095), ("s", -1.97, 0.985), ("r", 0.66, 0.965)],
            "bars": [[("r", 0.47, 1.055), ("r", 0.64, 1.093), ("s", -1.98, 1.098), ("s", -1.98, 1.078), ("r", 0.64, 1.070), ("r", 0.47, 1.035)], [("r", 0.67, 0.985), ("s", -2.01, 1.000), ("s", -2.00, 1.018), ("r", 0.665, 1.005)]],
            "clear": [("r", 0.585, 1.012), ("r", 0.665, 1.018), ("r", 0.665, 1.048), ("r", 0.585, 1.036)],
            "amber": [("s", -2.02, 1.028), ("s", -1.93, 1.036), ("s", -1.91, 1.066), ("s", -2.01, 1.062)],
        },
    },
    "top": {"bonnet": (1.275, 2.125, 0.050), "windscreen": (1.105, 0.335, 0.044), "ditches": []},
    "rails": (0.02, -1.62),
    "wipers": [(0.10, 0.04, 0.66), (-0.50, -0.63, -0.06)],
    "tail_parts": {"spoiler": (0.095, -0.010, 0.54), "wiper": (0.0, 1.215, 0.34, 1.260), "aerial": -1.62},
    "plates": [("f", 0.575, 0.012, 0.0), ("r", 0.865, 0.004, 0.02)],
    "cabin": {
        "from": -1.95,
        "to": 0.95,
        "half": 0.74,
        "dash": [(1.05, 1.115), (0.86, 1.115), (0.72, 1.085), (0.675, 1.015), (0.72, 0.80), (0.82, 0.42)],
        "wheel": (0.565, 1.020, 0.182, 0.42),
        "seats": [(0.11, 0.715, 0.385, 0.255, 0.34), (0.11, 0.715, -0.385, 0.255, 0.34), (-0.80, 0.74, 0.0, 0.63, 0.36)],
    },
}

SHAPES["sedan"] = {
    "outline": [
        (2.04, -0.04, 0.20, 0.24), (2.10, 0.05, 0.20, 0.24), (2.155, 0.145, 0.20, 0.24), (2.193, 0.245, 0.20, 0.24), (2.209, 0.35, 0.20, 0.24), (2.213, 0.46, 0.20, 0.24),
        (2.206, 0.58, 0.21, 0.24), (2.188, 0.685, 0.22, 0.21), (2.150, 0.770, 0.20, 0.16), (2.055, 0.828, 0.14, 0.12), (1.86, 0.872, 0.08, 0.10),
        (1.60, 0.918, 0.065, 0.09), (1.34, 0.958, 0.075, 0.085), (1.15, 0.988, 0.12, 0.08), (1.03, 1.016, 0.15, 0.075), (0.87, 1.092, 0.17, 0.07),
        (0.67, 1.192, 0.17, 0.07), (0.47, 1.290, 0.16, 0.07), (0.29, 1.368, 0.14, 0.075), (0.10, 1.424, 0.12, 0.085), (-0.14, 1.460, 0.11, 0.09),
        (-0.44, 1.476, 0.11, 0.09), (-0.74, 1.465, 0.11, 0.09), (-1.00, 1.430, 0.12, 0.085), (-1.22, 1.368, 0.13, 0.08), (-1.43, 1.275, 0.14, 0.075),
        (-1.62, 1.172, 0.14, 0.075), (-1.76, 1.098, 0.12, 0.08), (-1.87, 1.060, 0.08, 0.085), (-2.00, 1.044, 0.08, 0.10), (-2.100, 1.030, 0.10, 0.12),
        (-2.150, 0.985, 0.13, 0.15), (-2.165, 0.90, 0.14, 0.18), (-2.170, 0.79, 0.14, 0.20), (-2.185, 0.68, 0.16, 0.22), (-2.210, 0.58, 0.17, 0.24),
        (-2.213, 0.46, 0.17, 0.24), (-2.206, 0.355, 0.17, 0.24), (-2.183, 0.26, 0.17, 0.24), (-2.14, 0.155, 0.17, 0.24), (-2.08, 0.05, 0.17, 0.24), (-2.03, -0.03, 0.17, 0.24),
    ],
    "nose": 66,
    "tail": 48,
    "corner": 0.47,
    "section": [
        (0.11, 0.68), (0.155, 0.756), (0.195, 0.795), (0.25, 0.818), (0.35, 0.832), (0.47, 0.841), (0.60, 0.847), (0.72, 0.848), (0.82, 0.843), (0.90, 0.828),
        (0.96, 0.808), (1.04, 0.772), (1.15, 0.722), (1.26, 0.670), (1.36, 0.618), (1.46, 0.555), (1.60, 0.45),
    ],
    "belt": [(-2.2, 0.095), (-1.5, 0.07), (-0.6, 0.03), (0.9, -0.02), (2.2, -0.09)],
    "front": (1.10, 1.0, 2.4, 0.13, 0.10),
    "back": (-0.95, 1.25, 2.1, 0.070, 0.19),
    "creases": [(1.72, 0.745, -2.05, 0.915, 0.010, 0.13, 0.045, 0.35), (0.76, 0.34, -1.00, 0.44, 0.011, 0.05, 0.12, 0.40)],
    "folds": [(2.08, 0.50, 1.15, 0.60, 0.010, 0.10)],
    "axles": (1.345, -1.205),
    "tyre": (0.30, 0.185, 0.203),
    "rim": "steel",
    "track": 0.745,
    "arch": 0.342,
    "arch_up": 0.010,
    "flare": 0.011,
    "flare_wide": 0.085,
    "lip": 0.0,
    "lip_deep": 0.022,
    "well": 0.59,
    "bottom": (0.195, 0.195, 0.235),
    "pipe": [-2.15, 0.25, -0.45],
    "windows": {
        "margin": 0.044,
        "belt": [(-1.45, 1.045), (0.98, 0.930)],
        "top": -1.06,
        "round": 0.03,
        "panes": [((0.625, 0.53), (-0.165, -0.20)), ((-0.245, -0.28), (-0.955, -0.93)), ((-0.995, -0.97), (-3, -3))],
    },
    "doors": [
        rounded([(0.955, 0.99), (0.885, 0.84), (0.835, 0.54), (0.81, 0.240), (-0.200, 0.240), (-0.210, 0.58), (-0.200, 1.02)], [0, 0.2, 0.5, 0.05, 0.035, 0.3, 0], False),
        np.vstack([rounded([(-0.200, 0.240), (-0.790, 0.240), (-0.805, 0.30)], [0, 0.04, 0], False), through([(-0.805, 0.30), (-0.835, 0.45), (-0.91, 0.58), (-1.02, 0.675), (-1.09, 0.78), (-1.13, 0.92), (-1.12, 1.07)])]),
    ],
    "handles": [(-0.065, 0.815), (-0.965, 0.845)],
    "flap": (-1.62, 0.80),
    "mirror": (0.72, 0.965),
    "front_end": {
        "valance": [("f", 0.58, 0.240), ("s", 1.64, 0.240), ("s", 1.64, 0.10)],
        "grilles": [
            {"loop": [(0.42, 0.738), (0.45, 0.672)], "depth": 0.022, "round": 0.012, "slats": [(0.722, 0.435, 0.010, True), (0.694, 0.440, 0.012, False)]},
            {"loop": [(0.42, 0.560), (0.55, 0.44), (0.52, 0.295)], "depth": 0.045, "slats": [(0.522, 0.455, 0.018, False), (0.470, 0.510, 0.018, False), (0.418, 0.535, 0.018, False), (0.366, 0.530, 0.018, False)]},
        ],
        "seams": [[("s", 1.690, 0.46), ("s", 1.75, 0.60), ("s", 1.83, 0.70)]],
        "fogs": [{"loop": [("f", 0.63, 0.455), ("f", 0.735, 0.485), ("f", 0.750, 0.375), ("f", 0.66, 0.315), ("f", 0.60, 0.335)], "lamp": ("f", 0.682, 0.402, 0.036)}],
        "lamp": {
            "loop": [("f", 0.460, 0.668), ("f", 0.435, 0.745), ("f", 0.57, 0.750), ("f", 0.68, 0.752), ("s", 1.90, 0.768), ("s", 1.68, 0.822), ("s", 1.84, 0.735), ("f", 0.70, 0.660), ("f", 0.58, 0.652)],
            "depth": 0.032,
            "strips": [[("f", 0.480, 0.675), ("f", 0.58, 0.662), ("f", 0.70, 0.671), ("s", 1.87, 0.738), ("s", 1.86, 0.754), ("f", 0.70, 0.685), ("f", 0.58, 0.676), ("f", 0.475, 0.689)]],
            "bowls": [("f", 0.535, 0.720, 0.028, 0.016), ("f", 0.640, 0.725, 0.032, 0.016)],
            "amber": [("s", 1.90, 0.744), ("s", 1.80, 0.773), ("s", 1.79, 0.790), ("s", 1.90, 0.761)],
        },
    },
    "rear_end": {
        "valance": [("r", 0.46, 0.335), ("r", 0.52, 0.282), ("s", -1.53, 0.282), ("s", -1.53, 0.10)],
        "seams": [
            [("r", 0.62, 0.975), ("r", 0.605, 0.80), ("r", 0.590, 0.70), ("r", 0.565, 0.660), ("r", 0.50, 0.650), ("r", -0.02, 0.645)],
            [("s", -1.545, 0.46), ("s", -1.66, 0.58), ("s", -1.92, 0.70), ("r", 0.68, 0.735), ("r", 0.597, 0.74)],
        ],
        "recess": [(0.270, 0.880), (0.290, 0.715)],
        "reflectors": [[("r", 0.53, 0.400), ("r", 0.66, 0.415), ("r", 0.66, 0.450), ("r", 0.52, 0.435)]],
        "lamp": {
            "loop": [("r", 0.455, 0.930), ("r", 0.61, 0.950), ("s", -1.98, 0.966), ("s", -1.80, 0.984), ("s", -1.92, 0.845), ("r", 0.66, 0.785), ("r", 0.52, 0.795)],
            "bars": [[("r", 0.485, 0.918), ("r", 0.61, 0.936), ("s", -1.98, 0.954), ("s", -1.98, 0.936), ("r", 0.61, 0.918), ("r", 0.495, 0.900)], [("r", 0.54, 0.808), ("r", 0.66, 0.800), ("s", -1.99, 0.840), ("s", -1.98, 0.858), ("r", 0.66, 0.818), ("r", 0.535, 0.826)]],
            "clear": [("r", 0.525, 0.848), ("r", 0.615, 0.848), ("r", 0.615, 0.888), ("r", 0.515, 0.880)],
            "amber": [("s", -1.99, 0.880), ("s", -1.90, 0.900), ("s", -1.88, 0.935), ("s", -1.98, 0.925)],
        },
    },
    "top": {
        "bonnet": (1.175, 2.010, 0.045),
        "windscreen": (1.030, 0.290, 0.040),
        "back": (-1.665, -1.045, 0.045),
        "ditches": [(0.20, -0.95, 0.055)],
        "seams": [[(-1.755, -0.05), (-1.755, 0.56), (-1.80, 0.605), (-2.085, 0.620), (-2.112, 0.620)]],
    },
    "wipers": [(0.10, 0.04, 0.62), (-0.48, -0.60, -0.06)],
    "tail_parts": {},
    "roof_lamp": (-0.12, 0.165, 0.065, 0.115),
    "plates": [("f", 0.430, 0.012, 0.0), ("r", 0.798, 0.004, 0.0)],
    "cabin": {
        "from": -1.66,
        "to": 0.88,
        "half": 0.69,
        "dash": [(0.95, 0.965), (0.78, 0.965), (0.65, 0.935), (0.605, 0.865), (0.65, 0.66), (0.75, 0.34)],
        "wheel": (0.495, 0.865, 0.180, 0.42),
        "seats": [(0.03, 0.515, 0.36, 0.245, 0.40), (0.03, 0.515, -0.36, 0.245, 0.40), (-0.80, 0.55, 0.0, 0.58, 0.42)],
        "shelf": (-1.10, -1.72, 0.985),
    },
}

SHAPES["delivery"] = {
    "outline": [
        (1.87, -0.03, 0.16, 0.22), (1.925, 0.06, 0.16, 0.22), (1.972, 0.16, 0.16, 0.22), (2.003, 0.26, 0.16, 0.22), (2.020, 0.37, 0.16, 0.22), (2.026, 0.49, 0.16, 0.22),
        (2.020, 0.63, 0.17, 0.22), (2.004, 0.76, 0.17, 0.20), (1.975, 0.865, 0.16, 0.17), (1.915, 0.945, 0.14, 0.13), (1.83, 1.005, 0.13, 0.11),
        (1.745, 1.060, 0.13, 0.09), (1.66, 1.135, 0.13, 0.08), (1.52, 1.300, 0.13, 0.075), (1.36, 1.485, 0.12, 0.075), (1.21, 1.650, 0.11, 0.08),
        (1.08, 1.765, 0.10, 0.09), (0.90, 1.838, 0.09, 0.10), (0.63, 1.878, 0.08, 0.11), (0.28, 1.897, 0.075, 0.11), (-0.30, 1.905, 0.075, 0.11),
        (-1.00, 1.903, 0.075, 0.11), (-1.55, 1.893, 0.075, 0.11), (-1.87, 1.877, 0.08, 0.11), (-1.955, 1.835, 0.08, 0.11), (-1.980, 1.73, 0.08, 0.12),
        (-1.988, 1.50, 0.08, 0.12), (-1.994, 1.25, 0.08, 0.13), (-1.999, 1.00, 0.08, 0.13), (-2.004, 0.80, 0.09, 0.14), (-2.010, 0.66, 0.10, 0.15),
        (-2.024, 0.56, 0.11, 0.17), (-2.028, 0.45, 0.11, 0.18), (-2.018, 0.34, 0.11, 0.18), (-1.992, 0.235, 0.11, 0.18), (-1.95, 0.13, 0.11, 0.18), (-1.90, 0.03, 0.11, 0.18),
    ],
    "nose": 50,
    "tail": 45,
    "corner": 0.40,
    "section": [
        (0.13, 0.70), (0.175, 0.765), (0.215, 0.795), (0.27, 0.812), (0.38, 0.822), (0.52, 0.828), (0.68, 0.832), (0.84, 0.833), (0.96, 0.831), (1.06, 0.826),
        (1.16, 0.817), (1.30, 0.798), (1.46, 0.772), (1.62, 0.742), (1.76, 0.708), (1.88, 0.665), (2.02, 0.60),
    ],
    "belt": [(-2.0, 0.0), (2.0, 0.0)],
    "front": (1.25, 0.8, 2.2, 0.070, 0.055),
    "back": (-1.45, 0.6, 2.2, 0.018, 0.022),
    "creases": [(1.70, 0.945, -1.95, 0.945, 0.007, 0.10, 0.035, 0.25), (1.05, 0.44, -1.95, 0.44, 0.006, 0.05, 0.09, 0.25)],
    "folds": [],
    "axles": (1.325, -1.325),
    "tyre": (0.293, 0.165, 0.180),
    "rim": "steel",
    "track": 0.725,
    "arch": 0.338,
    "arch_up": 0.014,
    "flare": 0.012,
    "flare_wide": 0.07,
    "lip": 0.0,
    "lip_deep": 0.020,
    "well": 0.60,
    "bottom": (0.215, 0.215, 0.255),
    "pipe": [-1.96, 0.27, -0.40],
    "windows": {
        "margin": 0.055,
        "belt": [(0.505, 1.030), (1.80, 1.005)],
        "top": 0.525,
        "round": 0.05,
        "panes": [((1.42, 1.29), (0.42, 0.42))],
    },
    "panels": [
        [(0.27, 1.045), (-0.58, 1.045), (-0.58, 1.625), (0.27, 1.625)],
        [(-0.76, 1.045), (-1.80, 1.045), (-1.80, 1.625), (-0.76, 1.625)],
    ],
    "rail": (-0.70, -1.86, 0.985),
    "doors": [
        rounded([(1.60, 1.10), (1.555, 0.98), (1.02, 0.70), (0.965, 0.52), (0.955, 0.262), (0.425, 0.262), (0.425, 1.745), (1.10, 1.70)], [0, 0.08, 0.12, 0.1, 0.03, 0.04, 0.08, 0], False),
        rounded([(0.355, 1.76), (0.355, 0.262), (-0.670, 0.262), (-0.670, 1.76), (0.355, 1.76)], [0, 0.04, 0.04, 0.06, 0], False),
    ],
    "handles": [(0.545, 0.880), (0.215, 0.880)],
    "dark_handles": True,
    "flap": (-1.55, 0.80),
    "mirror": (1.36, 1.085),
    "dark_mirror": True,
    "front_end": {
        "bumper": True,
        "valance": [("f", 0.40, 0.505), ("f", 0.70, 0.505), ("s", 1.60, 0.505), ("s", 1.60, 0.10)],
        "grilles": [
            {"loop": [(0.40, 0.790), (0.42, 0.700)], "depth": 0.022, "round": 0.015, "slats": [(0.766, 0.41, 0.012, False), (0.735, 0.415, 0.012, False), (0.712, 0.42, 0.008, False)]},
            {"loop": [(0.40, 0.400), (0.38, 0.300)], "depth": 0.035, "round": 0.02, "slats": [(0.350, 0.39, 0.016, False)]},
        ],
        "seams": [[("s", 1.665, 0.52), ("s", 1.76, 0.525), ("f", 0.70, 0.525), ("f", 0.40, 0.528), ("f", -0.02, 0.528)]],
        "lamp": {
            "loop": [("f", 0.475, 0.650), ("f", 0.455, 0.800), ("f", 0.60, 0.835), ("f", 0.70, 0.850), ("s", 1.72, 0.855), ("s", 1.76, 0.700), ("f", 0.68, 0.648)],
            "depth": 0.034,
            "strips": [],
            "bowls": [("f", 0.560, 0.735, 0.052, 0.018)],
            "amber": [("f", 0.700, 0.675), ("s", 1.795, 0.700), ("s", 1.750, 0.835), ("f", 0.690, 0.825)],
        },
    },
    "rear_end": {
        "bumper": True,
        "valance": [("r", 0.40, 0.545), ("r", 0.70, 0.545), ("s", -1.60, 0.545), ("s", -1.60, 0.10)],
        "seams": [
            [("r", 0.640, 1.830), ("r", 0.690, 1.60), ("r", 0.715, 1.20), ("r", 0.705, 0.80), ("r", 0.690, 0.640), ("r", 0.655, 0.610), ("r", -0.02, 0.605)],
        ],
        "reflectors": [],
        "window": [(0.545, 1.640), (0.575, 1.150), (0.545, 1.120)],
        "lamp": {
            "loop": [("r", 0.735, 0.690), ("r", 0.725, 1.115), ("s", -1.885, 1.115), ("s", -1.885, 0.690)],
            "round": 0.012,
            "bars": [[("r", 0.745, 0.705), ("s", -1.900, 0.705), ("s", -1.900, 0.800), ("r", 0.742, 0.800)], [("r", 0.738, 0.985), ("s", -1.900, 0.985), ("s", -1.900, 1.100), ("r", 0.735, 1.100)]],
            "clear": [("r", 0.742, 0.815), ("s", -1.900, 0.815), ("s", -1.900, 0.885), ("r", 0.740, 0.885)],
            "amber": [("r", 0.740, 0.897), ("s", -1.900, 0.897), ("s", -1.900, 0.972), ("r", 0.738, 0.972)],
        },
    },
    "top": {"bonnet": (1.80, 1.925, 0.045), "windscreen": (1.690, 1.125, 0.045), "ditches": [(0.98, -1.88, 0.045)]},
    "wipers": [(0.10, 0.04, 0.62), (-0.50, -0.60, -0.06)],
    "tail_parts": {"wiper": (0.0, 1.095, 0.34, 1.140)},
    "plates": [("f", 0.445, 0.012, 0.0), ("r", 0.700, 0.010, 0.0)],
    "cabin": {
        "from": 0.36,
        "to": 1.62,
        "half": 0.70,
        "dash": [(1.66, 1.045), (1.50, 1.055), (1.40, 1.030), (1.35, 0.965), (1.38, 0.76), (1.45, 0.40)],
        "wheel": (1.215, 1.000, 0.185, 0.80),
        "seats": [(0.80, 0.780, 0.36, 0.235, 0.18), (0.80, 0.780, -0.36, 0.235, 0.18)],
        "back": 0.40,
    },
}

SHAPES["bus"] = {
    "level": {0: {"tol": 0.0024, "longest": 1.6, "grid": 0.72, "shine": 0.035}, 1: {"tol": 0.008, "longest": 3.0, "grid": 2.0}, 2: {"tol": 0.08, "longest": 12.0, "grid": 9.0}},
    "outline": [
        (5.86, 0.06, 0.055, 0.30), (5.905, 0.17, 0.055, 0.30), (5.945, 0.29, 0.055, 0.30), (5.975, 0.43, 0.055, 0.30), (5.992, 0.62, 0.055, 0.30),
        (5.998, 0.85, 0.055, 0.30), (5.995, 1.10, 0.055, 0.30), (5.983, 1.40, 0.055, 0.30), (5.962, 1.75, 0.055, 0.30), (5.935, 2.10, 0.055, 0.29),
        (5.905, 2.45, 0.055, 0.27), (5.870, 2.75, 0.055, 0.25), (5.820, 2.94, 0.055, 0.22), (5.715, 3.07, 0.050, 0.20), (5.51, 3.135, 0.040, 0.19),
        (5.15, 3.158, 0.032, 0.19), (4.4, 3.165, 0.030, 0.19), (2.5, 3.168, 0.030, 0.19), (0.0, 3.168, 0.030, 0.19), (-2.5, 3.168, 0.030, 0.19),
        (-4.6, 3.165, 0.030, 0.19), (-5.35, 3.155, 0.030, 0.18), (-5.68, 3.11, 0.030, 0.17), (-5.83, 3.00, 0.030, 0.17), (-5.885, 2.82, 0.030, 0.17),
        (-5.91, 2.50, 0.030, 0.17), (-5.93, 2.05, 0.030, 0.17), (-5.95, 1.60, 0.030, 0.17), (-5.97, 1.20, 0.030, 0.17), (-5.99, 0.90, 0.030, 0.17),
        (-5.998, 0.68, 0.030, 0.17), (-5.995, 0.50, 0.030, 0.17), (-5.975, 0.36, 0.030, 0.17), (-5.94, 0.23, 0.030, 0.17), (-5.90, 0.12, 0.030, 0.17),
    ],
    "nose": 58,
    "tail": 50,
    "corner": 0.45,
    "round_front": 0.25,
    "rows": (1.72, 2.70, 2.86, 2.96),
    "cols": (-5.30, -5.52, -5.66, -5.76),
    "section": [
        (0.08, 1.215), (0.20, 1.232), (0.32, 1.242), (0.48, 1.248), (0.75, 1.250), (1.10, 1.250), (1.55, 1.250), (1.95, 1.246), (2.35, 1.236),
        (2.70, 1.220), (2.95, 1.205), (3.15, 1.19), (3.40, 1.16),
    ],
    "belt": [(-6.0, 0.0), (6.0, 0.0)],
    "front": (4.7, 1.3, 2.4, 0.055, 0.050),
    "back": (-5.0, 1.0, 2.4, 0.020, 0.025),
    "creases": [],
    "axles": (3.40, -2.55),
    "tyre": (0.525, 0.29, 0.285),
    "rim": "hub",
    "track": 1.065,
    "rear_wheels": {"tyre": (0.525, 0.58, 0.285), "rim": "dish", "track": 0.925},
    "arch": 0.625,
    "arch_up": 0.030,
    "flare": 0.004,
    "flare_wide": 0.05,
    "lip": 0.0,
    "lip_deep": 0.030,
    "well": 0.60,
    "bottom": (0.335, 0.310, 0.400),
    "pipe": [-5.95, 0.42, -0.85],
    "skirt": (3.80, -5.75, 0.10, 0.560),
    "band": [(5.44, -4.98, 1.545, 2.880)],
    "doors": {1: [(1.32, 0.02, 1.075, 2.900), (-3.32, -4.62, 1.075, 2.900)], -1: [(5.26, 4.16, 0.420, 2.760)]},
    "panes": {
        1: [(5.32, 4.34, 1.620, 2.780), (4.24, 2.88, 1.620, 2.780), (2.82, 1.44, 1.620, 2.780), (-0.10, -1.60, 1.620, 2.780), (-1.66, -3.20, 1.620, 2.780)],
        -1: [(4.04, 2.66, 1.620, 2.780), (2.60, 1.20, 1.620, 2.780), (1.14, -0.26, 1.620, 2.780), (-0.32, -1.72, 1.620, 2.780), (-1.78, -3.18, 1.620, 2.780), (-3.24, -4.88, 1.620, 2.780)],
    },
    "panels": [
        [(2.70, 1.02), (-1.86, 1.02)],
        [(4.10, 0.34), (4.10, 1.54)], [(2.05, 0.34), (2.05, 1.54)], [(1.38, 0.34), (1.38, 1.02)], [(-0.60, 0.34), (-0.60, 1.54)], [(-1.45, 0.34), (-1.45, 1.02)],
        [(-3.25, 0.34), (-3.25, 1.54)], [(-4.72, 0.36), (-4.72, 2.95)], [(-4.72, 1.52), (-5.62, 1.52)],
    ],
    "markers": [(4.28, 1.16), (0.90, 0.76), (-3.45, 0.76)],
    "louvre": (-4.84, -5.56, 0.70, 1.42),
    "handles": [],
    "front_end": {
        "black": [(0.70, 3.4), ("s", 5.47, 3.4), ("s", 5.47, 1.60), ("f", 1.08, 1.40), ("f", 0.98, 1.24), ("f", 0.86, 1.09), ("f", 0.40, 1.06)],
        "windscreen": [(0.80, 2.640), ("f", 1.02, 2.620), ("s", 5.63, 2.56), ("s", 5.61, 1.74), ("f", 1.06, 1.49), ("f", 0.95, 1.400), ("f", 0.60, 1.375)],
        "display": [(0.82, 2.985), (0.86, 2.715)],
        "panel": [(0.40, 1.10), ("f", 0.84, 1.13), ("f", 0.62, 0.70)],
        "grilles": [
            {"loop": [(0.60, 1.005), (0.52, 0.945)], "depth": 0.026, "round": 0.015, "slats": [(0.968, 0.555, 0.022, False)]},
            {"loop": [(0.54, 0.900), (0.47, 0.840)], "depth": 0.026, "round": 0.015, "slats": [(0.863, 0.495, 0.022, False)]},
            {"loop": [(0.52, 0.455), (0.48, 0.385)], "depth": 0.035, "round": 0.015, "slats": []},
        ],
        "seam": [("f", 0.0, 0.660), ("f", 0.60, 0.660), ("f", 0.80, 0.700), ("s", 5.60, 0.80), ("s", 5.30, 0.80)],
        "marker": [("f", 0.93, 2.925), ("f", 0.93, 2.960), ("f", 1.03, 2.950), ("f", 1.03, 2.915)],
        "lamp": {
            "loop": [("f", 0.62, 0.715), ("f", 0.86, 1.045), ("s", 5.58, 1.150), ("s", 5.62, 0.930), ("f", 0.98, 0.820), ("f", 0.76, 0.700)],
            "round": 0.03,
            "depth": 0.040,
            "strips": [[("f", 0.700, 0.728), ("f", 0.770, 0.722), ("f", 0.975, 0.840), ("s", 5.65, 0.935), ("s", 5.65, 0.955), ("f", 0.970, 0.862), ("f", 0.765, 0.742), ("f", 0.710, 0.746)]],
            "bowls": [("f", 0.780, 0.812, 0.046, 0.022), ("f", 0.890, 0.895, 0.052, 0.022), ("f", 1.000, 0.975, 0.056, 0.022)],
            "amber": [("s", 5.70, 1.040), ("s", 5.62, 1.060), ("s", 5.61, 1.115), ("s", 5.70, 1.095)],
        },
    },
    "rear_end": {
        "window": [(0.92, 2.720), (0.95, 2.020)],
        "seams": [[("r", 0.0, 1.700), ("r", 0.92, 1.700), ("r", 0.94, 0.665), ("r", 0.0, 0.660)]],
        "grille": {"loop": [(0.72, 1.300), (0.72, 0.880)], "depth": 0.030, "round": 0.02, "slats": [(y, 0.71, 0.045, False) for y in (1.25, 1.17, 1.09, 1.01, 0.93)]},
        "bumper": [("r", 0.60, 0.615), ("s", -5.30, 0.615), ("s", -5.30, 0.1)],
        "lamp": {
            "loop": [("r", 1.000, 1.420), ("r", 1.145, 1.420), ("r", 1.145, 0.720), ("r", 1.000, 0.720)],
            "bowls": [(1.073, 1.335, 0.056, TAIL), (1.073, 1.200, 0.056, TAIL), (1.073, 1.065, 0.056, AMBER), (1.073, 0.930, 0.056, METAL), (1.073, 0.800, 0.050, TAIL)],
        },
    },
    "text": (0.030, 2.762),
    "roof": [(1.70, -1.60, 0.93, 0.235, 7), (3.95, 3.25, 0.36, 0.07, 6), (-3.10, -3.80, 0.36, 0.07, 6)],
    "wipers": [((0.66, 1.235), (0.42, 1.49), (-0.36, 1.62)), ((-0.40, 1.235), (-0.48, 1.44), (-1.00, 1.60))],
    "plates": [("f", 0.545, 0.012, 0.0), ("r", 0.520, 0.012, 0.0)],
    "cabin": {
        "lining": {
            1: [(5.42, 0.84), (5.42, 2.93), (-5.55, 2.93), (-5.55, 1.21), (4.06, 1.21), (4.06, 0.84)],
            -1: [(5.42, 0.40), (5.42, 2.93), (-5.55, 2.93), (-5.55, 1.21), (4.08, 1.21), (4.08, 0.40)],
        },
        "planes": [
            (5.45, -5.55, -1.16, 1.16, 2.93, -1, (0.34, 0.34, 0.33)),
            (4.02, -5.55, -0.60, 0.60, 1.10, 1, (0.050, 0.054, 0.060)),
            *((x0, x1, z, z + 0.60, y, 1, (0.050, 0.054, 0.060)) for z in (-1.20, 0.60) for x0, x1, y in ((4.02, 2.74, 1.21), (2.74, -1.89, 1.10), (-1.89, -3.21, 1.21), (-3.21, -5.55, 1.10))),
            (5.70, 4.02, -0.42, 1.18, 0.86, 1, (0.040, 0.041, 0.043)),
            (5.40, 4.05, -1.20, -0.42, 0.44, 1, (0.050, 0.050, 0.050)),
            (5.40, 4.05, -0.80, -0.42, 0.65, 1, (0.050, 0.050, 0.050)),
            (5.78, 5.18, -1.02, 1.12, 1.46, 1, (0.030, 0.030, 0.032)),
        ],
        "cross": [(5.18, -1.02, 1.12, 0.86, 1.46, -1, (0.030, 0.030, 0.032)), (3.98, 0.14, 1.20, 0.86, 2.30, 1, (0.12, 0.12, 0.12)), (4.03, -1.20, -0.42, 0.44, 1.10, 1, (0.10, 0.10, 0.10)), (-5.55, -1.20, 1.20, 1.10, 2.93, 1, (0.16, 0.16, 0.16))],
        "risers": [(5.40, 4.05, -0.80, 0.44, 0.65, (0.35, 0.23, 0.02)), (5.40, 4.05, -0.42, 0.65, 0.86, (0.35, 0.23, 0.02))],
        "seats": [(x, z) for x in (3.35, 2.55, 1.75, 0.95, 0.15, -0.65, -1.45, -2.25, -3.05, -3.85, -4.65) for z in (-0.95, -0.51)] + [(x, z) for x in (3.35, 2.55, -0.65, -1.45, -2.25) for z in (0.95,)],
        "poles": [(3.0, -0.52), (1.35, -0.52), (-0.25, -0.52), (-1.85, -0.52), (-3.45, -0.52), (1.42, 0.62), (-0.08, 0.62), (-3.20, 0.62), (-4.70, 0.62)],
        "driver": (4.42, 1.34, 0.66, 0.26, 0.16),
        "wheel": (4.98, 1.56, 0.225, 1.02),
    },
}

SHAPES["scooter"] = {
    "level": {0: {"tol": 0.0009, "longest": 0.12, "grid": 0.036, "shine": 0.012}, 1: {"tol": 0.004, "longest": 0.3, "grid": 0.12}, 2: {"tol": 0.015, "longest": 0.8, "grid": 0.5}},
    "front": (0.790, 0.250, 0.041, 0.184),
    "rear": (-0.480, 0.260, 0.046, 0.186),
    "rake": 26.5,
    "offset": 0.035,
    "seat": [0.0, 0.775],
    "bars": [0.355, 0.992, 0.275],
    "feet": [0.235, 0.292, 0.100],
    "pipe": [-0.775, 0.392, 0.168],
    "shield": [
        (0.935, 0.512, 0.452, 0.075, 0.000, 2.0), (0.900, 0.560, 0.444, 0.112, 0.004, 1.95), (0.850, 0.625, 0.436, 0.150, 0.010, 1.88),
        (0.790, 0.698, 0.430, 0.180, 0.018, 1.80), (0.735, 0.768, 0.425, 0.198, 0.026, 1.76), (0.700, 0.806, 0.422, 0.204, 0.030, 1.75),
        (0.665, 0.802, 0.419, 0.207, 0.030, 1.78), (0.620, 0.768, 0.415, 0.207, 0.026, 1.85), (0.580, 0.718, 0.412, 0.204, 0.020, 1.95),
        (0.540, 0.672, 0.407, 0.199, 0.014, 2.05), (0.460, 0.606, 0.397, 0.189, 0.006, 2.2), (0.370, 0.552, 0.388, 0.177, 0.000, 2.3),
        (0.290, 0.514, 0.380, 0.166, 0.000, 2.3), (0.210, 0.485, 0.373, 0.152, 0.000, 2.3),
    ],
    "shield_outline": [(0.0, 0.930), (0.40, 0.930), (0.40, 0.215), (0.165, 0.215), (0.150, 0.330), (0.142, 0.440), (0.125, 0.520), (0.085, 0.572), (0.0, 0.590)],
    "shield_trim": [(0.142, 0.200), (0.127, 0.440), (0.105, 0.545), (0.150, 0.560), (0.185, 0.470), (0.205, 0.330), (0.215, 0.200)],
    "headlamp": {
        "loop": [(-0.05, 0.698), (0.100, 0.694), (0.225, 0.706), (0.262, 0.690), (0.190, 0.630), (0.100, 0.608), (-0.05, 0.606)],
        "bowls": [(0.060, 0.654), (0.140, 0.660)],
        "strip": [(0.120, 0.716), (0.250, 0.742), (0.250, 0.752), (0.120, 0.728)],
        "amber": [(0.256, 0.743), (0.325, 0.760), (0.325, 0.773), (0.256, 0.754)],
        "seams": [[(0.0, 0.848), (0.130, 0.836), (0.250, 0.838), (0.395, 0.872)], [(0.262, 0.690), (0.310, 0.655), (0.395, 0.640)]],
    },
    "front_plate": 0.800,
    "inner": [(0.930, 0.447, 0.080), (0.900, 0.438, 0.108), (0.850, 0.428, 0.146), (0.790, 0.420, 0.176), (0.720, 0.414, 0.194), (0.620, 0.406, 0.202), (0.500, 0.393, 0.190), (0.380, 0.382, 0.174), (0.290, 0.374, 0.160)],
    "floor": {
        "plate": (0.400, 0.030, 0.290, 0.150),
        "sill": [(0.490, 0.232, 0.142, 0.006, 0.024), (0.470, 0.236, 0.147, 0.016, 0.046), (0.380, 0.250, 0.158, 0.020, 0.052), (0.180, 0.246, 0.160, 0.021, 0.050), (0.020, 0.262, 0.152, 0.020, 0.050), (-0.130, 0.345, 0.138, 0.010, 0.026)],
        "belly": [(0.470, 0.255, 0.0, 0.110, 0.040), (0.380, 0.215, 0.0, 0.130, 0.055), (0.050, 0.205, 0.0, 0.125, 0.055), (-0.060, 0.240, 0.0, 0.100, 0.050)],
    },
    "tail": {
        "chart": (1.16, 0.36),
        "rows": [
            (0.00, 0.272, 0.655, 0.085, 0.290, 0.100), (0.08, 0.236, 0.668, 0.060, 0.280, 0.112), (0.18, 0.140, 0.677, 0.005, 0.292, 0.126),
            (0.32, -0.010, 0.688, -0.095, 0.350, 0.144), (0.47, -0.180, 0.700, -0.225, 0.462, 0.156), (0.64, -0.390, 0.726, -0.400, 0.572, 0.150),
            (0.82, -0.610, 0.768, -0.590, 0.640, 0.118), (1.00, -0.840, 0.812, -0.785, 0.690, 0.066),
        ],
        "bulge": [(0.0, 0.86), (0.15, 0.94), (0.40, 1.0), (0.70, 0.98), (1.0, 0.88)],
        "dark": [(-0.10, -0.10), (0.085, -0.10), (0.160, 0.130), (0.280, 0.225), (0.500, 0.250), (0.800, 0.245), (1.30, 0.240), (1.30, 0.50), (-0.10, 0.50)],
        "seams": [[(0.085, 0.0), (0.160, 0.130), (0.280, 0.225), (0.500, 0.250), (0.800, 0.245), (1.155, 0.240)], [(0.0, 0.135), (0.155, 0.125)], [(0.620, 0.245), (0.690, 0.120), (0.780, 0.002)]],
        "amber": (-0.800, 0.716, 0.108),
        "rail": [(-0.440, 0.782, 0.122), (-0.560, 0.822, 0.128), (-0.720, 0.862, 0.108), (-0.815, 0.880, 0.070), (-0.838, 0.884, 0.0)],
        "mudguard": [(-0.690, 0.655, 0.0), (-0.775, 0.580, 0.0), (-0.850, 0.470, 0.0), (-0.900, 0.350, 0.0)],
    },
    "cushion": [
        (0.292, 0.678, 0.040, 0.012), (0.262, 0.700, 0.080, 0.034), (0.150, 0.722, 0.112, 0.046), (0.0, 0.731, 0.136, 0.046), (-0.140, 0.740, 0.145, 0.046),
        (-0.240, 0.762, 0.142, 0.054), (-0.330, 0.784, 0.132, 0.056), (-0.470, 0.798, 0.116, 0.050), (-0.600, 0.812, 0.090, 0.038), (-0.665, 0.816, 0.048, 0.016),
    ],
    "engine": {
        "belt": [(0.030, 0.265, -0.105, 0.020, 0.045), (-0.030, 0.262, -0.112, 0.040, 0.080), (-0.230, 0.262, -0.112, 0.040, 0.070), (-0.430, 0.262, -0.112, 0.040, 0.092), (-0.550, 0.262, -0.104, 0.024, 0.055)],
        "filter": [(-0.130, 0.395, -0.105, 0.030, 0.034), (-0.190, 0.402, -0.115, 0.040, 0.055), (-0.360, 0.418, -0.115, 0.038, 0.050), (-0.420, 0.420, -0.105, 0.024, 0.030)],
        "block": [(0.020, 0.270, 0.015, 0.070, 0.055), (-0.060, 0.280, 0.020, 0.090, 0.085), (-0.210, 0.300, 0.020, 0.085, 0.090), (-0.290, 0.290, 0.000, 0.055, 0.060)],
        "header": [(0.010, 0.215, 0.060), (-0.060, 0.160, 0.105), (-0.170, 0.165, 0.140), (-0.290, 0.225, 0.156)],
        "muffler": [(-0.270, 0.218, 0.156, 0.020, 0.022), (-0.330, 0.236, 0.162, 0.040, 0.050), (-0.500, 0.292, 0.168, 0.046, 0.066), (-0.660, 0.348, 0.168, 0.044, 0.062), (-0.740, 0.378, 0.168, 0.028, 0.040)],
        "guard": [(-0.360, 0.250, 0.203, 0.006, 0.030), (-0.460, 0.284, 0.212, 0.008, 0.044), (-0.640, 0.346, 0.210, 0.007, 0.036)],
        "pipe_end": (-0.775, 0.392, 0.168),
        "fan": (-0.105, 0.285, 0.108, 0.078),
        "bolts": [(-0.480, 0.260, -0.152, 0.040), (-0.030, 0.262, -0.150, 0.028), (-0.230, 0.300, -0.150, 0.012), (-0.330, 0.220, -0.150, 0.012)],
        "strut": [(-0.470, 0.330, -0.140), (-0.415, 0.600, -0.128)],
        "stands": [
            ([(0.060, 0.185, -0.120), (-0.060, 0.160, -0.150), (-0.205, 0.158, -0.158)], 0.009),
            ([(-0.130, 0.200, -0.070), (-0.300, 0.140, -0.095)], 0.010), ([(-0.130, 0.200, 0.070), (-0.300, 0.140, 0.095)], 0.010), ([(-0.300, 0.140, -0.110), (-0.300, 0.140, 0.110)], 0.010),
            ([(-0.120, 0.300, -0.165), (-0.150, 0.262, -0.182), (-0.330, 0.275, -0.186), (-0.345, 0.285, -0.215)], 0.008),
        ],
    },
    "steering": {
        "fork": 0.066,
        "guard": (0.290, 0.222, 0.062, 0.095),
        "guard_outline": [(0.0, 0.080), (0.030, 0.115), (0.070, 0.230), (0.095, 0.340), (0.095, 0.560), (0.080, 0.680), (0.0, 0.720)],
        "cowl": [(0.0, 0.412, 1.000, 0.098, 0.058), (0.060, 0.408, 1.001, 0.094, 0.056), (0.115, 0.396, 1.000, 0.076, 0.046), (0.155, 0.384, 0.998, 0.046, 0.034), (0.180, 0.376, 0.996, 0.026, 0.026)],
        "stalk": [(0.378, 1.020, 0.165), (0.402, 1.110, 0.200), (0.392, 1.190, 0.268), (0.386, 1.225, 0.300)],
        "mirror": (0.380, 1.240, 0.305),
    },
    "box": (-0.700, 0.900, 0.0, 0.40, 0.45, 0.32),
}

KINDS = {name: (lambda mesh, level, k=k, make={"bus": Bus, "scooter": Scooter}.get(name, Car): make(mesh, level, k).draw()) for name, k in SHAPES.items()}


# --- shade and file ----------------------------------------------------------


def shade(rows, tri, quiet) -> None:
    """Darkens points that other parts of the vehicle, or the road below it, shut off from the sky."""
    open_ = quiet | (rows[tri[:, 0], 10] == GLASS)
    tree = BVHTree.FromPolygons(rows[:, :3].tolist(), tri[~open_].tolist())
    n = 40
    i = np.arange(n) + 0.5
    up = np.sqrt(1 - i / n)
    a = math.pi * (1 + 5**0.5) * i
    rays = np.c_[np.sqrt(i / n) * np.cos(a), np.sqrt(i / n) * np.sin(a), up]
    low, high = rows[:, :3].min(0), rows[:, :3].max(0)
    for v in range(len(rows)):
        p, m = rows[v, :3], rows[v, 3:6]
        s = np.array([0, 0, 1.0]) if abs(m[2]) < 0.9 else np.array([1.0, 0, 0])
        x = unit(np.cross(s, m))
        y = np.cross(m, x)
        o = Vector(p + m * (0.03 if rows[v, 10] == PAINT else 0.003))
        shut = 0.0
        for d in rays[:, :1] * x + rays[:, 1:2] * y + rays[:, 2:] * m:
            if tree.ray_cast(o, Vector(d), 1.6)[0] is not None:
                shut += 1
            elif d[1] < -0.02:
                g = p + d * (p[1] / -d[1])
                if low[0] < g[0] < high[0] and low[2] < g[2] < high[2]:
                    shut += 0.8
        rows[v, 6:9] *= 1 - 0.75 * shut / n


def write(path: Path, kinds: list[tuple[str, np.ndarray, np.ndarray, dict]]) -> None:
    """GLB with one mesh for each kind. Blender's exporter cannot write `_PART` as two unsigned bytes."""
    blob, views, accessors, meshes, nodes = b"", [], [], [], []

    def put(data: np.ndarray, kind: str, component: int, stride: int, normalized=False, **more) -> int:
        nonlocal blob
        raw = data.tobytes()
        view = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw), "target": 34963 if stride == 0 else 34962}
        if stride:
            view["byteStride"] = stride
        views.append(view)
        blob += raw + b"\0" * (-len(raw) % 4)
        entry = {"bufferView": len(views) - 1, "componentType": component, "count": len(data) if stride else data.size, "type": kind, **more}
        if normalized:
            entry["normalized"] = True
        accessors.append(entry)
        return len(accessors) - 1

    for name, rows, tri, extras in kinds:
        pos = rows[:, :3].astype("<f4")
        part = np.zeros((len(rows), 4), "u1")
        part[:, :2] = rows[:, 9:11]
        attributes = {
            "POSITION": put(pos, "VEC3", 5126, 12, min=pos.min(0).tolist(), max=pos.max(0).tolist()),
            "NORMAL": put(rows[:, 3:6].astype("<f4"), "VEC3", 5126, 12),
            "COLOR_0": put(rows[:, 6:9].astype("<f4"), "VEC3", 5126, 12),
            "_PART": put(part, "VEC2", 5121, 4),
        }
        index = put(tri.astype("<u4"), "SCALAR", 5125, 0)
        meshes.append({"name": name, "primitives": [{"attributes": attributes, "indices": index, "material": 0}]})
        nodes.append({"name": name, "mesh": len(meshes) - 1, "extras": extras})
    doc = {
        "asset": {"version": "2.0", "generator": "scripts/blender/vehicles.py"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": [{"name": "vehicle", "pbrMetallicRoughness": {"metallicFactor": 0, "roughnessFactor": 0.5}}],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(blob)) + struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(blob), b"BIN\0") + blob)


def build(name: str, level: int) -> tuple[str, np.ndarray, np.ndarray, dict]:
    mesh = Mesh()
    extras = KINDS[name](mesh, LEVELS[level])
    rows, tri, quiet = mesh.done()
    shade(rows, tri, quiet)
    if level == 2:
        rows[rows[:, 10] == PAINT, 6:9] *= 0.95  # the gaps, handles and shadows it leaves out
    return name, rows, tri, extras


if __name__ == "__main__":
    out, level, *names = sys.argv[sys.argv.index("--") + 1 :]
    made = [build(n, int(level)) for n in names or KINDS]
    for n, rows, tri, _ in made:
        print(f"{n}: {len(tri)} triangles, {len(rows)} points, size {np.round(np.ptp(rows[:, :3], axis=0), 3)} from {np.round(rows[:, :3].min(0), 3)}")
    write(Path(out), made)
