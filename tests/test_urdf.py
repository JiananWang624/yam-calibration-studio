"""Check the visualization model independently of the calibration FK solver."""
import json
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

import numpy as np
from scipy.spatial.transform import Rotation

from calibration.yam_fk import MODEL


ROOT = Path(__file__).resolve().parents[1] / 'config/robot'
NAME = 'yam_station_linear_4310_d405'
URDF = ROOT / 'station' / NAME / (NAME + '.urdf')


def base_to_gripper(joints, side, q):
    result = np.eye(4)
    parent = side + '_base'
    for index, angle in enumerate(q, 1):
        joint = joints[f'{side}_joint{index}']
        if joint.get('type') != 'revolute' or joint.find('parent').get('link') != parent:
            raise ValueError('Broken arm chain at ' + joint.get('name'))
        parent = joint.find('child').get('link')
        origin = joint.find('origin')
        xyz = np.fromstring(origin.get('xyz'), sep=' ')
        rpy = np.fromstring(origin.get('rpy'), sep=' ')
        axis = np.fromstring(joint.find('axis').get('xyz'), sep=' ')
        # URDF uses fixed-axis roll, pitch, yaw followed by rotation in joint coordinates.
        rotation = Rotation.from_euler('xyz', rpy) * Rotation.from_rotvec(axis * angle)
        step = np.eye(4)
        step[:3, :3] = rotation.as_matrix()
        step[:3, 3] = xyz
        result = result @ step
    if parent != side + '_gripper':
        raise ValueError('Unexpected terminal link: ' + parent)
    return result


class StationModel(unittest.TestCase):
    def test_station_spacing(self):
        station = json.loads((ROOT.parent / 'station.json').read_text(encoding='utf8'))
        joint = ET.parse(URDF).find("joint[@name='right_base_joint']")
        self.assertEqual(joint.find('parent').get('link'), 'left_base')
        self.assertEqual(joint.find('child').get('link'), 'right_base')
        self.assertEqual(joint.find('origin').get('xyz').split(), ['0', '-0.61', '0'])
        self.assertAlmostEqual(-station['base_spacing_mm']/1000, -.515)

    def test_meshes(self):
        meshes = ET.parse(URDF).findall('.//mesh')
        self.assertTrue(meshes)
        for mesh in meshes:
            path = (URDF.parent / mesh.attrib['filename']).resolve()
            self.assertTrue(path.is_relative_to(ROOT))
            self.assertGreater(path.stat().st_size, 84, str(path))

    def test_both_base_frames(self):
        joints = {j.attrib['name']: j for j in ET.parse(URDF).findall('joint')}
        rows = json.loads(MODEL.read_text(encoding='utf8'))['reference']
        self.assertGreaterEqual(len(rows), 19)
        for side in ('left', 'right'):
            with self.subTest(side=side):
                actual = np.stack([base_to_gripper(joints, side, r['q_rad']) for r in rows])
                expected = np.array([r['T'] for r in rows])
                dp = np.linalg.norm(actual[:, :3, 3] - expected[:, :3, 3], axis=1)
                dr = Rotation.from_matrix(actual[:, :3, :3]) * Rotation.from_matrix(expected[:, :3, :3]).inv()
                # Rounded URDF RPY values differ from MuJoCo's quaternion encoding.
                self.assertLess(dp.max(), 1e-5)
                self.assertLess(dr.magnitude().max(), 2e-5)
