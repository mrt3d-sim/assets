import unittest

import numpy as np

from oc01.nets import Net, normals, pieces, rim, turned_normals, weld, without_scraps

from shapes_for_tests import ball, sheet


class Nets(unittest.TestCase):
    def test_a_cut_net_is_one_again_after_welding(self):
        p, tri = sheet(1, 5, 0)
        cut = p[tri].reshape(-1, 3)
        w = weld(cut, np.arange(len(cut)).reshape(-1, 3))
        self.assertEqual(len(w.p), 25)
        np.testing.assert_allclose(w.p[w.source], cut)
        np.testing.assert_allclose(w.mean(cut), w.p, atol=1e-12)

    def test_only_the_outline_of_a_sheet_is_open(self):
        p, tri = sheet(1, 5, 0)
        self.assertEqual(rim(tri, len(p)).sum(), 16)

    def test_normals_of_a_ball_point_away_from_its_middle(self):
        p, tri = ball(1, (0, 0, 0))
        w = weld(p, tri)
        self.assertGreater((normals(w.p, w.tri) * w.p).sum(1).min(), 0.999)

    def test_own_normals_turn_with_the_surface(self):
        p, tri = sheet(1, 5, 0)
        w = weld(p, tri)
        turned = p[:, [1, 0, 2]] * (-1, 1, 1)  # a quarter turn about z
        own = np.tile([0.0, 1, 0], (len(p), 1))
        np.testing.assert_allclose(turned_normals(w.p, turned[w.first], w, own), np.tile([-1.0, 0, 0], (len(p), 1)), atol=1e-9)

    def test_scraps_go_and_the_numbers_of_the_corners_stay_known(self):
        big, small = sheet(1, 9, 0), sheet(0.1, 3, 1)
        p = np.concatenate([small[0], big[0]])
        net = Net(p, np.zeros_like(p), p[:, :2], np.concatenate([small[1], big[1] + len(small[0])]))
        kept = without_scraps(net, 60)
        self.assertEqual(len(kept.tri), len(big[1]))
        np.testing.assert_array_equal(p[kept.source], kept.p)
        self.assertEqual(len(set(pieces(net.tri, len(p)))), 2)


if __name__ == "__main__":
    unittest.main()
