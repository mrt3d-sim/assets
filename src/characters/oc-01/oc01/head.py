"""His head. Face, ears, scars, lids and neck are his own net of step 27 with his own shapes; only the hair gets lighter.

The hair has one picture without seams: every spot of it as seen from the middle of the head, a direction becomes a place in a disc. In free corners of that
square lie the two eyeballs and the upper teeth (teeth.py).
"""

from __future__ import annotations

from functools import cache
from typing import NamedTuple

import numpy as np
import trimesh
from scipy.ndimage import gaussian_filter, maximum_filter
from scipy.sparse import diags

from . import teeth
from .glb import Shape
from .measure import nearest_on
from .nets import Net, joined, neighbours, normals, unit, weld
from .parts import tucked
from .paths import WORK, load, save
from .simplify import lighter
from .source import GROWN, HEAD, step27, to_work

FOLDER = WORK / "head"
SHAPES = {"blink": {"Blink_Both": 1.0}, "smile": {"Smile_Warm": 1.0, "Brow_Relax": 1.0, "Cool_Toothy_Smirk": 0.5, "Half_Lidded_Gaze": 0.55}}
"""The smile is the one of his own profile picture."""
EYE, BALL = np.array([0.0350, 1.7123, 0.0515]), 0.01205  # middle of the left eyeball, and its radius
MIDDLE = np.array([0, 1.735, -0.012])
WIDEST = 114.0  # degrees from the axis of the disc to its rim
HAIR, FRINGE = 8600, 1.9  # triangles; so much finer at first, for the fringe over his forehead


class Axis(NamedTuple):
    up: np.ndarray
    front: np.ndarray

    @classmethod
    def leaning(cls, back: float) -> Axis:
        a = np.radians(back)
        return cls(np.array([0, np.cos(a), -np.sin(a)]), np.array([0, np.sin(a), np.cos(a)]))

    def seen(self, p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Degrees from the axis, and radians round it from the front, seen from the middle of the head."""
        d = unit(p - MIDDLE)
        return np.degrees(np.arccos(np.clip(d @ self.up, -1, 1))), np.arctan2(d[:, 0], d @ self.front)


DISC = Axis.leaning(36)  # so far back that fringe and nape are about equally far from it
HAIRLINE = Axis.leaning(25)
HAIR_ENDS = np.array([92, 91.5, 92, 99, 102, 107, 91.5, 91, 99, 109, 114, 114])
"""Degrees from that axis, for every 15 degrees round it from the front: measured in the colours of his picture."""


def beyond_hair(p: np.ndarray) -> np.ndarray:
    """Degrees past the hairline: over 0 lies skin."""
    down, round_ = HAIRLINE.seen(p)
    return down - np.interp(np.abs(np.degrees(round_)), np.arange(12) * 15 + 7.5, HAIR_ENDS)


def in_disc(p: np.ndarray) -> np.ndarray:
    down, round_ = DISC.seen(p)
    r = down / WIDEST * 0.5
    return np.column_stack([0.5 + r * np.sin(round_), 0.5 + r * np.cos(round_)])


def out_of_disc(uv: np.ndarray) -> np.ndarray:
    """The direction that a place in the disc stands for."""
    x, y = (uv - 0.5).T
    down, round_ = np.radians(np.hypot(x, y) / 0.5 * WIDEST)[:, None], np.arctan2(x, y)[:, None]
    return np.cos(down) * DISC.up + np.sin(down) * (np.sin(round_) * [1.0, 0, 0] + np.cos(round_) * DISC.front)


def all_round(count: int, least: float = -1.0) -> np.ndarray:
    """Directions spread evenly over the sphere, without those that point down more than `least`."""
    i = np.arange(count) + 0.5
    up, a = 1 - 2 * i / count, np.pi * (1 + 5**0.5) * i
    level = np.sqrt(1 - up * up)
    d = np.column_stack([level * np.cos(a), up, level * np.sin(a)])
    return d[d[:, 1] > least]


def _free(net: trimesh.Trimesh, p: np.ndarray, way: np.ndarray) -> np.ndarray:
    """Points from which nothing stands in a direction."""
    return ~net.ray.intersects_any(p + way * 2e-5, np.tile(way, (len(p), 1)))


def seen_from_outside(p: np.ndarray, tri: np.ndarray, before: Net) -> np.ndarray:
    """The share of the space outside every triangle looks at; `before` stands in the way too."""
    net = trimesh.Trimesh(np.concatenate([p, before.p]), np.concatenate([tri, before.tri + len(p)]), process=False)
    corners = p[tri]
    middle = corners.mean(1)
    points = np.concatenate([middle, *(corners[:, i] * 0.75 + middle * 0.25 for i in range(3))])
    ways = all_round(240, -0.75)
    return sum(_free(net, points, way).reshape(4, -1).mean(0) for way in ways) / len(ways)


def own_net() -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    """Head and neck of step 27, with the ways of his shapes."""
    d = step27("head")
    p, middle = to_work(d["P0"]), to_work(d["P0"])[d["F"]].mean(1)
    neck = (middle[:, 1] > 1.42) & (np.hypot(middle[:, 0], middle[:, 2] + 0.035) < 0.100)
    w = weld(p, d["F"][(d["tm"] == HEAD) | neck])
    used, tri = np.unique(w.tri, return_inverse=True)
    ways = {name: sum(share * d[f"key_{key}"] for key, share in mix.items())[w.first] * GROWN for name, mix in SHAPES.items()}
    return w.p[used], tri.reshape(-1, 3), {name: way[used] for name, way in ways.items()}


def eyeballs(p: np.ndarray, tri: np.ndarray) -> Net:
    """Two light caps, only as much of the eyeballs as the lids ever show."""
    q = trimesh.creation.icosphere(5, BALL).vertices
    q = q[q[:, 2] > 0]
    head, seen = trimesh.Trimesh(p, tri, process=False), np.zeros(len(q), bool)
    for way in all_round(200):
        if way[2] > 0.15:
            seen |= _free(head, q + EYE, way) & (q @ way > 0)
    a = np.column_stack([np.arcsin(q[:, 0] / BALL), np.arctan2(q[:, 1], q[:, 2])])[seen]
    most = np.radians([68, 48])
    low, high = np.maximum(a.min(0) - 0.05, -most), np.minimum(a.max(0) + 0.05, most)
    columns, rows = 13, 9
    x, y = (v.ravel() for v in np.meshgrid(np.linspace(low[0], high[0], columns + 1), np.linspace(low[1], high[1], rows + 1)))
    n = np.column_stack([np.sin(x), np.cos(x) * np.sin(y), np.cos(x) * np.cos(y)])
    first = (np.arange(rows)[:, None] * (columns + 1) + np.arange(columns)).ravel()
    square = first[:, None] + [0, 1, columns + 2, columns + 1]
    caps = np.concatenate([square[:, [0, 1, 2]], square[:, [0, 2, 3]]])
    near = np.array([np.abs(a - point).max(1).min() for point in np.column_stack([x, y])]) < np.radians(9)
    caps = caps[near[caps].any(1)]
    reach = np.column_stack([x, -y]) / np.abs([low, high]).max() * 0.066
    left = Net(n * BALL + EYE, n, reach + 0.071, caps)
    right = left.mirrored()
    return joined(left, Net(right.p, right.n, reach + (0.929, 0.071), right.tri)).keep(np.arange(2 * len(caps)))


def smooth_skin(p: np.ndarray, tri: np.ndarray) -> Net:
    """A smooth skin over the tips of his hair: it carries the picture and lends its directions to the tufts."""
    rings, spokes = 84, 168
    down, round_ = np.linspace(0, WIDEST, rings + 1)[1:, None] / WIDEST * 0.5, np.arange(spokes) / spokes * 2 * np.pi
    uv = np.concatenate([[[0.5, 0.5]], np.column_stack([0.5 + (down * np.sin(round_)).ravel(), 0.5 + (down * np.cos(round_)).ravel()])])
    way = out_of_disc(uv)
    place, ray, _ = trimesh.Trimesh(p, tri, process=False).ray.intersects_location(MIDDLE + way * 0.4, -way, multiple_hits=False)
    far = np.full(len(way), np.nan)
    far[ray] = ((place - MIDDLE) * way[ray]).sum(1)
    far = np.where(np.isfinite(far), far, np.nanmedian(far))
    grid = np.vstack([np.full(spokes, far[0]), far[1:].reshape(rings, spokes)])
    over_the_top = np.roll(grid[1:5][::-1], spokes // 2, 1)
    grid = np.concatenate([over_the_top, grid])
    grid = gaussian_filter(maximum_filter(grid, size=(3, 3), mode=("nearest", "wrap")), (1.6, 2.2), mode=("nearest", "wrap"))[4:]
    far = np.concatenate([[grid[0].mean()], grid[1:].ravel()])

    def at(ring: int, spoke: int) -> int:
        return 1 + ring * spokes + spoke % spokes

    faces = [(0, at(0, k), at(0, k + 1)) for k in range(spokes)]
    for j in range(rings - 1):
        for k in range(spokes):
            faces += [(at(j, k), at(j + 1, k), at(j + 1, k + 1)), (at(j, k), at(j + 1, k + 1), at(j, k + 1))]
    faces, q = np.array(faces), MIDDLE + way * far[:, None]
    n = normals(q, faces)
    if (n * way).sum() < 0:
        faces, n = faces[:, ::-1], -n
    return Net(q, n, uv, faces)


def _ironed(p: np.ndarray, tri: np.ndarray, rounds: int = 4) -> np.ndarray:
    """The same net with small bumps flattened: only for cutting its picture."""
    beside = neighbours(tri, len(p))
    even = diags(1 / np.maximum(np.asarray(beside.sum(1)).ravel(), 1)) @ beside
    for i in range(rounds):
        if i % 2 == 0:
            p = p + 0.6 * (even @ p - p)
    return p


def cut_and_laid(p: np.ndarray, tri: np.ndarray, size: int = 2048, gap: int = 6) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A new picture for a net: the old corner of every corner, triangles, places from 0 to 1."""
    import xatlas

    atlas, chart, pack = xatlas.Atlas(), xatlas.ChartOptions(), xatlas.PackOptions()
    p = p.astype(np.float32)
    atlas.add_mesh(p, tri.astype(np.uint32), normals(p, tri).astype(np.float32))
    chart.max_iterations, chart.normal_deviation_weight, chart.max_cost = 2, 1.2, 3.5
    chart.straightness_weight, chart.normal_seam_weight, chart.roundness_weight = 4, 1, 0.02
    pack.resolution, pack.padding, pack.bilinear, pack.create_image = size, gap, True, False
    atlas.generate(chart, pack)
    corner, faces, uv = atlas[0]
    return corner.astype(int), faces.astype(np.int64), uv.astype(float)


def _larger_face(p: np.ndarray, middle=(0, 1.690, 0.075), reach: float = 0.075, by: float = 0.7) -> np.ndarray:
    """Eyes, nose and mouth get more room in the picture."""
    d = p - middle
    return middle + d * (1 + by * np.exp(-((np.linalg.norm(d, axis=1) / reach) ** 2)))[:, None]


def build() -> None:
    """The light head: `face` and `hair`, and for the pictures of the hair the smooth skin over it and the eyeballs alone."""
    p, tri, ways = own_net()
    past = beyond_hair(p)
    down, round_ = HAIRLINE.seen(p)
    skin = past >= -1.5
    whole = skin[tri].all(1).sum()
    q, left = lighter(p, tri, skin, whole + HAIR * FRINGE)
    fringe = (np.abs(np.degrees(round_)) < 75) & (down > 34)
    q, left = lighter(q, left, skin | fringe, whole + HAIR)
    balls = eyeballs(p, tri)
    left = left[seen_from_outside(q, left, balls) > 0.004]
    n = normals(q, left)
    is_face = beyond_hair(q[left].mean(1)) > 0
    # the face: pieces of a picture of its own
    used, faces = np.unique(left[is_face], return_inverse=True)
    faces = faces.reshape(-1, 3)
    corner, faces, uv = cut_and_laid(_larger_face(_ironed(q[used], faces)) * 25, faces)
    corner = used[corner]
    save(FOLDER / "face.npz", p=q[corner], n=n[corner], uv=uv, tri=faces, **{k: way[corner] for k, way in ways.items()})
    # the hair: place in the disc, and the direction of the smooth skin over it
    over = smooth_skin(p, tri)
    used, faces = np.unique(left[~is_face], return_inverse=True)
    uv = in_disc(q[used])
    spot = nearest_on(np.column_stack([over.uv * 100, np.zeros(len(over.uv))]), over.tri, np.column_stack([uv * 100, np.zeros(len(uv))]))
    lent = unit((over.n[over.tri[spot.triangle]] * spot.shares[:, :, None]).sum(1))
    hair = joined(Net(q[used], lent, uv, faces.reshape(-1, 3)), balls)
    still = np.zeros_like(balls.p)
    save(FOLDER / "hair.npz", p=hair.p, n=hair.n, uv=hair.uv, tri=hair.tri, eyeballs=np.array(len(used)), **{k: np.concatenate([way[used], still]) for k, way in ways.items()})
    save(FOLDER / "skin-of-hair.npz", p=over.p, n=over.n, uv=over.uv, tri=over.tri)
    save(FOLDER / "eyeballs.npz", p=balls.p, n=balls.n, uv=balls.uv, tri=balls.tri)


@cache
def nets() -> dict[str, tuple[Net, dict[str, Shape]]]:
    """Face (with the neck, tucked under the collars) and hair (with eyeballs and teeth), each with his shapes."""
    out = {}
    for name, file in (("head", "face"), ("hair", "hair")):
        d = load(FOLDER / f"{file}.npz")
        net, places = Net(d["p"], d["n"], d["uv"], d["tri"]), weld(d["p"], d["tri"])

        def ways_out(p: np.ndarray) -> np.ndarray:
            return normals(p[places.first], places.source[net.tri])[places.source]

        shapes = {}
        for key in SHAPES:
            way = d[key]
            shapes[key] = way, ways_out(net.p + way) - ways_out(net.p) if name == "head" else np.zeros_like(way)
        net = Net(tucked(net.p), net.n, net.uv, net.tri)
        if name == "hair":
            row = teeth.row()
            still = np.zeros_like(row.p)
            net, shapes = joined(net, row), {k: (np.concatenate([way, still]), np.concatenate([turn, still])) for k, (way, turn) in shapes.items()}
        out[name] = net, shapes
    return out
