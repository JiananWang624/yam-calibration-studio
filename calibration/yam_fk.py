"""Kinematics only. q is six *driver-frame* radians, never raw register values."""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

MODEL = Path(__file__).resolve().parent.parent / 'config/robot/20261219T134812Z--model.json'


class FK:
    def __init__(self, path=MODEL):
        self.path = Path(path)
        self.model = json.loads(self.path.read_text(encoding='utf8'))
        m = self.model
        if (m['frame'] != 'base_T_gripper' or m['arm'] != 'YAM'
                or m['gripper'] != 'LINEAR_4310'
                or m['joint_names'] != [f'joint{i}' for i in range(1, 7)]):
            raise ValueError('Wrong YAM model or frame convention')
        self.limits = np.array(m['limits_rad'])
        self.axes, self.anchors = np.array(m['axes']), np.array(m['anchors_m'])
        self.home = np.array(m['home'])
        if len(m['reference']) < 19:
            raise ValueError('Missing MuJoCo reference poses')
        errors = [np.max(np.abs(self(row['q_rad'])-row['T'])) for row in m['reference']]
        self.error = float(np.max(errors))
        if not self.error < 1e-9:
            raise ValueError(f'FK mismatch against MuJoCo: {self.error}')

    def __call__(self, q):
        q = np.asarray(q, dtype=float)
        if q.shape != (6,) or not np.isfinite(q).all():
            raise ValueError('Expected exactly six finite joint angles in radians')
        bad = np.flatnonzero((q < self.limits[:, 0]) | (q > self.limits[:, 1]))
        if bad.size:
            raise ValueError(f'Outside model limits: joint(s) {bad+1}; check units and zero offsets')
        return self._chain(q)

    def _chain(self, q):
        """Math only. Caller must check limits. Used by offline diagnostics."""
        result = np.eye(4)
        for angle, axis, anchor in zip(q, self.axes, self.anchors):
            R = Rotation.from_rotvec(angle * axis).as_matrix()
            step = np.eye(4)
            step[:3, :3] = R
            step[:3, 3] = anchor - R @ anchor
            result = result @ step
        return result @ self.home


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--model', type=Path, default=MODEL)
    cli.add_argument('--q', nargs=6, type=float)
    cli.add_argument('--state', nargs=14, type=float, help='RealYamDriver left 7 then right 7')
    args = cli.parse_args()
    fk = FK(args.model)
    print('MuJoCo references:', len(fk.model['reference']), 'max abs error:', fk.error)
    if args.q:
        print(fk(args.q))
    if args.state:
        for arm, i in [('left', 0), ('right', 7)]:
            print(arm, 'base_T_gripper', fk(args.state[i:i+6]))

