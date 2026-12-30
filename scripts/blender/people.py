"""People on and in the vehicles: the crowd figures of raw/props, bent at their joints, dressed and reduced.

A figure stands with hanging arms. All that is done to its clothes (where a hem runs, how wide a sleeve is) is written in the places of the
standing figure; `Pose` then says where such a place comes to. Measures: params/vehicles.yaml `figures`, `people` and the two riders.
"""

from __future__ import annotations

import logging
import math
from dataclasses import replace
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from forms import (
    BLACK, BODY, DRIVER, GLASS, INSIDE, JACKET, MATT, PLASTIC, RUBBER, SHELL, TROUSERS, WHITE, Area, Level, Mesh, Patch, Sheet, dense, facing, loft, outward, smooth, strip, thin, through, unit,
)

RAW = Path(__file__).resolve().parents[2] / "raw/props"
AREAS = {"skin": 0, "hair": 1, "top": 2, "legs": 3, "shoes": 4, "scarf": 5}
SKIN, HAIR, TOP, LEGS, SHOE, SCARF = AREAS.values()
OVER = {SKIN: (HAIR, TOP, LEGS, SHOE, SCARF), LEGS: (TOP, SCARF), TOP: (SCARF,)}  # what is worn over what


def step(s, b):
    """0 up to -b, 1 from b, soft between."""
    return smooth((s + b) / (2 * b))


def turned(p, at, vec):
    """Points turned round `at` by rotation vectors, one for each point."""
    vec = np.broadcast_to(vec, p.shape)
    a = np.linalg.norm(vec, axis=1, keepdims=True)
    k, d = vec / np.maximum(a, 1e-12), p - at
    return at + d * np.cos(a) + np.cross(k, d) * np.sin(a) + k * (k * d).sum(1, keepdims=True) * (1 - np.cos(a))


def swing(a, b):
    """Rotation vector that takes the direction a to b."""
    a, b = unit(np.asarray(a, float)), unit(np.asarray(b, float))
    x = np.cross(a, b)
    s = float(np.linalg.norm(x))
    return x / max(s, 1e-12) * math.atan2(s, float(a @ b))


def knee_of(a, b, upper, lower, pole):
    """Where the middle joint of a limb lies that starts at a and ends at b and bends towards `pole`."""
    d = b - a
    e, l = unit(d), min(float(np.linalg.norm(d)), 0.999 * (upper + lower))
    c = (upper**2 + l**2 - lower**2) / (2 * upper * l)
    out = unit(pole - (pole @ e) * e)
    return a + e * upper * c + out * upper * math.sqrt(max(0.0, 1 - c * c))


# --- triangles ---------------------------------------------------------------


def welded(p, tri, *more):
    """Points that lie on each other become one; triangles without an area go."""
    _, first, index = np.unique(np.round(p, 5), axis=0, return_index=True, return_inverse=True)
    tri = index.reshape(-1)[tri]
    ok = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 2] != tri[:, 0])
    return p[first], tri[ok], *(m[ok] for m in more)


def edges(tri):
    """The edges of the triangles as (all, which of them is edge i of triangle j, how many triangles share each)."""
    e = np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
    u, index, count = np.unique(e, axis=0, return_inverse=True, return_counts=True)
    return u, index.reshape(3, -1), count


def rounder(p, tri, area):
    """Loop's subdivision: each triangle in four, on a smooth surface; an open border keeps to its own curve."""
    u, index, count = edges(tri)
    n = len(p)
    far = np.zeros((len(u), 3))
    np.add.at(far, index.ravel(), p[tri[:, [2, 0, 1]].T.ravel()])
    inner = count == 2
    mid = np.where(inner[:, None], 0.375 * p[u].sum(1) + 0.125 * far, p[u].mean(1))
    many, near = np.zeros(n), np.zeros((n, 3))
    for a, b in (u.T, u.T[::-1]):
        np.add.at(many, a, 1)
        np.add.at(near, a, p[b])
    f = np.where(many > 3, 0.375 / np.maximum(many, 1), 0.1875)
    q = p * (1 - many * f)[:, None] + near * f[:, None]
    rim = u[~inner]
    many, near = np.zeros(n), np.zeros((n, 3))
    for a, b in (rim.T, rim.T[::-1]):
        np.add.at(many, a, 1)
        np.add.at(near, a, p[b])
    q[many > 0] = p[many > 0]
    q[many == 2] = 0.75 * p[many == 2] + 0.125 * near[many == 2]
    ab, bc, ca = index + n
    a, b, c = tri.T
    return np.vstack([q, mid]), np.vstack([np.c_[a, ab, ca], np.c_[ab, b, bc], np.c_[ca, bc, c], np.c_[ab, bc, ca]]), np.tile(area, 4)


def finer(v, tri, longest, at=slice(0, 3)):
    """Splits every edge longer than `longest`; `v` are rows of values of which `at` is the place."""
    while True:
        u, index, _ = edges(tri)
        long = np.linalg.norm(v[u[:, 0], at] - v[u[:, 1], at], axis=1) > longest
        if not long.any():
            return v, tri
        new = np.full(len(u), -1)
        new[long] = len(v) + np.arange(long.sum())
        v = np.vstack([v, v[u[long]].mean(1)])
        m = new[index].T
        out = [tri[(m < 0).all(1)]]
        for k in range(3):  # turned so that the split edge comes first
            t, s = np.roll(tri, -k, 1), np.roll(m, -k, 1)
            a, b, c = t.T
            x, y, z = s.T
            one = (x >= 0) & (y < 0) & (z < 0)
            out += [np.c_[a, x, c][one], np.c_[x, b, c][one]]
            two = (x >= 0) & (y >= 0) & (z < 0)
            out += [np.c_[x, b, y][two], np.c_[a, x, y][two], np.c_[a, y, c][two]]
        a, b, c = tri.T
        x, y, z = m.T
        three = (m >= 0).all(1)
        out += [np.c_[a, x, z][three], np.c_[x, b, y][three], np.c_[z, y, c][three], np.c_[x, y, z][three]]
        tri = np.vstack(out)


def cut(v, tri, f):
    """The part of the mesh where f > 0, with a clean new border along f = 0."""
    f = np.where(np.abs(f) < 1e-9, 1e-9, f)
    u, index, _ = edges(tri)
    cross = (f[u[:, 0]] > 0) != (f[u[:, 1]] > 0)
    new = np.full(len(u), -1)
    new[cross] = len(v) + np.arange(cross.sum())
    a, b = u[cross].T
    w = (f[a] / (f[a] - f[b]))[:, None]
    v = np.vstack([v, v[a] * (1 - w) + v[b] * w])
    m, on = new[index].T, f[tri] > 0
    out = [tri[on.all(1)]]
    for k in range(3):
        t, s, o = np.roll(tri, -k, 1), np.roll(m, -k, 1), np.roll(on, -k, 1)
        a, b, c = t.T
        x, _, z = s.T
        one = o[:, 0] & ~o[:, 1] & ~o[:, 2]
        out.append(np.c_[a, x, z][one])
        two = ~o[:, 0] & o[:, 1] & o[:, 2]
        out += [np.c_[x, b, c][two], np.c_[x, c, z][two]]
    return tidy(v, np.vstack(out))


def tidy(v, tri):
    """Without the points that no triangle uses."""
    used, index = np.unique(tri, return_inverse=True)
    return v[used], index.reshape(-1, 3)


def normals(p, tri):
    f = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
    n = np.zeros_like(p)
    for i in range(3):
        np.add.at(n, tri[:, i], f)
    return unit(n)


def eased(p, tri, times, share=1.0, border=False):
    """Moves points towards the middle of their neighbours, `times` times, by their `share`; an open border stays, or keeps to its own line."""
    u, _, count = edges(tri)
    rim = np.zeros(len(p), bool)
    rim[u[count == 1]] = True
    pairs = u[(count == 1) | ~(rim[u].any(1))] if border else u
    many = np.zeros(len(p))
    for a in u.T:
        np.add.at(many, a, 1)
    w = np.where(rim, 1.0 if border else 0.0, 1.0) * share * 0.5
    near_rim = u[(count == 1)]
    for _ in range(times):
        near, k = np.zeros_like(p), np.zeros(len(p))
        for a, b in (u.T, u.T[::-1]):
            ok = ~rim[a]
            np.add.at(near, a[ok], p[b[ok]])
            np.add.at(k, a[ok], 1)
        for a, b in (near_rim.T, near_rim.T[::-1]):
            np.add.at(near, a, p[b])
            np.add.at(k, a, 1)
        p = p + (near / np.maximum(k, 1)[:, None] - p) * np.reshape(w, (-1, 1))
    return p


def modified(p, tri, kind, **settings):
    """What one of Blender's modifiers makes of a mesh."""
    me = bpy.data.meshes.new("part")
    me.from_pydata(p.tolist(), [], tri.tolist())
    ob = bpy.data.objects.new("part", me)
    bpy.context.scene.collection.objects.link(ob)
    how = ob.modifiers.new("way", kind)
    for name, value in settings.items():
        setattr(how, name, value)
    new = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    new.calc_loop_triangles()
    q, t = np.empty(3 * len(new.vertices)), np.empty(3 * len(new.loop_triangles), "i4")
    new.vertices.foreach_get("co", q)
    new.loop_triangles.foreach_get("vertices", t)
    bpy.data.objects.remove(ob)
    bpy.data.meshes.remove(me)
    return tidy(q.reshape(-1, 3), t.reshape(-1, 3).astype(int))


def reduced(p, tri, most):
    """About `most` triangles that keep the shape."""
    return (p, tri) if len(tri) <= most else modified(p, tri, "DECIMATE", ratio=most / len(tri))


def look_up(q, m, p, tri, values):
    """Values of the fine mesh (p, tri) at the points q of a coarse one, from the nearest place that looks the same way as `m`."""
    out = np.empty((len(q), values.shape[1]))
    tree = BVHTree.FromPolygons(p.tolist(), tri.tolist())
    flat = unit(np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]]))
    for i, (a, n) in enumerate(zip(q, m)):
        hits = [h for r in (0.01, 0.025) for h in tree.find_nearest_range(Vector(a), r)] or [tree.find_nearest(Vector(a))]
        hits.sort(key=lambda h: h[3] - 0.02 * float(flat[h[2]] @ n))
        at, _, f, _ = hits[0]
        x, y, z = p[tri[f]]
        s, t, r = y - x, z - x, np.array(at) - x
        g = np.linalg.solve(np.array([[s @ s, s @ t], [s @ t, t @ t]]) + np.eye(2) * 1e-12, [s @ r, t @ r])
        w = np.clip([1 - g.sum(), *g], 0, 1)
        out[i] = w / w.sum() @ values[tri[f]]
    return out


# --- figures -----------------------------------------------------------------


class Figure:
    """A figure as it stands, `high` metres tall, feet on 0, on the smooth surface of its triangles, with the area of each."""

    def __init__(self, name: str, k: dict, high: float, bare=0.0, times=2):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        logging.disable(logging.WARNING)
        bpy.ops.import_scene.gltf(filepath=str(RAW / f"{name}.glb"))
        me = next(o for o in bpy.data.objects if o.type == "MESH").data
        p, tri = np.empty(3 * len(me.vertices)), np.empty(3 * len(me.polygons), "i4")
        me.vertices.foreach_get("co", p)
        me.loops.foreach_get("vertex_index", tri)
        uv = np.empty(2 * len(me.loops))
        me.uv_layers[0].uv.foreach_get("vector", uv)
        p, tri, uv = p.reshape(-1, 3)[:, [0, 2, 1]] * [1, 1, -1], tri.reshape(-1, 3).astype(int), uv.reshape(-1, 3, 2)
        picture = next(i for i in bpy.data.images if i.name.startswith("Color"))
        w, h = picture.size
        rgb = np.empty(w * h * 4, "f4")
        picture.pixels.foreach_get(rgb)
        mix = np.array([(1, 1, 1), (4, 1, 1), (1, 4, 1), (1, 1, 4)], float)
        at = np.einsum("ij,njk->nik", mix / mix.sum(1, keepdims=True), uv) % 1 * [w, h]
        c = np.median(rgb.reshape(h, w, 4)[at[..., 1].astype(int) % h, at[..., 0].astype(int) % w, :3], axis=1)
        self.high = high
        p = (p - [0, p[:, 1].min(), 0]) * high / np.ptp(p[:, 1])
        p, tri, c = welded(p, tri, c)
        y, light = p[tri].mean(1)[:, 1] / high, c.mean(1)
        area = np.where(light > k.get("light", 0.55), TOP, LEGS)
        area[(area == LEGS) & (y < k["shoe"])] = SHOE
        area[(area == LEGS) & (y > k["hair"])] = HAIR
        if "scarf" in k:
            area[(area != SHOE) & (y > k["scarf"])] = SCARF
        area[c[:, 0] > 2.0 * c[:, 2]] = SKIN
        low = (area == HAIR) & (y < bare)
        if low.any():  # hair that lies on the shoulders shrinks to a skin over the place it covers
            free, u = np.zeros(len(p), bool), edges(tri)[0]
            free[np.setdiff1d(tri[low], tri[~low])] = True
            for _ in range(500):
                near, many = np.zeros_like(p), np.zeros(len(p))
                for a, b in (u.T, u.T[::-1]):
                    np.add.at(near, a, p[b])
                    np.add.at(many, a, 1)
                p[free] = (near / many[:, None])[free]
            area[low] = TOP
        for _ in range(times):
            p, tri, area = rounder(p, tri, area)
        self.j = {n: np.array(v) * high for n, v in k["joints"].items()}
        # the crowd figures have the big heads of figures that are looked at from above
        size, lift = k["head"]
        neck, up = self.j["neck"], step(p[:, 1] - self.j["neck"][1] - 0.012 * high, 0.012 * high)[:, None]
        slim = up * (np.hypot(p[:, 0] - neck[0], p[:, 2]) < 0.12 * high)[:, None]
        p = p + ((p - neck) * (size - 1) + [0, lift, 0]) * slim
        self.p, self.tri, self.area = p, tri, area
        # how much a point belongs to an arm: beyond the line `side`, that is hard below the armpit; what looks inwards there is the arm, what looks outwards the body
        n = normals(p, tri)
        y, z = p[:, 1] / high, np.abs(p[:, 2]) / high
        off = z - np.interp(y, *np.array(k["side"]).T) - 0.012 * np.sign(p[:, 2]) * n[:, 2] * (y < k["pit"])
        self.arm = np.where(y < k["pit"], off > 0, step(off, 0.026)) * (y < k["joints"]["neck"][1]) * (y > 0.35)

    def piece(self, area):
        """The triangles of an area, as rows of place and share of the arm. It goes on for some centimetres under what is worn over it, for each piece is reduced by itself and one would look through between two."""
        v, own = np.c_[self.p, self.arm], self.tri[self.area == area]
        if area not in OVER:
            return tidy(v, own)
        near = KDTree(len(own := np.unique(own)))
        for i in own:
            near.insert(self.p[i], i)
        near.balance()
        far = np.array([near.find(q)[2] for q in self.p])
        v[:, :3] -= normals(self.p, self.tri) * 0.019 * smooth(far / 0.03)[:, None]
        return cut(v, self.tri[np.isin(self.area, (area, *OVER[area]))], 0.035 - far)


class Pose:
    """Where the places of a standing figure come to when it sits, by joints that turn it bit by bit.

    `k`: hip the place of the right hip joint; spine [height, degrees forward, half the length of the bend] from below; neck degrees back;
    look degrees to the right; and for the right and the left side: ankle, knee (which way it points), wrist, elbow (the same).
    """

    def __init__(self, fig: Figure, k: dict):
        self.fig, self.k, j = fig, k, fig.j
        both = lambda name: [np.array(v) for v in (k[name] if np.ndim(k[name]) == 2 else (k[name], np.multiply(k[name], [1, 1, -1])))]
        mirror = lambda v, s: v * [1, 1, s]
        length = lambda a, b: float(np.linalg.norm(j[a] - j[b]))
        self.root = np.array(k["hip"]) - j["hip"]
        self.bends = [(np.array([j["hip"][0], y * fig.high, 0]), -math.radians(a), b * fig.high) for y, a, b in k["spine"]]
        self.turns, self.places = {}, {}
        for i, s in enumerate((1, -1)):
            hip, ankle = mirror(j["hip"], s) + self.root, both("ankle")[i]
            knee = knee_of(hip, ankle, length("hip", "knee"), length("knee", "ankle"), both("knee")[i])
            thigh = swing(mirror(j["knee"] - j["hip"], s), knee - hip)
            back = lambda v, *by: self._back(v, by)
            shin = swing(mirror(j["ankle"] - j["knee"], s), back(ankle - knee, thigh))
            foot = self._flat(shin, thigh)
            at, angle = mirror(j["shoulder"], s)[None], 0.0
            for c, a, b in self.bends[::-1]:
                w = float(step(at[0, 1] - c[1], b)) if angle == 0 else 1.0
                at, angle = turned(at, c, np.array([[0, 0, a * w]])), angle + a * w
            shoulder, wrist = at[0] + self.root, both("wrist")[i]
            elbow = knee_of(shoulder, wrist, length("shoulder", "elbow"), length("elbow", "wrist"), both("elbow")[i])
            lean = np.array([0, 0, angle])
            upper = swing(mirror(j["elbow"] - j["shoulder"], s), back(elbow - shoulder, lean))
            lower = swing(mirror(j["wrist"] - j["elbow"], s), back(wrist - elbow, lean, upper))
            self.turns[s] = dict(thigh=thigh, shin=shin, foot=foot, upper=upper, lower=lower)
            self.places[s] = dict(hip=hip, knee=knee, ankle=ankle, shoulder=shoulder, elbow=elbow, wrist=wrist)

    @staticmethod
    def _back(v, by):
        for r in by:
            v = turned(v[None], np.zeros(3), -np.asarray(r)[None])[0]
        return v

    @staticmethod
    def _flat(shin, thigh):
        """What turns the foot back to the way it stood."""
        m = turned(turned(np.eye(3), np.zeros(3), shin), np.zeros(3), thigh)  # rows: where the axes come to
        r = m  # the transpose of the turn, as a matrix that works on columns
        a = math.acos(max(-1.0, min(1.0, (np.trace(r) - 1) / 2)))
        return unit(np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])) * a

    def head(self, p):
        """Places of what sits firmly on the head."""
        p = turned(p, self.fig.j["neck"], np.array([0, -math.radians(self.k.get("look", 0)), 0]))
        p = turned(p, self.fig.j["neck"], np.array([0, 0, math.radians(self.k["neck"])]))
        for c, angle, _ in self.bends[::-1]:
            p = turned(p, c, np.array([0, 0, angle]))
        return p + self.root

    def __call__(self, v, drape=1.0):
        """Places for rows of a standing place and its share of the arm; loose cloth goes only by the share `drape` with the thighs."""
        j, high, q, arm = self.fig.j, self.fig.high, v[:, :3], v[:, 3]
        y, right = q[:, 1], step(q[:, 2], 0.03 * high)[:, None]
        z = np.abs(q[:, 2])
        a = q * [1, 1, 0] + np.c_[np.zeros((len(q), 2)), z]
        mix = lambda name: right * self.turns[1][name] + (1 - right) * self.turns[-1][name]
        at = lambda name: right * j[name] + (1 - right) * j[name] * [1, 1, -1]
        along = lambda joint, u, v, b: step((a - j[joint]) @ unit(unit(j[joint] - j[u]) + unit(j[v] - j[joint])), b * high)
        leg = 1 - arm
        p = turned(q, at("ankle"), mix("foot") * (step(j["ankle"][1] + 0.012 * high - y, 0.018 * high) * leg)[:, None])
        p = turned(p, at("knee"), mix("shin") * (along("knee", "hip", "ankle", 0.045) * leg)[:, None])
        p = turned(p, at("hip"), mix("thigh") * (step(j["hip"][1] - 0.012 * high - y, 0.075 * high) * leg * drape)[:, None])
        p = turned(p, at("elbow"), mix("lower") * (along("elbow", "shoulder", "wrist", 0.034) * (arm > 0.5))[:, None])
        p = turned(p, at("shoulder"), mix("upper") * arm[:, None])
        neck = j["neck"]
        head = step(y - neck[1], 0.022 * high) * leg
        p = turned(p, neck, np.array([0, -math.radians(self.k.get("look", 0)), 0]) * head[:, None])
        p = turned(p, neck, np.array([0, 0, math.radians(self.k["neck"])]) * head[:, None])
        for c, angle, b in self.bends[::-1]:
            w = step(y - c[1], b) * leg + step(j["shoulder"][1] - c[1], b) * arm
            p = turned(p, c, np.array([0, 0, angle]) * w[:, None])
        return p + self.root


# --- cloth -------------------------------------------------------------------


def fan(p, at, inner, axis, r, deep, seed, many=6):
    """Folds that run out like a fan from the inner side of a bent joint and die before they reach its outer side: how far each point goes out."""
    inner, axis = unit(inner), unit(axis)
    v = p - (at + inner * 0.85 * r)
    a, x, y = v @ axis, v @ np.cross(axis, inner), -(v @ inner)
    far, angle = np.hypot(x, y), np.arctan2(x, y)
    rng = np.random.default_rng(seed)
    out = np.zeros(len(p))
    for i, c in enumerate(np.linspace(-1.3, 1.3, many)):
        c, slope, wide = c + rng.uniform(-0.10, 0.10), rng.uniform(-0.35, 0.35), rng.uniform(0.15, 0.22)
        out += (1 if i % 2 else -0.8) * np.exp(-(((angle - c - slope * a / r) / wide) ** 2)) * rng.uniform(0.7, 1.1)
    return deep * out * np.exp(-((far / (2.0 * r)) ** 2)) * smooth(far / (0.5 * r)) * smooth((2.0 * r - np.abs(a)) / r)


def uneven(q, deep, long, seed):
    """Soft bumps without a rule, about `long` metres from one to the next."""
    rng = np.random.default_rng(seed)
    out = np.zeros(len(q))
    for _ in range(6):
        out += np.sin(q @ unit(rng.normal(size=3)) * 2 * math.pi / (long * rng.uniform(0.75, 1.4)) + rng.uniform(0, 6.3))
    return deep * out / 2.5


def ripples(s, turn, long, seed):
    """Folds round a limb or the waist, `long` metres apart along s, that wander with the angle `turn` round it: from -1 to 1."""
    rng = np.random.default_rng(seed)
    a, b, c = rng.uniform(0, 6.3, 3)
    phase = s / long * 2 * math.pi + 1.1 * np.sin(turn + a) + 0.8 * np.sin(2 * turn + b)
    return np.sin(phase) * (0.65 + 0.35 * np.sin(1.5 * turn + c + s / long))


def along_arm(fig, v, name, end):
    """Distance along a limb from its joint `name` towards `end` and the place of its axis beside each point of `v`."""
    a, b = (fig.j[n] * np.c_[np.ones((len(v), 2)), np.sign(v[:, 2])] for n in (name, end))
    d = unit(b - a)
    s = ((v[:, :3] - a) * d).sum(1)
    return s, a + d * s[:, None]


def jacket(fig: Figure, pose: Pose, k: dict):
    """From the shirt, and all else below `neck`: wider, straight below the ribs, with a hem and cuffs of its own."""
    h, j = fig.high, fig.j
    v, tri = np.c_[fig.p, fig.arm], fig.tri
    if k["neck"]:
        v, tri = cut(*tidy(v, tri[~np.isin(fig.area, (HAIR, SHOE))]), k["neck"] * h - v[np.unique(tri[~np.isin(fig.area, (HAIR, SHOE))]), 1])
    else:
        v, tri = tidy(v, tri[np.isin(fig.area, (TOP, LEGS)) | (fig.arm[tri].min(1) > 0.5)])
    s, _ = along_arm(fig, v, "wrist", "elbow")
    v, tri = cut(v, tri, np.where(v[:, 3] > 0.5, s + k["cuff"], v[:, 1] - k["hem"] * h))
    v, tri = finer(v, tri, k["fine"])
    # the trunk hangs straight from the ribs to the hem
    body = v[:, 3] < 0.5
    c = np.array([j["hip"][0], 0, 0])
    turn, r = np.arctan2(v[:, 2], v[:, 0] - c[0]), np.hypot(v[:, 0] - c[0], v[:, 2])
    ribs = k["ribs"] * h
    ring = body & (np.abs(v[:, 1] - ribs) < 0.03 * h)
    bins = np.linspace(-math.pi, math.pi, 49)
    top = np.array([np.median(r[ring & (np.abs((turn - b + math.pi) % (2 * math.pi) - math.pi) < 0.12)]) for b in bins])
    want = np.interp(turn, bins, top) * (1 + k["wider"] * np.clip((ribs - v[:, 1]) / (0.1 * h), 0, 1.5))
    more = np.maximum(want - r, 0) * body * smooth((ribs + 0.02 * h - v[:, 1]) / (0.04 * h))
    v[:, [0, 2]] += np.c_[np.cos(turn), np.sin(turn)] * more[:, None]
    # sleeves: never narrower than cloth is
    s, axis = along_arm(fig, v, "elbow", "wrist")
    d = v[:, :3] - axis
    r = np.linalg.norm(d, axis=1)
    want = np.interp(s, [-0.05, 0.02, fig.j["elbow"][1] - fig.j["wrist"][1]], [0.0, k["sleeve"][0], k["sleeve"][1]])
    v[:, :3] += d / np.maximum(r, 1e-6)[:, None] * (np.maximum(want - r, 0) * (v[:, 3] > 0.5))[:, None]
    v[:, :3] = eased(v[:, :3], tri, 10, border=True)
    v[:, :3] += normals(v[:, :3], tri) * k["thick"]
    p = eased(pose(v, k["drape"]), tri, 4)
    n = normals(p, tri)
    rng = k["seed"]
    out = uneven(v[:, :3], 0.0022, 0.13, rng)
    # folds over the lap and in the small of the back
    low = (v[:, 1] - k["hem"] * h) / h
    waist = smooth(low / 0.03) * smooth((0.17 - low) / 0.09) * (1 - v[:, 3])
    out += k["waist"] * ripples(v[:, 1], turn, 0.058, rng + 1) * waist * (0.75 + 0.25 * np.cos(turn))
    for side in (1, -1):
        on = np.where(v[:, 2] * side > 0, 1.0, 0.0)
        a = pose.places[side]
        up, fore, down = unit(a["shoulder"] - a["elbow"]), unit(a["wrist"] - a["elbow"]), np.array([0.0, -1.0, 0.0])
        out += on * v[:, 3] * fan(p, a["elbow"], up + fore, np.cross(up, fore), 0.056, k["elbow"], rng + 3 + side)
        out += on * fan(p, a["shoulder"] + down * 0.03, down * 0.8 - up, np.cross(down, -up), 0.075, k["pit"], rng + 7 + side)
        s, axis = along_arm(fig, v, "elbow", "wrist")
        d = v[:, :3] - axis
        around = np.arctan2(d[:, 2], d[:, 0])
        reach = fig.j["elbow"][1] - fig.j["wrist"][1]
        end = smooth((s - 0.45 * reach) / (0.4 * reach)) * smooth((reach + 0.03 - s) / 0.02)
        out += on * (v[:, 3] > 0.5) * k["wrist"] * ripples(s, around, 0.036, rng + 11 + side) * end
        out += on * v[:, 3] * 0.002 * ripples(s + 0.3 * d[:, 0], around, 0.07, rng + 13 + side)
    return v, p + n * out[:, None], tri


def trousers(fig: Figure, pose: Pose, k: dict):
    v, tri = tidy(np.c_[fig.p, fig.arm], fig.tri[fig.area == LEGS])
    h = fig.high
    v, tri = cut(v, tri, np.minimum(k["top"] * h - v[:, 1], v[:, 1] - k["ankle"] * h))
    v, tri = finer(v, tri, k["fine"])
    v[:, :3] = eased(v[:, :3], tri, 6, border=True)
    shin = smooth((0.30 * h - v[:, 1]) / (0.2 * h))
    v[:, :3] += normals(v[:, :3], tri) * (k["thick"] + k["wide"] * shin)[:, None]
    p = eased(pose(v), tri, 4)
    n, rng = normals(p, tri), k["seed"]
    out = uneven(v[:, :3], 0.002, 0.14, rng)
    j = fig.j
    for side in (1, -1):
        on = np.where(v[:, 2] * side > 0, 1.0, 0.0)
        a = pose.places[side]
        thigh, shin_, trunk = unit(a["knee"] - a["hip"]), unit(a["ankle"] - a["knee"]), np.array([0.1, 1.0, 0.0])
        out += on * fan(p, a["knee"], shin_ - thigh, np.cross(thigh, shin_), 0.068, k["knee"], rng + 2 + side)
        out += on * fan(p, a["hip"] + [0, 0, 0.02 * side], unit(trunk) + thigh, np.cross(trunk, thigh), 0.095, k["lap"], rng + 5 + side)
        axis = np.interp(v[:, 1], [j["ankle"][1], j["knee"][1]], [j["ankle"][0], j["knee"][0]])
        around = np.arctan2(v[:, 2] - side * j["ankle"][2], v[:, 0] - axis)
        low = (v[:, 1] - k["ankle"] * h) / h
        out += on * k["stack"] * ripples(v[:, 1], around, 0.040, rng + 9 + side) * smooth(low / 0.012) * smooth((0.085 - low) / 0.05)
    return v, p + n * out[:, None], tri


# --- hands and helmets -------------------------------------------------------


def fist(grip, axis, r, wrist, side):
    """Hand closed round a bar of radius r: `grip` lies between its middle fingers, `axis` points from the forefinger to the little one."""
    a = unit(np.asarray(axis, float))
    f = grip - wrist
    f = unit(f - (f @ a) * a)
    u = np.cross(a, f) * side
    at = lambda deg, out, along: grip + (f * math.cos(math.radians(deg)) + u * math.sin(math.radians(deg))) * (r + out) + a * along
    solids = []
    for i, long in enumerate((0.93, 1.0, 0.97, 0.80)):
        path = [at(115 - long * d, o, (i - 1.5) * 0.0197) for d, o in ((0, 0.0165), (45, 0.0145), (90, 0.0105), (140, 0.0085), (190, 0.0080), (232, 0.0085))]
        solids.append(loft(through(path, 0.008), (0.0086, 0.0098), 8, 2, up=a))
    top = at(118, 0.0135, 0)
    solids.append(loft([wrist - (top - wrist) * 0.25, wrist, wrist * 0.5 + top * 0.5, top], [(0.018, 0.024), (0.019, 0.027), (0.0175, 0.035), (0.0125, 0.0395)], 12, 2.4, up=a))
    solids.append(loft([wrist, at(182, 0.012, 0.004)], [(0.013, 0.022), (0.013, 0.033)], 10, 2.4, up=a))
    thumb = [wrist * 0.55 + grip * 0.45 - a * 0.020, at(205, 0.014, -0.038), at(255, 0.011, -0.046), at(312, 0.0095, -0.036)]
    solids.append(loft(through(thumb, 0.008), (0.0112, 0.0112), 8, 2, up=u))
    pos, tri, n = [], [], 0
    for p, t in solids:
        pos.append(p)
        tri.append(t + n)
        n += len(p)
    p, tri = modified(np.vstack(pos), np.vstack(tri), "REMESH", mode="VOXEL", voxel_size=0.003)
    return eased(p, tri, 5), tri


class Shell:
    """The right half of a helmet over its side view: round the ear, `rim` is its outline in the middle of the head, `half` half its width."""

    POWER = 2.3

    def __init__(self, rim, half):
        c = through(np.vstack([rim, rim[:1]]), 0.004)
        a = np.unwrap(np.arctan2(c[:, 1], c[:, 0]))
        order = np.argsort(a)
        a, r = a[order], np.linalg.norm(c, axis=1)[order]
        self.a, self.r, self.half = np.r_[a - 2 * math.pi, a, a + 2 * math.pi], np.r_[r, r, r], half

    def reach(self, q):
        return np.interp(np.arctan2(q[:, 1], q[:, 0]), self.a, self.r)

    def at(self, q):
        """Place of a chart point: its angle is the one of the side view, its distance from the ear runs from 0 to `reach` at the middle of the head."""
        far, long = np.linalg.norm(q, axis=1), self.reach(q)
        t = far / long * math.pi / 2
        f = (np.abs(np.sin(t)) ** self.POWER + np.abs(np.cos(t)) ** self.POWER) ** (-1 / self.POWER)
        return np.c_[q * (long * f * np.sin(t) / np.maximum(far, 1e-9))[:, None], self.half * f * np.cos(t)]

    def view(self, q):
        """Chart point of a place in the side view."""
        q = np.asarray(q, float)
        v = np.clip(np.linalg.norm(q, axis=1) / self.reach(q), 1e-6, 1) ** self.POWER
        t = np.arctan2(v ** (1 / self.POWER), (1 - v) ** (1 / self.POWER))
        return q * (t * 2 / math.pi * self.reach(q) / np.maximum(np.linalg.norm(q, axis=1), 1e-9))[:, None]


def helmet(place, k, level, mesh):
    """Shell with its edges, and the visor over it. `place` takes the places round the ears of the standing figure to where the head is."""
    shell = Shell(np.array(k["rim"]), k["half"])
    patch = Patch(shell.at, np.array([[0.02, 0.02]]), np.array([0, 0, 1.0]))
    fine, out = level.rank == 0, Mesh()

    def view(points, closed=False):
        """A line of the side view on the chart; what reaches the middle of the head goes on beyond it."""
        q = shell.view(dense(points, 0.006, True) if closed else through(points, 0.006))
        q = q * np.where(np.linalg.norm(q, axis=1) > 0.999 * shell.reach(q), 1.15, 1.0)[:, None]
        return q if closed else np.vstack([q[:1] * 1.3, q, q[-1:] * 1.3])

    def front(a, b):
        """The middle of the head between two angles."""
        a = np.linspace(a, b, 160)
        q = np.c_[np.cos(a), np.sin(a)]
        return q * shell.reach(q)[:, None]

    turn = lambda p: math.atan2(p[1], p[0])
    edge = through(k["edge"], 0.006)
    crown = front(turn(edge[0]), turn(edge[-1]) % (2 * math.pi))
    rings = ((0.42, 10), (0.68, 18), (0.88, 28)) if fine else ((0.40, 5), (0.72, 10), (0.93, 14))
    points = [(0.0, 0.0)] + [(r * math.cos(t), r * math.sin(t)) for r, n in rings for t in np.linspace(0, 2 * math.pi, n, endpoint=False)]
    points = np.array(points) * shell.reach(np.array(points) + 1e-9)[:, None] if level.rank < 2 else ()
    middle = np.array([-0.01, 0.0, 1e-6])
    for side in (1, -1):
        s = Sheet(shell.at, patch.normal, crown[:1], level, SHELL, WHITE)
        s.areas = [Area(s.loop(np.vstack([crown, shell.view(edge)[::-1][1:-1]])), SHELL, WHITE)]
        if fine:
            way = unit(np.gradient(edge, axis=0))
            for tone, q in k.get("stripes", []):
                s.area(s.loop(view(q, True), 2), SHELL, (tone,) * 3, grid=False)
            for q in k["vents"]:
                s.area(s.loop(view(q, True), 3), MATT, BLACK, depth=0.004, grid=False)
            s.area(s.loop(np.vstack([view(edge), view(edge + np.c_[way[:, 1], -way[:, 0]] * k["band"])[::-1]]), 2), MATT, RUBBER, grid=False)
        if k.get("port"):
            if fine:
                s.area(s.loop(view(k["port_edge"]), 4), MATT, RUBBER, grid=False)
            s.area(s.loop(view(k["port"]), 4), MATT, BLACK, hole="port")
        s.draw(out, points, side)
        # from the edges the padding runs to the middle of the head: nobody looks through the helmet
        rims = [(p, q, np.array([0.0, -0.10, 1e-6]) if k.get("port") else np.array([0.10, -0.10, 1e-6])) for (_, p), (_, q) in zip(s.foot[::2], s.foot[1::2])]
        for p, q, c in rims + [(p, q, np.array([0.12, 0.0, 1e-6])) for p, q in s.rims.get("port", [])]:
            if abs(p[2]) + abs(q[2]) > 1e-4:
                t = np.array([p, q, middle])
                out.solid(t, facing(t, np.array([(0, 1, 2)]), None, c=c), BLACK, MATT, side=side)
        v = Sheet(shell.at, patch.normal, crown[:1], level, GLASS, k["tint"])
        v.areas = [Area(v.loop(np.vstack([front(turn(k["visor"][-1]), turn(k["visor"][0])), shell.view(through(k["visor"], 0.006))[1:-1]])), GLASS, k["tint"], -k["off"])]
        v.draw(out, points, side)
        if fine:
            for (a, p), (b, q) in zip(v.foot[::2], v.foot[1::2]):
                if abs(p[2]) + abs(q[2]) > 1e-4:
                    n = patch.normal(None, np.array([a, b])) * k["off"]
                    t = np.array([p, p - n[0], q - n[1], q])
                    out.solid(t, facing(t, np.array([(0, 1, 2), (0, 2, 3)]), np.cross(q - p, n[0])), RUBBER, MATT, side=side)
            x, y, r = k["pivot"]
            q = shell.view([(x, y)])
            at, n = shell.at(q)[0], patch.normal(None, q)[0]
            pos, tri = loft([at, at + n * (k["off"] + 0.004), at + n * (k["off"] + 0.006)], [(r, r), (r, r), (r * 0.7, r * 0.7)], 10, 2, caps=(False, True))
            out.solid(pos, tri, PLASTIC, MATT, side=side, crease=40)
    rows, tri, _ = out.done()
    p = place(rows[:, :3])
    mesh.add(p, unit(place(rows[:, :3] + rows[:, 3:6]) - p), tri, rows[:, 6:9], rows[:, 10])


# --- everybody ---------------------------------------------------------------


def folds(p, tri):
    """How bright cloth and skin are: what lies deeper than its neighbourhood gets darker."""
    n = normals(p, tri)
    return n, (1 - 0.5 * np.clip(((eased(p, tri, 14) - p) * n).sum(1) / 0.006, 0, 1))[:, None]


def border(p, tri):
    """The edges that belong to one triangle only, and for each point on them the way back into the piece."""
    _, index, count = edges(tri)
    own = np.repeat(np.arange(len(tri))[None], 3, 0).ravel()
    i = np.flatnonzero(count[index.ravel()] == 1)
    a, b = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])[i].T
    into = np.zeros_like(p)
    for e in (a, b):
        np.add.at(into, e, p[tri[own[i]]].mean(1) - (p[a] + p[b]) / 2)
    return a, b, unit(into)


def lined(p, tri, deep=0.03):
    """The dark inside of a garment: from each open border to a place in its middle, so that nobody looks through a sleeve."""
    a, b, into = border(p, tri)
    ring = np.arange(len(p))
    while (ring[a] != ring[b]).any():  # the points of one border get the same number
        low = np.minimum(ring[a], ring[b])
        np.minimum.at(ring, a, low)
        np.minimum.at(ring, b, low)
    ends = {r: p[on].mean(0) + unit(into[on].mean(0)) * deep for r in np.unique(ring[a]) for on in [a[ring[a] == r]]}
    return np.vstack([p[a], [ends[r] for r in ring[a]], p[b]]), np.arange(3 * len(a)).reshape(3, -1).T


def zipper(fig, v, p, tri):
    """A narrow band along the middle of the chest."""
    u = edges(tri)[0]
    a, b = u[(v[u[:, 0], 2] > 0) != (v[u[:, 1], 2] > 0)].T
    f = (v[a, 2] / (v[a, 2] - v[b, 2]))[:, None]
    rest = v[a] * (1 - f) + v[b] * f
    on = np.flatnonzero(rest[:, 0] > fig.j["hip"][0])
    line = (p[a] * (1 - f) + p[b] * f)[on[np.argsort(rest[on, 1])]]
    line = line[thin(line, 0.004, 0.08)]
    n = unit(np.cross(np.gradient(line, axis=0), [0, 0, 1.0]))
    n *= np.sign(n[:, :1])
    pos, tri = strip([line + n * out + [0, 0, z] for out, z in ((0.0, 0.007), (0.004, 0.006), (0.004, -0.006), (0.0, -0.007))], closed=False)
    return pos, facing(pos, tri, np.array([1.0, 0.2, 0]))


def features(fig: Figure, pose: Pose, bands):
    """Eyes, brows or lips: bands that lie on the skin. From some metres a face without them is that of a dummy."""
    tree, parts = BVHTree.FromPolygons(fig.p.tolist(), fig.tri.tolist()), []
    for y, a, b, high in np.array(bands) * fig.high:
        for side in (1, -1) if a else (1,):
            rows = [[np.array(tree.ray_cast(Vector((0.5, y + d, z * side)), Vector((-1, 0, 0)))[0]) + [0.003, 0, 0] for z in np.linspace(a or -b, b, 3)] for d in (high / 2, -high / 2)]
            parts.append(strip(rows, closed=False))
    p = np.vstack([q for q, _ in parts])
    tri = np.vstack([t + n * len(parts[0][0]) for n, (_, t) in enumerate(parts)])
    p = pose(np.c_[p, np.zeros(len(p))])
    return p, facing(p, tri, np.array([1.0, 0, 0]))


class Cast:
    """Everybody on and in the vehicles. The clothes of one are made once, as fine as folds need, and reduced for each level."""

    def __init__(self, params: dict):
        self.k, self.people = params["figures"], params["people"]
        self.figures, self.made, self.less, self.busts = {}, {}, {}, {}

    def figure(self, *what) -> Figure:
        """`what`: name, height in metres and, for somebody who wears something over it, up to where hair on the shoulders goes."""
        if what not in self.figures:
            self.figures[what] = Figure(what[0], self.k[what[0]], *what[1:])
        return self.figures[what]

    def dress(self, key: str, k: dict):
        """The parts of a person in full fineness (places, normals, how bright, triangles), and where the places round the head come to."""
        if key in self.made:
            return self.made[key]
        fig = self.figure(k["figure"], k["high"], *k.get("bare", ()))
        head, foot = (self.figure(*k[n]) if n in k else fig for n in ("head", "foot"))
        pose, above, out = Pose(fig, k["pose"]), Pose(head, k["pose"]), {}
        if "jacket" in k:
            v, p, tri = jacket(fig, pose, k["jacket"])
            out |= {"jacket": (p, tri), "zip": zipper(fig, v, p, tri), "trousers": trousers(fig, pose, k["trousers"])[1:]}
        for name in ("skin", "hair", "scarf", "top", "legs"):
            if name not in k["triangles"]:
                continue
            of = fig if name in ("top", "legs") else head
            v, tri = of.piece(AREAS[name])
            if name == "skin":  # hands that hold something are made anew, sleeves hide the arms
                wrist, _ = along_arm(of, v, "wrist", "elbow")
                v, tri = cut(v, tri, np.where(v[:, 3] > 0.5, -1.0 if "jacket" in k else wrist if "hold" in k else 1.0, v[:, 1] - (0.7 if "jacket" in k else 0.3) * of.high))
            if name == "scarf" and "tucked" in k:
                neck, (low, *_) = of.j["neck"] * [1, 0, 1], np.array(k["tucked"])
                v, tri = cut(v, tri, v[:, 1] - low[0] * of.high)
                most = np.interp(v[:, 1] / of.high, *np.array(k["tucked"]).T)
                v[:, :3] = neck + (v[:, :3] - neck) * np.where([[1, 0, 1]], np.minimum(1, most / np.hypot(v[:, 0] - neck[0], v[:, 2]))[:, None], 1)
            if len(tri):
                p = (above if of is head else pose)(v)
                out[name] = (eased(p, tri, 3, border=True) if name in ("top", "legs") else p), tri
        out = {n: (p, *folds(p, tri), tri) for n, (p, tri) in out.items()}
        if "bust" in k:
            self.busts[key] = self.bust(head, above, k["bust"])
        if "shoes" in k["triangles"]:
            v, tri = foot.piece(SHOE)
            p = Pose(foot, k["pose"])(v)
            n, bright = folds(p, tri)
            out["shoes"] = p, n, np.where(v[:, 1:2] < 0.013 * foot.high, k["sole"], bright), tri
        for name in ("marks", "lips"):
            if name in k["triangles"]:
                p, tri = features(head, above, self.k[k.get("head", [k["figure"]])[0]]["face"][name])
                out[name] = p, normals(p, tri), np.ones((len(p), 1)), tri
        for side in (1, -1) if "hold" in k else ():
            grip, axis, r = k["hold"]
            m = np.array([1, 1, side])
            p, tri = fist(grip * m, axis * m, r, pose.places[side]["wrist"], side)
            out[f"hand {side}"] = p, *folds(p, tri), tri
        self.made[key] = out, above.head
        return self.made[key]

    def add(self, mesh: Mesh, key: str, k: dict, level: Level, at=(0.0, 0.0, 0.0), turn=0.0, wear=None, part=BODY) -> None:
        """The person `key` at `at`, turned to the left by `turn` degrees; `wear` gives some of the clothes other colours."""
        parts, on_head = self.dress(key, k)
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        m = np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])
        inside = "helmet" not in k
        for name, (p, n, bright, tri) in parts.items():
            most = k["triangles"][name.split()[0]][level.rank]
            if not most:
                continue
            if (key, name, most) not in self.less:
                q, t = reduced(p, tri, most)
                value = look_up(q, normals(q, t), p, tri, np.c_[n, bright])
                self.less[key, name, most] = q, unit(value[:, :3]), value[:, 3:], t
            q, normal, bright, t = self.less[key, name, most]
            finish = INSIDE if inside else {"jacket": JACKET, "zip": JACKET, "trousers": TROUSERS}.get(name, MATT)
            rgb = np.array({**k["wear"], **(wear or {})}[name.split()[0]])
            corners, flat = normal[t], normals(q[t].reshape(-1, 3), np.arange(t.size).reshape(-1, 3)).reshape(-1, 3, 3)
            off = np.maximum(0.05 - (corners * flat).sum(2, keepdims=True), 0)  # of few triangles one can look another way than the cloth it stands for
            mesh.add(q[t].reshape(-1, 3) @ m + at, unit(corners + off * flat).reshape(-1, 3) @ m, np.arange(t.size).reshape(-1, 3), (bright * rgb)[t].reshape(-1, 3), finish, part)
            if name in ("jacket", "trousers") and level.rank < 2:
                mesh.solid(*lined(q, t), (0.1, 0.1, 0.1), finish, crease=20)
        for rgb, p, tri in self.busts.get(key, ()) if level.rank == 1 else ():
            mesh.solid(p @ m + at, tri, {**k["wear"], **(wear or {})}[rgb], finish, part, crease=100)
        if not inside:
            helmet(lambda p: on_head(p + np.array(k["ears"])), k["helmet"], replace(level, **k["helmet"]["level"][level.rank]), mesh)

    @staticmethod
    def bust(fig: Figure, pose: Pose, heights):
        """Head and neck for the middle level, where reduced ones look folded from paper: rings through the outermost places in eight directions, each face with the area it lies on."""
        tree, mid, names = BVHTree.FromPolygons(fig.p.tolist(), fig.tri.tolist()), fig.j["neck"][0] + 0.03 * fig.high, list(AREAS)

        def outermost(i, y):
            d = Vector((math.cos(i * math.pi / 4), 0, math.sin(i * math.pi / 4)))
            at, _, face, _ = tree.ray_cast(Vector((mid, y * fig.high, 0)) + d * 0.5, -d)
            return at, names[fig.area[face]]

        top = (mid, fig.p[:, 1].max(), 0)
        p, tri = strip([*([outermost(i, y)[0] for i in range(8)] for y in heights), [top] * 8])
        on = np.array([outermost(i + 0.5, (a + b) / 2)[1] for a, b in zip(heights, [*heights[1:], heights[-1]]) for i in range(8) for _ in "ab"])
        return [(name, pose(np.c_[p, np.zeros(len(p))]), outward(p, tri)[on == name]) for name in sorted(set(on))]

    def sketch(self, mesh: Mesh, k: dict, at, turn, wear) -> None:
        """Somebody in the bus at the middle level: a trunk and a head of about thirty triangles."""
        rgb, long, hip = {**k["wear"], **wear}, k["high"] / 1.68, k["pose"]["hip"][1]
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        cloth = rgb.get("top", rgb["legs"])
        for rows, turned_, low, high in (
            ([(-0.4 if hip else 0.0, 0.0, 0.19, 0.11), (0.45, 0.0, 0.215, 0.105), (0.56, 0.01, 0.052, 0.055)], math.pi / 4, cloth, cloth),
            ([(0.53, 0.02, 0.050, 0.060), (0.67, 0.02, 0.080, 0.102), (0.79, 0.0, 0.052, 0.064)], 0.0, rgb.get("scarf", rgb["skin"]), rgb.get("scarf", rgb.get("hair")))):
            pos, tri = loft([(x, hip + y * long, 0) for y, x, _, _ in rows], [r[2:] for r in rows], 4, 2.6, up=(1.0, 0, 0), caps=(False, not turned_), turn=turned_)
            for on, colour in ((tri.max(1) < 8, low), (tri.max(1) >= 8, high)):
                mesh.solid(pos @ np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]]) + at, tri[on], colour, INSIDE, crease=100)

    def driver(self, mesh: Mesh, key: str, who: str, wear: dict, seat, wheel, level: Level) -> None:
        """Somebody on the seat [x, y, z, half the width, lean] with both hands on the wheel [x, y, radius, tilt]."""
        k, (x, y, z, _, lean), (wx, wy, r, tilt) = self.people[who], seat, wheel
        j, lean = self.figure(k["figure"], k["high"]).j, math.degrees(lean)
        up, on = np.array([math.sin(tilt), math.cos(tilt), 0]), np.array([math.cos(tilt), -math.sin(tilt), 0])
        a = math.radians(72)  # from the top of the wheel
        grip = np.array([wx, wy, 0]) + r * (math.cos(a) * up + [0, 0, math.sin(a)])
        hip = [x + 0.07, y + 0.055, j["hip"][2]]
        pose = {
            "hip": hip, "spine": [[0.555, -lean, 0.05], [0.66, 7, 0.07], [0.76, 6, 0.05]], "neck": 13 - lean, "look": 0,
            "ankle": [hip[0] + 0.69, hip[1] - 0.27, 0.12], "knee": [0.5, 1.0, 0.15],
            "wrist": (grip - on * 0.078 + up * -0.006 + [0, 0, 0.012]).tolist(), "elbow": [-0.35, -0.9, 0.45],
        }
        hold = grip, up * -math.sin(a) + [0, 0, math.cos(a)], 0.014
        self.add(mesh, key, {**k, "pose": pose, "hold": hold}, level, (0, 0, z), wear=wear, part=DRIVER)
