"""Offline fixed-board calibration. No robot connection or deployment."""
import argparse
import hashlib
import json
from pathlib import Path
from io import BytesIO

import numpy as np
from scipy.spatial.transform import Rotation

from calibration.yam_charuco import BOARD, Camera, ROOT
from calibration.yam_fk import FK, MODEL

SERIAL = {'left': '262622270090', 'right': '128422272457', 'top': '262522072199'}


def rigid(R, t):
    T = np.eye(4)
    T[:3, :3] = R
    T[:3, 3] = np.ravel(t)
    if not np.isfinite(T).all() or not np.allclose(R.T @ R, np.eye(3), atol=1e-7) or np.linalg.det(R) < 0:
        raise ValueError('Invalid rigid transform')
    return T


def mean(transforms):
    a = np.stack(transforms)
    return rigid(Rotation.from_matrix(a[:, :3, :3]).mean().as_matrix(), a[:, :3, 3].mean(axis=0))


def joints(times, q, image_ns):
    if (times.shape != (2,) or times.dtype != np.int64 or q.shape != (2, 6)
            or not np.isfinite(q).all() or not 0 < times[0] <= image_ns <= times[1]
            or not 0 < times[1]-times[0] <= 20_000_000):
        raise ValueError('Need two ordered driver observations bracketing the image within 20 ms')
    if np.max(np.abs(q[1]-q[0])) > .002:
        raise ValueError('Not stationary: observed joint change exceeds 0.002 rad')
    return q[0]+(q[1]-q[0])*((image_ns-times[0])/(times[1]-times[0]))


def save_sample(folder, side, split, **arrays):
    """Validate a static observation before committing the original arrays."""
    if side not in SERIAL or split not in ('train', 'holdout'):
        raise ValueError('Choose left/right/top and train/holdout')
    buf = BytesIO()
    np.savez_compressed(buf, **arrays)
    buf.seek(0)
    obs = load(buf, FK(), side, Camera(SERIAL[side]))
    target = Path(folder)/side/split/f"{obs['stamp']}.npz"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('xb') as out:
        out.write(buf.getvalue())
    return target


def load(path, fk, side, camera):
    with np.load(path, allow_pickle=False) as a:
        if str(a['serial']) != SERIAL[side] or str(a['clock']) != 'host_monotonic_ns':
            raise ValueError('Camera identity or clock mismatch')
        if a['image_ns'].dtype != np.int64 or a['image_ns'].shape or int(a['image_ns']) <= 0:
            raise ValueError('Invalid image timestamp')
        stamp = int(a['image_ns'])
        rgb = a['bgr']
        if rgb.dtype != np.uint8 or rgb.shape != (480,848,3):
            raise ValueError('Expected original 848x480 BGR8 frame')
        obs = camera.annotate(rgb.copy(), include_points=True)
        if 'pixels' not in obs or obs['rms_px'] > 2:
            raise ValueError('Need >=6 noncollinear corners and PnP RMS <=2 px')
        obs['C'] = rigid(Rotation.from_rotvec(obs['rvec_rad']).as_matrix(), obs['tvec_m'])
        obs['stamp'] = stamp
        if side != 'top':
            if str(a['source']) != 'driver_joint_rad':
                raise ValueError('Only verified driver-frame radians accepted')
            times, q = a['joint_ns'], a['q_rad']
            interp = joints(times, q, stamp)
            fk(q[0])
            fk(q[1])
            obs['G'] = fk(interp)
        return obs


def fit(rows):
    if len(rows) < 15:
        raise ValueError('Need at least 15 training poses per wrist')
    G, C = (np.stack([r[key] for r in rows]) for key in ['G','C'])
    for poses in (G, C):
        rot = Rotation.from_matrix(poses[:, :3, :3])
        span = np.linalg.svd((rot[0].inv()*rot).as_rotvec(), compute_uv=False)
        if span[1] < .15:
            raise ValueError('Insufficient motion about independent axes')
    # Park-Martin: G_i X C_i = G_j X C_j, hence A X = X D.
    i, j = np.triu_indices(len(rows), 1)
    A = np.linalg.inv(G[j]) @ G[i]
    D = C[j] @ np.linalg.inv(C[i])
    a = Rotation.from_matrix(A[:, :3, :3]).as_rotvec()
    d = Rotation.from_matrix(D[:, :3, :3]).as_rotvec()
    # Exclude rotations whose principal log has a sign ambiguity near pi.
    keep = np.maximum(np.linalg.norm(a,axis=1), np.linalg.norm(d,axis=1)) < np.pi-.01
    U, s, Vt = np.linalg.svd(a[keep].T @ d[keep])
    if s[1] < 1e-6:
        raise ValueError('Unobservable hand-eye rotation')
    R = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
    lhs = (A[:, :3, :3] - np.eye(3)).reshape(-1,3)
    rhs = (D[:, :3, 3] @ R.T - A[:, :3, 3]).ravel()
    t, _, rank, _ = np.linalg.lstsq(lhs, rhs, rcond=None)
    if rank != 3:
        raise ValueError('Unobservable hand-eye translation')
    X = rigid(R, t)
    return X, mean(G @ X @ C)


def validate(rows, X, B, camera):
    if len(rows) < 3:
        raise ValueError('Need at least 3 held-out views per camera')
    errors = []
    for r in rows:
        # Predict from training and FK, never from this view's PnP.
        T = np.linalg.inv(r.get('G', np.eye(4)) @ X) @ B
        pts = BOARD.getChessboardCorners()[r['ids']] @ T[:3,:3].T + T[:3,3]
        if np.min(pts[:, 2]) <= 0:
            raise ValueError('Predicted points behind camera')
        errors.extend(np.linalg.norm(camera.project(pts)-r['pixels'], axis=1))
    return dict(points=len(errors), median_px=float(np.median(errors)),
                p95_px=float(np.percentile(errors, 95)), median_le_5=bool(np.median(errors) <= 5))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def solve(folder):
    fk = FK()
    inputs = {p.name: digest(p) for p in (MODEL, ROOT/'config/charuco_board.json', ROOT/'config/camera_intrinsics.json',
                                         ROOT/'calibration/yam_fk.py', ROOT/'calibration/yam_charuco.py', Path(__file__))}
    metrics, transforms, boards = {}, {}, {}
    for side in SERIAL:
        camera = Camera(SERIAL[side])
        splits = {}
        stamps = set()
        for split in ('train', 'holdout'):
            rows = splits[split] = []
            for path in sorted((folder/side/split).glob('*.npz')):
                try:
                    r = load(path, fk, side, camera)
                except Exception as exc:
                    raise ValueError(f'{path}: {exc}') from exc
                if r['stamp'] in stamps:
                    raise ValueError(f'Duplicate frame timestamp: {path}')
                stamps.add(r['stamp'])
                inputs[str(path.relative_to(folder))] = digest(path)
                rows.append(r)
        train = splits['train']
        if side == 'top':
            if len(train) < 3:
                raise ValueError('Need >=3 top training views of the same fixed board')
            B = boards['left']
            X = B @ np.linalg.inv(mean([r['C'] for r in train]))
            transforms['left_base_T_top_color'] = X.tolist()
        else:
            X, B = fit(train)
            boards[side] = B
            transforms[side+'_gripper_T_color'] = X.tolist()
        metrics[side] = validate(splits['holdout'], X, B, camera)
    transforms['left_base_T_right_base'] = (boards['left'] @ np.linalg.inv(boards['right'])).tolist()
    return dict(status='candidate_only_depth_validation_pending', hand_eye='PARK',
                transforms_m=transforms, holdout=metrics, inputs_sha256=inputs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    report = solve(args.folder)
    with (args.folder/'candidate.json').open('x') as output:
        json.dump(report, output, indent=2, allow_nan=False)
    print(json.dumps(report['holdout'], indent=2))
    if not all(m['median_le_5'] for m in report['holdout'].values()):
        raise SystemExit('Held-out pixel threshold failed. Do not deploy.')

