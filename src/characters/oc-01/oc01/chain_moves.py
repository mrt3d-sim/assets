"""The chains over every clip: they go with the cloth they lie on and with their own swing, and where a link would sink into the cloth it is lifted out, there and then only.

The result is a few shapes for all clips and their strengths, like those of the garments. It needs the final clips and the packed garments.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from multiprocessing import Pool

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.sparse import coo_matrix, csr_matrix
from scipy.spatial import cKDTree

from . import clip as clips
from .chains import BIG, HIDDEN, PENDANT, PLATE, THIN, goes_with, hanging, on_cloth
from .garments import shapes_file, strengths, worn
from .layout import laid_out
from .measure import cast, nearest_on
from .nets import Net, face_ways, normals, unit
from .paths import load, picture, save
from .shapes import packed
from .skeleton import JOINTS, skeleton, skinned
from .swing import Swing, swing
from .turns import between, matrix

SHAPES = {"tshirt": 12, "hoodie": 10, "jacket": 12}
OUT = {BIG: 0.0034, THIN: 0.0027, PENDANT: 0.0030, PLATE: 0.0012}
"""Metres the middle of a piece lies out of the cloth."""
DEEP = {BIG: 0.0065, THIN: 0.0035, PENDANT: 0.0035, PLATE: 0.0010}
"""The same downwards, under a lapel or the hood."""
MOST = 0.022  # the farthest a link is ever lifted
RISE = {"jacket": 20, "hoodie": 50}
"""Degrees over level in which lapel and hood lie over a link."""
LEATHER = 62  # the grey, up to 255, that parts the leather of the jacket from its light knit


def _shares(x: np.ndarray, y: np.ndarray, reach: float, soft: float | None, same: tuple[np.ndarray, np.ndarray]) -> csr_matrix:
    """For every point x the shares of the points y within reach, only those of the same piece."""
    near = cKDTree(y).query_ball_point(x, reach)
    i = np.repeat(np.arange(len(x)), [len(n) for n in near])
    j = np.concatenate([np.array(n, int) for n in near])
    share = np.ones(len(i)) if soft is None else np.exp(-((np.linalg.norm(x[i] - y[j], axis=1) / soft) ** 2) / 2)
    out = coo_matrix((share * (same[0][i] == same[1][j]), (i, j)), (len(x), len(y))).tocsr()
    return out.multiply(1 / np.maximum(np.asarray(out.sum(1)), 1e-12)).tocsr()


def _thinned(p: np.ndarray, gap: float) -> np.ndarray:
    """A few of the points, none nearer to another than `gap`."""
    tree, free, out = cKDTree(p), np.ones(len(p), bool), []
    for i in range(len(p)):
        if free[i]:
            out.append(i)
            free[tree.query_ball_point(p[i], gap)] = False
    return np.array(out)


def _outward(p: np.ndarray, top: str) -> np.ndarray:
    """Away from the neck and up: where a hood or a lapel lies over a link."""
    level = np.column_stack([p[:, 0], p[:, 2] + 0.03])
    level /= np.linalg.norm(level, axis=1, keepdims=True) + 1e-9
    rise = np.radians(RISE.get(top, 0))
    return np.column_stack([level[:, 0] * np.cos(rise), np.full(len(p), np.sin(rise)), level[:, 1] * np.cos(rise)])


def _knit(net: Net) -> tuple[np.ndarray, np.ndarray]:
    """Heights, and how far the light knit reaches to his right and left between the lapels there: from the colour of what lies in front."""
    middle = net.p[net.tri].mean(1)
    chest = np.flatnonzero((middle[:, 2] > -0.02) & (middle[:, 1] > 1.2) & (middle[:, 1] < 1.66) & (np.abs(middle[:, 0]) < 0.2))
    grey = np.asarray(Image.open(picture("jacket", "colour")).convert("L").resize((1024, 1024)), float)
    laid = laid_out("jacket", net)
    column, row = ((laid.uv[laid.tri[chest]].mean(1) % 1) * 1023).astype(int).T
    light = grey[row, column] > LEATHER
    x, y = np.arange(-0.12, 0.1201, 0.003), np.arange(1.25, 1.601, 0.01)
    across, up = np.meshgrid(x, y)
    start = np.column_stack([across.ravel(), up.ravel(), np.full(across.size, 0.4)])
    back = np.tile([0, 0, -1.0], (len(start), 1))
    knit, leather = (cast(start, back, net.p[net.tri[chest[k]]], 0, 0.6) for k in (light, ~light))
    dark = ~(knit < leather).reshape(across.shape)

    def nearest(row: np.ndarray, side: int) -> float:
        beside = np.abs(x[row & (x * side > 0.035)])
        return beside.min() if len(beside) else 0.06

    return y, median_filter(np.array([[nearest(row, side) for side in (-1, 1)] for row in dark]), (7, 1))


def _layers(top: str, net: Net, links: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Triangles the chains can lie on, and those that lie over them: the leather beside the light knit, the hood without its cords."""
    middle, way = net.p[net.tri].mean(1), face_ways(net.p, net.tri)
    x, y, z = middle.T
    size = np.linalg.norm(way, axis=1)
    front = (z > -0.02) & (way[:, 2] > -0.3 * size)
    under = front & (y > 1.15) & (np.abs(x) < 0.20)
    over = np.zeros(len(net.tri), bool)
    if top == "jacket":
        height, reach = _knit(net)
        edge = np.where(x < 0, np.interp(y, height, reach[:, 0]), np.interp(y, height, reach[:, 1]))
        under &= (np.abs(x) <= edge) | (y <= 1.25)
        over = front & (np.abs(x) > edge) & (y > 1.25) & (cKDTree(links).query(middle)[0] < 0.06)
    if top == "hoodie":
        hood = np.flatnonzero((y > 1.53) & (np.abs(x) < 0.24) & (np.abs(x) > 0.05))
        out = _outward(links, top)
        gap = cast(links, out, net.p[net.tri[hood]], 0.008, 0.07)
        met = np.isfinite(gap)
        away, near = cKDTree(links[met] + out[met] * gap[met, None]).query(middle[hood])
        over[hood] = (away < 0.03) & ((way[hood] / np.maximum(size[hood, None], 1e-12) * out[met][near]).sum(1) > -0.2)
        under &= ~over
    return under, over


@dataclass(frozen=True)
class _Laying:
    """What stays the same in all clips of a top. The chains are followed at some points along them; every corner takes the ways of the points round it."""

    p: np.ndarray
    w: np.ndarray
    kind: np.ndarray
    """piece of every point"""
    middles: csr_matrix
    """the middle of the link at every point, out of the corners"""
    even: csr_matrix
    """what a point does together with its neighbours along the chain"""
    spread: csr_matrix
    """what a corner does, out of the points"""
    touch: np.ndarray | None
    """how far every point of the thin chain is from the pendant"""
    out: np.ndarray
    ways: np.ndarray
    """how the chains go with every shape of the cloth"""
    places: np.ndarray
    """numbers of the places of the cloth that matter, their T-pose and weights"""
    bind: np.ndarray
    cloth_w: np.ndarray
    under: np.ndarray
    over: np.ndarray


@cache
def _laying(top: str) -> _Laying:
    chains, cloth = on_cloth(top), worn(top)
    p, kind = chains.net.p, chains.kind
    round_ = np.abs(np.degrees(np.arctan2(p[:, 0], p[:, 2] + 0.03)))
    front = np.flatnonzero((round_ < HIDDEN.get(top, 95)) & (p[:, 2] > -0.01))
    pieces = [front[kind[front] == k] for k in (BIG, THIN, PENDANT, PLATE)]
    s = np.concatenate([k[_thinned(p[k], 0.008 if kind[k[0]] == PLATE else 0.005)] for k in pieces if len(k)])
    points = p[s]
    middles = _shares(points, p, 0.007, None, (kind[s], kind))
    thin, pendant = kind[s] == THIN, kind[s] == PENDANT
    touch = np.linalg.norm(points[thin][:, None] - points[pendant][None], axis=2).min(1) if pendant.any() else None
    under, over = _layers(top, cloth.net, middles @ p)
    tri = cloth.source[cloth.net.tri]
    whole = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])
    places, renumbered = np.unique(np.concatenate([tri[under & whole], tri[over & whole]]), return_inverse=True)
    renumbered = renumbered.reshape(-1, 3)
    count = int((under & whole).sum())
    shapes = load(shapes_file(top))["ways"]
    ways = goes_with(p, cloth.net.p, shapes[:, cloth.source], chains.stiff())
    return _Laying(
        p, chains.w, kind[s], middles, _shares(points, points, 0.030, 0.009, (kind[s], kind[s])), _shares(p, points, 0.030, 0.006, (kind, kind[s])), touch,
        _outward(middles @ p, top), ways.astype(np.float32), places, cloth.bind[places], cloth.w[places].astype(np.float32), renumbered[:count], renumbered[count:],
    )  # fmt: skip


def with_swing(clip: clips.Clip, moves: Swing, t: float) -> np.ndarray:
    """The skinning matrices of all bones, chain and pendant at the end."""
    s, hang = skeleton(), hanging()
    world = s.world(*clip.at(t))
    axes, chest = s.axes["spine_03"], world[s.index["spine_03"]]
    j = int(np.clip(np.searchsorted(moves.times, t) - 1, 0, len(moves.times) - 2))
    share = float(np.clip((t - moves.times[j]) / (moves.times[j + 1] - moves.times[j]), 0, 1))

    def child(above: np.ndarray, turns: np.ndarray, joint: np.ndarray, parent: np.ndarray) -> np.ndarray:
        own = np.eye(4)
        own[:3, :3] = matrix(between(turns[j], turns[j + 1], share))
        own[:3, 3] = axes.T @ (joint - parent)
        return above @ own

    def unbind(joint: np.ndarray) -> np.ndarray:
        rest = np.eye(4)
        rest[:3, :3], rest[:3, 3] = axes, joint
        return np.linalg.inv(rest)

    chain = child(chest, moves.chain, hang.collar, JOINTS["spine_03"])
    pendant = child(chain, moves.pendant, hang.link, hang.collar)
    return np.concatenate([s.skinning(world), [chain @ unbind(hang.collar), pendant @ unbind(hang.link)]])


def _as_one(s: _Laying, way: np.ndarray, step: np.ndarray) -> np.ndarray:
    """The pendant takes the links it hangs on with it, and they take it; returns the whole way of every point so far."""
    out = way + step
    links, pendant = np.flatnonzero(s.kind == THIN), np.flatnonzero(s.kind == PENDANT)
    share, holding = np.clip(1 - s.touch / 0.028, 0, 1)[:, None], s.touch < 0.010
    whole = out[pendant[0]]
    if holding.any():
        own = out[links[holding]]
        farthest = own[np.linalg.norm(own, axis=1).argmax()]
        whole = whole if whole @ whole > farthest @ farthest else farthest
    out[pendant] = whole
    out[links] = out[links] * (1 - share) + whole * share
    return out


def lifted(s: _Laying, m: np.ndarray, cloth: np.ndarray, with_cloth: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """One picture: how far every point along the chains goes so that it lies on the cloth, or stays under what covers it; also the matrix of every corner."""
    want, deep = (np.array([table[int(k)] for k in s.kind]) for table in (OUT, DEEP))
    n = normals(cloth, s.under)
    x, turn = skinned(s.p + with_cloth, s.w, m)
    start, way = s.middles @ x, np.zeros((len(s.kind), 3))
    up = s.out @ m[skeleton().index["spine_03"]][:3, :3].T
    for _ in range(6):
        q = start + way
        spot = nearest_on(cloth, s.under, q)
        out = unit((n[s.under[spot.triangle]] * spot.shares[:, :, None]).sum(1))
        far = np.linalg.norm(q - spot.place, axis=1) > 0.05
        missing = np.where(far, 0, np.clip(want - ((q - spot.place) * out).sum(1), 0, MOST))
        go = out * missing[:, None]
        if len(s.over):  # what lies over a link hides it: there it stays below
            gap = cast(q, up, cloth[s.over], -0.035, 0.07)
            hidden = np.isfinite(gap) & (s.kind != PENDANT)
            down = np.where(hidden, np.clip(deep - np.where(hidden, gap, 0), 0, MOST), 0)
            go[hidden] = -up[hidden] * down[hidden, None]
            missing = np.where(hidden, down, missing)
        if missing.max() < 2e-4:
            break
        step = s.even @ go
        step += np.where(missing[:, None] > 0, go - step, 0) * 0.5
        for piece in (PENDANT, PLATE):  # a stiff piece goes out as a whole
            k = np.flatnonzero(s.kind == piece)
            if len(k):
                step[k] = go[k][np.argsort(-missing[k])[: max(1, len(k) // 8)]].mean(0)
        way = way + step if s.touch is None else _as_one(s, way, step)
    return way * np.minimum(1, MOST / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-9)), turn


def _over_clip(job: tuple[str, str]) -> tuple[np.ndarray, np.ndarray]:
    """Times, and what every corner of the chains does beyond the bones."""
    top, name = job
    s, clip = _laying(top), clips.read(name, "final")
    times, strength = strengths(top, name)
    shapes, moves = load(shapes_file(top))["ways"][:, s.places], swing(clip, hanging())
    ways, with_cloth, back = [], [], []
    for t, v in zip(times, strength):
        m = with_swing(clip, moves, t)
        cloth = skinned(s.bind + np.tensordot(v, shapes, axes=(0, 0)), s.cloth_w, m[:-2])[0]
        with_cloth.append(np.tensordot(v, s.ways, axes=(0, 0)))
        way, turn = lifted(s, m, cloth, with_cloth[-1])
        ways.append(way)
        back.append(np.linalg.inv(turn[:, :3, :3]).astype(np.float32))
    ways, even = np.array(ways), 0.05 / (times[1] - times[0] if len(times) > 1 else 1)
    if clip.loop and len(ways) > 2:
        ways = gaussian_filter1d(ways[:-1], even, axis=0, mode="wrap")
        ways = np.concatenate([ways, ways[:1]])
    else:
        ways = gaussian_filter1d(ways, even, axis=0, mode="nearest")
    return times, np.stack([d + (a @ (s.spread @ w)[:, :, None])[:, :, 0] for d, a, w in zip(with_cloth, back, ways)]).astype(np.float32)


def solve(top: str) -> None:
    """All clips of a top, packed."""
    names = [str(n) for n in load(shapes_file(top))["names"]]
    with Pool(4) as pool:
        moves = pool.map(_over_clip, [(top, n) for n in names], chunksize=1)
    pictures = np.concatenate([ways for _, ways in moves])
    shapes = packed(pictures, SHAPES[top], np.concatenate([np.full(len(t), 1 / len(t)) for t, _ in moves]))
    starts = np.cumsum([0, *(len(t) for t, _ in moves)])
    kept = {}
    for n, (times, _), start in zip(names, moves, starts):
        kept |= {f"times_{n}": times, f"strengths_{n}": shapes.strengths[start : start + len(times)].astype(np.float32)}
    save(shapes_file(f"necklace-{top}"), ways=shapes.ways, turns=np.zeros_like(shapes.ways), names=np.array(names), **kept)
