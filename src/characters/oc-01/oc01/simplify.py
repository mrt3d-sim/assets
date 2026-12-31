"""Fewer triangles, with meshoptimizer (simplify.ts).

`fewer` leaves every corner where it is, so pictures, weights and moving shapes stay valid; `lighter` may move the corners that are not locked.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import numpy as np

SCRIPT = Path(__file__).parents[1] / "simplify.ts"


def _run(p: np.ndarray, tri: np.ndarray, target: int, attributes: np.ndarray, weights: list[float], locked: np.ndarray, moves: bool, crosses: bool) -> tuple[np.ndarray, np.ndarray]:
    with tempfile.TemporaryDirectory() as folder:
        source, result = Path(folder, "in"), Path(folder, "out")
        head = np.array([len(p), len(tri), attributes.shape[1], target, moves, crosses], np.uint32)
        parts = (head, p.astype(np.float32), attributes.astype(np.float32), np.array(weights, np.float32), tri.astype(np.uint32), locked.astype(np.uint8))
        source.write_bytes(b"".join(a.tobytes() for a in parts))
        subprocess.run(["node", SCRIPT, source, result], check=True)
        data = result.read_bytes()
    count = int(np.frombuffer(data, np.uint32, 1)[0])
    left = np.frombuffer(data, np.uint32, count * 3, 4).reshape(-1, 3).astype(np.int64)
    return left, np.frombuffer(data, np.float32, -1, 4 + 12 * count).reshape(-1, 3).astype(float)


def fewer(
    p: np.ndarray, n: np.ndarray, tri: np.ndarray, target: int, uv: np.ndarray | None = None, *,
    bend: float = 0.3, cut: float = 0.35, detail: np.ndarray | None = None, crosses: bool = False,
) -> np.ndarray:  # fmt: skip
    """About `target` triangles on the same corners.

    bend: how much a turned direction of the surface counts beside a changed place; cut: the same for a shifted picture (only with `uv`);
    detail: other places to measure by, larger where more triangles shall stay; crosses: a cut in the picture may be closed.
    """
    if len(tri) <= target:
        return tri
    attributes, weights = [n], [bend] * 3
    if uv is not None:
        attributes.append(uv)
        weights += [cut] * 2
    return _run(p if detail is None else detail, tri, target, np.concatenate(attributes, 1), weights, np.zeros(len(p)), False, crosses)[0]


def lighter(p: np.ndarray, tri: np.ndarray, locked: np.ndarray, target: int) -> tuple[np.ndarray, np.ndarray]:
    """Places and triangles of a net of about `target` triangles; locked corners stay exactly where they are."""
    left, moved = _run(p, tri, target, np.zeros((len(p), 0)), [], locked, True, False)
    return np.where(locked[:, None], p, moved), left
