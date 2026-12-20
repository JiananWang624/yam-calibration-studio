"""Temporary synthetic images, no hardware. Check end-to-end transform direction."""
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

from calibration.yam_calibrate import BOARD, Camera, FK, SERIAL, rigid, save_sample, solve


def render(cam, pose):
    board = BOARD.generateImage((1400,900))
    vertices = np.array([[0,0,0],[.28,0,0],[.28,.18,0],[0,.18,0]])
    pixels = cam.project(vertices @ pose[:3,:3].T + pose[:3,3])
    H = cv2.getPerspectiveTransform(np.float32([[0,0],[1400,0],[1400,900],[0,900]]),
                                   pixels.astype(np.float32))
    # Planar synthetic render approximates distortion at the four boundaries.
    gray = cv2.warpPerspective(board, H, (848,480), borderValue=235)
    return cv2.cvtColor(gray,cv2.COLOR_GRAY2BGR)


class Pipeline(unittest.TestCase):
    def test_candidate(self):
        fk = FK()
        q0 = fk.limits.mean(axis=1)
        rng = np.random.default_rng(404)
        with tempfile.TemporaryDirectory() as tmp:
            for side, serial in SERIAL.items():
                cam = Camera(serial)
                top = side == 'top'
                C = rigid(Rotation.from_rotvec([.18,-.1,.04]).as_matrix(), [-.14,-.09,.55])
                X = rigid(Rotation.from_rotvec([.1,.04,-.03]).as_matrix(), [.01,.015,.03])
                B = fk(q0)@X@C
                for i in range(6 if top else 21):
                    ts = (i+1)*100_000_000
                    kwargs = dict(serial=serial, clock='host_monotonic_ns', image_ns=np.int64(ts))
                    if not top:
                        q = q0 + rng.uniform(-.15,.15,6)
                        kwargs.update(q_rad=np.stack([q,q]), source='driver_joint_rad',
                                      joint_ns=np.array([ts-1000,ts+1000], dtype=np.int64))
                        C = np.linalg.inv(fk(q)@X) @ B
                    split = 'holdout' if i<3 else 'train'
                    save_sample(tmp, side, split, bgr=render(cam,C), **kwargs)
            report = solve(Path(tmp))
            for view in report['holdout'].values():
                self.assertTrue(view['median_le_5'], view)
            self.assertLess(np.linalg.norm(np.array(report['transforms_m']['left_base_T_right_base'])[:3,3]),.03)

