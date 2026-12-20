"""Offline camera diversity audit. --write regenerates the built-in diverse profile."""
import argparse
import copy
import json

import numpy as np
from scipy.spatial.transform import Rotation

from calibration import yam_calibrate as cal
from studio.motion import PERIOD, check_limits, trajectory
from studio.planner import ARMS, TEMPLATE, validate
from studio.workspace import check_dual


NEUTRAL = np.radians([0, 90, 90, 0, 0, 0])
DIVERSE = TEMPLATE.with_name('yam_diverse.json')


def angles(rotations):
    """Pairwise camera-frame rotation, viewing-axis change and optical-axis twist (degrees)."""
    rel = rotations[:, None].transpose(0, 1, 3, 2) @ rotations[None, :]
    degrees = lambda x: np.degrees(np.arccos(np.clip(x, -1, 1)))
    total = degrees((np.trace(rel, axis1=-1, axis2=-2) - 1) / 2)
    view = degrees(rel[..., 2, 2])
    twist = np.abs(np.degrees(np.arctan2(rel[..., 1, 0] - rel[..., 0, 1],
                                         rel[..., 0, 0] + rel[..., 1, 1])))
    return total, view, twist


class Views:
    def __init__(self, plan, side):
        self.side = side
        self.fk = cal.FK()
        self.cam = cal.Camera(cal.SERIAL[side])
        ref = plan['reference']
        self.base = np.eye(4) if side == 'left' else np.array(ref['left_base_T_right_base'])
        self.mount = np.array(ref[side + '_gripper_T_color'])
        self.world = np.array(plan['board_world'])
        self.corners = cal.BOARD.getChessboardCorners()

    def pose(self, deg):
        return self.base @ self.fk(np.radians(deg)) @ self.mount

    def projection(self, pose):
        c = np.linalg.inv(pose) @ self.world
        points = self.corners @ c[:3, :3].T + c[:3, 3]
        if points[:, 2].min() < .05:
            raise ValueError('Near or behind camera')
        uv = self.cam.project(points)
        visible = np.all((uv > [15, 15]) & (uv < [833, 465]), axis=1).sum()
        return int(visible), points.mean(axis=0).tolist()


def optimize(plan):
    """Training targets only. Keep held-out poses out of the sampling objective."""
    plan = copy.deepcopy(plan)
    rng = np.random.default_rng(185919)
    for side in ARMS:
        views = Views(plan, side)
        rows = [p for p in plan['steps'] if p['side'] == side and p['split'] == 'train']
        prev = NEUTRAL
        chosen = []
        for i, row in enumerate(rows):
            seed = np.array(row['degrees'])
            candidates = []
            for deg in np.vstack([seed, seed + rng.uniform(-1, 1, (120, 6))*[5, 5, 4, 14, 13, 24]]):
                try:
                    check_limits(deg.tolist())
                    pose = views.pose(deg)
                    visible, center = views.projection(pose)
                except ValueError:
                    continue
                if visible < 92 or not .23 < center[2] < .49:
                    continue
                if not chosen:
                    score = -np.linalg.norm(deg - seed)
                else:
                    rot, view, twist = (a[-1, :-1] for a in angles(np.array(chosen + [pose[:3, :3]])))
                    if min(rot) < 10 or view[-1] < 8:
                        continue
                    # Reward new orientations, tilt and roll without very long transitions.
                    travel = np.max(np.abs(deg - np.degrees(prev)))
                    score = (min(min(rot), 24) + min(min(view), 14)
                             + .6*min(twist[-1], 14) + .4*min(view[-1], 20)
                             - .6*travel + .12*visible)
                candidates.append((score, deg, pose, visible, center))
            for _, deg, pose, visible, center in sorted(candidates, key=lambda x: -x[0]):
                q = np.radians(deg)
                try:
                    check_dual(side, prev, q, NEUTRAL)
                except ValueError:
                    continue
                row.update(degrees=deg.tolist(), predicted_corners=visible, expected_center_m=center,
                           base_T_gripper=views.fk(q).tolist(), replacement=True)
                chosen.append(pose[:3, :3])
                prev = q
                break
            else:
                raise ValueError(f'No feasible training pose for {side} {i+1}')
    return plan


def audit(plan):
    validate(plan['steps'], {s: NEUTRAL for s in ARMS})
    for speed in (3, 15):
        prev = {s: NEUTRAL for s in ARMS}
        frames = 0
        for step in plan['steps']:
            side = step['side']
            q = np.radians(step['degrees'])
            frames += sum(1 for _ in trajectory(prev[side], q, speed))
            prev[side] = q
        print('nominal motion seconds at', speed, 'deg/s:', round(frames * PERIOD, 2))
    for side in ARMS:
        views = Views(plan, side)
        rows = [p for p in plan['steps'] if p['side'] == side and p['split'] != 'transit']
        q = np.array([p['degrees'] for p in rows])
        poses = np.array([views.pose(d) for d in q])
        visible = [views.projection(p)[0] for p in poses]
        train = poses[[p['split'] == 'train' for p in rows]]
        r = Rotation.from_matrix(train[:, :3, :3])
        axes = np.degrees((r.mean().inv() * r).as_rotvec())
        spreads = np.linalg.svd(axes - axes.mean(0), compute_uv=False)/np.sqrt(len(r))
        print(side, 'rotation RMS principal axes', spreads.round(1), 'min corners', min(visible))
        for key, pairwise in zip(('rotation', 'view', 'twist'), angles(r.as_matrix())):
            gap = np.diag(pairwise, 1)
            print(key, 'consecutive min/median/max', np.percentile(gap, [0,50,100]).round(1),
                  'overall max', round(pairwise.max(), 1))
        holdout = np.array([p['split'] == 'holdout' for p in rows])
        near = angles(poses[:, :3, :3])[0][holdout][:, ~holdout].min(axis=1)
        print('holdout nearest training', near.round(1))
        if np.min(np.max(np.abs(q[:, None] - q), axis=2) + 360*np.eye(len(q))) < 2.3:
            raise ValueError('Repeated pose')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    base = json.loads(TEMPLATE.read_text(encoding='utf8'))
    alternative = optimize(base) if args.write else json.loads(DIVERSE.read_text(encoding='utf8'))
    for path, plan in ((TEMPLATE, base), (DIVERSE, alternative)):
        print(path.name)
        audit(plan)
    if args.write:
        DIVERSE.write_text(json.dumps(alternative, indent=2), encoding='utf8')

