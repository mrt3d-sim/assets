import unittest

import numpy as np

from oc01 import turns
from oc01.skeleton import HELPERS, JOINTS, SIDES, skeleton, skinned

from shapes_for_tests import held_by


def bent(bone: str, axis: tuple[float, float, float], angle: float) -> np.ndarray:
    """The T-pose with one bone turned about an axis of the world."""
    s = skeleton()
    q = s.turns.copy()
    q[s.index[bone]] = turns.quaternion(s.axes[s.parent[bone]].T @ turns.about(axis, angle) @ s.axes[bone])
    return s.with_helpers(q)


def turned(world: np.ndarray, bone: str) -> float:
    """Degrees between a bone and the same bone in the T-pose."""
    s = skeleton()
    return float(turns.degrees(turns.quaternion(world[s.index[bone]][:3, :3] @ s.axes[bone].T), turns.NO_TURN))


class TestTurns(unittest.TestCase):
    def test_matrix_and_quaternion_are_the_same_turn(self):
        q = np.random.default_rng(1).normal(size=(50, 4))
        q /= np.linalg.norm(q, axis=1, keepdims=True)
        self.assertLess(turns.degrees(turns.quaternion(turns.matrix(q)), q).max(), 1e-4)
        np.testing.assert_allclose(turns.matrix(turns.product(q[0], q[1])), turns.matrix(q[0]) @ turns.matrix(q[1]), atol=1e-12)

    def test_half_way_between_two_turns(self):
        a, b = turns.quaternion(turns.about((0, 1, 0), 10)), turns.quaternion(turns.about((0, 1, 0), 50))
        self.assertAlmostEqual(turns.degrees(turns.between(a, -b, 0.5), turns.quaternion(turns.about((0, 1, 0), 30))), 0, places=4)


class TestSkeleton(unittest.TestCase):
    def test_at_rest_nothing_moves(self):
        s = skeleton()
        world = s.world(s.turns)
        np.testing.assert_allclose(s.skinning(world), np.broadcast_to(np.eye(4), world.shape), atol=1e-8)
        self.assertLessEqual(len(s.names), 90)

    def test_both_sides_are_mirror_images(self):
        for name, place in JOINTS.items():
            if name.endswith("_l"):
                np.testing.assert_allclose(JOINTS[name[:-2] + "_r"], place * (-1, 1, 1))

    def test_a_twisted_hand_turns_the_forearm_little_by_little(self):
        s = skeleton()
        along = JOINTS["hand_l"] - JOINTS["lowerarm_l"]
        world = s.world(bent("hand_l", tuple(along), 80))
        angle = [turned(world, b) for b in ("lowerarm_l", "lowerarm_twist_01_l", "lowerarm_twist_02_l")]
        np.testing.assert_allclose(angle, [0, 40, 80], atol=0.01)

    def test_the_elbow_bone_bends_by_half(self):
        s = skeleton()
        world = s.world(bent("lowerarm_l", (0, 1, 0), -90))
        self.assertAlmostEqual(turned(world, "elbow_l"), 45, places=3)

    def test_helper_bones_sit_on_their_limb(self):
        for side in SIDES:
            for name in ("upperarm_twist_02", "lowerarm_twist_01"):
                h = HELPERS[name + side]
                np.testing.assert_allclose(JOINTS[name + side], (JOINTS[h.start] + JOINTS[h.end]) / 2)

    def test_a_corner_goes_with_its_bone(self):
        s = skeleton()
        finger = JOINTS["middle_03_l"][None]
        moved, _ = skinned(finger, held_by("hand_l", 1), s.skinning(s.world(bent("upperarm_l", (0, 0, 1), -90))))
        self.assertAlmostEqual(np.linalg.norm(moved - JOINTS["upperarm_l"]), np.linalg.norm(finger - JOINTS["upperarm_l"]), places=7)
        self.assertLess(moved[0, 1], JOINTS["upperarm_l"][1] - 0.6)


if __name__ == "__main__":
    unittest.main()
