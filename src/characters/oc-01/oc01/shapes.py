"""Many pictures of moving cloth as a few shapes and their strengths over time.

One set of shapes for all clips is many times smaller than shapes of every clip, and two clips that are mixed mix their clothes by themselves.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree


@dataclass(frozen=True)
class Shapes:
    ways: np.ndarray
    """shapes x corners x 3: where every corner goes at full strength"""
    strengths: np.ndarray
    """pictures x shapes, from -1 to 1"""

    def pictures(self) -> np.ndarray:
        return np.tensordot(self.strengths, self.ways, axes=(1, 0))

    def off(self, pictures: np.ndarray) -> np.ndarray:
        """How far every corner of every picture is from where it should be."""
        return np.linalg.norm(pictures - self.pictures(), axis=2)


def packed(pictures: np.ndarray, count: int, weight: np.ndarray | None = None) -> Shapes:
    """The `count` shapes that come nearest to all pictures (pictures x corners x 3). A picture of weight 2 counts like two.

    There are far fewer pictures than corners, so the sums over the corners are taken first.
    """
    x = pictures.reshape(len(pictures), -1)
    root = np.ones(len(x)) if weight is None else np.sqrt(weight)
    heavy = x * root[:, None].astype(x.dtype)
    value, vector = np.linalg.eigh((heavy @ heavy.T).astype(float))
    best = np.argsort(-value)[:count]
    best = best[value[best] > 1e-9 * value.max()]
    ways = (vector[:, best].T @ heavy) / np.sqrt(value[best])[:, None]
    strengths = x @ ways.T
    most = np.abs(strengths).max(0)
    return Shapes((ways * most[:, None]).reshape(len(best), -1, 3).astype(np.float32), strengths / most)


def packed_and_pushed(pictures: np.ndarray, count: int, weight: np.ndarray, missing: Callable[[np.ndarray], np.ndarray], rounds: int = 8) -> Shapes:
    """The same, but where the packed cloth lies in something, what it aims at moves on, and it is packed again.

    missing(pictures) says how far every corner still has to go.
    """
    aim = pictures
    out = packed(aim, count, weight)
    for _ in range(rounds - 1):
        more = missing(out.pictures())
        if not more.any():
            break
        aim = aim + more
        out = packed(aim, count, weight)
    return out


def along(shapes: Shapes, pictures: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """Ways of something else that goes with the same strengths (the directions of the surface): the best ones in the sense of least squares."""
    w = shapes.strengths
    a = np.linalg.solve(w.T @ (w * weight[:, None]) + 1e-9 * np.eye(w.shape[1]), w.T * weight[None])
    return np.tensordot(a, pictures, axes=(1, 0)).astype(np.float32)


def evened(p: np.ndarray, pictures: np.ndarray, reach: float, most: int = 64) -> np.ndarray:
    """Every corner takes the mean way of the corners within about `reach` metres: folds move as a whole, and no single corner makes a facet."""
    away, near = cKDTree(p).query(p, k=min(most, len(p)), distance_upper_bound=2.6 * reach)
    there = np.isfinite(away)
    near = np.where(there, near, 0)
    share = np.where(there, np.exp(-((away / reach) ** 2) / 2), 0)
    share /= share.sum(1, keepdims=True)
    return np.stack([(x[near] * share[:, :, None]).sum(1) for x in pictures]).astype(np.float32)
