"""Cloth that moves: projective dynamics over a body it cannot go into, itself and the floor.

Every edge, every pair of neighbouring triangles and every pair of layers is a spring. Their matrix is factorised once, so a picture costs a few
solves. The cloth goes along with the bones by itself for a share (`carry`), the rest it has to be pulled.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from scipy.sparse import coo_matrix, diags
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree

from .colliders import Body, beside_arms, forearms
from .nets import edges, normals, soft_step
from .skeleton import skinned

STRETCH, TOUCH, DOUBLED = 2e6, 6e5, 1e6
FIRM = 8e5  # what is tied more firmly than this (collar, ribs, cuffs) is not pushed about by the body


@dataclass(frozen=True)
class Fabric:
    bend: float = 1e4
    """How much it resists a fold."""
    gap: float = 0.005
    """Metres it keeps from what it lies on."""
    apart: float = 0.007
    """Metres two places of it keep from each other."""
    doubled: float = 0.012
    """An inner and an outer side nearer than this are tied together."""
    arm_gap: float | None = None
    """Metres the trunk's cloth keeps from a forearm; None: the arms do not touch it."""


class Cloth:
    """p, tri: welded net as it was modelled; w: weights for the bones; tied: 0 to 1 for every corner, how firmly it is held where the bones carry it."""

    def __init__(self, p: np.ndarray, tri: np.ndarray, w: np.ndarray, fabric: Fabric, tied: np.ndarray | None = None, dt: float = 1 / 60) -> None:
        self.shape, self.tri, self.w, self.fabric, self.dt = p, tri, w, fabric, dt
        self.bind = p
        n = len(p)
        self.edges = edges(tri).ends
        across = _across_edges(tri, n)
        ways = normals(p, tri)
        layers = cKDTree(p).query_pairs(fabric.doubled, output_type="ndarray")
        layers = layers[(ways[layers[:, 0]] * ways[layers[:, 1]]).sum(1) < -0.5]
        self.springs = np.concatenate([self.edges, across, layers])
        self.strength = np.repeat([STRETCH, fabric.bend, DOUBLED], [len(self.edges), len(across), len(layers)])
        self.lengths = self._spans(p)
        self.lengths_for: Callable[[np.ndarray], np.ndarray] | None = None
        """For a garment that strives for another shape in another pose: the lengths for a pose."""
        self.tied = np.zeros(n) if tied is None else tied * STRETCH
        self.free = self.tied < FIRM
        self.trunk = np.zeros(n, bool)
        self.sleeves: dict[str, np.ndarray] | None = None
        self.inertia = 1 / dt**2
        a, b = self.springs.T
        k = self.strength
        rows, columns = np.concatenate([a, b, a, b]), np.concatenate([a, b, b, a])
        matrix = coo_matrix((np.concatenate([k, k, -k, -k]), (rows, columns)), (n, n)).tocsc()
        matrix += diags(np.full(n, self.inertia + TOUCH) + self.tied).tocsc()
        self.solve = splu(matrix, permc_spec="MMD_AT_PLUS_A", options={"SymmetricMode": True}, diag_pivot_thresh=0.0).solve
        self.steps = 0
        self.close = np.zeros((0, 2), int)
        self.put(p)

    def _spans(self, p: np.ndarray) -> np.ndarray:
        return np.linalg.norm(p[self.springs[:, 0]] - p[self.springs[:, 1]], axis=1)

    def mixed_lengths(self, other: np.ndarray, share: Callable[[np.ndarray], np.ndarray]) -> None:
        """Lengths between those of another shape of the garment (share 0) and those it was modelled in (share 1); share(m) gives one number for every spring."""
        modelled, there = self._spans(self.shape), self._spans(other)
        self.lengths_for = lambda m: there + (modelled - there) * share(m)

    def put(self, x: np.ndarray) -> None:
        """The cloth lies still in the shape x."""
        self.x, self.last = x.copy(), x.copy()

    def carried(self, m: np.ndarray) -> np.ndarray:
        """Where the bones alone would take it."""
        return skinned(self.bind, self.w, m)[0]

    def step(
        self,
        body: Body,
        m: np.ndarray,
        before: np.ndarray,
        *,
        carry: float = 1.0,
        damping: float = 0.97,
        rounds: int = 12,
        gravity: float = 9.8,
        grip: float = 0.85,
        wind: np.ndarray | None = None,
        floor: Callable[[np.ndarray], np.ndarray | float] | None = None,
        force: Callable[[np.ndarray], np.ndarray] | None = None,
    ) -> None:
        """One picture further. `m`, `before`: skinning matrices of this picture and of the one before; `body` stands in this one already.

        `grip`: how little it slips on what faces up; `floor`: how low a corner may go; `force`: acceleration by place.
        """
        if self.lengths_for:
            self.lengths = self.lengths_for(m)
        target = self.carried(m)
        moved = (target - self.carried(before)) * carry
        self.x, self.last = self.x + moved, self.last + moved
        speed = (self.x - self.last) * damping
        if wind is not None and np.linalg.norm(wind) > 0.05:  # it presses on what faces the way he goes and hardly reaches the other side
            facing = normals(self.x, self.tri) @ (-wind / np.linalg.norm(wind))
            speed = speed + (wind * self.dt - speed) * 0.02 * np.clip(0.25 + 0.9 * facing, 0.05, 1)[:, None]
        if force is not None:
            speed = speed + force(self.x) * self.dt**2
        start = self.x
        aim = start + speed + (0, -gravity * self.dt**2, 0)
        if self.steps % 2 == 0:
            pairs = cKDTree(aim).query_pairs(self.fabric.apart, output_type="ndarray")
            self.close = pairs[np.linalg.norm(self.shape[pairs[:, 0]] - self.shape[pairs[:, 1]], axis=1) > 0.035]
        self.steps += 1

        gap = self.fabric.gap
        rods = forearms(m) if self.fabric.arm_gap is not None else None

        def aside(q: np.ndarray) -> np.ndarray:
            if body.hull:
                q = body.hull.push(q, gap, self.trunk)
            if rods:
                q = beside_arms(q, m, rods, np.flatnonzero(self.trunk), self.sleeves, self.fabric.arm_gap)
            return q if floor is None else np.column_stack([q[:, 0], np.maximum(q[:, 1], floor(q)), q[:, 2]])

        x = aim.copy()
        for i in range(rounds):
            if i % 4 == 0:
                under, nearest, _ = body.under(x, gap)
                under &= self.free
            q = body.lift(x.copy(), gap, under, nearest)
            if grip:
                q[under] -= _held_back(q[under] - start[under], body.n[nearest[under]], grip)
            q = self._apart(x, aside(q))
            d = x[self.springs[:, 1]] - x[self.springs[:, 0]]
            pull = d * (self.lengths / (np.linalg.norm(d, axis=1) + 1e-12) * self.strength)[:, None]
            x = self.solve(self.inertia * aim + TOUCH * q + self.tied[:, None] * target + self._sum(1, pull) - self._sum(0, pull))
        under, nearest, _ = body.under(x, gap)
        under &= self.free
        x = aside(body.lift(x, gap, under, nearest))
        self.last = start.copy()
        self.last[under] += (x[under] - start[under]) * 0.6
        self.x = x

    def _sum(self, end: int, v: np.ndarray) -> np.ndarray:
        return _gathered(self.springs[:, end], v, len(self.x))

    def _apart(self, x: np.ndarray, q: np.ndarray) -> np.ndarray:
        """Two places of the cloth that lie far from each other in it do not go through each other."""
        if not len(self.close):
            return q
        a, b = self.close.T
        d = x[b] - x[a]
        length = np.linalg.norm(d, axis=1) + 1e-9
        push = d * (np.minimum(length - self.fabric.apart, 0) / length * 0.5)[:, None]
        count = np.maximum(np.bincount(self.close.ravel(), minlength=len(x)), 1)
        return q + (_gathered(a, push, len(x)) - _gathered(b, push, len(x))) / count[:, None] * 1.5

    def stretch(self) -> np.ndarray:
        """Length of the edges against the modelled ones: the middle one and the 99th of a hundred."""
        now, then = (np.linalg.norm(p[self.edges[:, 1]] - p[self.edges[:, 0]], axis=1) for p in (self.x, self.shape))
        return np.percentile(now / then, [50, 99])

    def unposed(self, x: np.ndarray, m: np.ndarray, w: np.ndarray | None = None) -> np.ndarray:
        """The shape in the T-pose that the bones would carry to x."""
        a = np.tensordot(self.w if w is None else w, m, axes=(1, 0))
        return (np.linalg.inv(a[:, :3, :3]) @ (x - a[:, :3, 3])[:, :, None])[:, :, 0]


def _held_back(moved: np.ndarray, n: np.ndarray, grip: float) -> np.ndarray:
    """What cloth that lies on something does not slip: most of the way on the shoulders, little on chest and back."""
    share = 0.12 + (grip - 0.12) * soft_step((n[:, 1] - 0.1) / 0.5)
    return share[:, None] * (moved - n * (moved * n).sum(1, keepdims=True))


def _gathered(to: np.ndarray, v: np.ndarray, count: int) -> np.ndarray:
    return np.stack([np.bincount(to, v[:, k], count) for k in range(3)], 1)


def _across_edges(tri: np.ndarray, count: int) -> np.ndarray:
    """The two far corners of every two triangles that share an edge."""
    ends = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), 1)
    far = np.concatenate([tri[:, 2], tri[:, 0], tri[:, 1]])
    key = ends[:, 0] * count + ends[:, 1]
    order = np.argsort(key, kind="stable")
    same = key[order][1:] == key[order][:-1]
    pairs = np.stack([far[order][:-1][same], far[order][1:][same]], 1)
    return pairs[pairs[:, 0] != pairs[:, 1]]
