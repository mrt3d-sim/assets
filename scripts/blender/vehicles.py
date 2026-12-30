"""Cars, a bus and a scooter for the road before the start view, and all who ride in and on them.

Usage: blender -b --factory-startup --python scripts/blender/vehicles.py -- <vehicles.params.json> <out-dir>

A body is a formula made from the curves in params/vehicles.yaml; all that lies on it is cut into it, and its normals come from the formula.
The people come from people.py.
Frame, attributes, parts, finishes and extras: docs/specification.md "Vehicles".
"""

from __future__ import annotations

import json
import math
import struct
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import tessellate_polygon

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import run_main  # noqa: E402
from forms import (  # noqa: E402
    AMBER, BLACK, BODY, CLEAR, DISPLAY, EXTRA, FRONT_LEFT, GLASS, HEAD, INSIDE, LEVELS, MATT, METAL, ORANGE, OTHER, PAINT, PLASTIC, PLATE, POWER, REAR_LEFT, RUBBER,
    SEAM, SIDE, SILVER, STEER, TAIL, TINTED, TRIM, WHITE, Area, Level, Mesh, Patch, Sheet, blob, ccw, circle, clip, corner, dense, eased, extent,
    facing, inset, inside, joined, lathe, loft, outward, ring, rounded, smooth, soften, spline, strip, swell, table, thin, through, unit,
)
from people import Cast  # noqa: E402

FOLD = 0.011  # half the width of the round edge of a crease
SKIRT = (0.085, 0.087, 0.092)  # of the bus

# --- the body ----------------------------------------------------------------


class Body:
    """Right half of a body: the side z = half(x, y) and the outline seen from the side, joined by a rounded edge.

    The outline is a spline of rows (x, y, crown, round): `crown` z^2 is how far it lies further in at z from the
    middle, `round` the radius of the edge to the side. Two charts cover the body. The wall is seen along level rays
    (front, corner, side, corner, rear; s runs along it), the lid from above (bonnet, windscreen, roof).
    """

    def __init__(self, k: dict):
        self.k = k
        self.flares = [k["arch"] + k.get("cladding", 0) + f * k["flare_wide"] for f in (0, 0.4, 1)]  # round each wheel: its edge, where it falls steepest, where it ends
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
        self._soften()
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
        for row in k["creases"]:
            xa, _, xb, _, h, below, above, fade = row
            r = FOLD  # the two flanks end where they began, so the steep one is as much steeper as it is shorter
            up = (2 * below - r) / (2 * below**2)
            slopes = [0, up, -up * (2 * below + r) / (2 * above + r), 0]
            w = w + h * smooth((xa - x) / fade) * smooth((x - xb) / fade) * swell(y - crease_line(row, x), [-2 * below, -r, r, 2 * above], slopes)
        for ax in k["axles"]:
            w = w + k["flare"] * (1 - swell(np.hypot(x - ax, y - k["tyre"][0] - k["arch_up"]), self.flares, [0, 2 / k["flare_wide"], 0]))
        return w

    # outline ---------------------------------------------------------

    def _soften(self, grid=0.01, soft=0.05):
        """Crown and round over the side view. Inside the nose the nearest place jumps from the front to the bonnet, and without this the body has a step there."""
        low = self.p[:, :2].min(0) - 0.1
        size = (np.ptp(self.p[:, :2], axis=0) + 0.2) // grid + 1
        x, y = np.meshgrid(*(a + grid * np.arange(n) for a, n in zip(low, size)), indexing="ij")
        c = spline(self.ctrl, self.foot(x.ravel(), y.ravel())[1])[0][:, 2:].reshape(*x.shape, 2)
        w = round(3 * soft / grid)
        bell = np.exp(-0.5 * (np.arange(-w, w + 1) * grid / soft) ** 2)
        for axis in (0, 1):
            c = np.pad(c, [(w, w) if i == axis else (0, 0) for i in range(3)], "edge")
            c = np.apply_along_axis(np.convolve, axis, c, bell / bell.sum(), "valid")
        self.soft = low, grid, c

    def crown_round(self, q):
        """Crown and round at places (x, y) of the side view."""
        low, grid, c = self.soft
        at = np.clip((q - low) / grid, 0, np.array(c.shape[:2]) - 1.001)
        i, j = at.astype(int).T
        u, v = (at % 1).T[:, :, None]
        return ((c[i, j] * (1 - u) + c[i + 1, j] * u) * (1 - v) + (c[i, j + 1] * (1 - u) + c[i + 1, j + 1] * u) * v).T

    def foot(self, x, y, t=None):
        """Distance to the outline and parameter of the nearest place on it; `t` is where to look."""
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
        return ((q - p[:, :2]) * n).sum(1), t

    def field(self, p, t=None):
        x, y, z = p[:, 0], p[:, 1], np.abs(p[:, 2])
        d, t = self.foot(x, y, t)
        crown, r = self.crown_round(p[:, :2])
        g = d + crown * z * z - self.dome(t, z)
        h = z - self.half(x, y)
        u, v = np.maximum(1 + h / r, 0), np.maximum(1 + g / r, 0)
        return np.where((u > 0) & (v > 0), r * ((u**POWER + v**POWER) ** (1 / POWER) - 1), np.maximum(h, g))

    def dome(self, t, z):
        """What stands out of the smooth nose: folds of the bonnet, a raised middle with a soft edge that runs back and outwards, and the lip under the grille."""
        out = np.zeros_like(z)
        x, y = (np.interp(t, self.t, self.p[:, i]) for i in (0, 1))
        if "chin" in self.k:
            at, high, h, end = self.k["chin"]
            out = out + (x > 0) * h * ramp((at + high / 2 - y) / high) * smooth((end - z) / 0.3)
        for x0, z0, x1, z1, h, wide in self.k.get("folds", []):
            f = np.clip((x - x0) / (x1 - x0), 0, 1)
            here = smooth((x - x1 + 0.12) / 0.24) * smooth((x0 + 0.05 - x) / 0.2)
            out = out + h * here * ramp((z0 + (z1 - z0) * f + wide / 2 - z) / wide)
        return out

    def normal(self, p, _q=None):
        h = 4e-4
        g = np.empty_like(p)
        t = self.foot(p[:, 0], p[:, 1])[1]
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
        lift = self.dome(t, z)
        h = c[:, 2] * z * z - lift
        for _ in range(40):
            p = c[:, :2] - n * h[:, None]
            crown, r = self.crown_round(p)
            u = np.clip(1 + (z - self.half(p[:, 0], p[:, 1])) / r, 0, 0.98)
            h = crown * z * z - lift + r * (1 - (1 - u**POWER) ** (1 / POWER))
        return np.c_[p, z]

    def edge(self, t):
        """Where lid and wall meet at `t`: the middle of the rounded edge."""
        c, v, _ = spline(self.ctrl, t)
        n = unit(np.c_[v[:, 1], -v[:, 0]])
        p, z = c[:, :2], np.full(len(t), 0.6)
        for _ in range(40):
            crown, r = self.crown_round(p)
            g = r * (2 ** (-1 / POWER) - 1)
            p = c[:, :2] + n * (g - crown * z * z + self.dome(t, z))[:, None]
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


# --- cars --------------------------------------------------------------------


def seen(pos, tri, way):
    """Without the triangles that look away from `way`."""
    return tri[unit(np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])) @ unit(np.array(way, float)) > -0.3]


class Car:
    """One car from its measures `k`: the body with all that is cut into it, then the parts that stand on it."""

    def __init__(self, mesh: Mesh, level: Level, k: dict, cast: Cast):
        self.mesh, self.k, self.cast = mesh, k, cast
        self.level = level = replace(level, **k["level"][level.rank] if "level" in k else {})
        self.body = b = Body(k if level.rank == 0 else {n: v for n, v in k.items() if n != "chin"})  # a coarse mesh makes spots of light of the narrow lip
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
        belt = lambda x: y0 + (x - x0) * (y1 - y0) / (x1 - x0)
        self.belt = belt
        on = (top[:, 1] > belt(top[:, 0])) & (top[:, 0] > w["top"]) & (top[:, 0] < x1)
        top = top[on]
        x = np.linspace(x0, top[0, 0], 60)
        self.band = soften(np.vstack([np.c_[x, belt(x)], top[1:]]), w.get("round", 0.03))
        inner = inset(self.band, 0.012)
        out = []
        for a, b in w["panes"]:
            p = clip(inner, (a[0], 1.0), (a[1], 1.5))
            p = clip(p, (b[1], 1.5), (b[0], 1.0))
            out.append(soften(p, 0.028))
        return out

    def side(self, w: Sheet, side: int) -> None:
        k, S = self.k, lambda p: self.view("s", p)
        if not self.far:
            for pieces in k["doors"]:
                self.seam(w, S(joined(pieces)))
            self.folds(w)
        if self.fine:
            if side < 0 and k.get("flap"):
                x, y = k["flap"]
                q = rounded([(x - 0.085, y - 0.08), (x + 0.085, y - 0.08), (x + 0.08, y + 0.08), (x - 0.08, y + 0.08)], 0.035)
                self.seam(w, S(np.vstack([q, q[:1]])), 0.009)
            for x, y in k["handles"]:  # the hollow behind the handle, dark towards its middle
                edge, low = (ccw(S(circle((0, 0), size, 10) * [0.070, 0.038] + [x + 0.030, y])) for size in (1.0, 0.55))
                w.area(edge, PAINT, WHITE, low=[np.vstack([low, low[:1]])], dim=0.22, grid=False)
                w.lines.append(np.vstack([low, low[:1]]))
        elif not self.far:
            for x, y in k["handles"]:  # the hollow under it, and a dark one itself
                for low, high, finish, rgb in ((-0.030, 0.0, PAINT, SEAM), (-0.004, 0.018, MATT, PLASTIC))[: 2 if k.get("dark_handles") else 1]:
                    self.lay(w, S([(x - 0.1, y + low), (x + 0.1, y + low), (x + 0.1, y + high), (x - 0.1, y + high)]), finish, rgb)
        if k.get("sill") and (not self.far or k.get("cladding")):
            (f, b), r, y = k["axles"], k["arch"], k["sill"]
            q = S([*self.far_arch(0)[-2:], *self.far_arch(1)[:-3:-1]]) if self.far else w.loop(S([(f - r, y), (b + r, y), (b + r, 0.1), (f - r, 0.1)]))
            w.area(q, MATT, TRIM, depth=-0.006 if self.fine else 0, wall=(MATT, TRIM), grid=False)
        if not self.far:
            for q in k.get("panels", []):
                self.dent(w, S(soften(q, 0.07)), 0.022)
            if k.get("rail"):
                x0, x1, y = k["rail"]
                self.put(w, S([(x0, y - 0.011), (x1, y - 0.011), (x1, y + 0.011), (x0, y + 0.011)]), MATT, BLACK, depth=0.012)
        if self.far:
            w.area(w.loop(S(self.band), 0.6), GLASS, BLACK)
        elif k["windows"]["panes"]:
            w.area(w.loop(S(self.band)), MATT, BLACK)
            if self.fine and k["windows"].get("bright"):
                (x0, _), (x1, _) = k["windows"]["belt"]
                low = self.band[np.argsort(self.band[:, 0])]
                low = np.array([(x, self.belt(x) + 0.0015) for x in np.linspace(x0 + 0.04, self.band[:, 0].max() - 0.05, 40)])
                w.area(w.loop(S(np.vstack([low, (low + [0, 0.011])[::-1]]))), METAL, (0.60, 0.61, 0.63), grid=False)
            for i, p in enumerate(self.panes):
                self.pane(w, S(p), rgb=TINTED if i else CLEAR)

    def bonnet(self):
        """Its side line on the lid and its front edge on the wall, which runs over the grille and the lamps; they meet where the two charts do."""
        back, margin = self.k["top"]["bonnet"]
        a = np.linspace(self.body.along(back), self.edge_arc[0], 2000)
        side = np.c_[a, self.lid_edge(a) - margin]
        side = side[inside(side, self.rim)]
        p = self.body.lid(side[-1:])
        end = [self.body.chart_s(p)[0], p[0, 1]]
        lip = dense(self.mixed(self.k["front_end"]["lip"]))
        lip = lip[lip[:, 0] < end[0]]
        return side, corner(lip, dense([lip[-1], end]), 0.05)

    def folds(self, w: Sheet) -> None:
        """Where the slope of a crease or of the flare round a wheel has a corner runs an edge of the mesh, so that the light breaks along it and not in teeth."""
        for row in self.k["creases"]:
            x = np.linspace(row[0] - 0.25 * row[7], row[2] + 0.25 * row[7], 80)
            q = self.view("s", np.c_[x, crease_line(row, x)])
            p = self.body.wall(q)
            x = x[thin(np.c_[p, self.body.normal(p) * self.level.shine], self.level.tol, self.level.longest)]
            for d in fold_lines(row, self.fine):
                w.lines += w.free(self.view("s", np.c_[x, crease_line(row, x) + d]))
        for ax in self.k["axles"] if self.fine else []:
            for r in self.body.flares[1:]:
                w.lines += w.free(self.view("s", self.round_wheel(ax, r)))

    def masks(self) -> list[np.ndarray]:
        """Windows, lamps, wheel arches and sill: below them the mesh needs no seam and no crease."""
        k, S = self.k, lambda p: self.view("s", p)
        (f, b), r = k["axles"], k["arch"] + k.get("cladding", 0)
        ends = lambda q: np.vstack([q, [q[-1, 0], 0.05], [q[0, 0], 0.05]])
        out = [S(self.band), *(ends(S(self.round_wheel(ax, r))) for ax in (f, b)), *(self.mixed(k[end]["lamp"]["loop"]) for end in ("front_end", "rear_end"))]
        out += [self.both("r", k["rear_end"]["window"])] if k["rear_end"].get("window") else []
        return out + ([S([(f, k["sill"]), (b, k["sill"]), (b, 0.05), (f, 0.05)])] if k.get("sill") else [])

    def far_arch(self, i):
        """The dark front (0) or rear (1) arch as drawn from afar, from its foot beside the bumper. A dark bumper and the sill end in its corners, for each one of their own costs triangles."""
        k, way, y = self.k, 1 - 2 * i, self.k["tyre"][0] + self.k["arch_up"]
        r, end = k["arch"] * 1.03 + k.get("cladding", 0), k[("front_end", "rear_end")[i]]
        a = np.r_[0, np.linspace(math.asin((end["valance"][-2][2] - y) / r) if end.get("bumper") is True else math.pi / 6, math.pi, 6)]
        x = k["axles"][i]
        return np.vstack([[(x + way * r, 0.1)], np.c_[x + way * r * np.cos(a), y + r * np.sin(a)], [(x - way * r, 0.1)]])

    def valance(self, w: Sheet, v):
        """The dark lower part of a bumper; its last two points lie at the wheel arch."""
        i = "fr".index(v)
        points = self.k[("front_end", "rear_end")[i]]["valance"]
        return self.both(v, [*points[:-2], *(("s", *p) for p in self.far_arch(i)[2::-1])]) if self.far else w.loop(self.both(v, points))

    def round_wheel(self, ax, r):
        """Points round the wheel arch at `ax` at the distance `r` from its middle, seen from the side; they end a little below the body."""
        y = self.k["tyre"][0] + self.k["arch_up"]
        low = math.asin((self.k["bottom"][0] - 0.012 - y) / r)
        a = np.linspace(low, math.pi - low, 19 if self.fine else 17)
        return np.c_[ax + r * np.cos(a), y + r * np.sin(a)]

    def level_line(self, v, y, z):
        """Chart points at each `z` as seen from the front or the rear where the nearest place of the outline has the height `y`; towards the corners they lie elsewhere."""
        body, s = self.body, self.view(v, np.c_[z, np.full(len(z), y)])[:, 0]
        up = np.linspace(-0.04, 0.10, 60)
        p = body.wall(np.c_[np.repeat(s, 60), np.tile(y + up, len(z))])
        at = np.interp(body.foot(p[:, 0], p[:, 1])[1], body.t, body.p[:, 1]).reshape(len(z), 60)
        return np.c_[s, [y + np.interp(y, row, up) for row in at]]

    def soft(self, q, radius):
        """The polygon with round corners, where one sees that they are."""
        return soften(q, radius) if self.fine else q

    def lay(self, sheet: Sheet, q, finish, rgb, off=0.0) -> None:
        """A polygon laid on the body, over those it covers. That takes a third of the triangles of one that is cut into it."""
        q, first, more = np.asarray(q, float), *((0.008, 0.005), (0.012, 0.005), (0.030, 0.015))[self.level.rank]  # from afar less than that flickers
        self.flats.append((sheet, q, finish, rgb, max([off + first, *(o + more for s, p, *_, o in self.flats if s is sheet and inside(q, p).any())])))

    def put(self, sheet: Sheet, q, finish, rgb, **deep) -> None:
        """A part of its own colour, at the finest level cut in and `deep`, else laid on."""
        if self.fine:
            sheet.area(sheet.loop(q), finish, rgb, grid=False, **deep)
        else:  # as exact as two that lie on each other need; of few points both halves have to have the same
            self.lay(sheet, sheet.loop(self.half(sheet, q) if self.far else q, (0.02 if self.far else 0.0025) / self.level.tol), finish, rgb)

    def seam(self, sheet: Sheet, q, wide=0.011, flat=False):
        if self.fine and not flat:
            sheet.gap(q, wide)
            return
        for piece in sheet.free(dense(q, 0.003)):  # wider and lighter than it is, or it breaks into dots
            c = sheet.keep(piece)
            d = unit(np.gradient(c, axis=0))
            n = np.c_[-d[:, 1], d[:, 0]] * wide / 2
            self.lay(sheet, self.half(sheet, np.vstack([c + n, (c - n)[::-1]])), PAINT, (0.3,) * 3 if self.fine else SEAM)

    def dent(self, sheet: Sheet, q, wide, deep=0.010):
        """A part of the body that lies `deep` below the rest, with a slope of the width `wide` round it."""
        q = sheet.loop(q)
        floor = sheet.loop(inset(q, wide))
        sheet.area(q, PAINT, WHITE, low=[np.vstack([floor, floor[:1]])], deep=deep, grid=False)
        sheet.area(floor, PAINT, WHITE, depth=deep)

    def pane(self, sheet: Sheet, q, seal=0.012, depth=0.014, border=0.0, rgb=TINTED):
        """A pane in its seal; `border` is the black print behind the edge of a glued pane, the lighter `rgb` the clearer the glass."""
        if self.far:
            sheet.area(inset(sheet.loop(q), seal), GLASS, BLACK)
            return
        if not self.fine:
            q = sheet.loop(q)
            if border:
                sheet.area(q, MATT, BLACK, grid=False)
            sheet.area(inset(q, max(seal, border)), GLASS, rgb, grid=False)
            return
        glass = sheet.pane(q, seal, depth, rgb=rgb, grid=border > 0)
        if border:
            self.after.append((sheet, glass.loop, border, depth + 0.004))

    def front(self, w: Sheet) -> None:
        k = self.k["front_end"]
        if k.get("valance") and (not self.far or k.get("bumper")):
            w.area(self.valance(w, "f"), MATT, PLASTIC, grid=False)
        high = lambda g: np.ptp([p[-1] for p in g["loop"]])
        for g in k["grilles"]:
            if not self.far or high(g) > 0.13:
                self.grille(w, "f", g)
        if self.fine:
            for line in k["seams"]:
                w.gap(eased(self.mixed(line)))
            if "chin" in self.k:
                y, slope, _, end = self.k["chin"]
                w.lines += [self.level_line("f", y + d * slope, np.linspace(-0.02, end, 10)) for d in (-0.5, 0.0, 0.5)]
        if not self.far:
            self.seam(w, self.bonnet()[1], flat=True)
        for f in k.get("fogs", []):
            if self.far and high(f) < 0.2:
                continue
            loop = w.loop(soften(self.mixed(f["loop"]), 0.018))
            if self.fine:
                w.area(w.loop(inset(loop, -0.020)), PAINT, WHITE, low=[np.vstack([loop, loop[:1]])], deep=0.014, grid=False)
            self.put(w, loop, MATT, PLASTIC, depth=0.044, wall=(MATT, TRIM))
            if "lamp" in f and not self.far:
                self.bulb(w, *f["lamp"], 0.020, True)
        self.lamp(w, k["lamp"])

    def grille(self, w: Sheet, v: str, g: dict) -> None:
        """Dark opening with level slats; `metal` slats are bright."""
        loop = ccw(self.soft(self.both(v, g["loop"]), g.get("round", 0.03)))
        if g.get("frame") and self.fine:
            w.area(w.loop(inset(loop, -0.010)), METAL, (0.55, 0.56, 0.58), depth=-0.004, grid=False)
        if g.get("bevel") and self.fine:
            wide, deep = g["bevel"]
            w.area(w.loop(inset(loop, -wide)), PAINT, WHITE, low=[np.vstack([loop, loop[:1]])], deep=deep, grid=False)
        loop = w.loop(loop)
        self.put(w, loop, MATT, BLACK, depth=g["depth"])
        if self.far:
            return
        edge = inset(loop, 0.003)
        for y, half, high, metal in g["slats"]:
            q = ccw(self.both(v, [(half, y + high / 2), (half, y - high / 2)]))
            for a, b in zip(edge, np.roll(edge, -1, 0)):
                q = clip(q, a, b)
            self.put(w, q, METAL if metal else MATT, (0.55, 0.56, 0.58) if metal else TRIM, depth=0.008, wall=(MATT, PLASTIC))

    def lamp_edge(self, w: Sheet, l: dict, radius: float):
        """Edge of a lamp; from afar with sharp corners, because thinning would make a round one smaller."""
        q = self.mixed(l["loop"])
        return w.loop(q, 0.65) if self.far else w.loop(soften(q, l.get("round", radius)))

    def lamp(self, w: Sheet, l: dict) -> None:
        """Headlamp: a dark housing under a clear cover with bright bowls, a light strip and an indicator; at the coarser levels light grey in a dark rim."""
        loop = self.lamp_edge(w, l, 0.02)
        if self.fine:  # deep round the bowls; beyond them it comes close to the cover, or the road shows through the lamp at the far corner of the car
            dish = METAL, (0.50, 0.51, 0.53)
            v, z, y, r, _ = max(l["bowls"], key=lambda q: q[1])
            end = self.mixed([(v, z + r + 0.008, y)])[0, 0]
            low = clip(inset(loop, 0.012), (end, 0), (end, 1))
            w.area(loop, *dish, depth=0.012, low=[np.vstack([low, low[:1]])], deep=l["depth"], wall=(MATT, BLACK), grid=False)
            w.area(low, *dish, depth=l["depth"], grid=False)
            self.covers.append((w, loop))
        else:
            self.put(w, loop, MATT, PLASTIC)
            self.put(w, inset(dense(loop, closed=True), 0.012), HEAD, (0.36, 0.363, 0.37))
            if self.far:
                return
        for q in l["strips"]:
            self.put(w, self.mixed(q), HEAD, WHITE if self.fine else (0.74, 0.74, 0.75), depth=0.008, wall=(METAL, (0.5, 0.5, 0.52)))
        self.put(w, self.soft(self.mixed(l["amber"]), 0.008), AMBER, ORANGE, depth=0.007)
        for x in l["bowls"]:
            self.bulb(w, *x)

    def rear(self, w: Sheet) -> None:
        k = self.k["rear_end"]
        if k.get("valance") and (not self.far or k.get("bumper")):
            w.area(self.valance(w, "r"), MATT, PLASTIC, depth=-k.get("ledge", 0) if self.fine else 0, wall=(MATT, PLASTIC), grid=False)
        if self.level.rank == 1:  # rows from the points of the middle line, or wedges of light run out of them
            for s, y in w.areas[0].loop:
                if s == self.body.s5 and 0.3 < y < max(p[-1] for p in k["lamp"]["loop"]):
                    w.lines += w.free(self.level_line("r", y, np.array([0, 0.3, 0.6])))
        for y in k.get("rows", []) if self.fine else []:
            w.lines += w.free(self.level_line("r", y, np.linspace(-0.02, 0.64, 8)))
        for line in k["seams"] if not self.far else []:
            self.seam(w, eased(self.mixed(line)), flat=True)
        if k.get("recess") and self.fine:
            self.dent(w, soften(self.both("r", k["recess"]), 0.03), 0.020)
        if k.get("handle") and not self.far:
            self.put(w, self.soft(self.both("r", k["handle"]), 0.01), MATT, PLASTIC, depth=-0.012, wall=(MATT, BLACK))
        if k.get("pad") and self.fine:
            w.area(w.loop(soften(self.both("r", k["pad"]), 0.02)), MATT, PLASTIC, depth=-0.014, wall=(MATT, PLASTIC), grid=False)
        for loop in k.get("reflectors", []) if not self.far else []:
            q = ccw(self.soft(self.mixed(loop), 0.01))
            if self.fine:
                self.put(w, q, MATT, PLASTIC, depth=-k.get("ledge", 0))
            self.put(w, inset(q, 0.005), MATT, (0.38, 0.012, 0.013), depth=0.002 - k.get("ledge", 0))
        if k.get("window"):
            self.pane(w, soften(self.both("r", k["window"]), 0.05), 0.010, 0.006, 0.035)
        t = k["lamp"]
        loop, dim = self.lamp_edge(w, t, 0.015), 1 if self.fine else 0.7  # flat on the body it lacks the shade of a lamp that is set in
        dark = np.array([0.22, 0.006, 0.008]) * dim
        parts = [(self.mixed(q), TAIL, np.array([0.55, 0.012, 0.014]) * dim) for q in t["bars"]]
        for name, finish, rgb in (("clear", METAL, [0.62, 0.63, 0.66]), ("amber", AMBER, ORANGE)):
            parts.append((ccw(self.soft(self.mixed(t[name]), 0.006)), finish, np.array(rgb) * dim))
        if self.far:  # one area in the mean colour of the parts
            w.area(loop, TAIL, dark + sum(abs(extent(q)) / extent(loop) * (rgb - dark) for q, _, rgb in parts), grid=False)
            return
        for q, finish, rgb in [(loop, TAIL, dark), *parts]:
            self.put(w, q, finish, rgb, depth=0.012)
        if self.fine:
            self.covers.append((w, loop))

    def top(self, l: Sheet) -> None:
        k = self.k["top"]
        along = self.body.along
        if not self.far:
            self.seam(l, self.bonnet()[0], flat=True)
        low, high, margin = k["windscreen"]
        if not self.far:
            cowl = self.across(k["bonnet"][0], low - 0.012, k["bonnet"][1] + 0.004)
            q = l.loop(cowl)
            front = q[np.abs(q[:, 0] - q[:, 0].min()) < 0.02]
            l.area(q, MATT, PLASTIC, low=[front[np.argsort(front[:, 1])]], deep=0.022 if self.fine else 0)
        self.pane(l, soften(self.across(low, high, margin), 0.06), 0.008, 0.004, 0.045, CLEAR)
        if k.get("back"):
            low, high, margin = k["back"]
            self.pane(l, soften(self.across(high, low, margin), 0.06), 0.008, 0.004, 0.04)
        rows = k.get("rows", [])
        for back in rows if self.fine else [] if self.far else rows[1:2]:
            a, n = self.edge_arc[-1] - back, 6 if self.fine else 3
            l.lines.append(np.c_[np.full(n, a), np.linspace(0, self.lid_edge(a) - 0.03, n)])
        if self.fine:
            for line in k.get("seams", []):
                q = rounded([(along(x), z) for x, z in line], 0.05, closed=False)
                if self.body.lid(q)[:, 1].min() > 1.2:  # one sees a roof so flat that a gap breaks into dashes
                    self.seam(l, q, flat=True)
                else:
                    l.gap(q)

    # the whole car ----------------------------------------------------

    def draw(self) -> dict:
        k, body, mesh, level = self.k, self.body, self.mesh, self.level
        wall, lid, top, arc = outlines(body, level)
        self.rim = lid
        for side in (1, -1):
            self.after, self.covers, self.units, self.flats = [], [], [], []
            w = Sheet(body.wall, body.normal, wall, level)
            l = Sheet(body.lid, body.normal, lid, level)
            w.masks = self.masks()
            self.side(w, side)
            self.front(w)
            self.rear(w)
            self.top(l)
            self.arch_holes(w)
            w.draw(mesh, wall_points(body, level), side, mend=level.mend)
            l.draw(mesh, lid_points(body, level), side, mend=level.mend)
            mesh.casts = False
            for sheet, q, finish, rgb, off in self.flats:
                c = q[:, 1] if sheet is l else np.minimum(q[:, 0], body.s5 - q[:, 0])
                if side > 0 or c.min() > -1e-6:  # what runs across the middle is whole already
                    Sheet(sheet.surface, sheet.normal, q, level, finish, rgb, -off).draw(mesh, side=side)
            mesh.casts = True
            if not self.far:
                arches(mesh, body, w, level, side)
            for sheet, loop, border, depth in self.after:
                half = self.half(sheet, loop)
                s = Sheet(sheet.surface, sheet.normal, half, level, MATT, BLACK, depth)
                s.area(s.loop(inset(dense(loop, closed=True), border)), MATT, BLACK, hole="print")
                s.draw(mesh, side=side)
            for sheet, loop in self.covers:
                Sheet(sheet.surface, sheet.normal, loop[thin(sheet.surface(loop), 0.003, 0.4, True)], level, GLASS, WHITE, 0.0015).draw(mesh, side=side, mend=level.mend)
            for lens in self.units:
                self.bowl(side, *lens)
        if not self.far:
            self.cabin()
            mesh.casts = False
            self.wipers()
            self.pipe()
        self.tail()
        self.plates()
        if k.get("roof_lamp"):
            self.roof_lamp()
        mesh.casts = True
        r = k["tyre"][0]
        rear = {"rear_" + name: k[name] for name in ("tyre", "rim", "track")} | k
        wheels = []
        for x, tyre, rim, track in ((k["axles"][0], k["tyre"], k["rim"], k["track"]), (k["axles"][1], rear["rear_tyre"], rear["rear_rim"], rear["rear_track"])):
            for side in (-1, 1):
                wheels.append([x, r, side * track, r])
                proud = float(body.half(np.array([x]), np.array([r + 0.1]))[0]) + 0.012 - track
                wheel(mesh, wheels[-1], len(wheels), tyre, rim, level, side, proud)
        size = mesh.size()
        mesh.casts = False
        for side in (1, -1):
            self.mirror(side)
            for x, y in k["handles"] if self.fine else []:
                self.handle(x, y, side)
        mesh.casts = True
        return {"body": size[:2], "wheels": wheels, "pipe": k["pipe"]}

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
        for i, (name, ax) in enumerate(zip(("front", "rear"), k["axles"])):
            if self.far:
                w.area(self.view("s", self.far_arch(i)), MATT, PLASTIC if k.get("cladding") else BLACK, grid=False)
                continue
            if k.get("cladding"):
                q = self.view("s", self.round_wheel(ax, r + k["cladding"]))
                w.area(np.vstack([q, [q[-1, 0], 0.05], [q[0, 0], 0.05]]), MATT, TRIM, depth=-0.006 if self.fine else 0, wall=(MATT, TRIM), grid=False)
            q = self.view("s", self.round_wheel(ax, r))
            w.area(np.vstack([q, [q[-1, 0], 0.05], [q[0, 0], 0.05]]), MATT, BLACK, hole=name)

    # parts on the body -------------------------------------------------

    def place(self, v, a, y):
        """Point on the wall and the direction out of it."""
        p = self.body.wall(self.mixed([(v, a, y)]))
        return p[0], self.body.normal(p)[0]

    def bulb(self, w: Sheet, v, a, y, r, deep, flat=False) -> None:
        """A round lamp in its housing: from near a `bowl`, at the middle level a bright spot."""
        if self.fine:
            self.units.append((v, a, y, r, deep, flat))
        else:
            self.lay(w, self.mixed([(v, a, y)]) + circle((0, 0), r * (0.6 if flat else 0.8), 8), HEAD, (0.30, 0.305, 0.315) if flat else (0.62, 0.62, 0.63))

    def bowl(self, side, v, a, y, r, deep, flat) -> None:
        """Round lamp that looks ahead: bright bowl and a lens in it, or a `flat` lens at the end of a tube."""
        p, n = self.place(v, a, y)
        ahead = unit(n * [1, 0, 0.45])
        x = unit(np.cross([0, 1, 0], ahead))
        turn = np.stack([x, np.cross(ahead, x), ahead])
        c = p - n * deep
        if flat:
            for rows, rgb, look in (
                ([(0, 0.006), (r * 0.84, 0.0)], (0.09, 0.092, 0.10), HEAD),
                ([(r * 0.84, 0.0), (r, 0.004)], (0.34, 0.345, 0.36), METAL),
                ([(r, 0.004), (r * 1.02, -0.024)], PLASTIC, MATT)):
                pos, tri = lathe(rows, 12)
                self.mesh.solid(pos @ turn + c, tri, rgb, look, side=side, crease=50)
            return
        pos, tri = lathe([(r * 0.62, -0.010), (r, 0.010)], 12)
        self.mesh.solid(pos @ turn + c, tri, (0.88, 0.89, 0.90), METAL, side=side, crease=50)
        pos, tri = lathe([(0, 0.004), (r * 0.64, -0.009)], 12)
        self.mesh.solid(pos @ turn + c, tri, (0.52, 0.53, 0.55), HEAD, side=side, crease=90)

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
            self.mesh.solid(pos, seen(pos, tri, (0, 1, 0)), PLASTIC if self.k.get("dark_mirror") else SEAM, MATT if self.k.get("dark_mirror") else PAINT, side=side)
            return
        turns = [-7, -5, -3, -1, 1, 3, 5, 7] if self.fine else [-7, -4, -1, 1, 4, 7]  # of 24 round the housing, none in the flat back
        n = len(turns)
        rows = [(0.0, 0.46, 0.62), (0.020, 0.80, 0.84), (0.075, 1.0, 0.96), (0.155, 0.94, 1.0), (0.194, 0.74, 0.86), (0.206, 0.44, 0.60)]
        if not self.fine:
            rows = [rows[0], rows[2], (0.203, 0.62, 0.66)]
        rings = []
        for dz, deep, high in rows:
            q = ring(24, 0.092 * deep, 0.076 * high, 2.8)[turns]
            q[[0, -1], 0] = -0.024
            rings.append(np.c_[x + q[:, 0] - 0.16 * dz, y + q[:, 1] + 0.06 * dz, np.full(n, z0 + dz)])
        pos, tri = strip(rings, True, (True, True))
        tri = outward(pos, tri)
        under = np.isin(tri % n, [i for i in range(n) if q[i, 1] < (-0.45 if self.fine else -0.8) * abs(q[:, 1]).max()]).all(1)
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
            if not self.fine:
                self.tape(ends + n * 0.012, n[1], 0.009)
                continue
            self.rod(np.array(ends) + n * 0.009, (0.006, 0.009), BLACK, up=n[1])
            s = lid(low - 0.045, pivot)
            self.rod([s + [0, 0.006, 0], s * 0.4 + ends[1] * 0.6 + [0, 0.020, 0], ends[1] + n[1] * 0.018], [(0.011, 0.008), (0.008, 0.006), (0.006, 0.005)], BLACK, up=n[1])

    def tape(self, path, way, half) -> None:
        """What is left of a dark rod at the middle level: a flat strip that looks one `way`."""
        p = np.asarray(path, float)
        d = unit(np.cross(way, p[-1] - p[0])) * half
        pos, tri = strip([p - d, p + d], closed=False)
        self.mesh.solid(pos, facing(pos, tri, np.asarray(way, float)), BLACK, MATT)

    def rod(self, path, sizes, rgb, up=(0, 1, 0), finish=MATT, side=1, caps=(True, True)) -> None:
        n = 4 if self.fine else 3
        pos, tri = loft(path, sizes, n, 2, up=up, turn=math.pi / n, caps=caps)
        self.mesh.solid(pos, tri, rgb, finish, side=side)

    def tail(self) -> None:
        """Spoiler over the rear window with the third brake light, wiper and aerial."""
        k = self.k.get("tail_parts", {})
        body, mesh = self.body, self.mesh
        end = self.edge_arc[-1]
        if k.get("spoiler") and not self.far:
            deep, drop, half = k["spoiler"]
            f, reach = np.array(
                [(-1, 0.25), (-0.96, 0.72), (-0.80, 1), (-0.4, 1), (0, 1), (0.4, 1), (0.80, 1), (0.96, 0.72), (1, 0.25)]
                if self.fine else [(-1, 0.25), (-0.88, 1), (0, 1), (0.88, 1), (1, 0.25)]).T
            z, m = f * half, len(f)
            at = lambda back: body.lid(np.c_[np.full(m, end - back), np.abs(z)]) * [1, 1, 0] + np.c_[np.zeros((m, 2)), z]
            top, lip = at(0.13), at(0.0)
            out = unit(lip.mean(0) - top.mean(0)) * [1, 1, 0]
            far = lip + (out * deep + [0, drop, 0]) * reach[:, None]
            rows = [top - [0, 0.003, 0], (top + lip) / 2 + [0, 0.007, 0], far, far - [-0.006, 0.022, 0], lip - [-0.01, 0.055, 0]]
            pos, tri = strip(np.stack(rows, 1), True, (True, True))
            tri = outward(pos, tri)
            under = np.isin(tri % 5, (3, 4)).all(1) & (tri.max(1) < 5 * m)
            mesh.solid(pos, tri[~under], WHITE, PAINT, crease=50)
            mesh.solid(pos, tri[under], PLASTIC, MATT)
            a, b = (far[3], far[5]) if self.fine else far[2] + far[[1, 3]] * [0, 0, 0.45]
            q = np.array([a, b, b, a]) - np.array([(-0.0015, 0.005, 0), (-0.0015, 0.005, 0), (-0.0045, 0.018, 0), (-0.0045, 0.018, 0)]) - [0.003, 0, 0]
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
        if k.get("aerial") and not self.far:
            p = body.lid(np.array([[body.along(k["aerial"]), 0.0]]))[0]
            fin = [p + [0.07 - 0.13 * f, 0.058 * f**1.4 - 0.004, 0] for f in (0, 0.4, 0.8, 1)]
            if not self.fine:
                q = np.array([fin[0], fin[3], fin[3] * [1, 0, 1] + [0, p[1] - 0.004, 0]])
                for way in (1.0, -1.0):
                    mesh.solid(q, facing(q, np.array([(0, 1, 2)]), np.array([0, 0, way])), WHITE, PAINT)
                return
            pos = np.vstack([fin, [[q[0], p[1] - 0.004, w] for q, w in zip(fin, (0.004, 0.018, 0.020, 0.014))]])
            t = [(i, i + 1, 4 + i + 1) for i in range(3)] + [(i, 4 + i + 1, 4 + i) for i in range(3)]
            for side in (1, -1):
                mesh.solid(pos, facing(pos, np.array(t), np.array([0, 0.3, 1.0])), WHITE, PAINT, side=side, crease=70)
                back = np.array([fin[3], pos[7], pos[7] * [1, 1, 0]])
                mesh.solid(back, facing(back, np.array([(0, 1, 2)]), np.array([-1.0, 0, 0])), WHITE, PAINT, side=side)

    def pipe(self) -> None:
        """End of the exhaust under the bumper, open to the rear."""
        x, y, z = self.k["pipe"]
        r, n = self.k.get("pipe_radius", 0.024), 10 if self.fine else 6
        ring_ = circle((0, 0), r, n)
        rows = [np.c_[np.full(n, x + ahead), y + 0.2 * ahead + size * ring_[:, 1], z + size * ring_[:, 0]] for ahead, size in ((0.24, 1), (0, 1), (0, 0.8), (0.06, 0.8))]
        pos, tri = strip(rows[: 4 if self.fine else 2], True, (False, True))
        dark = tri.min(1) >= (2 if self.fine else 1) * n
        self.mesh.solid(pos, tri[~dark], (0.20, 0.195, 0.19), METAL, crease=50)
        self.mesh.solid(pos, tri[dark], BLACK, MATT)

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
                hits = [tree.ray_cast(Vector((p[0] + d, y + b, a)), Vector((-d, 0, 0)), 2)[0] for a in (0.001, 0.11, 0.225) for b in np.linspace(-0.0775, 0.0775, 16)]  # close enough for a slat
                out = max(out, *(d * (c.x - p[0]) + lean * (c.y - y) + (0.02 if self.far else 0.004) for c in hits if c))
            for half, high, off, rgb in ((0.225, 0.0775, 0.0, BLACK), (0.215, 0.0675, 0.003, PLATE)):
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
                    self.mesh.solid(pos, facing(pos, tri, None, c=face.mean(0), away=True), rgb, MATT)

    # inside --------------------------------------------------------------

    def cabin(self) -> None:
        """What one sees through the glass: lining, dashboard, wheel, seats and the driver on the right."""
        k, body, mesh, fine = self.k, self.body, self.mesh, self.fine
        c = k["cabin"]
        grey, dark, cloth, roof = (np.array(c["colours"][n]) for n in ("lining", "dash", "seats", "roof"))
        rough = Level(0, 0.012, 0.6, 0.4, 8) if fine else Level(1, 0.035, 3.0, 3.0, 8)
        x0, x1 = c["from"], c["to"]
        a = self.view("s", [(x1, 0.45), (x0, 0.45)])
        on = (self.edge[:, 0] < x1 + 0.12) & (self.edge[:, 0] > x0)
        top3 = self.edge[on]
        q = np.c_[body.chart_s(top3), top3[:, 1]]
        loop = np.vstack([a, q[::-1]])
        some = lambda p: thin(p, 0.01, 0.5, True) if fine else thin(p, 0.035, 3.0, True)
        keep = some(body.wall(loop))
        arc = self.edge_arc[on]
        for side in (1, -1):
            s = Sheet(body.wall, body.normal, loop[keep], rough, INSIDE, grey, 0.03)
            for p in self.panes:  # a little smaller than the pane, or one looks past the glass at a slant
                s.area(s.loop(inset(ccw(self.view("s", p)), 0.02)), INSIDE, grey, hole="pane")
            s.draw(mesh, side=side, inwards=True)
            over = np.vstack([np.c_[arc, top3[:, 2]], [[arc[-1], 0], [arc[0], 0]]])
            s = Sheet(body.lid, body.normal, over[some(body.lid(over))], rough, INSIDE, roof, 0.03)
            low, high, margin = k["top"]["windscreen"]
            s.area(s.loop(self.half(s, soften(self.across(low, high, margin + 0.03), 0.06))), INSIDE, grey, hole="pane")
            s.draw(mesh, side=side, inwards=True)
        w = c["half"]
        floor = np.array([(x0, 0.36, -w), (x1 + 0.2, 0.36, -w), (x1 + 0.2, 0.36, w), (x0, 0.36, w)])
        mesh.solid(floor, facing(floor, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 1.0, 0])), dark, INSIDE)
        dash = np.array(c["dash"])
        half = np.full(len(dash), w - 0.03)
        pos, tri = strip([np.c_[dash, -half], np.c_[dash, half]], closed=False)
        mesh.solid(pos, facing(pos, tri, None, c=np.array([dash[:, 0].max(), dash[:, 1].min(), 0]), away=True), dark, INSIDE, crease=60)
        for a, b, y in [c["shelf"]] if c.get("shelf") else []:
            q = np.array([(a, y, -w + 0.1), (b, y, -w + 0.1), (b, y, w - 0.1), (a, y, w - 0.1)])
            mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 1.0, 0])), dark, INSIDE)
        if c.get("hold"):
            x, end, y, half = c["hold"]
            h = np.array([0.36, 0.9, 1.2, 1.5, 1.76])
            pos, tri = strip([np.c_[np.full(5, x), h, side * (body.half(np.full(5, x), h) - 0.02)] for side in (1, -1)], closed=False)
            mesh.solid(pos, facing(pos, tri, np.array([1.0, 0, 0])), grey, INSIDE)
            pos, tri = loft([(x, y, 0), (end, y, 0)], (half, half), 4, 40, caps=(True, False), turn=math.pi / 4)
            mesh.solid(pos, tri[:, ::-1], grey, INSIDE)
        for x, y, z, wide, lean in c["seats"]:
            seat(mesh, x, y, z, wide, lean, cloth, fine)
        steering_wheel(mesh, *c["wheel"], c["seats"][0][2], fine)
        self.cast.driver(mesh, k["name"], *c["driver"], c["seats"][0], c["wheel"], self.level)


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


def ramp(t):
    """From 0 to 1, steepest in the middle."""
    return swell(t, [0, 0.5, 1], [0, 2, 0])


def crease_line(row, x):
    xa, ya, xb, yb = row[:4]
    return ya + (np.asarray(x, float) - xa) * (yb - ya) / (xb - xa)


def fold_lines(row, fine) -> list[float]:
    """Heights over a crease of the lines beside it: its two flanks, and at the finest level the end of the steep one."""
    return [-FOLD, FOLD, *([2 * row[6] if row[6] < row[5] else -2 * row[5]] if fine else [])]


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
        for r in lines:
            rows = rows[np.abs(rows[:, None] - crease_line(r, mid) - fold_lines(r, True)).min(1) > 0.03]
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
    """Lip and dark liner of each wheel arch, then at the finest level the closed underside of this half."""
    k = body.k
    y0 = k["tyre"][0] + k["arch_up"]
    feet = []
    for name, ax in zip(("front", "rear"), k["axles"]):
        pts = np.array(list({tuple(np.round(p, 5)): p for e in w.rims[name] for p in e}.values()))
        ang = np.arctan2(pts[:, 1] - y0, pts[:, 0] - ax)
        a = pts[np.argsort(np.where(ang < -math.pi / 2, ang + 2 * math.pi, ang))]
        axis = np.array([ax, y0, 0])
        lip = a - [0, 0, k["lip_deep"]]
        pos, tri = strip([a, lip], closed=False)
        tri = tri[np.repeat((a[1:, 1] + a[:-1, 1]) / 2 - y0 < 0.88 * k["arch"], 2)]  # the rest looks at the road, below every eye
        dark = k.get("cladding") or k.get("skirt")
        mesh.solid(pos, facing(pos, tri, None, c=axis), TRIM if dark else WHITE, MATT if dark else PAINT, side=side, crease=50)
        few, more = (2, 0.03) if level.rank == 0 else (4, 0.11)  # nobody sees the corners of the dark, but its edges have to lie outside the arch
        out = lip + unit((lip - axis) * [1, 1, 0]) * more * k["arch"]
        out = out[np.unique(np.r_[np.arange(0, len(out), few), len(out) - 1])]
        well = np.c_[out[:, :2], np.full(len(out), k["well"])]
        pos, tri = strip([out, well], closed=False)
        mesh.solid(pos, facing(pos, tri, None, c=axis), BLACK, MATT, side=side, crease=50)
        n = len(well)
        cap = np.vstack([well, [[ax, well[:, 1].min(), k["well"]]]])
        mesh.add(cap, np.tile([0, 0, 1.0], (n + 1, 1)), [(n, i, i + 1) for i in range(n - 1)], BLACK, MATT, side=side)
        feet.append([out[0], well[0], well[-1], out[-1]])
    if level.rank:
        return
    low = {tuple(np.round(q, 5)): p for q, p in w.foot if 0 <= q[0] <= body.s5 and abs(q[1] - body.bottom(q[:1])[0]) < 0.004}
    line = [p for _, p in sorted(low.items(), key=lambda i: i[0])]
    under = [line[0] * [1, 1, 0], *line, line[-1] * [1, 1, 0]]
    for foot, ax in zip(feet, k["axles"]):
        i = next(i for i, p in enumerate(under) if i and p[0] < ax and p[2] > 0.3)
        under[i:i] = foot
    pts = np.array(under)
    tri = np.array(tessellate_polygon([[Vector((p[0], p[2], 0)) for p in pts]]))
    mesh.add(pts, np.tile([0, -1.0, 0], (len(pts), 1)), facing(pts, tri, np.array([0, -1.0, 0])), BLACK, MATT, side=side)


# --- wheels, seats, people ----------------------------------------------------


def wheel(mesh: Mesh, at, part: int, tyre, style, level: Level, side: int, proud: float) -> None:
    """Tyre, rim with spokes, disc; built with its outer face to +z. The coarsest one stands `proud` of its middle, in front of the dark arch."""
    r, w, rim = tyre
    h = w / 2
    n = level.round
    centre = np.array([at[0], at[1], abs(at[2])])

    def put(pos, tri, rgb, finish, crease=40.0):
        mesh.solid(np.asarray(pos) + centre, tri, rgb, finish, part, side, crease)

    def disc(radius, m, z, rgb, top=9.0):
        q = np.c_[circle((0, 0), radius, m) @ np.array([[0, -1.0], [1.0, 0]]), np.full(m, z)]
        q = q[q[:, 1] < top]
        put(q, facing(q, np.array([(0, i, i + 1) for i in range(1, len(q) - 1)]), np.array([0, 0, z])), rgb, MATT)

    if level.rank == 2:
        pos, tri = lathe([(r, proud), (r, -h)], n)
        put(pos, tri[np.isin(np.arange(2 * n) // 2, (0, 1, n - 2, n - 1))], RUBBER, MATT)  # the upper half lies in the body
        mean = ({"steel": 0.19, "hub": 0.20, "dish": 0.14}[style] if isinstance(style, str) else 0.23) * np.array([1, 1.01, 1.05])  # colour of the whole rim
        disc(r, n, proud, RUBBER)
        disc(r, n, -h, BLACK, 0.1 * r)
        disc(rim * 1.03, 10, proud + 0.02, mean)
        return
    if level.rank == 1:  # discs that lie on each other instead of rings
        pos, tri = lathe([(r, h * 0.80), (r, -h * 0.85)], n)
        put(pos, tri[(pos[tri][:, :, 1] < 0.1 * r).all(1)], RUBBER, MATT)
        disc(r, 6, -h * 0.85, BLACK)
        faces = {
            "steel": [(rim, 16, 0.84, 0.28), (rim - 0.014, 12, 0.88, 0.11), (rim * 0.80, 12, 0.92, 0.20), (0.030, 6, 0.98, 0.03)],
            "hub": [(rim, 16, 0.84, 0.27), (0.225, 12, 0.88, 0.16), (0.110, 8, 0.92, 0.30)],
            "dish": [(rim, 16, 0.84, 0.27), (0.255, 12, 0.88, 0.07), (0.105, 6, 0.92, 0.14)],
        }.get(style if isinstance(style, str) else "", [(rim, 18, 0.84, 0.44), (rim - 0.018, 16, 0.88, 0.05), (0.058, 6, 0.97, 0.30)])
        for radius, m, z, light in [(r, n, 0.80, RUBBER[0]), *faces]:
            disc(radius, m, h * z, light * np.array([1, 1.01, 1.04]))
        if style == "steel":
            for i in range(10):
                a = 2 * math.pi * i / 10
                c, d = np.array([math.cos(a), math.sin(a)]) * rim * 0.66, np.array([-math.sin(a), math.cos(a)]) * 0.017
                q = np.array([[*p, h * 0.96] for p in (c * 0.86, c * 1.06 + d, c * 1.06 - d)])
                put(q, facing(q, np.array([(0, 1, 2)]), np.array([0, 0, 1.0])), BLACK, MATT)
        elif not isinstance(style, str):
            thin_, wide = style[3]
            for a, b in spoke_lines(style, rim):
                s = unit(np.array([a[1] - b[1], b[0] - a[0]]))
                q = np.array([[*p, h * 0.92] for p in (a - s * thin_, b - s * wide, b + s * wide, a + s * thin_)])
                put(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 0, 1.0])), SILVER, MATT)
        return
    pos, tri = lathe([(r, -h * 0.85), (0, -h * 0.8)], n // 2)  # one sees the back of the wheels under the bumpers
    put(pos, tri, BLACK, MATT)
    truck = style in ("hub", "dish")
    pos, tri = lathe([(rim + 0.004, h * 0.78), (r - 0.022, h * 0.96), (r, h * 0.62), (r, -h * 0.85)], n)
    put(pos, tri, RUBBER, MATT, 60)
    if truck:
        truck_rim(put, rim, h, style == "dish")
        return
    pos, tri = lathe([(rim - 0.020, h * 0.81), (rim + 0.006, h * 0.79)], n)
    put(pos, tri, (0.30, 0.305, 0.315) if style == "steel" else SILVER, MATT, 60)
    pos, tri = lathe([(rim * 0.74, h * 0.1), (rim - 0.008, h * 0.76)], n // 2)
    put(pos, tri, (0.16, 0.163, 0.17), MATT)
    if style != "steel":  # brake disc with its caliper on the side of the rear, dark behind them
        pos, tri = lathe([(0, h * 0.14), (rim * 0.76, h * 0.14)], 16)
        put(pos, tri, (0.62, 0.61, 0.60), METAL, 30)
        a = math.pi + np.array([-0.42, 0.0, 0.42])
        q = np.vstack([np.c_[np.cos(a), np.sin(a)] * rim * 0.84, (np.c_[np.cos(a), np.sin(a)] * rim * 0.50)[::-1]])
        pos, tri = strip([np.c_[q, np.full(6, h * z)] for z in (0.14, 0.44)], True, (False, True))
        put(pos, facing(pos, tri, None, c=pos.mean(0), away=True), (0.20, 0.20, 0.21), METAL, 30)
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
    """Hub with five nuts and either spokes with a ridge and dark flanks, or a pressed steel disc with holes."""
    if style == "steel":
        rows = [(0, 0.63), (0.027, 0.62), (0.050, 0.60), (0.075, 0.40), (rim * 0.62, 0.52), (rim * 0.86, 0.44), (rim - 0.012, 0.60)]
        for some, rgb in ((rows[:2], PLASTIC), (rows[1:5], (0.21, 0.214, 0.222)), (rows[4:], (0.13, 0.133, 0.14))):  # cap, disc and the groove along the rim
            pos, tri = lathe([(r, h * z) for r, z in some], 14)
            put(pos, tri, rgb, MATT, 50)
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
            for c, half, z in ((inner, thin_, 0.58), (outer, wide, 0.72)):
                rows.append([(*(c + s * o), h * (z - d)) for o, d in ((half + 0.006, 0.36), (half, 0), (0, -0.07), (-half, 0), (-half - 0.006, 0.36))])
            pos, tri = strip(rows, closed=False)
            tri = facing(pos, tri, np.array([0, 0, 1.0]))
            face = np.isin(tri % 5, (1, 2, 3)).all(1)
            put(pos, tri[face], SILVER, MATT, 10)
            put(pos, tri[~face], (0.06, 0.061, 0.064), MATT)
        pos, tri = lathe([(0, h * 0.74), (0.027, h * 0.72), (0.033, h * 0.64), (0.062, h * 0.58)], 10)
        put(pos, tri, (0.34, 0.345, 0.355), MATT, 35)
    for i in range(5):
        a = 2 * math.pi * (i + 0.5) / 5
        q = np.c_[circle((0.046 * math.cos(a), 0.046 * math.sin(a)), 0.010, 4), np.full(4, h * 0.67)]
        put(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 0, 1.0])), (0.03, 0.03, 0.032), METAL)


def truck_rim(put, rim, h, deep: bool) -> None:
    """Closed steel rim with ten nuts: the hub stands out in front and lies deep in the twin wheels at the rear."""
    profile = [(0, 1.02), (0.090, 1.0), (0.102, 0.78), (0.182, 0.70), (0.262, 0.86), (rim + 0.006, 0.90)]
    if deep:
        profile = [(0, 0.52), (0.100, 0.50), (0.114, 0.28), (0.240, 0.34), (0.264, 0.90), (rim + 0.006, 0.92)]
    pos, tri = lathe([(r, h * z) for r, z in profile], 18)
    put(pos, tri, (0.30, 0.305, 0.315), MATT, 40)
    for i in range(10):
        a = 2 * math.pi * (i + 0.5) / 10
        pos, tri = lathe([(0, 0.032), (0.018, 0.0)], 3)
        put(pos + [0.142 * math.cos(a), 0.142 * math.sin(a), h * (0.28 if deep else 0.755)], tri, (0.10, 0.10, 0.105), METAL, 30)


def seat(mesh: Mesh, x, y, z, wide, lean, cloth, fine) -> None:
    """Seat with its hip point at (x, y, z) and `wide` half the width; a bench has two headrests. At the middle level only what stands over the doors."""
    heads = (0,) if wide < 0.35 else (-wide * 0.55, wide * 0.55)
    at = lambda h, o=0.0: (x - 0.10 - lean * h, y - 0.08 + h, z + o)
    if not fine:
        for path, sizes in (([at(0.2), at(0.60)], [(0.060, wide), (0.034, wide * 0.80)]), *(([at(0.62, o), at(0.82, o)], [(0.045, 0.130), (0.022, 0.095)]) for o in heads)):
            blob(path, sizes, 4, 40, cloth, mesh, finish=INSIDE, turn=math.pi / 4, caps=(False, True))
        return
    blob([(x - 0.08, y - 0.10, z), (x + 0.32, y - 0.06, z)], [(0.075, wide), (0.060, wide * 0.95)], 6, 3.5, cloth, mesh, finish=INSIDE)
    blob([at(h) for h in (0, 0.42, 0.60)], [(0.060, wide * 0.95), (0.060, wide), (0.035, wide * 0.70)], 8, 3.5, cloth, mesh, finish=INSIDE)
    for o in heads:
        blob([at(h, o) for h in (0.62, 0.72, 0.82)], [(0.030, 0.10), (0.050, 0.135), (0.022, 0.095)], 8, 3, cloth, mesh, turn=math.pi / 8, finish=INSIDE, caps=(False, True))


def steering_wheel(mesh: Mesh, x, y, r, tilt, z, fine) -> None:
    """Rim, hub and three spokes; at the middle level only a flat rim, as seen from before the car."""
    black = (0.035, 0.035, 0.036)
    on = np.array([math.cos(tilt), -math.sin(tilt), 0])
    up = np.array([math.sin(tilt), math.cos(tilt), 0])
    mid = np.array([x, y, z])
    around = lambda a: np.cos(a)[:, None] * up + np.sin(a)[:, None] * [0, 0, 1.0]
    a = np.linspace(0, 2 * math.pi, 18 if fine else 9, endpoint=False)
    if not fine:
        pos, tri = strip([mid + (r + d) * around(a) for d in (-0.016, 0.016)])
        mesh.solid(pos, facing(pos, tri, on), black, INSIDE)
        return
    rings = [mid + (r + 0.015 * math.cos(t)) * around(a) + on * 0.015 * math.sin(t) for t in np.linspace(0, 2 * math.pi, 3, endpoint=False)]
    pos, tri = strip([*rings, rings[0]])
    centre = mid + np.tile(around(a) * r, (4, 1))
    flat = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    mesh.solid(pos, tri if (flat * (pos[tri].mean(1) - centre[tri].mean(1))).sum() > 0 else tri[:, ::-1], black, INSIDE, crease=100)
    blob([mid + on * 0.045, mid + on * 0.01, mid - on * 0.012], [(0.055, 0.055), (0.075, 0.062), (0.060, 0.048)], 8, 2.6, black, mesh, up=up, finish=INSIDE)
    for t in (math.pi / 2, math.pi, -math.pi / 2):
        end = around(np.array([t]))[0] * r
        blob([mid + on * 0.012 + end * 0.2, mid + end * 0.97], [(0.008, 0.026), (0.007, 0.018)], 4, 2.6, black, mesh, up=np.cross(end, on), finish=INSIDE)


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

    def masks(self):
        return []

    def rect(self, x0, x1, y0, y1, radius=0.03, v="s"):
        """Rectangle on the wall, at the coarser levels with sharp corners."""
        q = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return self.view(v, self.soft(q, radius) if radius else q)

    def between(self, a, b, side):
        """What the doors leave of the length from a to b."""
        return np.reshape([a, *(x for d in self.k["doors"][SIDE[side]] for x in d[:2]), b], (-1, 2))

    def stripe(self, w: Sheet, a, b, finish, rgb, wide=0.011) -> None:
        """Joint of two panels from a to b."""
        a, b = np.array(a, float), np.array(b, float)
        n = unit(b - a)[::-1] * [-wide / 2, wide / 2]
        self.lay(w, self.view("s", [a + n, a - n, b - n, b + n]), finish, rgb)

    def skin(self, points, off):
        """Points `off` in front of the wall at the front from (z, y), z with its sign."""
        z, y = np.asarray(points, float).T
        p = self.body.wall(self.view("f", np.c_[np.abs(z), y]))
        return (p + self.body.normal(p) * np.reshape(off, (-1, 1))) * np.c_[np.ones((len(z), 2)), np.where(z < 0, -1, 1)]

    def side(self, w: Sheet, side: int) -> None:
        k, S = self.k, lambda p: self.view("s", p)
        doors, panes = k["doors"][SIDE[side]], k["panes"][SIDE[side]]
        b = self.body
        for start in (b.s1, b.s3):
            for f in self.pick((0.25, 0.50, 0.75), (0.3, 0.65), (0.5,)):
                w.line([(start + f * b.radius * math.pi / 2, 0.34), (start + f * b.radius * math.pi / 2, 2.90)])  # the corners stay round between the windows and the lamps
        for y in k["rows"] if self.fine else []:
            w.line([(b.s3, y), (b.s5, y)])  # the bend to the roof needs points in rows, or its edge is wavy and the light along it has notches
        for y in k["eaves"][0] if self.fine else []:
            w.line([(b.s2, y), (b.s3, y)])
        x0, x1, edge = k["skirt"]
        q = S([(x0, 0.10), (x1, 0.10), (x1, edge), (x0, edge)])
        w.area(q if self.far else w.loop(q), MATT, SKIRT, grid=False)
        a, b, low, high = k["band"]
        for a, b in self.between(a, b, side) if self.level.rank == 1 else [(a, b)]:  # its edges behind a door would cost the door more triangles
            w.area(w.loop(self.rect(a, b, low, high, 0.04)), GLASS, BLACK, grid=False)
        if not self.far:
            for (x0, y0), (x1, y1) in k["joints"]:
                for low, high, finish, rgb in ((0, edge, MATT, BLACK), (edge, 9, PAINT, SEAM))[0 if self.fine else 1 :]:
                    if min(y1, high) - max(y0, low) > 0.01 or y0 == y1 and low < y0 < high:
                        self.stripe(w, (x0, max(y0, low)), (x1, min(y1, high)), finish, rgb)
            for spots, high, finish, rgb in ((k["markers"], 0.024, AMBER, ORANGE), (k["latches"], 0.022, MATT, PLASTIC)):
                for x, y in spots:
                    if not any(b < x < a and low < y < top for a, b, low, top in doors):
                        self.lay(w, self.rect(x - 0.055, x + 0.055, y - high, y + high, 0), finish, rgb)
        x0, x1, y0, y1 = k["louvre"]
        if self.fine:
            w.area(w.loop(self.rect(x0, x1, y0, y1)), MATT, BLACK, depth=0.03, grid=False)
            for y in np.arange(y0 + 0.05, y1 - 0.06, 0.110):
                w.area(w.loop(S([(x0 - 0.015, y), (x1 + 0.015, y), (x1 + 0.015, y + 0.065), (x0 - 0.015, y + 0.065)])), MATT, TRIM, depth=0.012, wall=(MATT, BLACK), grid=False)
        else:
            self.lay(w, self.rect(x0, x1, y0, y1), MATT, (0.02, 0.02, 0.021))
        if self.far:
            for a, b, low, _ in doors:
                self.lay(w, self.rect(a, b, low, 1.62), GLASS, BLACK)
            return
        for a, b, low, high in doors:
            w.area(w.loop(self.rect(a, b, low, high, 0.02)), MATT, PLASTIC, grid=False)
            if self.fine:
                w.area(S([((a + b) / 2 - 0.006, low + 0.01), ((a + b) / 2 + 0.006, low + 0.01), ((a + b) / 2 + 0.006, high - 0.01), ((a + b) / 2 - 0.006, high - 0.01)]), MATT, BLACK, grid=False)
            for c, d in ((a, (a + b) / 2), ((a + b) / 2, b)):
                self.pane(w, self.rect(c - 0.055, d + 0.055, low + 0.10, high - 0.09))
        for i, (a, b, low, high) in enumerate(panes):
            self.pane(w, self.rect(a, b, low, high, 0.05), 0.010, 0.008, rgb=CLEAR if side > 0 and not i else TINTED)  # the first one on the right is the driver's
            if self.fine:
                w.area(w.loop(S([(a - 0.012, high - 0.34), (b + 0.012, high - 0.34), (b + 0.012, high - 0.318), (a - 0.012, high - 0.318)])), MATT, BLACK, depth=0.008, grid=False)

    def front(self, w: Sheet) -> None:
        k = self.k["front_end"]
        w.area(w.loop(self.both("f", k["black"]), self.pick(1, 2, 2)), GLASS if self.far else MATT, BLACK, grid=False)
        if self.far:
            self.put(w, self.both("f", k["panel"]), MATT, (0.075, 0.077, 0.082))
            self.lamp(w, k["lamp"])
            return
        self.pane(w, self.soft(self.both("f", k["windscreen"]), 0.06), 0.010, 0.006, 0.05 * self.fine, CLEAR)  # the black round it needs no print at the middle level
        if self.fine:
            w.area(w.loop(soften(self.both("f", k["display"]), 0.02)), MATT, BLACK, depth=0.030, grid=False)
        self.put(w, self.soft(self.both("f", k["panel"]), 0.05), MATT, (0.075, 0.077, 0.082), depth=0.010, wall=(MATT, BLACK))
        for g in k["grilles"]:
            self.grille(w, "f", g if self.fine else {**g, "slats": []})
        self.seam(w, self.both("f", k["seam"])[: len(k["seam"])], 0.008)
        self.put(w, self.soft(self.mixed(k["marker"]), 0.012), AMBER, ORANGE, depth=-0.010, wall=(MATT, BLACK))
        self.lamp(w, k["lamp"])

    def rear(self, w: Sheet) -> None:
        k = self.k["rear_end"]
        w.area(w.loop(self.soft(self.both("r", k["field"]), 0.06)), GLASS, BLACK, grid=False)
        q = self.both("r", k["bumper"])
        w.area(q if self.far else w.loop(q), MATT, SKIRT, depth=-k["ledge"] if self.fine else 0, wall=(MATT, SKIRT), grid=False)
        t = k["lamp"]
        if self.far:
            (_, top), (half, low) = k["grille"]["loop"][0], k["grille"]["loop"][-1]
            self.lay(w, self.rect(0, half, low, top, v="r"), MATT, (0.02, 0.02, 0.021))
            self.lay(w, self.mixed(t["loop"]), TAIL, (0.27, 0.085, 0.07))  # the mean of its fields and the black between them
            return
        self.pane(w, self.soft(self.both("r", k["window"]), 0.05), 0.012, 0.008, 0.02 * self.fine)
        for line in k["seams"]:
            self.seam(w, self.mixed(line), flat=True)
        self.grille(w, "r", k["grille"])
        loop = self.soft(self.mixed(t["loop"]), 0.03)
        self.put(w, loop, MATT, BLACK, depth=0.014)
        kinds = {"tail": (TAIL, (0.22, 0.006, 0.008)), "bar": (TAIL, (0.55, 0.012, 0.014)), "amber": (AMBER, ORANGE), "clear": (METAL, (0.62, 0.63, 0.66)), "red": (MATT, (0.38, 0.012, 0.013))}
        for z0, z1, y0, y1, kind in t["fields"]:
            self.put(w, self.rect(z0, z1, y0, y1, 0.010, "r"), *kinds[kind], depth=0.010)
        if self.fine:
            self.covers.append((w, w.loop(loop)))
        for z0, z1, y0, y1, kind, off in k["flats"]:
            self.lay(w, self.rect(z0, z1, y0, y1, 0, "r"), *(kinds[kind] if kind != "latch" else (MATT, PLASTIC)), off if self.fine else 0)

    def top(self, l: Sheet) -> None:
        for a in self.body.along(self.k["cols"]) if self.fine else []:
            l.line([(a, 0.0), (a, float(self.lid_edge(a)))])
        a = np.linspace(self.body.along(self.body.xf), self.body.along(self.body.xr), 80)
        for d in self.k["eaves"][1] if self.fine else []:
            l.line(np.c_[a, self.lid_edge(a) - d])

    def draw(self) -> dict:
        extras = super().draw()
        for x0, x1, half, high, power in self.k["roof"][: 3 if self.fine else 1]:
            self.hump(x0, x1, half, high, power)
        for part, text in ((EXTRA, "KOTA"), (OTHER, "BLOK M")):
            self.text(part, text)
        return extras

    def hump(self, x0, x1, half, high, power) -> None:
        """Unit on the roof: a flat box with round edges."""
        n = self.pick(12 if half > 0.5 else 8, 8, 4)
        y = self.body.lid(np.array([[self.body.along((x0 + x1) / 2), 0.0]]))[0, 1]
        rows = [(-0.05, 1.0), (high * 0.60, 0.985), (high * 0.90, 0.95), (high, 0.89)] if self.fine else [(-0.3 if self.far else -0.05, 1.0), (high, 0.93)]
        turn = math.pi / 4 % (2 * math.pi / n)  # one point lies in each corner
        rings = [
            np.c_[(q := ring(n, (x0 - x1) / 2, half, power, turn) - np.sign(ring(n, 1, 1, power, turn).round(6)) * (1 - f) * half)[:, 0] + (x0 + x1) / 2, np.full(n, y + h), q[:, 1]]
            for h, f in rows]
        pos, tri = strip(rings, True, (False, True))
        self.mesh.solid(pos, outward(pos, tri), WHITE, PAINT, crease=50)
        if self.far or half < 0.5:
            return
        a, b, c = x0 - 0.45, x1 + 0.45, half * 0.986 + 0.002
        for low, tall, out, rgb in ((0.035, 0.100, 0.0, BLACK), *(((0.052, 0.012, 0.004, SEAM), (0.079, 0.012, 0.004, SEAM), (0.106, 0.012, 0.004, SEAM)) if self.fine else ())):  # slots of the cooler
            q = np.array([(a, y + low, c + out), (b, y + low, c + out), (b, y + low + tall, c + out), (a, y + low + tall, c + out)])
            for side in (1, -1):
                self.mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 0, 1.0])), rgb, MATT, side=side)
        for x in (x0 - 0.95, x1 + 0.95) if self.fine else ():  # its two fans
            for r, off, rgb in ((0.30, 0.002, BLACK), (0.10, 0.004, SEAM)):
                q = np.insert(circle((x, 0), r, 14), 1, y + high + off, axis=1)
                self.mesh.solid(q, facing(q, np.array([(0, i, i + 1) for i in range(1, len(q) - 1)]), np.array([0, 1.0, 0])), rgb, MATT)

    def text(self, part: int, line: str) -> None:
        """Lit letters in the display over the windscreen, and smaller ones at the top of the first window on the kerb's side."""
        rgb = np.array([0.95, 0.62, 0.05]) * (0.27 if self.far else 1)  # a bar as bright as its letters
        flat = lambda q: np.array([(i + a, i + b, i + c) for i in range(0, len(q), 4) for a, b, c in ((0, 1, 2), (0, 2, 3))])
        dot, low = self.k["text"]
        quads, wide = letters(line, self.level.rank)
        q = np.vstack(quads)
        p = self.skin(np.c_[(wide / 2 - q[:, 0]) * dot, low + q[:, 1] * dot], -0.020 if self.fine else 0.006)
        self.mesh.solid(p, facing(p, flat(q), np.array([1.0, 0, 0])), rgb, DISPLAY, part)
        if not self.fine:
            return
        x, low, dot = self.k["side_text"]
        board = [np.array([(-4, -2), (37, -2), (37, 8), (-4, 8)])] if part == EXTRA else []
        for quads, off, look in ((letters(line, 1)[0], -0.030, (rgb, DISPLAY, part)), (board, -0.040, (BLACK, MATT))):
            if quads:
                q = np.vstack(quads)
                p = self.body.wall(self.view("s", [x, low] + q * [-dot, dot]))
                p = p + self.body.normal(p) * off
                self.mesh.solid(p, facing(p, flat(q), np.array([0, 0, 1.0])), *look, side=-1)

    def mirror(self, side) -> None:
        """Mirror that hangs from a bent arm at the upper corner."""
        arm = np.array([(5.62, 2.78, 1.10), (5.92, 2.85, 1.25), (6.14, 2.80, 1.36), (6.19, 2.62, 1.38)])
        if self.far:  # arm and mirror flat, as seen from the front; of the rear only the mirror
            q = np.array([(5.62, 2.83, 1.10), (5.62, 2.74, 1.10), (6.14, 2.75, 1.36), (6.14, 2.84, 1.36), *((6.24, y, z) for y, z in ((2.13, 1.265), (2.13, 1.495), (2.66, 1.495), (2.66, 1.265)))])
            tri = np.array([(0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7)])
            for way, some in ((1.0, tri), (-1.0, tri[2:])):
                self.mesh.solid(q, facing(q, some, np.array([way, 0, 0])), PLASTIC, MATT, side=side)
            return
        arm = through(arm, 0.12) if self.fine else arm[[0, 2, 3]]
        self.rod(arm, (0.023, 0.021) if self.fine else (0.030, 0.030), PLASTIC, side=side, caps=(False, False), up=(0, 0, 1.0))
        rows = [(2.66, 0.5, 0.55), (2.62, 0.92, 0.94), (2.44, 1.0, 1.0), (2.18, 0.95, 0.98), (2.13, 0.55, 0.62)]
        if not self.fine:
            rows = [(2.66, 1.0, 1.0), (2.13, 1.0, 1.0)]
        n = 8 if self.fine else 4
        pos, tri = loft([(6.19, y, 1.38) for y, _, _ in rows], [(0.055 * a, 0.115 * b) for _, a, b in rows], n, 3.2 if self.fine else 40,
                        up=(0, 0, 1.0), turn=math.pi / n)
        self.mesh.solid(pos, tri, PLASTIC, MATT, side=side, crease=50)
        if self.fine:
            q = np.array([(6.133, y, z) for y, z in ((2.19, 1.285), (2.19, 1.475), (2.60, 1.475), (2.60, 1.285))])
            self.mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([-1.0, 0, 0])), (0.55, 0.57, 0.60), METAL, side=side)

    def wipers(self) -> None:
        for pivot, a, b in self.k["wipers"]:
            blade = self.skin([a, np.add(a, b) / 2, b], [0.022, 0.024, 0.022])
            foot, arm = self.skin([pivot, pivot], [0.012, 0.05])
            if not self.fine:
                self.tape(blade, (1.0, 0, 0), 0.013)
                self.tape([foot, blade[1]], (1.0, 0, 0), 0.010)
                continue
            self.rod(blade, (0.008, 0.012), BLACK, up=(1.0, 0, 0))
            self.rod([foot, (arm + blade[1]) / 2 + [0.02, 0, 0], blade[1] + [0.014, 0, 0]], [(0.018, 0.012), (0.012, 0.010), (0.008, 0.008)], BLACK, up=(1.0, 0, 0))

    def tail(self) -> None:
        """Gutters over the doors."""
        for name, doors in self.k["doors"].items() if self.fine else ():
            for a, b, _, y in doors:
                p = self.body.wall(self.view("s", [(a + 0.05, y + 0.022), (b - 0.05, y + 0.022)]))
                self.rod(p + [0, 0, 0.006], (0.018, 0.012), PLASTIC, side=1 if name == "right" else -1)

    def cabin(self) -> None:
        """Lining, floor with the steps at the kerb, seats, poles, passengers, and the driver at the front on the right."""
        k, body, mesh = self.k, self.body, self.mesh
        c = k["cabin"]
        rough = Level(0, 0.02, 3.0, 3.0, 8)
        wider = lambda a, b, low, high: (a + 0.02, b - 0.02, low - 0.02, high + 0.02)
        wall, cloth, steel = (np.array(c["colours"][n]) for n in ("lining", "seats", "poles"))
        for side in (1, -1) if self.fine else ():
            loop = self.view("s", dense(c["lining"][SIDE[side]], 0.05, True))
            s = Sheet(body.wall, body.normal, loop[thin(body.wall(loop), 0.02, 3.0, True)], rough, INSIDE, wall, 0.045)
            for q in [self.rect(*wider(*p)) for p in k["panes"][SIDE[side]]] + [self.rect(*d) for d in k["doors"][SIDE[side]]]:
                s.area(s.loop(q), INSIDE, wall, hole="pane")
            s.draw(mesh, side=side, inwards=True)

        def plane(corners, way, rgb):
            q = np.array(corners, float)
            mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array(way, float)), rgb, INSIDE)

        if not self.fine:  # beside the windows the wall is dark glass, which one sees from both sides: only below it, down to the driver's floor, does it need a lining, and the ceiling comes down to it
            (x0, x1, *_, rgb), *_ = c["planes"]
            plane([(x0, 2.86, -1.15), (x1, 2.86, -1.15), (x1, 2.86, 1.15), (x0, 2.86, 1.15)], (0, -1, 0), rgb)
            for side in (1, -1):
                for a, b in self.between(x0, x1, side):
                    plane([(a, 0.86, side * 1.19), (b, 0.86, side * 1.19), (b, 1.56, side * 1.19), (a, 1.56, side * 1.19)], (0, 0, -side), wall)
        for x0, x1, z0, z1, y, up, rgb in c["planes"] if self.fine else c["planes"][1:10]:
            plane([(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)], (0, up, 0), rgb)
        for x, z0, z1, y0, y1, ahead, rgb in c["cross"]:
            plane([(x, y0, z0), (x, y0, z1), (x, y1, z1), (x, y1, z0)], (ahead, 0, 0), rgb)
        for x0, x1, z, y0, y1, way, rgb in c["risers"]:
            plane([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)], (0, 0, way), rgb)
        for x, zs in ((x, zs) for xs, zs in c["seats"] for x in xs):
            if self.fine:
                backs = [(z, [(x - 0.17, 1.30), (x - 0.275, 2.03), (x - 0.292, 2.12)], [(0.040, 0.205), (0.032, 0.195), (0.014, 0.150)]) for z in zs]
            else:  # two beside each other are one
                backs = [(sum(zs) / len(zs), [(x - 0.17, 1.30), (x - 0.29, 2.10)], [(0.040, np.ptp(zs) / 2 + 0.205), (0.020, np.ptp(zs) / 2 + 0.180)])]
            for z, path, sizes in backs:
                blob([(*p, z) for p in path], sizes, 4, 40, cloth, mesh, turn=math.pi / 4, caps=(False, True), finish=INSIDE)
        for x, z in c["poles"][:: 1 if self.fine else 2]:
            self.rod([(x, 1.10, z), (x, 2.93, z)], (0.022, 0.022), steel, up=(1.0, 0, 0), finish=INSIDE, caps=(False, False))
        for z in (-0.52, 0.52)[: 2 if self.fine else 1]:
            self.rod([(3.7, 2.62, z), (-5.4, 2.62, z)], (0.020, 0.020), steel, finish=INSIDE, caps=(False, False))
        seat(mesh, *c["seat"], np.array(c["colours"]["dash"]) * 1.5, self.fine)
        steering_wheel(mesh, *c["wheel"], c["seat"][2], self.fine)
        self.cast.driver(mesh, k["name"], *c["driver"], c["seat"], c["wheel"], self.level)
        for who, x, y, z, turn, wear in c["passengers"] if self.fine else []:
            self.cast.add(mesh, who, self.cast.people[who], self.level, (x, y, z), turn, wear)
        for who, x, y, z, turn, wear in [] if self.fine else c["passengers"][:6]:
            self.cast.sketch(mesh, self.cast.people[who], (x, y, z), turn, wear)


class Scooter:
    """Scooter with a flat footboard. The rider sits over the origin."""

    def __init__(self, mesh: Mesh, level: Level, k: dict, _cast: Cast):
        self.mesh, self.k = mesh, k
        self.level = replace(level, **k["level"][level.rank])
        self.fine, self.far = level.rank == 0, level.rank == 2
        self.front, self.rear = ((x, r, wide / 2, rim) for x, (r, wide, rim) in zip(k["axles"], (k["tyre"], k["rear_tyre"])))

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

    def lump(self, path, sizes, rgb, finish=MATT, part=BODY, side=1, n=None, power=2.6, crease=50, up=(0, 1, 0), caps=(True, True), way=None):
        """Solid through superelliptic sections of half sizes (across, along `up`); from afar only what does not look away from `way`."""
        n = n or self.pick(12, 8, 4)
        pos, tri = loft(path, sizes, n, power, up=up, caps=caps, turn=math.pi / n)
        self.mesh.solid(pos, seen(pos, tri, way) if way and self.far else tri, rgb, finish, part, side, crease)

    def shell(self, at, outline, way, build, part=BODY, finish=PAINT, rgb=WHITE, thick=0.004, inner=True, even=False):
        """Both halves of a shell of the chart polygon `outline`; `build` cuts its areas and, where the mesh is to be `even`, draws its rows. Its edges are thick and of its colour: a dark one as wide as a pixel breaks into dots. Its inside is dark."""
        q = np.asarray(outline, float)
        patch = Patch(at, q.mean(0, keepdims=True), way)
        g = self.level.grid
        x, y = np.meshgrid(np.arange(q[:, 0].min() + g / 2, q[:, 0].max(), g), np.arange(q[:, 1].min() + g / 2, q[:, 1].max(), g))
        grid = np.zeros((0, 2)) if even else np.c_[x.ravel(), y.ravel()]
        for side in (1, -1):
            s = Sheet(at, patch.normal, q[:1], self.level, finish, rgb)
            s.areas = [Area(s.loop(q), finish, rgb)]
            if build:
                build(s, side)
            s.part = part
            s.draw(self.mesh, grid, side, mend=0 if even else self.level.mend)
            if self.fine and thick:
                for (qi, pi), (qj, pj) in zip(s.foot[::2], s.foot[1::2]):
                    if abs(pi[2]) < 1e-4 and abs(pj[2]) < 1e-4:
                        continue
                    n = patch.normal(None, np.array([qi, qj]))
                    f = np.array([pi, pi - n[0] * thick, pj - n[1] * thick, pj])
                    self.mesh.solid(f, facing(f, np.array([(0, 1, 2), (0, 2, 3)]), np.cross(pj - pi, n[0])), rgb, finish, part, side)
            if inner and not self.far:
                b = Sheet(at, patch.normal, q[:1], replace(self.level, tol=self.level.tol * 2.5, shine=0.0), MATT, BLACK, thick)
                b.areas = [Area(b.loop(q), MATT, BLACK, thick)]
                b.part = part
                b.draw(self.mesh, (), side, inwards=True)

    # the whole scooter ---------------------------------------------------

    def draw(self) -> dict:
        k = self.k
        self.wheel(self.front, FRONT_LEFT, disc=True)
        self.wheel(self.rear, REAR_LEFT, disc=False)
        self.shield()
        self.floor()
        self.tail()
        self.seat()
        self.engine()
        self.steering()
        size = self.mesh.size()
        self.mirrors()
        self.box()
        (fx, fr, _, _), (rx, rr, _, _) = self.front, self.rear
        turn = math.radians(k["rake"])
        return {
            "body": size[:2],
            "wheels": [[fx, fr, 0.0, fr], [rx, rr, 0.0, rr]],
            "pipe": k["pipe"],
            "steer": {"at": [fx - k["offset"], fr, 0.0], "axis": [round(-math.sin(turn), 4), round(math.cos(turn), 4), 0.0]},
        }

    def axis(self, y):
        """Place of the steering axis at the height y."""
        x, r, _, _ = self.front
        return x - self.k["offset"] - math.tan(math.radians(self.k["rake"])) * (y - r)

    def wheel(self, w, part, disc) -> None:
        """Thin cast wheel with five pairs of spokes that reach the rim like a Y."""
        x, r, half, rim = w
        n = self.pick(28, 24, 9)
        put = lambda pos, tri, rgb, finish, crease=50.0, side=1: self.mesh.solid(np.asarray(pos) + [x, r, 0], tri, rgb, finish, part, side, crease)
        if self.far:
            pos, tri = lathe([(r, half * 0.8), (r, -half * 0.8)], n)
            put(pos, tri, RUBBER, MATT)
            for radius, z, rgb in ((r, half * 0.8, RUBBER), (rim, half * 0.8 + 0.015, (0.10, 0.10, 0.102))):  # the road shines through between the spokes
                q = np.c_[circle((0, 0), radius, n) @ np.array([[0, -1.0], [1.0, 0]]), np.full(n, z)]
                for side in (1, -1):
                    put(q, facing(q, np.array([(0, i, i + 1) for i in range(1, n - 1)]), np.array([0, 0, 1.0])), rgb, MATT, side=side)
            return
        tyre = [(rim, 0.62), (rim + (r - rim) * 0.34, 0.98), (rim + (r - rim) * 0.62, 0.97), (rim + (r - rim) * 0.88, 0.62), (r, 0.0)]
        if not self.fine:
            tyre = [tyre[0], tyre[2], tyre[4]]
        line = [(a, half * b) for a, b in tyre] + [(a, -half * b) for a, b in tyre[-2::-1]]
        pos, tri = lathe(line, n)
        put(pos, tri, RUBBER, MATT, 70)
        dark, bright = (0.035, 0.035, 0.037), (0.33, 0.335, 0.345)
        inner = [(rim + 0.001, -0.62 * half), (rim - 0.016, -0.40 * half), (rim - 0.016, 0.40 * half), (rim + 0.001, 0.62 * half)]
        pos, tri = lathe(inner if self.fine else inner[::3], n)
        put(pos, tri, dark, METAL, 40)
        for i in range(5):
            for turn in (-1, 1) if self.fine else (0,):
                a, b = 2 * math.pi * i / 5 + 0.10 * turn, 2 * math.pi * i / 5 + 0.17 * turn
                p0, p1 = np.array([math.cos(a), math.sin(a), 0]) * 0.026, np.array([math.cos(b), math.sin(b), 0]) * (rim - 0.012)
                pos, tri = loft([p0, p0 * 0.45 + p1 * 0.55, p1] if self.fine else [p0, p1],
                                [(0.007, 0.013), (0.0055, 0.010), (0.0075, 0.012)] if self.fine else (0.012, 0.012),
                                4, 6, up=(0, 0, 1.0), turn=math.pi / 4, caps=(False, False))
                put(pos, tri, dark, METAL, 40)
        hub = [(0, 1.05), (0.012, 1.0), (0.030, 0.72), (0.034, 0.5), (0.034, -0.5), (0.030, -0.72), (0.012, -1.0), (0, -1.05)]
        pos, tri = lathe([(a, half * b) for a, b in (hub if self.fine else hub[1:-1:2] + [hub[-1]])], self.pick(12, 6, 4))
        put(pos, tri, bright, METAL, 40)
        z = -half - 0.004
        if disc:
            pos, tri = lathe([(0.050, z + 0.002), (0.095, z + 0.002), (0.095, z - 0.002), (0.050, z - 0.002)], self.pick(24, 12, 8))
            put(pos, tri, (0.55, 0.555, 0.565), METAL, 30)
            for i in range(20 if self.fine else 0):
                a, d = 2 * math.pi * i / 20, 0.066 if i % 2 else 0.082
                c = np.c_[circle((d * math.cos(a), d * math.sin(a)), 0.0042, 4), np.full(4, z - 0.0026)]
                put(c, facing(c, np.array([(0, 1, 2), (0, 2, 3)]), np.array([0, 0, -1.0])), BLACK, MATT)
        else:
            pos, tri = lathe([(0.034, z), (0.068, z), (0.074, z + 0.03), (0.034, z + 0.03)][::-1], self.pick(18, 8, 6))
            put(pos, tri, (0.16, 0.162, 0.168), METAL, 40)

    def shield(self) -> None:
        """Front shield with a pointed nose over the lamp, open below for the wheel, and the dark inner side."""
        rows = table(self.k["shield"])
        fold = np.array(self.k["shield_fold"])
        wide = 0.40

        def at(q):
            xf, xr, zw, rise, power = rows(q[:, 1])
            u = q[:, 0] / wide * math.pi / 2
            c, z = np.abs(np.cos(u)), np.abs(np.sin(u))
            low = smooth((np.interp(q[:, 0], *fold.T) - q[:, 1]) / 0.012) * smooth((q[:, 0] - fold[0, 0]) / 0.06)  # the side lies deeper below the fold
            f = (c**power + z**power) ** (-1 / power) * (1 - 0.05 * low)
            return np.c_[xr + (xf - xr) * f * c, q[:, 1] + rise * (q[:, 0] / wide) ** 2, np.sign(q[:, 0]) * zw * f * z]

        def cuts(s, side):
            lamp = self.k["headlamp"]
            loop = s.loop(soften(lamp["loop"], 0.010, 0.004))
            loop = np.c_[np.maximum(loop[:, 0], 0.0), loop[:, 1]]
            deep = 0.026 if self.fine else 0
            s.area(loop, MATT, BLACK, depth=deep, wall=(MATT, BLACK), grid=False)
            s.area(s.loop(soften(lamp["eye"], 0.008, 0.004)), HEAD, (0.27, 0.277, 0.295) if self.fine else (0.36, 0.363, 0.37), depth=deep, grid=False)
            if not self.far:
                for q, finish, rgb in ((lamp["strip"], HEAD, WHITE), (lamp["amber"], AMBER, ORANGE)):
                    s.area(s.loop(q), finish, rgb, depth=0.003 if self.fine else 0, grid=False)
            if not self.far:
                for d in (0.0, 0.012):
                    s.line(fold - [0, d])
            if self.fine:
                self.cover = loop
                for line in lamp["seams"]:
                    s.gap(line, 0.007)
            s.area(s.loop(self.k["shield_trim"]), MATT, TRIM, grid=False)

        self.shell(at, self.k["shield_outline"], np.array([0.6, 0, 0.8]), cuts)
        patch = Patch(at, np.array([[0.2, 0.7]]), np.array([0, 0, 1.0]))
        if self.fine:
            for side in (1, -1):
                Sheet(at, patch.normal, self.cover, replace(self.level, tol=0.003), GLASS, WHITE, 0.001).draw(self.mesh, side=side)
                for *bowl, r in self.k["headlamp"]["bowls"]:
                    q = np.array([bowl])
                    n = patch.normal(None, q)[0]
                    ahead = unit(n * [1, 0.5, 0.5])
                    x = unit(np.cross([0, 1, 0], ahead))
                    look, p = np.stack([x, np.cross(ahead, x), ahead]), at(q)[0] - n * 0.029
                    pos, tri = lathe([(r * 0.62, 0.0), (r, 0.014)], 12)
                    self.mesh.solid(pos @ look + p, tri, (0.72, 0.73, 0.75), METAL, side=side, crease=50)
                    pos, tri = lathe([(0, 0.010), (r * 0.46, 0.007), (r * 0.68, -0.002)], 12)
                    self.mesh.solid(pos @ look + p, tri, (0.62, 0.64, 0.67), HEAD, side=side, crease=60)
        elif not self.far:
            for q in (circle(bowl, r * 0.9, 6) for *bowl, r in self.k["headlamp"]["bowls"]):
                p = at(q) + patch.normal(None, q) * 0.003
                for side in (1, -1):
                    self.mesh.solid(p, facing(p, np.array([(0, i, i + 1) for i in range(1, 5)]), np.array([1.0, 0, 0])), (0.62, 0.62, 0.63), HEAD, side=side)
        y = self.k["front_plate"]
        a, b = at(np.array([[0.0, y - 0.03], [0.0, y + 0.03]]))
        d = unit(unit(b - a) + [0, 0.45, 0])
        rest = [at(np.array([[0.0, y + v * 0.04 * d[1]]]))[0, 0] - v * 0.04 * d[0] for v in (-1, 0, 1)]
        self.plate(np.array([max(rest) - 0.004, y, 0]), d, np.array([1.0, 0, 0]), 0.110, 0.040)
        if not self.far:  # its holder, a wedge that comes out of the shield
            self.lump([(min(rest) - 0.05, y - 0.012, 0), (max(rest) - 0.010, y - 0.004, 0)], [(0.080, 0.045), (0.070, 0.026)], PLASTIC, n=self.pick(8, 4, 4), power=6)

        inside = table(self.k["inner"])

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
                    s.gap(np.vstack([pocket, pocket[:1]]), 0.007)
                s.gap([(0.0, 0.700), (0.185, 0.712)], 0.007)

        y0, y1 = self.k["inner"][-1][0], self.k["inner"][0][0]
        self.shell(behind, [(0, y0), (0.2, y0), (0.2, y1), (0, y1)], np.array([-1.0, 0, 0]), pockets, finish=MATT, rgb=TRIM)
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
            self.lump([p[:3] for p in rows], [p[3:] for p in rows], PLASTIC, side=side, n=self.pick(10, 6, 4), power=self.pick(3.2, 3.2, 40), caps=(not self.far, not self.far), way=(0, 1, 1))
        rows = [k["belly"][i] for i in self.pick(range(4), (0, 1, 2, 3), (0, 3))]
        self.lump([p[:3] for p in rows], [p[3:] for p in rows], BLACK, n=self.pick(10, 6, 4), power=self.pick(4, 4, 40), caps=(not self.far, not self.far), way=(0, -1, 0))

    def tail(self) -> None:
        """Body under the seat that rises to the tail, with its lamp, mudguard, plate and grab rail."""
        k = self.k["tail"]
        top, low = table([(f, x, y) for f, x, y, *_ in k["rows"]]), table([(r[0], r[3], r[4]) for r in k["rows"]])
        wide = table([(r[0], r[5]) for r in k["rows"]])
        long, high = k["chart"]
        bulge = table(k["bulge"])

        def at(q):
            f, v = q[:, 0] / long, q[:, 1] / high
            ux, uy = top(np.abs(f))
            lx, ly = low(np.abs(f))
            (w,), (b,) = wide(np.abs(f)), bulge(np.clip(v, 0, 1))
            front = np.sqrt(np.clip(1 - np.clip(1 - np.abs(f) / 0.09, 0, 1) ** 2, 0, 1))
            return np.c_[ux + (lx - ux) * v, uy + (ly - uy) * v, np.sign(f) * w * b * front]

        def cuts(s, side):
            if self.fine:  # rows in even steps, or the light on the panel is rippled
                s.lines += [np.c_[np.linspace(0.04, long - 0.03, 17), np.full(17, y)] for y in k["mesh"]]
            s.area(s.loop(k["dark"]), MATT, PLASTIC, grid=True)
            if self.fine:
                for line in k["seams"]:
                    s.gap(line, 0.007)

        self.shell(at, [(0, 0), (long, 0), (long, high), (0, high)], np.array([0, 0, 1.0]), cuts, even=self.fine)
        rows = []
        for f in self.pick((0.03, 0.18, 0.36, 0.50, 0.64, 0.76, 0.88, 1.0), (0.03, 0.36, 0.64, 1.0), (0.36, 1.0)):  # cover under and behind the seat
            (x, y), (w,) = top(f), wide(f)
            rows.append([(x, y - 0.002, -0.84 * w), (x, y + 0.010, 0.0), (x, y - 0.002, 0.84 * w)])
        pos, tri = strip(rows, closed=False)
        self.mesh.solid(pos, facing(pos, tri, np.array([0, 1.0, 0])), PLASTIC, MATT, crease=80)
        end = at(np.array([(long, 0.0), (long, high * 0.33), (long, high * 0.66), (long, high)]))[:: 1 if not self.far else 3]
        for side in (1, -1):
            rows = [np.vstack([e * [1, 1, 0] - [0.026, 0, 0], e * [1, 1, 0.55] - [0.020, 0, 0], e][:: 1 if not self.far else 2]) for e in end]
            pos, tri = strip(rows, closed=False)
            tri = facing(pos, tri, np.array([-1.0, 0, 0]))
            row = tri.max(1) // self.pick(3, 3, 2)
            for which, rgb, finish in ((row == 1, (0.45, 0.010, 0.012), TAIL), (row == 2, (0.24, 0.006, 0.008), TAIL), (row == 3, PLASTIC, MATT)):
                self.mesh.solid(pos, tri[which], rgb, finish, side=side)
            x, y, z = k["amber"]
            if not self.far:
                self.lump([(x + 0.045, y, z - 0.03), (x, y + 0.004, z)], [(0.018, 0.018), (0.016, 0.014)], ORANGE, AMBER, side=side, n=self.pick(8, 4, 4), up=(0, 1, 0))
            rail = np.array(k["rail"])[:: len(k["rail"]) - 1 if self.far else 1]
            self.tube(rail, 0.0125, (0.36, 0.365, 0.375), METAL, side=side, n=self.pick(8, 5, 3), step=0.05)
        line = through(k["mudguard"], 0.05) if self.fine else np.array(k["mudguard"])[:: self.pick(1, 1, 3)]
        t = np.linspace(0, 1, len(line))
        self.lump(line, np.c_[0.075 - 0.012 * t, 0.006 + 0.026 * (1 - t) ** 1.2], PLASTIC, n=4, power=40, up=(0.6, 0.8, 0))
        a, b = np.array(k["mudguard"][1]), np.array(k["mudguard"][2])
        c, d = a * 0.35 + b * 0.65, unit(b - a)
        out = np.array([d[1], -d[0], 0])
        self.plate(c + out * 0.016, d, out, 0.1375, 0.055)
        if self.fine:  # its holder, and the lamp over it
            self.lump([c, c + out * 0.020], (0.062, 0.036), PLASTIC, n=4, power=40, up=d)
            self.lump([c - d * 0.074, c - d * 0.074 + out * 0.056], [(0.040, 0.013), (0.032, 0.009)], PLASTIC, n=8, power=5, up=d)

    def plate(self, c, d, way, wide, high) -> None:
        """Blank plate in a black frame at `c`; `d` runs up or down its face, which looks towards `way`."""
        out = np.array([-d[1], d[0], 0])
        out = out if out @ way > 0 else -out
        two = np.array([(0, 1, 2), (0, 2, 3)])
        for more, off, rgb in ((0.005, 0.010, BLACK), (0.0, 0.012, PLATE)):
            if self.far and more:
                continue
            q = np.array([c + d * v * (high + more) + out * off + [0, 0, u * (wide + more)] for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
            self.mesh.solid(q, facing(q, two, out), rgb, MATT)
            if more and self.fine:
                pos, tri = strip([q, q - out * 0.008], True, (False, True))
                self.mesh.solid(pos, facing(pos, tri, None, c=q.mean(0), away=True), BLACK, MATT, crease=30)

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
        grey = (0.16, 0.162, 0.168)
        cut = lambda rows: rows if self.fine else [rows[0], rows[-1]] if len(rows) < 5 else [rows[i] for i in self.pick((), (0, 2, 4), (1, 3))]
        for name, rgb, finish in (("belt", grey, METAL), ("filter", PLASTIC, MATT), ("block", (0.27, 0.272, 0.28), METAL), ("muffler", (0.030, 0.030, 0.032), METAL)):
            rows = cut(k[name])
            if self.far and name in ("filter", "block"):
                continue
            self.lump([r[:3] for r in rows], [r[3:] for r in rows], rgb, finish, n=self.pick(12, 6, 4), power=3.0 if name != "muffler" else 2.5)
        if self.far:
            return
        self.tube(k["header"], 0.015, (0.20, 0.19, 0.18), METAL)
        for rows in k["guards"]:
            rows = cut(rows)
            self.lump([r[:3] for r in rows], [r[3:] for r in rows], (0.33, 0.335, 0.345), METAL, n=self.pick(8, 6, 4), power=4)
        strut = np.array(k["strut"])
        if not self.fine:
            self.tube(strut, 0.022, (0.12, 0.12, 0.124), METAL)
            return
        x, y, z = self.k["pipe"]
        d = unit(np.array(k["muffler"][-1][:3]) - np.array(k["muffler"][-2][:3]))
        self.tube([np.array([x, y, z]) - d * 0.05, np.array([x, y, z])], 0.015, (0.10, 0.10, 0.10), METAL, n=8, caps=(False, True))
        x, y, z, r = k["fan"]
        pos, tri = lathe([(0, 0.010), (r * 0.30, 0.012), (r * 0.36, 0.004), (r * 0.92, 0.004), (r, 0.014), (r * 1.08, 0.0), (r * 1.10, -0.05)], 20)
        self.mesh.solid(pos + [x, y, z], tri, PLASTIC, MATT, crease=35)
        for i in range(10):
            a = 2 * math.pi * i / 10
            ends = [(x + r * 0.34 * math.cos(a), y + r * 0.34 * math.sin(a), z + 0.008), (x + r * 0.95 * math.cos(a), y + r * 0.95 * math.sin(a), z + 0.010)]
            pos, tri = loft(ends, (0.004, 0.006), 4, 2, up=(0, 0, 1), caps=(False, False))
            self.mesh.solid(pos, tri, TRIM, MATT)
        for x, y, z, r in k["bolts"]:
            pos, tri = lathe([(0, -0.012), (r * 0.8, -0.012), (r, -0.004), (r, 0.02)][::-1], 10)
            self.mesh.solid(pos + [x, y, z], tri, (0.16, 0.16, 0.165), METAL, crease=35)
        self.tube(strut, 0.012, (0.30, 0.30, 0.31), METAL, n=8)
        a, b = strut
        t = np.linspace(0.06, 0.94, 7 * 5 + 1)
        d = unit(b - a)
        u = unit(np.cross(d, [0, 0, 1.0]))
        w = np.cross(d, u)
        turn = t * 2 * math.pi * 7
        coil = a + (b - a) * t[:, None] + 0.024 * (np.cos(turn)[:, None] * u + np.sin(turn)[:, None] * w)
        pos, tri = loft(coil, (0.0048, 0.0048), 3, 2, up=d, caps=(True, True))
        self.mesh.solid(pos, tri, (0.05, 0.05, 0.052), METAL, crease=80)
        for path, r in k["stands"]:
            self.tube(path, r, (0.045, 0.045, 0.048), METAL, n=5, caps=(True, True), step=0.06)

    def steering(self) -> None:
        """All that turns with the handlebar but the mirrors: fork, mudguard, cowl, grips and levers."""
        k, mesh = self.k["steering"], self.mesh
        x, r, _, _ = self.front
        turn = math.radians(self.k["rake"])
        up = np.array([-math.sin(turn), math.cos(turn), 0])
        foot = np.array([x, r, 0])
        for side in (1, -1):
            z = np.array([0, 0, k["fork"]])
            self.tube([foot + z - up * 0.03, foot + z + up * (0.44 if self.far else 0.27)], 0.019, (0.30, 0.303, 0.31), METAL, STEER, side, n=self.pick(10, 5, 3), caps=(self.fine, self.fine))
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
        back = ((angle > 95) & (angle < (230 if self.far else 215))).all(1) & (tri.max(1) < n * len(pts))
        mesh.solid(pos, tri[~back], WHITE, PAINT, STEER, crease=60)
        mesh.solid(pos, tri[back], PLASTIC, MATT, STEER, crease=60)
        if not self.far:  # the dark visor before the instrument, narrow below
            z = np.linspace(-1, 1, self.pick(11, 5))
            low = np.radians(12 + 66 * np.abs(z) ** 1.4)
            turns = [low + (math.radians(98) - low) * f for f in self.pick((0, 0.33, 0.67, 1), (0, 0.5, 1))]
            pos, tri = strip([self.on_cowl(rows, 0.118 * z, t, self.pick(0.005, 0.009)) for t in turns], closed=False)
            mesh.solid(pos, facing(pos, tri, np.array([0.7, 0.7, 0])), BLACK, GLASS, STEER, crease=80)
        if self.fine:
            self.dial(rows)
        gx, gy, gz = self.k["bars"]
        for side in (1, -1):
            if not self.far:
                self.tube([(gx + 0.026, gy + 0.004, 0.12), (gx + 0.012, gy + 0.002, gz - 0.06)], 0.012, (0.05, 0.05, 0.052), METAL, STEER, side)
            self.lump(
                [(gx + 0.011, gy + 0.002, gz - 0.062), (gx + 0.009, gy + 0.001, gz - 0.056), (gx - 0.009, gy - 0.001, gz + 0.056), (gx - 0.011, gy - 0.001, gz + 0.064)]
                if self.fine else [(gx + 0.011, gy, gz - 0.06), (gx - 0.011, gy, gz + 0.064)],
                [(0.021, 0.021), (0.0165, 0.0165), (0.0165, 0.0165), (0.019, 0.019)] if self.fine else (0.018, 0.018),
                RUBBER, MATT, STEER, side, n=self.pick(10, 5, 3), power=2)
            if self.fine:
                self.tube([(gx + 0.045, gy + 0.004, gz - 0.075), (gx + 0.066, gy - 0.004, gz - 0.02), (gx + 0.052, gy - 0.012, gz + 0.055)],
                          0.005, (0.42, 0.425, 0.435), METAL, STEER, side, n=5, caps=(True, True))
                self.lump([(gx + 0.018, gy + 0.004, gz - 0.105), (gx + 0.014, gy + 0.003, gz - 0.066)], (0.022, 0.024), PLASTIC, MATT, STEER, side, n=8)

    def on_cowl(self, rows, z, t, out):
        """Places `out` in front of the cowl along `rows`, at the angle `t` round it."""
        x, y, hx, hy = (np.interp(np.abs(z), rows[:, 0], rows[:, i]) for i in range(1, 5))
        f = (np.abs(np.cos(t)) ** 2.3 + np.abs(np.sin(t)) ** 2.3) ** (-1 / 2.3)
        q = np.c_[hx * f * np.cos(t) - 0.35 * hy * f * np.sin(t), hy * f * np.sin(t), np.zeros(len(t))]
        return q + unit(q) * out + np.c_[x, y, z]

    def dial(self, rows) -> None:
        """Speedometer on the dark back of the cowl, which runs along `rows`."""

        def at(a, size, out):
            return self.on_cowl(rows, 0.058 * size * np.cos(a), math.radians(143) - 0.40 * size * np.sin(a), out)

        def put(rings, rgb, finish, closed=False):
            pos, tri = strip(rings, closed)
            self.mesh.solid(pos, facing(pos, tri, np.array([-0.8, 0.6, 0])), rgb, finish, STEER, crease=80)

        a = np.linspace(0, 2 * math.pi, 14, endpoint=False)
        put([at(a, 1.0, 0.0), at(a, 0.93, 0.006)], (0.42, 0.425, 0.435), METAL, True)
        face = at(a, 0.93, 0.006)
        self.mesh.solid(face, facing(face, np.array([(0, i, i + 1) for i in range(1, 13)]), np.array([-0.8, 0.6, 0])), BLACK, MATT, STEER)
        a = np.radians(np.linspace(-35, 215, 9))
        put([at(a, 0.62, 0.008), at(a, 0.74, 0.008)], (0.50, 0.50, 0.49), MATT)
        a = np.radians([128, 142])
        put([at(a, 0.08, 0.009), at(a, 0.66, 0.009)], (0.50, 0.03, 0.02), MATT)

    def mirrors(self) -> None:
        k, mesh = self.k["steering"], self.mesh
        m = np.array(k["mirror"])
        stalk = [np.array(p) for p in k["stalk"]]
        for side in (1, -1):
            self.tube(stalk[:: 3 if self.far else 1], 0.006 if self.fine else 0.008, BLACK, MATT, STEER, side, n=self.pick(6, 3, 3))
            rows = [(0.020, 0.30, 0.30), (0.017, 0.62, 0.62), (0.004, 0.96, 0.96), (-0.008, 1.0, 1.0), (-0.012, 0.95, 0.94)] if self.fine else [(0.018, 0.45, 0.45), (-0.012, 1.04, 1.04)]
            if self.far:
                a, b = 0.063, 0.040
                q = np.array([m + [0, v * b + 0.14 * u * a, u * a] for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
                for way, rgb, finish in ((1.0, PLASTIC, MATT), (-1.0, (0.55, 0.57, 0.60), METAL)):
                    mesh.solid(q, facing(q, np.array([(0, 1, 2), (0, 2, 3)]), np.array([way, 0, 0])), rgb, finish, STEER, side)
                continue
            nn = 12 if self.fine else 6
            pos, tri = strip(
                [np.c_[np.full(nn, m[0] + dx), (q := ring(nn, 0.064 * a, 0.044 * b, 2.6, math.pi / nn))[:, 1] + m[1] + 0.14 * q[:, 0], q[:, 0] + m[2]] for dx, a, b in rows],
                True, (True, False))
            mesh.solid(pos, outward(pos, tri) if self.fine else facing(pos, tri, None, c=m, away=True), PLASTIC, MATT, STEER, side, 60)
            face = pos[(len(rows) - 1) * nn : len(rows) * nn]
            mesh.solid(face, facing(face, np.array([(0, i, i + 1) for i in range(1, nn - 1)]), np.array([-1.0, 0, 0])), (0.55, 0.57, 0.60), METAL, STEER, side)

    def box(self) -> None:
        """Plain box behind the seat, on a carrier: a plate that lies on the rail and two arms down to where the rail begins."""
        x, y, z, long, wide, high = self.k["box"]
        n = self.pick(20, 12, 4)
        plan = ring(n, 0.5, 0.5, self.pick(5.5, 5.5, 40), math.pi / n)
        rows = [(0.0, 0.86), (0.012, 0.93), (0.05, 0.96), (high * 0.58, 0.985), (high * 0.582, 0.95), (high * 0.61, 0.95), (high * 0.612, 1.0), (high * 0.68, 1.0), (high * 0.88, 0.965), (high * 0.97, 0.87), (high, 0.70)]
        if not self.fine:
            rows = [(0.0, 0.90), rows[3], rows[8], rows[10]] if not self.far else [(-0.05, 0.80), (high, 0.86)]
        rings = [np.c_[plan[:, 0] * long * f + x, np.full(len(plan), y + h), plan[:, 1] * wide * f] for h, f in rows]
        pos, tri = strip(rings, True, (not self.far, True))
        self.mesh.solid(pos, outward(pos, tri), (0.030, 0.031, 0.034), MATT, EXTRA, crease=60)
        if self.far:
            return
        self.lump([(x + long * 0.55, y - 0.028, 0), (x + long * 0.42, y - 0.020, 0), (x - long * 0.42, y - 0.020, 0)], [(0.070, 0.012), (0.105, 0.021), (0.105, 0.021)], TRIM, MATT, EXTRA, n=self.pick(8, 4), power=self.pick(6, 40))
        for side in (1, -1):
            self.tube([(x + long * 0.42, y - 0.022, 0.095), self.k["tail"]["rail"][0]], 0.011, TRIM, MATT, EXTRA, side)
        if self.fine:
            self.lump([(x - long * 0.45, y + high * 0.34, 0), (x - long * 0.483 - 0.004, y + high * 0.34, 0)], (0.075, 0.013), (0.30, 0.012, 0.012), MATT, EXTRA, n=4, power=40)  # reflector
            for way in (1, -1):  # lock at the rear, hinge at the front
                self.lump([(x - way * long * 0.485, y + high * 0.60, 0), (x - way * long * 0.512, y + high * 0.60, 0)], (0.028, 0.018), SEAM if way > 0 else PLASTIC, METAL if way > 0 else MATT, EXTRA, n=10, power=3)


# --- shade and file ----------------------------------------------------------


def shade(rows, tri, quiet, beside=None) -> None:
    """Darkens points that other parts of the vehicle, what stands `beside` it, or the road below it, shut off from the sky. Behind glass only the near corners."""
    open_ = quiet | (rows[tri[:, 0], 10] == GLASS)
    around, faces = rows, tri[~open_]
    if beside:
        faces = np.vstack([faces, beside[1][beside[0][beside[1][:, 0], 10] != GLASS] + len(rows)])
        around = np.vstack([rows, beside[0]])
    tree = BVHTree.FromPolygons(around[:, :3].tolist(), faces.tolist())

    def spread(n):
        i = np.arange(n) + 0.5
        a = math.pi * (1 + 5**0.5) * i
        return np.c_[np.sqrt(i / n) * np.cos(a), np.sqrt(i / n) * np.sin(a), np.sqrt(1 - i / n)]

    rays, many = spread(40), spread(400)  # the road takes more of them, or its shade lies in spots on a door
    low, high = around[:, [0, 2]].min(0), around[:, [0, 2]].max(0)
    for v in np.flatnonzero(rows[:, 10] != GLASS):  # the colour of glass says how clear it is
        p, m = rows[v, :3], rows[v, 3:6]
        s = np.array([0, 0, 1.0]) if abs(m[2]) < 0.9 else np.array([1.0, 0, 0])
        x = unit(np.cross(s, m))
        turn = np.stack([x, np.cross(m, x), m])
        paint, inside_ = rows[v, 10] == PAINT, rows[v, 10] == INSIDE
        o = Vector(p + m * (0.03 if paint else 0.003))
        shut = sum(tree.ray_cast(o, Vector(d), 0.25 if inside_ else 1.6)[0] is not None for d in rays @ turn) / len(rays)
        d = many @ turn
        d = d[d[:, 1] < -0.02]
        g = p[[0, 2]] - d[:, [0, 2]] * (p[1] / d[:, 1:2])
        road = 0 if inside_ else 0.8 * smooth((np.minimum(g - low, high - g).min(1) + 0.15) / 0.3).sum() / len(many)
        rows[v, 6:9] *= 1 - (0.75 if paint else 0.6) * (shut + (1 - shut) * road)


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


def build(name: str, k: dict, level: Level, cast: Cast, beside=None) -> tuple[str, np.ndarray, np.ndarray, dict]:
    """One kind from its measures `k` at one level; a rider sits on what is `beside` him."""
    mesh = Mesh()
    k = {**k, **k["shape"], "name": name}
    if "wheelbase" in k:
        k["axles"] = (k["axle"], round(k["axle"] - k["wheelbase"], 4))
        extras = {"bus": Bus, "scooter": Scooter}.get(name, Car)(mesh, level, k, cast).draw()
        rim = min(edge / r for r, _, edge in (k["tyre"], k.get("rear_tyre", k["tyre"])))
        extras = {"size": mesh.size(), "rim": round(rim, 4), **extras}
    else:
        cast.add(mesh, name, k, level)
        extras = {"size": mesh.size()}
    rows, tri, quiet = mesh.done()
    shade(rows, tri, quiet, beside)
    if level.rank == 2:
        rows[rows[:, 10] == PAINT, 6:9] *= 0.95  # the gaps, handles and shadows it leaves out
    return name, rows, tri, extras


def main() -> None:
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if len(args) != 2:
        raise SystemExit("usage: blender -b --python scripts/blender/vehicles.py -- <vehicles.params.json> <out-dir>")
    params, out_dir = json.loads(Path(args[0]).read_text(encoding="utf-8")), Path(args[1])
    cast = Cast(params)
    said: dict[str, dict] = {}  # what the finest level says of a kind holds for all
    for level in LEVELS:
        made: dict[str, tuple] = {}
        for name, k in params.items():
            if "shape" in k:
                made[name] = build(name, k, level, cast, None if "wheelbase" in k else made["scooter"][1:3])
        said = said or {name: extras for name, _, _, extras in made.values()}
        path = out_dir / f"vehicles.lod{level.rank}.glb"
        write(path, [(name, rows, tri, said[name]) for name, rows, tri, _ in made.values()])
        print(f"vehicles: wrote {path.name}")


if __name__ == "__main__":
    run_main(main)
