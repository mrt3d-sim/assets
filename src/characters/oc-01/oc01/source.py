"""His own shapes: where a spot of a model lies in his step 27, found by the point of the picture (UV) that both nets share.

All the work happens in one frame: glTF axes in metres, the sole of his bare foot at y = 0.04, his body as the skeleton was measured. His file is a
little smaller and stands 0.04 m lower, so the soles of his shoes are at FLOOR. The finished files stand on y = 0 and are HEIGHT tall (`to_file`).
"""

from __future__ import annotations

import json
from functools import cache

import numpy as np
import trimesh
from scipy.spatial import cKDTree

from .glb import read_net
from .nets import Net, normals, weld
from .paths import WORK

BODY_SIZE = 1.79 / 0.983  # metres for one unit of the model of his body
GROWN = BODY_SIZE / 1.80991
LIFTED = 0.04
FLOOR = LIFTED - 0.002 * GROWN
HEIGHT = 1.85
SCALE = HEIGHT / (1.80584 * GROWN + LIFTED - FLOOR)

OBJECT = {
    "tshirt": "Outfit_Tshirt", "hoodie": "Outfit_Hoodie", "jacket": "Outfit_Jacket", "trousers": "Outfit_Pants", "shoes": "Shoe_Right",
    "necklace": "Acc_Necklace", "watch": "Acc_Watch", "head": "Body", "body": "Body", "teeth": "Teeth_Upper", "gums": "Gums",
}  # fmt: skip
SKIN, HEAD = 0, 1  # the two materials of the object `Body`
GARMENTS = ("tshirt", "hoodie", "jacket", "trousers")
EVEN = {"watch": 0.004, "necklace": 0.006, "shoes": 0.006, "head": 0.006}
"""Metres over which his changes by hand are evened; cloth 0.009."""


def to_work(p: np.ndarray) -> np.ndarray:
    return p * GROWN + (0, LIFTED, 0)


def to_file(p: np.ndarray) -> np.ndarray:
    return (p - (0, FLOOR, 0)) * SCALE


@cache
def step27(name: str) -> dict[str, np.ndarray]:
    """An object of step 27 as numbers (blender/export_parts.py)."""
    with np.load(WORK / "step27" / f"{OBJECT[name]}.npz", allow_pickle=True) as file:
        return dict(file)


def posed27(name: str, pose: str) -> np.ndarray:
    """The corners of an object in one of the poses of step 27 (blender/export_pose.py)."""
    with np.load(WORK / "step27" / "poses" / f"{pose}.npz") as file:
        return to_work(file[OBJECT[name]])


def _cross2(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]


class SpotFinder:
    """Finds the place on a net that a point of its picture shows."""

    WIDE = 100  # the picture is laid out so large that rays do not miss small triangles

    def __init__(self, net: Net) -> None:
        self.net = net
        a, b, c = (net.uv[net.tri[:, i]] for i in range(3))
        self.kept = np.flatnonzero(np.abs(_cross2(b - a, c - a)) > 1e-14)
        flat = np.column_stack([net.uv * self.WIDE, np.zeros(len(net.uv))])
        self.picture = trimesh.Trimesh(flat, net.tri[self.kept], process=False)

    def __call__(self, uv: np.ndarray) -> np.ndarray:
        """Places in metres; nan where the picture shows nothing."""
        down = np.tile([0, 0, -1.0], (len(uv), 1))
        hit = self.picture.ray.intersects_first(np.column_stack([uv * self.WIDE, np.ones(len(uv))]), down)
        found = hit >= 0
        tri = self.net.tri[self.kept[hit[found]]]
        a, b, c = (self.net.uv[tri[:, i]] for i in range(3))
        area = _cross2(b - a, c - a)
        second, third = _cross2(uv[found] - a, c - a) / area, _cross2(b - a, uv[found] - a) / area
        shares = np.stack([1 - second - third, second, third], 1)
        out = np.full((len(uv), 3), np.nan)
        out[found] = (self.net.p[tri] * shares[:, :, None]).sum(1)
        return out


class ToHis:
    """From a model's own units to step 27: one turn and size for the whole part and, on top of it, what he changed by hand."""

    def __init__(self, name: str, key: str | None = None) -> None:
        d = step27(name)
        fit = json.loads((WORK / "step27" / "fit.json").read_text())[name]
        self.turn, self.move = np.array(fit["turn"]), np.array(fit["move"])
        p = d["P"] if "P" in d and name in GARMENTS else d["P0"]
        p = p + (d["key_" + key] if key else 0)
        faces = d["tm"] == (HEAD if name == "head" else SKIN) if OBJECT[name] == "Body" else np.ones(len(d["F"]), bool)
        there = p[d["F"][faces]].reshape(-1, 3)
        uv = d["U_UVMap"].reshape(-1, 2)[np.repeat(faces, 3)]
        spot = SpotFinder(read_net(WORK / "models" / f"{name}.600k.glb"))(np.column_stack([uv[:, 0], 1 - uv[:, 1]]))
        found = np.isfinite(spot[:, 0])
        here = self._rough(spot[found])
        way = there[found] - here
        # a corner that lies on another piece of the picture than its surroundings says nothing
        near = cKDTree(here).query(here, k=24)[1]
        good = np.linalg.norm(way - np.median(way[near], 1), axis=1) < 0.006
        self.way, self.tree, self.even = way[good], cKDTree(here[good]), EVEN.get(name, 0.009)

    def _rough(self, p: np.ndarray) -> np.ndarray:
        return p @ self.turn.T + self.move

    def __call__(self, p: np.ndarray) -> np.ndarray:
        q = self._rough(p)
        away, near = self.tree.query(q, k=48)
        share = np.exp(-((away / np.maximum(self.even, away[:, :1] * 1.2)) ** 2)) + 1e-12
        share /= share.sum(1, keepdims=True)
        return q + (self.way[near] * share[:, :, None]).sum(1)


to_his = cache(ToHis)


def shaped(name: str, net: Net, key: str | None = None) -> Net:
    """A light net in the model's units with his shape, in the frame of the work. `key`: one of his shape keys."""
    way = to_his(name, key)
    p = to_work(way(net.p))
    tri = net.tri[:, ::-1] if np.linalg.det(way.turn) < 0 else net.tri
    w = weld(p, tri)
    return Net(p, normals(w.p, w.tri)[w.source], net.uv, tri)
