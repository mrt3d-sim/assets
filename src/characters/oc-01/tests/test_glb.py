import tempfile
import unittest
from pathlib import Path

import numpy as np

from oc01.glb import Writer, numbers, read, read_net, strongest
from oc01.nets import Net, normals
from oc01.skeleton import JOINTS, skeleton

from shapes_for_tests import ball, held_by


class TestGlb(unittest.TestCase):
    def setUp(self):
        p, tri = ball(0.1, tuple(JOINTS["head"]), 8, 12)
        self.net = Net(p, normals(p, tri), np.zeros((len(p), 2)), tri)
        s = skeleton()
        g = Writer()
        g.bones(s.names, s.parent, s.axes, JOINTS)
        g.doc["materials"].append({"name": "skin"})
        way = np.tile([0, 0.02, 0], (len(p), 1))
        g.part("ball", self.net, held_by("head", len(p)), 0, {"up": (way, way * 0)})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ball.glb"
            g.save(path)
            self.size = path.stat().st_size
            self.doc, self.data = read(path)
            self.again = read_net(path)

    def test_a_net_that_is_written_is_read_again(self):
        np.testing.assert_allclose(self.again.p, self.net.p, atol=1e-7)
        np.testing.assert_array_equal(self.again.tri, self.net.tri)

    def test_the_bones_stand_where_they_should(self):
        place = {}
        for i, node in enumerate(self.doc["nodes"]):
            for child in node.get("children", []):
                place[child] = i
        self.assertEqual(self.doc["nodes"][place[self.doc["skins"][0]["skeleton"]]]["name"], "Armature")
        unbind = numbers(self.doc, self.data, self.doc["skins"][0]["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
        head = [self.doc["nodes"][i]["name"] for i in self.doc["skins"][0]["joints"]].index("head")
        np.testing.assert_allclose(np.linalg.inv(unbind[head].astype(float))[:3, 3], JOINTS["head"], atol=1e-6)

    def test_a_shape_keeps_its_way(self):
        target = self.doc["meshes"][0]["primitives"][0]["targets"][0]
        way = numbers(self.doc, self.data, target["POSITION"]) / 32767
        np.testing.assert_allclose(way, np.tile([0, 0.02, 0], (len(way), 1)), atol=2e-5)
        self.assertIn("KHR_mesh_quantization", self.doc["extensionsRequired"])


class TestStrongest(unittest.TestCase):
    def test_four_shares_make_a_whole(self):
        w = np.random.default_rng(2).random((50, 9))
        bones, shares = strongest(w)
        self.assertTrue((shares.sum(1, dtype=int) == 255).all())
        np.testing.assert_array_equal(bones[:, 0], w.argmax(1))


if __name__ == "__main__":
    unittest.main()
