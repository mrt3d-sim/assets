"""His chains and the metal plate on the chest: as they hang in step 27 over each top, and laid on the cloth he wears in the clips.

The three tops share one net of chains (corners and triangles); only the T-shirt has the plate, whose corners come last.
"""

from __future__ import annotations

from functools import cache
from typing import NamedTuple

import numpy as np
from scipy.spatial import cKDTree

from .garments import FOLDER, Worn, worn
from .idle import pose, spots
from .nets import Net, joined, normals, unit, weld
from .parts import light_net, part
from .paths import WORK, load, save
from .skeleton import skinned
from .source import posed27, shaped
from .swing import Chest, Hanging, chain_weights
from .weights import weights

BIG, THIN, PENDANT, PLATE = 0, 1, 2, -1
FIT = {"tshirt": "Fit_Tshirt", "hoodie": "Fit_Hoodie", "jacket": "Fit_Jacket"}
"""His own shape of the chains for each top."""
HIDDEN = {"jacket": 50, "hoodie": 86}
"""Degrees from the front up to which the chains are seen; further back collar and hood cover them, and single links would come through."""
PLATE_AT, PLATE_SLOPE = np.array([0.0847, 1.4512]), 0.062
"""Middle and slope of the plate in his idle pose, measured on its metal corners."""


class Chains(NamedTuple):
    net: Net
    w: np.ndarray
    kind: np.ndarray
    """for every corner: BIG, THIN, PENDANT or PLATE"""

    def stiff(self) -> list[np.ndarray]:
        """Corners of what shifts and turns as a whole: the pendant and, on the T-shirt, the plate."""
        return [np.flatnonzero(self.kind == k) for k in (PENDANT, PLATE) if (self.kind == k).any()]


def kinds(p: np.ndarray) -> np.ndarray:
    """Which chain a corner of the model belongs to (its own units)."""
    x, y, z = p.T
    between = np.interp(z, [-0.1, -0.05, 0, 0.1, 0.2, 0.3, 0.33], [0.86, 0.80, 0.75, 0.63, 0.53, 0.45, 0.43])
    pendant = (y < 0.387) & (np.abs(x) < 0.062) & (z > 0.2)
    thin = ~pendant & (z > -0.1) & (y < between)
    return np.where(pendant, PENDANT, np.where(thin, THIN, BIG))


def _slow(x: np.ndarray, places: np.ndarray, w: np.ndarray, reach: float = 0.035, most: int = 120) -> np.ndarray:
    """Weights that change slowly along the chain, so that the links keep their shape."""
    away, near = cKDTree(places).query(x, k=most)
    share = np.exp(-((away / reach) ** 2)) + 1e-12
    share /= share.sum(1, keepdims=True)
    return (w[near] * share[:, :, None]).sum(1)


def _unposed(x: np.ndarray, w: np.ndarray, m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Where corners lie in the T-pose that the bones carry to x; also the turn of every corner."""
    a = np.tensordot(w, m, axes=(1, 0))
    return (np.linalg.inv(a[:, :3, :3]) @ (x - a[:, :3, 3])[:, :, None])[:, :, 0], a[:, :3, :3]


def pill(half_width: float = 0.0249, half_height: float = 0.0075, radius: float = 0.0060, steps: int = 6) -> tuple[np.ndarray, np.ndarray]:
    """The plate: a pill of polished metal, 50 x 15 mm, domed, with two round rivets. x along it, y up, z out."""
    p, tri = [], []

    def ring(inset: float, z: float) -> int:
        a, b, r = half_width - inset, half_height - inset, max(radius - inset, 0.0008)
        first = len(p)
        for x, y, start in ((a - r, b - r, 0), (-a + r, b - r, 90), (-a + r, -b + r, 180), (a - r, -b + r, 270)):
            p.extend((x + r * np.cos(t), y + r * np.sin(t), z) for t in np.radians(start + np.linspace(0, 90, steps)))
        return first

    def band(a: int, b: int, count: int) -> None:
        for i in range(count):
            j = (i + 1) % count
            tri.extend(((a + i, a + j, b + j), (a + i, b + j, b + i)))

    def cap(first: int, count: int, middle: tuple[float, float, float]) -> None:
        p.append(middle)
        tri.extend((first + i, first + (i + 1) % count, len(p) - 1) for i in range(count))

    rings = [ring(inset, z) for inset, z in ((0, -0.0045), (0, 0.0004), (0.0005, 0.0014), (0.0019, 0.0027), (0.0042, 0.0036))]
    for a, b in zip(rings, rings[1:]):
        band(a, b, 4 * steps)
    cap(rings[-1], 4 * steps, (0, 0, 0.0040))
    for side in (-1, 1):
        x, first = side * (half_width - 0.0069), len(p)
        for r, z in ((0.0029, 0.0028), (0.0024, 0.0045), (0.0013, 0.0053)):
            p.extend((x + r * np.cos(t), r * np.sin(t), z) for t in np.arange(8) * np.pi / 4)
        band(first, first + 8, 8)
        band(first + 8, first + 16, 8)
        cap(first + 16, 8, (x, 0, 0.0055))
    return np.array(p), np.array(tri)


def _plate(x: np.ndarray, n: np.ndarray, tri: np.ndarray, w: np.ndarray, m: np.ndarray) -> tuple[Net, np.ndarray]:
    """The plate on the shirt (corners x with directions n, as he stands): a little bent like the chest under it, and stiff as metal, so with one set of weights."""
    p, faces = pill()
    front = np.where(x[:, 2] > 0, np.linalg.norm(x[:, :2] - PLATE_AT, axis=1), 9).argmin()
    middle = np.array([*PLATE_AT, x[front, 2]])
    away, near = cKDTree(x).query(middle, k=60)
    share = np.exp(-(((away - away[0]) / 0.004) ** 2))
    share /= share.sum()
    out = unit(unit(share @ n[near]))
    middle = middle - out * ((middle - share @ x[near]) @ out)
    along = unit(np.array([1, PLATE_SLOPE, 0]) - out * (out @ [1, PLATE_SLOPE, 0]))
    up = np.cross(out, along)
    # the bend of the cloth under it, from many points on its triangles
    corners = x[tri]
    corners = corners[np.linalg.norm(corners.mean(1) - middle, axis=1) < 0.06]
    rng = np.random.default_rng(2)
    a, b = np.sqrt(rng.random((len(corners), 60)))[:, :, None], rng.random((len(corners), 60))[:, :, None]
    points = (corners[:, None, 0] * (1 - a) + corners[:, None, 1] * (a * (1 - b)) + corners[:, None, 2] * (a * b)).reshape(-1, 3) - middle
    u, v, high = points @ along, points @ up, points @ out
    under = (np.abs(u) < 0.027) & (np.abs(v) < 0.010) & (np.abs(high) < 0.02)

    def terms(u: np.ndarray, v: np.ndarray) -> np.ndarray:
        return np.stack([np.ones(len(u)), u, v, u**2], 1)

    bend = np.linalg.lstsq(terms(u[under], v[under]), high[under], rcond=None)[0]
    over = np.percentile(high[under] - terms(u[under], v[under]) @ bend, 99) + 0.0006
    lies = middle + p[:, :1] * along + p[:, 1:2] * up + (p[:, 2] + terms(p[:, 0], p[:, 1]) @ bend + over)[:, None] * out
    ways = normals(p, faces) @ np.stack([along, up, out])
    near = np.argsort(np.linalg.norm(x - middle, axis=1))[:30]
    own = np.repeat(w[near].mean(0)[None], len(p), 0)
    rest, turn = _unposed(lies, own, m)
    spot = load(WORK / "chains" / "metal.npz")  # a corner of the picture of the chains that has the colour of the plate (looks.py)
    uv = spot["middle"] + p[:, :2] * (1, -1) / 0.025 * spot["half"]
    return Net(rest, unit((turn.transpose(0, 2, 1) @ ways[:, :, None])[:, :, 0]), uv, faces), own


def hang_as_in_step27(top: str) -> None:
    """The chains where they are in his idle pose with this top, bound to the new skeleton."""
    m = pose("idle").skinning()
    light = light_net("necklace")
    kind = kinds(light.p)
    net = shaped("necklace", light, FIT[top])
    x = spots("necklace", net, f"idle-{top}", rest=posed27("necklace", f"rest-{top}"))
    cloth = Worn.read(FOLDER / "step27" / f"{top}.npz")
    places, w = cloth.x[cloth.source], cloth.w[cloth.source]
    under, under_w = places, w
    if top == "tshirt":  # at the nape they lie on the neck
        head = weld(part("head").p, part("head").tri)
        head_w = weights("head", head.p)
        skin = skinned(head.p, head_w, m)[0]
        neck = (skin[:, 1] > 1.42) & (skin[:, 1] < 1.66)
        under, under_w = np.concatenate([places, skin[neck]]), np.concatenate([w, head_w[neck]])
    own = _slow(x, under, under_w)
    own[kind == PENDANT] = own[kind == PENDANT].mean(0)
    own /= own.sum(1, keepdims=True)
    rest = _unposed(x, own, m)[0]
    welded = weld(rest, net.tri)
    net = Net(rest, normals(welded.p, welded.tri)[welded.source], net.uv, net.tri)
    if top == "tshirt":
        welded = weld(places, cloth.net.tri)
        plate, plate_w = _plate(places, normals(welded.p, welded.tri)[welded.source], cloth.net.tri, w, m)
        net = joined(net, plate)
        own = np.concatenate([own, plate_w])
    kind = np.concatenate([kind, np.full(len(net.p) - len(kind), PLATE)])
    save(WORK / "chains" / f"{top}.npz", p=net.p, n=net.n, uv=net.uv, tri=net.tri, w=own, kind=kind)


@cache
def hanging() -> Hanging:
    """What swings, in the T-pose, and the shirt under it."""
    d = load(WORK / "chains" / "tshirt.npz")
    thin, pendant = d["p"][d["kind"] == THIN], d["p"][d["kind"] == PENDANT]
    low = thin[np.argsort(thin[:, 1])[:60]].mean(0)
    beside = (np.abs(thin[:, 1] - low[1] - 0.10) < 0.006) & (thin[:, 2] > 0)
    collar = np.mean([thin[beside & (side * (thin[:, 0] - low[0]) > 0)].mean(0) for side in (-1, 1)], 0)
    shirt = weld(worn("tshirt").net.p, worn("tshirt").net.tri)
    p, n = shirt.p, normals(shirt.p, shirt.tri)
    chest = (p[:, 2] > 0.02) & (p[:, 1] > 1.27) & (p[:, 1] < 1.50) & (np.abs(p[:, 0]) < 0.08) & (n[:, 2] > 0.2)
    return Hanging(collar, low, (pendant.min(0) + pendant.max(0)) / 2, Chest(p[chest]))


def goes_with(p: np.ndarray, cloth: np.ndarray, ways: np.ndarray, stiff: list[np.ndarray], reach: float = 0.02) -> np.ndarray:
    """What lies on a cloth goes its way, evened over `reach` metres; stiff pieces shift and turn as a whole. ways: pictures x corners of the cloth x 3."""
    away, near = cKDTree(cloth).query(p, k=24)
    share = np.exp(-((away / reach) ** 2) / 2) + 1e-9
    share /= share.sum(1, keepdims=True)
    out = np.stack([(way[near] * share[:, :, None]).sum(1) for way in ways])
    for piece in stiff:
        x, y, z = (p[piece] - p[piece].mean(0)).T
        o, e = np.zeros_like(x), np.ones_like(x)
        shift_and_turn = np.stack([np.stack(r, 1) for r in ((e, o, o, o, z, -y), (o, e, o, -z, o, x), (o, o, e, y, -x, o))], 1).reshape(-1, 6)
        fit = shift_and_turn @ np.linalg.pinv(shift_and_turn)
        out[:, piece] = (out[:, piece].reshape(len(out), -1) @ fit.T).reshape(len(out), -1, 3)
    return out


def _settled(top: str, chains: Chains) -> np.ndarray:
    """They were laid on the shirt of step 27; in the clips it hangs a little lower. The plate goes with it, the chains only sink onto it."""
    before, now = Worn.read(FOLDER / "step27" / f"{top}.npz").net, worn(top).net
    p, stiff = chains.net.p, chains.stiff()
    way = goes_with(p, before.p, (now.p - before.p)[None], stiff)[0]
    welded = weld(now.p, now.tri)
    near = cKDTree(before.p).query(p, k=24)[1]
    out = unit(normals(welded.p, welded.tri)[welded.source][near].sum(1))
    sinks = out * (way * out).sum(1, keepdims=True)
    plate, pendant = chains.kind == PLATE, stiff[0]
    sinks[plate] = way[plate]
    sinks[pendant] = sinks[pendant].mean(0)
    return p + sinks


@cache
def on_cloth(top: str) -> Chains:
    """The chains of a top in the T-pose, laid on its cloth, with weights for the bones of the skeleton and the two that swing."""
    d = load(WORK / "chains" / f"{top}.npz")
    chains = Chains(Net(d["p"], d["n"], d["uv"], d["tri"]), d["w"], d["kind"])
    p = _settled(top, chains)
    return Chains(Net(p, chains.net.n, chains.net.uv, chains.net.tri), chain_weights(p, chains.w, chains.kind, hanging()), chains.kind)
