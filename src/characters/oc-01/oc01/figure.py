"""The figure as he is worn: every part with its net, weights and moving shapes, ready to be written into a file."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from . import head
from .arms import SLEEVES, bare_arms, thinner
from .chains import HIDDEN, PLATE, on_cloth
from .garments import TOPS, shapes_file, worn
from .glb import Shape
from .layout import laid_out
from .nets import Net, joined, soft_step
from .parts import part
from .paths import load
from .simplify import fewer
from .source import FLOOR
from .tidy import calm
from .weights import weights

TRIANGLES = {"arms": 8600, "hands": 6600, "watch": 3300, "shoes": 3400, "necklace": 8300}
"""Of what is not cloth; a shoe counts once. The chains are whole: with 5400 the links lost their round and the pendant its tip."""


@dataclass(frozen=True)
class Piece:
    name: str
    net: Net
    w: np.ndarray
    """how much every corner goes with every bone; the chains have two columns more, for the bones that swing"""
    looks: str
    """whose pictures and material it has"""
    shapes: dict[str, Shape] = field(default_factory=dict)
    moved_by: str | None = None
    """the garment, or the chains, whose strengths over time move its shapes (garments.strengths)"""
    plate: np.ndarray | None = None
    """true for the corners of the metal plate"""

    def with_triangles(self, tri: np.ndarray) -> Piece:
        used = np.unique(tri)
        return replace(
            self, net=self.net.with_triangles(tri), w=self.w[used], shapes={k: (way[used], turn[used]) for k, (way, turn) in self.shapes.items()},
            plate=None if self.plate is None else self.plate[used],
        )  # fmt: skip

    def lighter(self, target: int, *, plate: int = 180, uv: bool = False, **how) -> Piece:
        """About `target` triangles on the same corners. The plate keeps some of its own: as a small part it would be the first to vanish."""
        net = self.net
        if len(net.tri) <= target:
            return self
        cuts = net.uv if uv else None
        if self.plate is None or not self.plate.any():
            return self.with_triangles(fewer(net.p, net.n, net.tri, target, cuts, **how))
        metal = self.plate[net.tri].all(1)
        rest, own = (fewer(net.p, net.n, net.tri[which], count, cuts, **how) for which, count in ((~metal, target - plate), (metal, plate)))
        return self.with_triangles(np.concatenate([rest, own]))


def arms(name: str) -> Piece:
    """`arms` to go with the short sleeves, `hands` with the long ones."""
    net, sleeve = bare_arms(), SLEEVES[name]
    out = Piece(name, net, weights("body", net.p), "arms").with_triangles(net.tri[(np.abs(net.p[:, 0]) > sleeve.cut)[net.tri].any(1)])
    out = replace(out, net=replace(out.net, p=thinner(out.net.p, sleeve)))
    p = out.net.p - (0, 1.47, 0)
    hand = np.clip((np.abs(p[:, 0]) - 0.70) / 0.05, 0, 1)  # seen from 40 cm: finer than the rest of the arm
    return out.lighter(TRIANGLES[name], detail=p * (1 + 0.5 * hand)[:, None])


def _head() -> list[Piece]:
    """Face with neck, and hair. The shape `collar` makes the neck a little thinner under the roll neck of the jacket."""
    out = []
    for name, (net, shapes) in head.nets().items():
        x, y, z = net.p.T
        share = soft_step((1.604 - y) / 0.020) * soft_step((y - 1.40) / 0.02) * 0.26
        middle = np.interp(y, [1.45, 1.60], [-0.045, -0.025])
        way = np.column_stack([-x * share, np.zeros(len(x)), -(z - middle) * share])
        out.append(Piece(name, net, weights("head", net.p), name, {"collar": (way, np.zeros_like(way)), **shapes}))
    return out


def garment(name: str) -> Piece:
    cloth, moves = worn(name), load(shapes_file(name))
    net = laid_out(name, calm(name, cloth.net))
    places = cloth.source[net.source]
    shapes = {f"cloth.{i}": (way[places], turn[net.source]) for i, (way, turn) in enumerate(zip(moves["ways"], moves["turns"]))}
    return Piece(name, net, cloth.w[places], name, shapes, name)


def shoes() -> Piece:
    """The shaft stands under the trousers: it gets narrower upwards, so that it does not come through the hem."""
    left = Piece("shoes", part("shoes"), weights("shoe_l", part("shoes").p), "shoes").lighter(TRIANGLES["shoes"], uv=True)
    p = left.net.p.copy()
    middle = np.median(p[p[:, 1] > FLOOR + 0.12], 0)
    out = p[:, [0, 2]] - middle[[0, 2]]
    far = np.linalg.norm(out, axis=1, keepdims=True)
    p[:, [0, 2]] -= out / np.maximum(far, 1e-6) * np.minimum(0.009, far * 0.3) * soft_step((p[:, 1] - FLOOR - 0.075) / 0.05)[:, None]
    net = replace(left.net, p=p)
    both = joined(net, net.mirrored())
    return Piece("shoes", both, np.concatenate([weights("shoe_l", p), weights("shoe_r", net.mirrored().p)]), "shoes")


def necklace(top: str) -> Piece:
    """Named after its top, because it hangs differently on each. Under hood and lapel, where no one sees it, there is none."""
    chains, moves = on_cloth(top), load(shapes_file(f"necklace-{top}"))
    shapes = {f"cloth.{i}": (way, np.zeros_like(way)) for i, way in enumerate(moves["ways"])}
    out = Piece(f"necklace-{top}", chains.net, chains.w, "necklace", shapes, f"necklace-{top}", chains.kind == PLATE)
    if top in HIDDEN:
        middle = chains.net.p[chains.net.tri].mean(1)
        out = out.with_triangles(chains.net.tri[np.abs(np.degrees(np.arctan2(middle[:, 0], middle[:, 2] + 0.03))) < HIDDEN[top]])
    return out.lighter(TRIANGLES["necklace"])


def watch() -> Piece:
    net = part("watch")
    return Piece("watch", net, weights("watch", net.p), "watch").lighter(TRIANGLES["watch"])


def wearing(top: str) -> list[Piece]:
    """All of him in one top."""
    return [*_head(), arms("arms" if top == "tshirt" else "hands"), garment(top), garment("trousers"), shoes(), necklace(top), watch()]


def everything() -> list[Piece]:
    """All of him and all tops with their chains, each net once."""
    return [*_head(), arms("arms"), arms("hands"), *(garment(n) for n in (*TOPS, "trousers")), shoes(), watch(), *(necklace(top) for top in TOPS)]
