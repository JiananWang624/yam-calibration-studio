"""Offline checks. Never opens a camera or CAN bus."""
import unittest
import numpy as np
from scipy.spatial.transform import Rotation

from calibration.yam_calibrate import BOARD, Camera, FK, SERIAL, fit, joints, rigid, validate


def T(r, t):
    return rigid(Rotation.from_rotvec(r).as_matrix(), t)


class TestYam(unittest.TestCase):
    def test_fk(self):
        fk = FK()
        self.assertLess(fk.error, 1e-9)
        for q in [[0]*7, [np.nan]*6, [0, -1, 0, 0, 0, 0]]:
            with self.assertRaises(ValueError):
                fk(q)

    def test_time(self):
        ts = np.array([1, 10_000_001], dtype=np.int64)
        q = np.array([[0.]*6, [.001]*6])
        np.testing.assert_allclose(joints(ts,q,5_000_001), .0005)
        for t, values, stamp in [(ts,q,0), (ts[::-1],q,3), (ts*3,q,4), (ts,q*4,5000)]:
            with self.assertRaises(ValueError):
                joints(t, values, stamp)

    def test_bimanual(self):
        fk = FK()
        rng = np.random.default_rng(33)
        L = T([.1, -.2, .3], [.32,.15,.04])
        D = T([0,0,2.9], [.62,.03,0])
        recovered = {}
        for side, B in [('left',L), ('right',np.linalg.inv(D)@L)]:
            X = T(rng.uniform(-.2,.2,3), [.06,-.01,.04])
            rows = []
            for q in rng.uniform(*fk.limits.T, size=(20,6)):
                G = fk(q)
                rows.append(dict(G=G, C=np.linalg.inv(G@X)@B))
            est, base = fit(rows)
            np.testing.assert_allclose(est, X, atol=1e-8)
            np.testing.assert_allclose(base, B, atol=1e-8)
            recovered[side] = base
            with self.assertRaises(ValueError):
                fit([rows[0]]*16)
            camera = Camera(SERIAL[side])
            hold = []
            for a in [.1,.2,.3]:
                C = T([a,-.1,.1],[-.14,-.09,.45])
                points = BOARD.getChessboardCorners() @ C[:3,:3].T + C[:3,3]
                pixels = camera.project(points)
                hold.append(dict(G=B@np.linalg.inv(C)@np.linalg.inv(X),
                                 ids=list(range(104)), pixels=pixels))
            self.assertLess(validate(hold,est,base,camera)['median_px'], 1e-5)
            for row in hold:
                row['pixels'] += 10
            self.assertFalse(validate(hold,est,base,camera)['median_le_5'])
        np.testing.assert_allclose(recovered['left']@np.linalg.inv(recovered['right']), D, atol=1e-8)


if __name__ == '__main__':
    unittest.main()

