"""Distances to a net: the nearest place on it, what a ray meets first, what lies inside."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import trimesh
from scipy.spatial import cKDTree

SIX_WAYS = np.array([[1, 0.03, 0.02], [-1, 0.02, 0.03], [0.02, 1, 0.03], [0.03, 0.02, 1], [0.02, 0.03, -1], [0.03, -1, 0.02]])
SIX_WAYS /= np.linalg.norm(SIX_WAYS, axis=1, keepdims=True)


class Spot(NamedTuple):
    place: np.ndarray
    triangle: np.ndarray
    shares: np.ndarray
    """of the three corners of the triangle"""


def _dot(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return (a * b).sum(-1)


def nearest_on(p: np.ndarray, tri: np.ndarray, x: np.ndarray, most: int = 14) -> Spot:
    """The nearest place of a net for every point x, looked for in the `most` triangles whose middles are nearest."""
    near = cKDTree(p[tri].mean(1)).query(x, k=min(most, len(tri)), workers=2)[1].reshape(len(x), -1)
    a, b, c = (p[tri[near][:, :, k]] for k in range(3))
    q = x[:, None]
    ab, ac = b - a, c - a
    d1, d2 = _dot(ab, q - a), _dot(ac, q - a)
    d3, d4 = _dot(ab, q - b), _dot(ac, q - b)
    d5, d6 = _dot(ab, q - c), _dot(ac, q - c)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    tiny = 1e-18
    v, w = vb / (va + vb + vc + tiny), vc / (va + vb + vc + tiny)
    shares = np.stack([1 - v - w, v, w], -1)
    none, whole = np.zeros_like(v), np.ones_like(v)
    # over an edge or a corner instead of the inside of the triangle
    t = (d4 - d3) / ((d4 - d3) + (d5 - d6) + tiny)
    cases = [((va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0), (none, 1 - t, t))]
    t = d2 / (d2 - d6 + tiny)
    cases.append(((vb <= 0) & (d2 >= 0) & (d6 <= 0), (1 - t, none, t)))
    t = d1 / (d1 - d3 + tiny)
    cases.append(((vc <= 0) & (d1 >= 0) & (d3 <= 0), (1 - t, t, none)))
    cases.append(((d6 >= 0) & (d5 <= d6), (none, none, whole)))
    cases.append(((d3 >= 0) & (d4 <= d3), (none, whole, none)))
    cases.append(((d1 <= 0) & (d2 <= 0), (whole, none, none)))
    for when, then in cases:
        shares = np.where(when[..., None], np.stack(then, -1), shares)
    place = shares[..., :1] * a + shares[..., 1:2] * b + shares[..., 2:] * c
    best = np.linalg.norm(place - q, axis=2).argmin(1)
    row = np.arange(len(x))
    return Spot(place[row, best], near[row, best], shares[row, best])


def first_hit(mesh: trimesh.Trimesh, start: np.ndarray, way: np.ndarray) -> np.ndarray:
    """How far every ray goes until it meets the net; inf where it meets nothing."""
    place, ray, _ = mesh.ray.intersects_location(start, way, multiple_hits=False)
    out = np.full(len(start), np.inf)
    out[ray] = np.linalg.norm(place - start[ray], axis=1)
    return out


def inside(mesh: trimesh.Trimesh, x: np.ndarray) -> np.ndarray:
    """In a closed or almost closed thing: more than half of six rays leave through its inner side first."""
    count = np.zeros(len(x))
    if len(x):
        for way in SIX_WAYS:
            _, ray, tri = mesh.ray.intersects_location(x, np.repeat(way[None], len(x), 0), multiple_hits=False)
            count[ray] += (mesh.face_normals[tri] @ way) > 0
    return count >= 4


def cast(start: np.ndarray, way: np.ndarray, corners: np.ndarray, low: float, high: float) -> np.ndarray:
    """The shortest way from each point along its direction to one of a few triangles, between low and high (inf: none). It may be negative: backwards."""
    e1, e2 = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    out = np.full(len(start), np.inf)
    for i in range(0, len(start), 128):
        d = way[i : i + 128, None]
        p = np.cross(d, e2[None])
        det = _dot(e1[None], p)
        det = np.where(np.abs(det) < 1e-14, 1e-14, det)
        s = start[i : i + 128, None] - corners[None, :, 0]
        u = _dot(s, p) / det
        q = np.cross(s, e1[None])
        v = _dot(d, q) / det
        t = _dot(e2[None], q) / det
        out[i : i + 128] = np.where((u >= 0) & (v >= 0) & (u + v <= 1) & (t > low) & (t < high), t, np.inf).min(1)
    return out
