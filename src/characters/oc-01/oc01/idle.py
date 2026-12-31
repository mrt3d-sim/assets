"""How he stands in step 27, on the new skeleton, and where every spot of a garment lies when he stands so.

For every bone the turn is read off his own skin (T-pose against pose), so nothing of the old rig is needed.
"""

from __future__ import annotations

from functools import cache
from typing import NamedTuple

import numpy as np
from scipy.spatial import cKDTree

from .nets import Net
from .paths import WORK, load, save
from .skeleton import HELPERS, JOINTS, skeleton
from .source import HEAD, SKIN, posed27, step27, to_work
from .turns import quaternion
from .weights import from_skin

POSES = {
    "idle": "idle-tshirt", "idle_hoodie": "idle-hoodie", "idle_jacket": "idle-jacket",
    "profile": "photo-profile", "squat": "photo-squat", "handstand": "photo-handstand",
}  # fmt: skip
CARRIES = {"upperarm": ("lowerarm", 0.55, 1.0), "lowerarm": ("hand", 0.0, 0.45)}
"""The end of a part of the arm that turns like its bone, as shares of its length."""


class Pose(NamedTuple):
    turns: np.ndarray
    hip: np.ndarray

    def skinning(self) -> np.ndarray:
        s = skeleton()
        return s.skinning(s.world(*self))


def best_turn(a: np.ndarray, b: np.ndarray, w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The turn and the way that take the points a as near as possible to b; w: how much every point counts."""
    w = w / w.sum()
    middle_a, middle_b = w @ a, w @ b
    u, _, v = np.linalg.svd((a - middle_a).T @ ((b - middle_b) * w[:, None]))
    turn = v.T @ np.diag([1, 1, np.sign(np.linalg.det(v.T @ u.T))]) @ u.T
    return turn, middle_b - turn @ middle_a


@cache
def _skin() -> tuple[np.ndarray, np.ndarray]:
    """The corners of his skin in step 27 and how much they go with every bone; corners that belong to no skin count nothing."""
    d = step27("body")
    p = to_work(d["P0"])
    w = from_skin(p)
    face, body = np.zeros(len(p), bool), np.zeros(len(p), bool)
    face[d["F"][d["tm"] == HEAD]] = True
    body[d["F"][d["tm"] == SKIN]] = True
    skull = face & (p[:, 1] > 1.64)
    w[skull] = 0
    w[skull, skeleton().index["head"]] = 1
    return p, w * (face | body)[:, None]


def read_pose(name: str) -> Pose:
    p, w = _skin()
    posed = posed27("body", POSES[name])
    s = skeleton()
    a = np.abs(p[:, 0])
    axes, turns, turned = {}, s.turns.copy(), {}
    for bone in s.names:
        if bone in HELPERS or "leaf" in bone or bone == "root":
            continue
        counts = w[:, s.index[bone]]
        counts = np.where(counts > 0.35 * counts.max(), counts, 0) ** 2
        if bone[:-2] in CARRIES:
            end, low, high = CARRIES[bone[:-2]]
            start = abs(JOINTS[bone][0])
            t = (a - start) / (abs(JOINTS[end + bone[-2:]][0]) - start)
            counts = counts * ((t > low) & (t < high))
        if (counts > 0).sum() >= 8:
            turned[bone] = best_turn(p, posed, counts)[0] @ s.axes[bone]
    for bone in s.names:
        parent = s.parent[bone]
        above = axes[parent] if parent else np.eye(3)
        axes[bone] = turned.get(bone, above @ s.axes[parent].T @ s.axes[bone] if parent else s.axes[bone])
        turns[s.index[bone]] = quaternion(above.T @ axes[bone])
    turn, way = best_turn(p, posed, w[:, s.index["pelvis"]] ** 2)
    return Pose(s.with_helpers(turns), s.axes["root"].T @ (turn @ JOINTS["pelvis"] + way))


@cache
def pose(name: str) -> Pose:
    """One of POSES; read once from his skin and kept."""
    path = WORK / "step27" / "poses.npz"
    if not path.exists():
        save(path, **{f"{n}_{k}": v for n in POSES for k, v in read_pose(n)._asdict().items()})
    d = load(path)
    return Pose(d[f"{name}_turns"], d[f"{name}_hip"])


def _frames(x: np.ndarray, tri: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    a, b, c = (x[tri[:, i]] for i in range(3))
    n = np.cross(b - a, c - a)
    twice = np.linalg.norm(n, axis=1, keepdims=True)
    return (a + b + c) / 3, np.stack([b - a, c - a, n / np.sqrt(twice + 1e-12)], 2), twice[:, 0] / 2, n / (twice + 1e-12)


def spots(name: str, net: Net, pose_name: str, soft: float = 0.007, rest: np.ndarray | None = None) -> np.ndarray:
    """The corners of a light net in the T-pose, where his own garment has them in a pose: every triangle of his net near by says how it moves its surroundings."""
    d = step27(name)
    tri = d["F"].astype(np.int64)
    here = _frames(to_work(d.get("P", d["P0"])) if rest is None else rest, tri)
    there = _frames(posed27(name, pose_name), tri)
    whole = here[2] > 2e-8
    middle, frame, area, n = (v[whole] for v in here)
    moved, moved_frame = there[0][whole], there[1][whole]
    turn = moved_frame @ np.linalg.inv(frame)
    away, near = cKDTree(middle).query(net.p, k=24)
    share = np.exp(-((np.maximum(away - away[:, :1], 0) / soft) ** 2)) * area[near]
    share = share * (0.05 + np.clip((net.n[:, None] * n[near]).sum(2), 0, 1))  # the side of the cloth that faces the same way
    share /= share.sum(1, keepdims=True)
    return (share[:, :, None] * (moved[near] + (turn[near] @ (net.p[:, None] - middle[near])[:, :, :, None])[:, :, :, 0])).sum(1)
