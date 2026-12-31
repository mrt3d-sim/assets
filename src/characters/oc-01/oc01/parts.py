"""Every part as a light net at its place on his body, in the frame of source.py."""

from __future__ import annotations

from dataclasses import replace
from functools import cache

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

from .glb import read_net
from .layout import laid_out
from .nets import Net, areas, edges, normals, soft_step, weld, without_scraps
from .paths import WORK, load
from .source import BODY_SIZE, FLOOR, LIFTED, shaped, to_work

# the middle of his left arm in the T-pose: x, y, z; his bare foot at y = 0
ARM_LINE = np.array(
    [
        [0.30, 1.434, -0.054], [0.36, 1.433, -0.042], [0.42, 1.431, -0.033], [0.48, 1.436, -0.035], [0.54, 1.435, -0.026],
        [0.60, 1.436, -0.015], [0.66, 1.437, -0.003], [0.70, 1.436, 0.003], [0.72, 1.434, 0.008], [0.76, 1.430, 0.016],
    ]
)  # fmt: skip
PLATE = to_work(np.array([0.1072, 1.4068, 0.0777]))  # the metal plate on the chest of the T-shirt
SHOULDERS_NEARER = 0.016  # metres: the leather of the jacket stood 4 to 6 cm off his shoulders


def arm_line(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Height and depth of the middle of the arm, so far out to the side."""
    a = np.abs(x)
    return np.interp(a, ARM_LINE[:, 0], ARM_LINE[:, 1]) + LIFTED, np.interp(a, ARM_LINE[:, 0], ARM_LINE[:, 2])


def light_net(name: str) -> Net:
    """The net a part was simplified to, in the units of its model."""
    d = load(WORK / "nets" / f"{name}.npz")
    return Net(d["P"], d["N"], d["U"], d["F"])


@cache
def body() -> Net:
    """His skin with 30,000 triangles; a triangle with a long edge closes a hole of the model and goes."""
    net = read_net(WORK / "models" / "body.30k.glb")
    longest = np.max([np.linalg.norm(net.p[net.tri[:, i]] - net.p[net.tri[:, (i + 1) % 3]], axis=1) for i in range(3)], 0)
    net = net.keep(longest < 0.08)
    return Net(net.p * BODY_SIZE + (0, LIFTED, 0), net.n, net.uv, net.tri)


@cache
def part(name: str) -> Net:
    """`source` of the net numbers the corners of the light net."""
    net = shaped(name, light_net(name), "Fit_Tshirt" if name == "necklace" else None)
    if name == "head":
        return replace(net, p=tucked(net.p))
    if name == "shoes":  # the model is a right shoe; here it is the left one, without the part of the shaft that no one sees
        return cut(laid_out(name, net).mirrored(), lambda p: p[:, 1] < FLOOR + 0.185)
    if name == "tshirt":
        return level_under_plate(trimmed(without_scraps(net)))
    if name in ("hoodie", "trousers"):
        return without_scraps(net)
    if name == "jacket":
        return nearer_shoulders(without_scraps(net), SHOULDERS_NEARER)
    return net


def cut(net: Net, keep) -> Net:
    """Only triangles with at least one corner in the part to keep."""
    return net.keep(keep(net.p)[net.tri].any(1))


def tucked(p: np.ndarray) -> np.ndarray:
    """The shoulders of the bust get narrower, so that they are under every collar."""
    low = soft_step((1.592 - p[:, 1]) / 0.05)
    middle = -0.045
    x = p[:, 0] * (1 - 0.47 * low * soft_step((np.abs(p[:, 0]) - 0.03) / 0.05))
    return np.column_stack([x, p[:, 1], middle + (p[:, 2] - middle) * (1 - 0.42 * low)])


def trimmed(net: Net, reach: float = 0.018, least: float = 0.30, rounds: int = 2) -> Net:
    """Without narrow strips of the inner hem that hang on by a few corners: a corner of the rim with too little cloth within reach goes."""
    for _ in range(rounds):
        w = weld(net.p, net.tri)
        count = len(w.p)
        tri = w.source[net.tri]
        ends, faces = edges(tri)
        length = np.linalg.norm(w.p[ends[:, 0]] - w.p[ends[:, 1]], axis=1) + 1e-9
        rim = np.unique(ends[faces == 1])
        around = np.bincount(tri.ravel(), np.repeat(areas(w.p, tri) / 3, 3), count)
        way = dijkstra(coo_matrix((length, ends.T), (count, count)).tocsr(), directed=False, indices=rim, limit=reach)
        bad = np.zeros(count, bool)
        bad[rim[(np.isfinite(way) * around).sum(1) < least * np.pi * reach**2]] = True
        net = net.keep(~bad[tri].any(1))
    return without_scraps(net)


def level_under_plate(net: Net, wide: float = 0.030, high: float = 0.014) -> Net:
    """In the model the plate is a bump of the shirt itself; it is a part of its own now, so the cloth under it is laid flat: a bent plane through what is round it."""
    w = weld(net.p, net.tri)
    d = w.p - PLATE
    front = (normals(w.p, w.tri)[:, 2] > 0.2) & (np.abs(d[:, 2]) < 0.03)
    away = np.hypot(d[:, 0] / wide, d[:, 1] / high)
    round_it = front & (away > 1.25) & (np.linalg.norm(d, axis=1) < 0.055)

    def terms(q: np.ndarray) -> np.ndarray:
        x, y = q[:, 0], q[:, 1]
        return np.stack([np.ones(len(q)), x, y, x**2, x * y, y**2], 1)

    plane = np.linalg.lstsq(terms(d[round_it]), d[round_it, 2], rcond=None)[0]
    bump = front & (away < 1.7)
    down = np.zeros(len(w.p))
    down[bump] = (terms(d[bump]) @ plane - d[bump, 2]) * (1 - soft_step((away[bump] - 1.1) / 0.6))
    p = net.p + np.column_stack([np.zeros((len(net.p), 2)), down[w.source]])
    again = weld(p, net.tri)
    new = (front & (away < 1.8))[w.source]
    return replace(net, p=p, n=np.where(new[:, None], normals(again.p, again.tri)[again.source], net.n))


def nearer_shoulders(net: Net, by: float) -> Net:
    """The top of the jacket's shoulders comes `by` metres nearer, softly towards neck and elbow."""
    a = np.abs(net.p[:, 0])
    out = net.p[:, 1:] - np.stack(arm_line(a), 1)
    far = np.linalg.norm(out, axis=1) + 1e-9
    share = soft_step((a - 0.12) / 0.08) * (1 - soft_step((a - 0.30) / 0.14)) * soft_step((out[:, 0] / far + 0.1) / 0.6) * soft_step((far - 0.05) / 0.03)
    p = net.p.copy()
    p[:, 1:] -= out / far[:, None] * by * share[:, None]
    return replace(net, p=p)
