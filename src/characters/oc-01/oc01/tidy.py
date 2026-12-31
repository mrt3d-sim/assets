"""Corners of a light garment that lie folded over on themselves, and corners whose direction is worthless.

A triangle that looks the wrong way makes a dark mark as soon as the cloth moves. This is done on the finished shape in any pose, so the numbering the solver
worked with stays as it is.
"""

from __future__ import annotations

from functools import cache
from typing import NamedTuple

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix, diags
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from .nets import Net, Welded, areas, broad_normals, face_ways, neighbours, normals, rim, unit, weld
from .parts import part


def folded(p: np.ndarray, tri: np.ndarray, n: np.ndarray, around: float = 0.014, least: float = -0.1) -> np.ndarray:
    """Triangles that look against the cloth round them though that cloth is smooth there: the fold of a corner, not a crease of the garment."""
    face, middle, size = unit(face_ways(p, tri)), p[tri].mean(1), areas(p, tri)
    away, near = cKDTree(middle).query(middle, k=min(40, len(tri)), distance_upper_bound=around * 2)
    there = np.isfinite(away)
    near = np.where(there, near, 0)
    side = unit(n[tri].sum(1))
    same_side = (side[near] * side[:, None]).sum(2) > 0
    share = np.where(there & same_side, size[near] * np.exp(-((away / around) ** 2)), 0)
    mean = (face[near] * share[:, :, None]).sum(1) / share.sum(1, keepdims=True).clip(1e-15)
    length = np.linalg.norm(mean, axis=1)
    return ((face * mean).sum(1) < least * length) & (length > 0.75)


def _belongs_so(name: str, p: np.ndarray) -> np.ndarray:
    """Where a fold is meant: the crotch, the side panel of the hoodie, zips and pockets of the jacket, the collar of the shirt."""
    a, y, z = np.abs(p[:, 0]), p[:, 1], p[:, 2]
    if name == "trousers":
        return (a < 0.05) & (y < 0.95)
    if name == "hoodie":
        return (a > 0.12) & (y < 1.47)
    armpit = (a > 0.12) & (a < 0.34) & (y > 1.20) & (y < 1.50)
    return armpit | (((z > 0) & (a < 0.26)) if name == "jacket" else (y > 1.46))


def unfolded(name: str, w: Welded) -> tuple[np.ndarray, np.ndarray, csr_matrix]:
    """The shape with small folds drawn out, the places that moved, and the matrix that lays a place in the middle of its neighbours."""
    count = len(w.p)
    beside = neighbours(w.tri, count)
    even = diags(1 / np.asarray(beside.sum(1)).ravel()) @ beside
    open_edge = rim(w.tri, count)
    x, moved = w.p.copy(), np.zeros(count, bool)
    for _ in range(12):
        k = np.zeros(count, bool)
        k[w.tri[folded(x, w.tri, normals(x, w.tri))].ravel()] = True
        k &= ~open_edge
        if not k.any():
            break
        moved |= k
        x[k] = 0.4 * x[k] + 0.6 * (even @ x)[k]
    # only single small folds: no crease of the garment, no long ways
    k = np.flatnonzero(moved)
    if len(k):
        spot = connected_components(beside[k][:, k], directed=False)[1]
        plain = (np.abs(w.p[k, 0]) < 0.12) & (w.p[k, 1] < 1.50) & (name != "trousers")
        too_far = np.linalg.norm(x - w.p, axis=1)[k] > np.where(plain, 0.022, 0.008)
        bad = np.bincount(spot, too_far | _belongs_so(name, w.p[k])) > 0
        large = np.bincount(spot) > np.where(np.bincount(spot, plain) > 0, 10, 4)
        back = k[(bad | large)[spot]]
        x[back] = w.p[back]
        moved[back] = False
    return x, moved, even


class Tidy(NamedTuple):
    places: Welded
    even: csr_matrix
    moved: np.ndarray
    round_them: np.ndarray
    """the moved places and their neighbours"""
    laid_back: np.ndarray
    """numbers of places whose direction looks away from a smooth cloth round them; they take the mean direction of that cloth, in every pose"""
    mean: csr_matrix
    """makes that mean direction, one row for each of them"""
    outvoted: np.ndarray
    """places where a tiny triangle outvoted the large ones"""


def _mean_round(x: np.ndarray, tri: np.ndarray, n: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For every place the places near by on its side of the cloth, and their shares by size."""
    size = np.bincount(tri.ravel(), np.repeat(areas(x, tri) / 3, 3), len(x))
    away, near = cKDTree(x).query(x, k=min(48, len(x)), distance_upper_bound=0.026)
    there = np.isfinite(away)
    near = np.where(there, near, 0)
    share = np.where(there, (size[near] + 1e-9) * np.exp(-((away / 0.012) ** 2)), 0)
    towards = n
    for _ in range(3):
        alike = (n[near] * towards[:, None]).sum(2) > 0
        towards = unit((n[near] * (share * alike)[:, :, None]).sum(1))
    share = share * ((n[near] * towards[:, None]).sum(2) > 0)
    return near, share / share.sum(1, keepdims=True).clip(1e-15)


@cache
def tidy(name: str) -> Tidy:
    net = part(name)
    w = weld(net.p, net.tri)
    count = len(w.p)
    x, moved, even = unfolded(name, w)
    n = normals(x, w.tri)
    own = unit(w.mean(net.n))
    near, share = _mean_round(x, w.tri, n)
    mean = (n[near] * share[:, :, None]).sum(1)

    def turned(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return np.degrees(np.arccos(np.clip((a * b).sum(1), -1, 1)))

    askew = (turned(unit(mean), np.where(moved[:, None], n, own)) > 38) & (np.linalg.norm(mean, axis=1) > 0.86)
    k = np.flatnonzero(askew)
    rows = np.repeat(np.arange(len(k)), near.shape[1])
    matrix = coo_matrix((share[k].ravel(), (rows, near[k].ravel())), (len(k), count)).tocsr()
    broad = broad_normals(x, w.tri)
    outvoted = ~askew & (turned(broad, own) > 45) & (np.linalg.norm(broad, axis=1) > 0.5)
    round_them = (neighbours(w.tri, count) @ moved.astype(float) > 0) | moved
    return Tidy(w, even, moved, round_them, k, matrix, outvoted)


def poor_corners(name: str) -> tuple[np.ndarray, np.ndarray, csr_matrix]:
    """Places whose own direction is worthless; those that take the mean one, and the matrix for it."""
    t = tidy(name)
    poor = t.outvoted | t.moved
    poor[t.laid_back] = True
    return poor, t.laid_back, t.mean


def calm(name: str, net: Net) -> Net:
    """A pose of the garment with those corners laid flat between their neighbours, and new directions there."""
    t = tidy(name)
    w = t.places
    x = w.mean(net.p)
    y = x.copy()
    for _ in range(30):
        y[t.moved] = (t.even @ y)[t.moved]
    n = normals(y, w.tri)
    out = np.where(t.round_them[w.source][:, None], n[w.source], net.n)
    better = broad_normals(y, w.tri)
    better[t.laid_back] = unit(t.mean @ n)
    poor = t.outvoted.copy()
    poor[t.laid_back] = True
    out = np.where(poor[w.source][:, None], better[w.source], out)
    return Net(net.p + (y - x)[w.source], out, net.uv, net.tri, net.source)
