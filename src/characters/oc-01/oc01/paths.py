"""Where the originals and the results of every step lie. Neither is part of the repository."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[4]
WORK = Path(os.environ.get("OC01_WORK", REPO / "work" / "oc-01"))


def originals() -> Path:
    """The folder with his models, Blender files and recordings. No default inside the repository: `make clean` would delete them."""
    if "OC01_ORIGINALS" not in os.environ:
        raise SystemExit("OC01_ORIGINALS must name the folder with the originals")
    return Path(os.environ["OC01_ORIGINALS"])


def save(path: Path, **arrays: np.ndarray) -> None:
    """Writes a result whole or not at all, so that a run can be stopped at any moment and started again."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.stem}.npz")
    np.savez(part, **arrays)
    part.replace(path)


def load(path: Path) -> dict[str, np.ndarray]:
    with np.load(path) as file:
        return dict(file)


def picture(name: str, kind: str) -> Path:
    """A finished picture of a part. kind: colour, surface (shade, roughness, metal) or relief."""
    return WORK / "looks" / f"{name}.{kind}.png"


def older(result: Path, *sources: Path) -> bool:
    """True when a result is missing or was made before one of the files it is made from."""
    return not result.exists() or any(s.stat().st_mtime > result.stat().st_mtime for s in sources)
