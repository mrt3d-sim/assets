"""Lays the picture of a garment out anew.

The nets came with a picture that is stretched 2.5 times in the middle and 6.8 times at a tenth of the cloth, so the weave turned into fur. Every piece
keeps its seams and is laid flat (blender/lay_flat.py); only a piece that cannot lie flat, or lies on itself, gets one cut more. The old corners keep
their numbers and the new ones come after them, so weights and moving shapes that belong to the old net stay valid (`laid_out`).
"""

from __future__ import annotations

import subprocess
import tempfile
from functools import cache
from pathlib import Path
from typing import NamedTuple

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra

from .nets import Net, edges, pieces
from .paths import WORK, load, save

LAY_FLAT = Path(__file__).parents[1] / "blender" / "lay_flat.py"
Cut = tuple[int, int]


def separated(tri: np.ndarray, cuts: list[Cut], count: int) -> tuple[np.ndarray, np.ndarray]:
    """Cuts a net along edges. Triangles that still share a whole edge share its corners; every further fan of triangles round a corner gets a corner of its own.

    Returns the triangles and, for every corner, the old one it was.
    """
    n = len(tri)
    ends = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    first, second = (np.concatenate([np.arange(n) * 3 + (i + k) % 3 for i in range(3)]) for k in (0, 1))
    up = ends[:, 0] < ends[:, 1]
    key = ends.min(1) * count + ends.max(1)
    order = np.argsort(key, kind="stable")
    starts = np.flatnonzero(np.r_[True, np.diff(key[order]) != 0])
    twice = starts[np.diff(np.r_[starts, len(key)]) == 2]
    i, j = order[twice], order[twice + 1]
    joined = (up[i] != up[j]) & ~np.isin(key[i], [min(c) * count + max(c) for c in cuts])
    i, j = i[joined], j[joined]
    same = coo_matrix((np.ones(2 * len(i)), (np.r_[first[i], second[i]], np.r_[second[j], first[j]])), (3 * n, 3 * n))
    fans, fan = connected_components(same, directed=False)
    corner = np.zeros(fans, int)
    corner[fan] = tri.ravel()
    more = np.setdiff1d(np.arange(fans), np.unique(corner, return_index=True)[1])
    number = corner.copy()
    number[more] = count + np.arange(len(more))
    return number[fan].reshape(-1, 3), np.r_[np.arange(count), corner[more]]


def stretches(q: np.ndarray, u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """How much longer or shorter the two main ways of every triangle are in the picture, and its size on him. q, u: three corners for every triangle."""
    a, b = q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]
    x = np.linalg.norm(a, axis=1).clip(1e-9)
    along = a / x[:, None]
    y = (b * along).sum(1)
    z = np.linalg.norm(b - y[:, None] * along, axis=1).clip(1e-9)
    m = np.zeros((len(q), 2, 2))
    m[:, :, 0] = (u[:, 1] - u[:, 0]) / x[:, None]
    m[:, :, 1] = (u[:, 2] - u[:, 0] - y[:, None] * m[:, :, 0]) / z[:, None]
    return np.linalg.svd(m, compute_uv=False), x * z / 2


def twice_the_area(u: np.ndarray) -> np.ndarray:
    """Of every triangle in the picture; negative where it is turned over."""
    a, b = u[:, 1] - u[:, 0], u[:, 2] - u[:, 0]
    return a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]


def askew(s: np.ndarray, area: np.ndarray) -> tuple[float, float]:
    """1 for a piece that lies flat without any stretch, more for others; and the square of the size at which it lies best."""
    longer, shorter = (s**2).sum(1), (1 / s.clip(1e-9) ** 2).sum(1)
    size = np.sqrt((area * shorter).sum() / max((area * longer).sum(), 1e-30))
    return float((area * (size * longer + shorter / max(size, 1e-30))).sum() / area.sum() / 4), size


def one_more_cut(p: np.ndarray, tri: np.ndarray, pain: np.ndarray) -> list[Cut]:
    """The way of a cut through a piece: from hem to hem as long as it has several, else from the spot that suffers most (`pain` of every triangle) to the hem."""
    used, t = np.unique(tri, return_inverse=True)
    t = t.reshape(-1, 3)
    n = len(used)
    ends, faces = edges(t)
    length = np.linalg.norm(p[used[ends[:, 0]]] - p[used[ends[:, 1]]], axis=1) + 1e-5
    ways = coo_matrix((np.r_[length, length], np.concatenate([ends, ends[:, ::-1]]).T), (n, n)).tocsr()
    open_ends = ends[faces == 1]
    rim = np.unique(open_ends)
    if not len(rim):
        start = [int(dijkstra(ways, indices=0).argmax())]
        goal = np.array([int(dijkstra(ways, indices=start[0]).argmax())])
    else:
        loop = connected_components(coo_matrix((np.ones(len(open_ends)), open_ends.T), (n, n)), directed=False)[1][rim]
        name, size = np.unique(loop, return_counts=True)
        if len(name) > 1:
            longest = loop == name[size.argmax()]
            start, goal = rim[longest], rim[~longest]
        else:
            worst = np.zeros(n)
            np.maximum.at(worst, t.ravel(), np.repeat(pain, 3))
            worst[rim] = 0
            start, goal = [int(worst.argmax())], rim
    far, before, _ = dijkstra(ways, indices=start, min_only=True, return_predecessors=True)
    way = [int(goal[np.argmin(far[goal])])]
    while before[way[-1]] >= 0:
        way.append(int(before[way[-1]]))
    return [(int(used[a]), int(used[b])) for a, b in zip(way[:-1], way[1:])]


def lying_on_itself(u: np.ndarray, pixel: float = 0.0007) -> tuple[list[Cut], float]:
    """Pairs of triangles of a flat piece that lie on each other, and how many square metres of it do."""
    q = (u - u.reshape(-1, 2).min(0)) / pixel
    wide, high = np.ceil(q.reshape(-1, 2).max(0)).astype(int) + 2
    first = np.full((high, wide), -1)
    pairs: set[Cut] = set()
    pixels = 0
    for i, (a, b, c) in enumerate(q):
        low, up = np.ceil(np.minimum(np.minimum(a, b), c)).astype(int), np.floor(np.maximum(np.maximum(a, b), c)).astype(int)
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if (up < low).any() or abs(area) < 1e-9:
            continue
        x, y = np.meshgrid(np.arange(low[0], up[0] + 1), np.arange(low[1], up[1] + 1))
        w1 = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / area
        w2 = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / area
        inside = (w1 > 1e-3) & (w2 > 1e-3) & (w1 + w2 < 0.999)
        yy, xx = y[inside], x[inside]
        there = first[yy, xx]
        taken = there >= 0
        pixels += taken.sum()
        pairs.update((int(j), i) for j in np.unique(there[taken]))
        first[yy, xx] = np.where(taken, there, i)
    return sorted(pairs), float(pixels * pixel**2)


def between_the_halves(tri: np.ndarray, pairs: list[Cut], area: np.ndarray) -> np.ndarray:
    """The edges between the two halves of a piece that lies on itself: every triangle goes with the nearer one of the two spots that meet."""
    n = len(tri)
    ends = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), 1)
    face = np.tile(np.arange(n), 3)
    key = ends[:, 0] * (tri.max() + 1) + ends[:, 1]
    order = np.argsort(key, kind="stable")
    same = key[order][1:] == key[order][:-1]
    i, j, shared = face[order][:-1][same], face[order][1:][same], ends[order][:-1][same]
    beside = coo_matrix((np.ones(2 * len(i)), (np.r_[i, j], np.r_[j, i])), (n, n)).tocsr()
    p = np.array(pairs)
    on = np.unique(p)
    spot = np.full(n, -1)
    spot[on] = connected_components(beside[on][:, on], directed=False)[1]
    size = np.bincount(spot[on], area[on])
    meet = {(min(spot[a], spot[b]), max(spot[a], spot[b])) for a, b in p if spot[a] != spot[b]}
    if meet:
        best = max(meet, key=lambda c: min(size[c[0]], size[c[1]]))
        one, two = (np.flatnonzero(spot == k) for k in best)
    else:  # one spot folded on itself
        a, b = p[np.argmax(np.minimum(area[p[:, 0]], area[p[:, 1]]))]
        one, two = [a], [b]
    near = dijkstra(beside, indices=one, min_only=True, unweighted=True) < dijkstra(beside, indices=two, min_only=True, unweighted=True)
    return shared[near[i] != near[j]]


def _by_blender(p: np.ndarray, tri: np.ndarray) -> list[np.ndarray]:
    with tempfile.TemporaryDirectory() as folder:
        source, target = Path(folder) / "net.npz", Path(folder) / "flat.npz"
        np.savez(source, p=p, tri=tri)
        subprocess.run(["blender", "-b", "--factory-startup", "--python-exit-code", "1", "--python", LAY_FLAT, "--", source, target], capture_output=True, check=True)
        return [u.astype(float).reshape(-1, 3, 2) for u in load(target).values()]


class Flat(NamedTuple):
    tri: np.ndarray
    take: np.ndarray
    """the old corner of every corner"""
    u: np.ndarray
    """places in metres, three corners for every triangle"""


def flat(p: np.ndarray, tri: np.ndarray, most: float = 1.06, rounds: int = 16, small: float = 2e-4, over: float = 5e-6, unwrap=_by_blender) -> Flat:
    """Every piece laid flat. Pieces under `small` square metres may stay a little askew, and `over` square metres may lie double."""
    cuts: list[Cut] = []
    for _ in range(rounds):
        t, take = separated(tri, cuts, len(p))
        q = p[take][t]
        ways = unwrap(p[take], t)
        label = pieces(t, len(take))[t[:, 0]]
        out = np.zeros((len(t), 3, 2))
        before = len(cuts)
        for name in np.unique(label):
            f = np.flatnonzero(label == name)
            tried = []
            for u in ways:
                s, area = stretches(q[f], u[f])
                tried.append((*askew(s, area), u[f], s))
            bad, size, u, s = min(tried, key=lambda v: v[0])
            if not np.isfinite(bad) or bad > 30:  # nothing worked: seen from its broad side
                c = q[f].reshape(-1, 3)
                u = ((c - c.mean(0)) @ np.linalg.svd(c - c.mean(0), full_matrices=False)[2][:2].T).reshape(-1, 3, 2)
                s, size = stretches(q[f], u)[0], 1.0
            out[f] = u * np.sqrt(size) * ([1, 1] if twice_the_area(u).sum() > 0 else [-1, 1])
            if bad > most and area.sum() > small:
                v = s * np.sqrt(size)
                more = one_more_cut(p[take], t[f], (v**2).sum(1) + (1 / v.clip(1e-3) ** 2).sum(1))
            else:
                pairs, double = lying_on_itself(out[f])
                more = between_the_halves(t[f], pairs, area) if double > over else []
            cuts += [(int(take[a]), int(take[b])) for a, b in more]
        if len(cuts) == before:
            break
    return Flat(t, take, out)


def packed(p: np.ndarray, tri: np.ndarray, u: np.ndarray, size: int = 1024, gap: int = 4, tries: int = 9) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The pieces beside each other in one square, all in one scale and as large as they fit. Returns the old corner of every corner, triangles and places from 0 to 1."""
    import xatlas

    uv = np.zeros((tri.max() + 1, 2), np.float32)
    uv[tri.ravel()] = u.reshape(-1, 2)
    high = 1.35 * size / np.sqrt(np.abs(twice_the_area(u)).sum() / 2)
    low = high * 0.45
    best = None
    for i in range(tries):
        scale = low if best is None and i else (low + high) / 2
        atlas = xatlas.Atlas()
        atlas.add_mesh(p.astype(np.float32), tri.astype(np.uint32), None, uv)
        chart, pack = xatlas.ChartOptions(), xatlas.PackOptions()
        chart.use_input_mesh_uvs, chart.fix_winding = True, False
        pack.resolution, pack.texels_per_unit, pack.padding = size, float(scale), gap
        pack.bilinear = pack.bruteForce = pack.rotate_charts = True
        atlas.generate(chart, pack)
        if atlas.atlas_count == 1 and max(atlas.width, atlas.height) <= size:
            low = scale
            corner, t, place = atlas[0]
            best = corner.astype(int), t.astype(int), place * [atlas.width, atlas.height] / size
        else:
            high = scale
    assert best is not None, "the pieces do not fit"
    return best


def lay_out(name: str, net: Net) -> None:
    """Makes the new layout of a part and keeps it."""
    f = flat(net.p, net.tri)
    corner, tri, uv = packed(net.p[f.take], f.tri, f.u)
    take = f.take[corner]
    assert np.abs(net.p[take][tri] - net.p[net.tri]).max() < 1e-9, "the triangles changed their order"
    n = len(net.p)
    first = np.unique(take, return_index=True)[1]  # the old corners first, in their old order
    assert len(first) == n, "a corner that belongs to no triangle"
    order = np.r_[first, np.setdiff1d(np.arange(len(take)), first)]
    number = np.empty(len(take), int)
    number[order] = np.arange(len(take))
    save(WORK / "layouts" / f"{name}.npz", take=take[order], tri=number[tri], uv=uv[order].astype(np.float32), count=np.array(n))


@cache
def layout(name: str) -> dict[str, np.ndarray]:
    return load(WORK / "layouts" / f"{name}.npz")


def laid_out(name: str, net: Net) -> Net:
    """The net with its new layout; `source` says which corner of the net every corner was."""
    new = layout(name)
    assert len(net.p) == new["count"] and len(net.tri) == len(new["tri"]), f"{name}: the layout belongs to another net"
    take = new["take"]
    return Net(net.p[take], net.n[take], new["uv"], new["tri"], take if net.source is None else net.source[take])
