import unittest

import numpy as np
from shapes_for_tests import sheet

from oc01.nets import areas, normals
from oc01.simplify import fewer, lighter


class Simplify(unittest.TestCase):
    def setUp(self):
        self.p, self.tri = sheet(1.0, 20, 0.0)

    def test_same_corners_fewer_triangles(self):
        n = normals(self.p, self.tri)
        left = fewer(self.p, n, self.tri, 100)
        self.assertLessEqual(len(left), 100)
        self.assertLess(left.max(), len(self.p))
        self.assertAlmostEqual(areas(self.p, left).sum(), areas(self.p, self.tri).sum(), places=5)

    def test_nothing_to_do(self):
        self.assertIs(fewer(self.p, self.p, self.tri, len(self.tri)), self.tri)

    def test_locked_corners_stay(self):
        locked = self.p[:, 0] < self.p[:, 0].mean()
        p, tri = lighter(self.p + np.random.default_rng(1).normal(0, 1e-3, self.p.shape), self.tri, locked, 300)
        self.assertLess(len(tri), len(self.tri))
        self.assertTrue(set(np.flatnonzero(locked)) <= set(tri.ravel()))


if __name__ == "__main__":
    unittest.main()
