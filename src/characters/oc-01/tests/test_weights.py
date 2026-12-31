import unittest

import numpy as np

from oc01.skeleton import JOINTS, skeleton
from oc01.weights import _of_a_top, _shoe, arms, blended, bone, only, spread, stiff

SIDEWAYS = np.linspace(0.15, 0.75, 121)
ARM = np.column_stack([SIDEWAYS, np.full(121, JOINTS["upperarm_l"][1]), np.zeros(121)])


def along_the_arm() -> np.ndarray:
    """An arm whose weights go over from the upper to the lower bone within 8 cm."""
    below = np.clip((SIDEWAYS - JOINTS["lowerarm_l"][0]) / 0.08 + 0.5, 0, 1)
    return stiff(121, upperarm_l=1 - below, lowerarm_l=below)


class TestArms(unittest.TestCase):
    def test_no_weight_is_lost_or_won(self):
        for firm in (0, 0.5):
            out = arms(ARM, along_the_arm(), firm)
            np.testing.assert_allclose(out.sum(1), 1, atol=1e-6)
            self.assertGreaterEqual(out.min(), 0)

    def test_the_elbow_turns_by_half_and_firm_makes_that_zone_wider(self):
        soft, firm = (arms(ARM, along_the_arm(), f)[:, bone("elbow_l")] for f in (0, 0.5))
        self.assertGreater(soft.max(), 0.94)
        self.assertGreater(firm.sum(), soft.sum() * 1.1)

    def test_the_twist_goes_on_along_each_part(self):
        out = arms(ARM, along_the_arm())
        near_shoulder = np.argmin(np.abs(SIDEWAYS - JOINTS["upperarm_l"][0]))
        near_wrist = np.argmin(np.abs(SIDEWAYS - JOINTS["hand_l"][0]))
        self.assertAlmostEqual(out[near_shoulder, bone("upperarm_twist_01_l")], 1, places=1)
        self.assertAlmostEqual(out[near_wrist, bone("lowerarm_twist_02_l")], 1, places=1)


class TestTools(unittest.TestCase):
    def test_evening_leaves_legs_apart(self):
        x = np.concatenate([np.linspace(-0.10, -0.012, 45), np.linspace(0.012, 0.10, 45)])
        p = np.column_stack([x, np.zeros(90), np.zeros(90)])
        w = stiff(90, thigh_r=(x < 0) * 1.0, thigh_l=(x > 0) * 1.0)
        mixed, apart = spread(p, w, 0.045, 6), spread(p, w, 0.045, 6, side=x)
        left = bone("thigh_l")
        self.assertGreater(mixed[x < 0, left].max(), 0.2)
        self.assertLess(apart[x < 0, left].max(), mixed[x < 0, left].max() / 2)
        np.testing.assert_allclose(apart.sum(1), 1, atol=1e-6)

    def test_what_other_bones_had_goes_to_one(self):
        out = only(stiff(3, thigh_l=0.4, pelvis=0.6), ["pelvis", "spine_01"], "spine_01")
        np.testing.assert_allclose(out[:, [bone("pelvis"), bone("spine_01"), bone("thigh_l")]], np.tile([0.6, 0.4, 0], (3, 1)), atol=1e-6)

    def test_a_top_does_not_go_with_legs_or_fingers(self):
        p = np.array([[0.1, 1.1, 0], [0.5, 1.45, 0]])
        out = _of_a_top(p, stiff(2, thigh_l=0.5, index_02_l=0.5))
        self.assertEqual(out[:, [bone("thigh_l"), bone("index_02_l")]].max(), 0)
        np.testing.assert_allclose(out[0, [bone("pelvis"), bone("upperarm_l"), bone("lowerarm_l")]], [0.5, 0.25, 0], atol=1e-6)
        np.testing.assert_allclose(out[1, [bone("pelvis"), bone("lowerarm_l")]], [0.5, 0.5], atol=1e-6)

    def test_a_shoe_goes_with_toes_foot_and_shaft(self):
        p = np.array([[0.15, 0.05, 0.16], [0.15, 0.06, -0.03], [0.15, 0.23, -0.04]])
        out = _shoe(p, "_l")
        self.assertEqual([skeleton().names[i] for i in out.argmax(1)], ["ball_l", "foot_l", "calf_l"])
        np.testing.assert_allclose(out.sum(1), 1, atol=1e-6)

    def test_blending(self):
        a, b = stiff(2, head=1), stiff(2, neck_01=1)
        np.testing.assert_allclose(blended(a, b, np.array([0, 0.25]))[:, bone("neck_01")], [0, 0.25])


if __name__ == "__main__":
    unittest.main()
