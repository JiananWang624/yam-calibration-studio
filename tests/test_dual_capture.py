"""Verify simultaneous candidate capture on synthetic views without a robot."""
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from calibration.yam_preview import Dataset
from calibration.yam_calibrate import FK, SERIAL, Camera, rigid
from test_calibration_pipeline import render


class DualCapture(unittest.TestCase):
    def test_views(self):
        q = FK().limits.mean(axis=1).tolist()+[.5]
        with tempfile.TemporaryDirectory() as tmp:
            session = Dataset(Path(tmp))
            for side, serial in SERIAL.items():
                image = render(Camera(serial), rigid(np.eye(3),[-.14,-.09,.55]))
                sync = dict(image_ns=100000000, bracket=[
                    [1,93000000,98000000,q], [1,102000000,108000000,q]])
                info = dict(serial=serial, sync=sync, board={'rms_px':.3})
                def item():
                    return info,time.monotonic(),None,image,np.zeros((480,848),np.uint16)
                if side != 'top':
                    sync['issue'] = 'joints'
                    session.add(side,'train',item())
                    self.assertEqual(session.count[side]['train'],0)
                    del sync['issue']
                session.add(side,'train',item())
                self.assertEqual(session.count[side]['train'],1)
                with np.load(next((Path(tmp)/side/'train').glob('*.npz'))) as sample:
                    self.assertEqual(sample['depth_z16'].shape,(480,848))
                    self.assertFalse(sample['sync_verified'])
                session.add(side,'holdout',item())
                self.assertEqual(session.count[side]['holdout'],0)
                if side != 'top':
                    sync['image_ns'] += 1
                    session.add(side,'holdout',item())
                    self.assertEqual(session.count[side]['holdout'],0)
