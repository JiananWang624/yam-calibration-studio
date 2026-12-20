"""Offline hypothesis check only. Never selects a channel for robot control."""
import argparse
import datetime
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from calibration.yam_fk import FK, MODEL

ROOT = Path(__file__).resolve().parent.parent
WRISTS = {'left_A': '262622270090', 'right_B': '128422272457'}
# Nominal wrist mounting from i2rt yam_station_linear_4310_d405, not calibrated.
MOUNT = Rotation.from_euler('x', -25, degrees=True).as_matrix()


def predict(rows, fk):
    if [r['motor'] for r in rows] != list(range(1,8)):
        raise ValueError('Need ordered readings for motors 1 through 7')
    raw = np.array([r['xout'] for r in rows[:6]], dtype=float)
    if not np.isfinite(raw).all():
        raise ValueError('Invalid shaft reading')
    # Only a startup hypothesis: register xout may differ from MIT position.
    q = (raw - 2*np.pi*np.where(np.abs(raw)>np.pi, np.sign(raw), 0))*fk.model['directions']
    low, high = fk.limits.T
    excess = np.maximum.reduce([low-q, q-high, np.zeros(6)])
    if excess.max() > .15:
        raise ValueError('Outside even i2rt startup buffer; stop and check joint convention')
    R = fk._chain(q)[:3,:3] @ MOUNT
    return dict(candidate_rad=q.tolist(), limit_excess_rad=excess.tolist(),
                lattice_error_ticks=float(np.max(np.abs(raw*4096/(2*np.pi)-np.rint(raw*4096/(2*np.pi))))),
                predicted_up=R[2].tolist(), raw_gripper=rows[6]['xout'])


def plane(xyz):
    if len(xyz) < 500:
        raise ValueError('Insufficient valid surface points')
    rng = np.random.default_rng(42)
    subset = xyz[rng.choice(len(xyz), 3000)]
    a,b,c = subset[rng.integers(len(subset), size=(3,256))]
    normals = np.cross(b-a,c-a)
    normals /= np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-12)
    offset = -np.sum(a*normals, axis=1)
    votes = (np.abs(subset@normals.T+offset)<.006).sum(axis=0)
    votes[np.abs(offset)<.04] = 0
    best = votes.argmax()
    n, d = normals[best], offset[best]
    for _ in range(3):
        mask = np.abs(xyz@n+d)<.006
        if mask.mean()<.25:
            raise ValueError('No dominant plane. Keep a clear view of the table.')
        pts = xyz[mask]
        center = pts.mean(axis=0)
        n = np.linalg.svd(pts-center,full_matrices=False)[2][-1]
        d = -center@n
    return n*np.sign(d), float(mask.mean()), float(abs(d))


def observe(serial, path):
    # Invert the preview color ramp only for coarse orientation, never calibration.
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape != (960,848,3):
        raise ValueError('Unexpected preview format')
    color = image[480::4,::4]
    lut = cv2.applyColorMap(np.arange(256,dtype=np.uint8),cv2.COLORMAP_TURBO).reshape(-1,3)
    error, code = cKDTree(lut).query(color)
    v,u = np.where((error < 13) & (code > 6) & (code < 224))
    z = .6*(1-(code[v,u]+.5)/255)
    intr = json.loads((ROOT/'config/camera_intrinsics.json').read_text())['cameras'][serial]['depth']
    if any(intr['coeffs']):
        raise ValueError('Expected rectified depth')
    points = np.column_stack(((u*4-intr['ppx'])/intr['fx'], (v*4-intr['ppy'])/intr['fy'], np.ones(len(v))))
    return plane(points*z[:,None])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('report', type=Path)
    cli.add_argument('--archived-frames', type=Path, nargs=2, metavar=('LEFT', 'RIGHT'),
                     help='Optional same-pose 848x960 RGB/Turbo composites, left then right; historical comparison only')
    args = cli.parse_args()
    sample = json.loads(args.report.read_text())
    if sample['errors'] or sample['register'] != 'xout' or sample['address'] != 81:
        raise ValueError('Need successful xout report')
    fk = FK()
    pred = {k: predict(sample['arms'][k],fk) for k in ('can0','can1')}
    result = dict(utc=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
                  status='hypothesis_only', model=MODEL.name, snapshot=args.report.name, predicted=pred)
    if args.archived_frames:
        result['observations'] = {}
        for (wrist, serial), path in zip(WRISTS.items(), args.archived_frames):
            n, fraction, distance = observe(serial, path)
            angles = {k:float(np.degrees(np.arccos(np.clip(n@v['predicted_up'],-1,1)))) for k,v in pred.items()}
            result['observations'][wrist] = dict(serial=serial, source=path.name,
                plane_normal=n.tolist(), fraction=fraction, height_estimate_m=distance, angle_deg=angles)
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__ == '__main__':
    main()

