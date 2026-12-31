"""Nets of triangles: corners that belong together, borders, loose pieces, directions of the surface.

A net in a file has several corners in one place wherever its picture is cut. Everything that moves or measures a net works on its places
(`Welded`), and `Welded.source` brings the result back to the corners of the file.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import NamedTuple

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import connected_components


@dataclass(frozen=True)
class Net:
    """p: corners in metres, n: directions of the surface, uv: places in the picture, tri: triangles; source: number of every corner in the net it was cut from."""

    p: np.ndarray
    n: np.ndarray
    uv: np.ndarray
    tri: np.ndarray
    source: np.ndarray | None = None

    def with_triangles(self, tri: np.ndarray) -> Net:
        """Other triangles on the same corners, without corners that belong to none."""
        used, tri = np.unique(tri, return_inverse=True)
        return Net(self.p[used], self.n[used], self.uv[used], tri.reshape(-1, 3), used if self.source is None else self.source[used])

    def keep(self, triangles: np.ndarray) -> Net:
        """The net with only some of its triangles."""
        return self.with_triangles(self.tri[triangles])

    def mirrored(self) -> Net:
        """The other side of him."""
        return replace(self, p=self.p * (-1, 1, 1), n=self.n * (-1, 1, 1), tri=self.tri[:, ::-1])


def joined(a: Net, b: Net) -> Net:
    """Two nets as one; the corners of the second come last."""
    return Net(*(np.concatenate(x) for x in ((a.p, b.p), (a.n, b.n), (a.uv, b.uv), (a.tri, b.tri + len(a.p)))))


class Welded(NamedTuple):
    """p: places, tri: triangles between them, first: a corner of the file for every place, source: the place of every corner of the file."""

    p: np.ndarray
    tri: np.ndarray
    first: np.ndarray
    source: np.ndarray

    def mean(self, values: np.ndarray) -> np.ndarray:
        """One value for every place out of those of its corners."""
        count = np.bincount(self.source, minlength=len(self.p))
        return np.stack([np.bincount(self.source, values[:, k], len(self.p)) for k in range(values.shape[1])], 1) / count[:, None]


def unit(v: np.ndarray) -> np.ndarray:
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-20)


def weld(p: np.ndarray, tri: np.ndarray, grid: float = 1e-5) -> Welded:
    """Corners in one place become one; triangles that lose their area go."""
    _, first, source = np.unique(np.round(p / grid).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    source = source.ravel()
    t = source[tri]
    whole = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])
    return Welded(p[first], t[whole], first, source)


def face_ways(p: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Direction of every triangle, as long as twice its area."""
    return np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])


def areas(p: np.ndarray, tri: np.ndarray) -> np.ndarray:
    return np.linalg.norm(face_ways(p, tri), axis=1) / 2


def normals(p: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Direction of the surface at every place; a triangle counts by its angle there."""
    face = unit(face_ways(p, tri))
    out = np.zeros_like(p)
    for i in range(3):
        a, b, c = (p[tri[:, (i + k) % 3]] for k in range(3))
        angle = np.arccos(np.clip((unit(b - a) * unit(c - a)).sum(1), -1, 1))
        np.add.at(out, tri[:, i], face * angle[:, None])
    return unit(out)


def broad_normals(p: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """The same, but a triangle counts by its size: a tiny one that stands askew cannot outvote the large ones. Zero where the two sides of a doubled sheet cancel."""
    out = np.zeros_like(p)
    np.add.at(out, tri.ravel(), np.repeat(face_ways(p, tri), 3, 0))
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)


def turned_normals(before: np.ndarray, after: np.ndarray, net: Welded, own: np.ndarray) -> np.ndarray:
    """The model's own directions, turned by the smallest turn that takes the surface round a place from its old to its new direction."""
    a, b = normals(before, net.tri), normals(after, net.tri)
    axis = np.cross(a, b)[net.source]
    cos = (a * b).sum(1)[net.source, None]
    return unit(own * cos + np.cross(axis, own) + axis * (axis * own).sum(1, keepdims=True) / np.maximum(1 + cos, 0.05))


class Edges(NamedTuple):
    ends: np.ndarray
    faces: np.ndarray
    """How many triangles an edge belongs to: 1 at an open rim."""


def edges(tri: np.ndarray) -> Edges:
    all_ends = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), 1)
    ends, faces = np.unique(all_ends, axis=0, return_counts=True)
    return Edges(ends, faces)


def rim(tri: np.ndarray, count: int) -> np.ndarray:
    """True for the places at an open edge: hem, cuff, collar."""
    e = edges(tri)
    out = np.zeros(count, bool)
    out[e.ends[e.faces == 1].ravel()] = True
    return out


def neighbours(tri: np.ndarray, count: int) -> csr_matrix:
    """1 for every two places that an edge joins."""
    ends = edges(tri).ends
    rows, columns = np.concatenate([ends, ends[:, ::-1]]).T
    return coo_matrix((np.ones(len(rows)), (rows, columns)), (count, count)).tocsr()


def pieces(tri: np.ndarray, count: int) -> np.ndarray:
    """Number of the loose piece every place belongs to."""
    return connected_components(neighbours(tri, count), directed=False)[1]


def without_scraps(net: Net, least: int = 60) -> Net:
    """The net without loose pieces of fewer than `least` triangles."""
    w = weld(net.p, net.tri)
    piece = pieces(w.source[net.tri], len(w.p))[w.source[net.tri[:, 0]]]
    return net.keep(np.bincount(piece)[piece] >= least)


def soft_step(t: np.ndarray | float) -> np.ndarray:
    """0 up to t = 0, 1 from t = 1, soft between."""
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)
