"""A movement: the turns of his bones and the way of his hip over time.

A clip that loops stays in place and says how fast he goes (`velocity`); one that happens once carries its way (`way`, `heading`) with it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from .paths import WORK, load, save
from .skeleton import skeleton
from .turns import between

STAGES = ("recorded", "clear", "final")
"""recorded: as it comes from the recording; clear: arms kept off trunk and trousers; final: kept off the finished cloth of every top."""


@dataclass
class Clip:
    name: str
    times: np.ndarray
    turns: np.ndarray
    """pictures x bones x 4"""
    hip: np.ndarray
    """pictures x 3, seen from the root"""
    velocity: np.ndarray
    """metres a second, while the clip loops"""
    loop: bool
    way: np.ndarray
    heading: np.ndarray
    """radians about the upright axis"""
    notes: dict = field(default_factory=dict)

    @property
    def seconds(self) -> float:
        return float(self.times[-1])

    def at(self, t: float) -> tuple[np.ndarray, np.ndarray]:
        """Turns of all bones and place of the hip at a time."""
        i = int(np.clip(np.searchsorted(self.times, t) - 1, 0, len(self.times) - 2))
        share = float(np.clip((t - self.times[i]) / (self.times[i + 1] - self.times[i]), 0, 1))
        return between(self.turns[i], self.turns[i + 1], share), self.hip[i] * (1 - share) + self.hip[i + 1] * share

    def skinning(self, t: float) -> np.ndarray:
        s = skeleton()
        return s.skinning(s.world(*self.at(t)))

    def mean(self, pictures: int = 24) -> tuple[np.ndarray, np.ndarray]:
        """The pose in the middle of all its poses."""
        poses = [self.at(self.seconds * i / pictures) for i in range(pictures)]
        q = np.array([p[0] for p in poses])
        q = np.where((q * q[:1]).sum(-1, keepdims=True) < 0, -q, q).mean(0)
        return q / np.linalg.norm(q, axis=1, keepdims=True), np.mean([p[1] for p in poses], 0)

    def with_turns(self, turns: np.ndarray) -> Clip:
        return replace(self, turns=skeleton().with_helpers(turns))

    def write(self, stage: str) -> None:
        save(
            path(self.name, stage), times=self.times, turns=self.turns, hip=self.hip, velocity=self.velocity, loop=np.array(self.loop),
            way=self.way, heading=self.heading, notes=np.array(json.dumps(self.notes)),
        )  # fmt: skip


def path(name: str, stage: str) -> Path:
    return WORK / "clips" / stage / f"{name}.npz"


def read(name: str, stage: str) -> Clip:
    d = load(path(name, stage))
    d["turns"] = skeleton().with_helpers(d["turns"])
    return Clip(name, loop=bool(d.pop("loop")), notes=json.loads(str(d.pop("notes"))), **d)


def names(stage: str) -> list[str]:
    """All clips of a stage; those that begin with _ are photo poses and take their own way."""
    return sorted(f.stem for f in (WORK / "clips" / stage).glob("*.npz") if f.name[0] not in "._")
