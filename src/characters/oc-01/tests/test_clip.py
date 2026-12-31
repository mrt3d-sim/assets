import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from oc01 import clip, turns
from oc01.skeleton import JOINTS, skeleton


def swinging_arm(pictures: int = 21, seconds: float = 1.0) -> clip.Clip:
    """A loop in which the left upper arm swings to both sides by 30 degrees."""
    s = skeleton()
    q = np.repeat(s.turns[None], pictures, 0)
    times = np.linspace(0, seconds, pictures)
    bone, parent = "upperarm_l", "clavicle_l"
    for i, t in enumerate(times):
        q[i, s.index[bone]] = turns.quaternion(s.axes[parent].T @ turns.about((1, 0, 0), 30 * np.sin(2 * np.pi * t / seconds)) @ s.axes[bone])
    still = np.zeros((pictures, 3))
    return clip.Clip("swing", times, s.with_helpers(q), np.tile(JOINTS["pelvis"], (pictures, 1)), np.zeros(3), True, still, still[:, 0], {"beat": 0.5})


class TestClip(unittest.TestCase):
    def test_a_time_between_two_pictures_is_between_them(self):
        c = swinging_arm()
        q, hip = c.at(0.025)
        i = skeleton().index["upperarm_l"]
        self.assertAlmostEqual(turns.degrees(q[i], c.turns[0, i]), turns.degrees(q[i], c.turns[1, i]), places=4)
        np.testing.assert_allclose(hip, JOINTS["pelvis"])

    def test_the_end_of_a_loop_is_its_start(self):
        c = swinging_arm()
        self.assertLess(turns.degrees(c.at(c.seconds)[0], c.at(0)[0]).max(), 1e-4)

    def test_the_mean_of_a_swing_is_its_middle(self):
        c = swinging_arm()
        q, _ = c.mean()
        self.assertLess(turns.degrees(q, skeleton().turns).max(), 0.5)

    def test_what_is_written_is_read_again(self):
        c = swinging_arm()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(clip, "WORK", Path(folder)):
            c.write("final")
            again = clip.read("swing", "final")
            self.assertEqual(clip.names("final"), ["swing"])
        np.testing.assert_allclose(again.turns, c.turns, atol=1e-12)
        self.assertEqual((again.notes, again.loop, again.seconds), (c.notes, True, 1.0))


if __name__ == "__main__":
    unittest.main()
