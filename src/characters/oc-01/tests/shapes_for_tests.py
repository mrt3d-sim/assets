"""Small nets that stand in for his models."""

import numpy as np

from oc01.skeleton import skeleton


def sheet(size: float, count: int, height: float) -> tuple[np.ndarray, np.ndarray]:
    """A square piece of cloth, lying level."""
    side = np.linspace(-size / 2, size / 2, count)
    x, z = np.meshgrid(side, side, indexing="ij")
    p = np.column_stack([x.ravel(), np.full(count**2, height), z.ravel()])
    a = (np.arange(count - 1)[:, None] * count + np.arange(count - 1)).ravel()
    return p, np.concatenate([np.column_stack([a, a + 1, a + count]), np.column_stack([a + 1, a + count + 1, a + count])])


def ball(radius: float, middle: tuple[float, float, float], rows: int = 40, columns: int = 60) -> tuple[np.ndarray, np.ndarray]:
    down = np.linspace(0, np.pi, rows)[:, None]
    round_ = np.linspace(0, 2 * np.pi, columns, endpoint=False)[None]
    p = np.stack([np.sin(down) * np.sin(round_), np.cos(down) * np.ones_like(round_), np.sin(down) * np.cos(round_)], -1).reshape(-1, 3)
    i, j = (v.ravel() for v in np.meshgrid(np.arange(rows - 1), np.arange(columns), indexing="ij"))
    k = (j + 1) % columns
    a, b, c, d = i * columns + j, i * columns + k, (i + 1) * columns + j, (i + 1) * columns + k
    return p * radius + middle, np.concatenate([np.column_stack([a, c, b]), np.column_stack([b, c, d])])


def held_by(bone: str, count: int) -> np.ndarray:
    """Weights of a net that hangs on one bone."""
    w = np.zeros((count, len(skeleton().names)))
    w[:, skeleton().index[bone]] = 1
    return w


def at_rest() -> np.ndarray:
    """Skinning matrices of the T-pose."""
    return np.broadcast_to(np.eye(4), (len(skeleton().names), 4, 4)).copy()
