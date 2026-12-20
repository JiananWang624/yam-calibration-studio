"""ChArUco diagnostics in the color optical frame. All lengths in metres."""
import json
from pathlib import Path

import cv2 as cv
import numpy as np
import pyrealsense2 as rs

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / 'config/charuco_board.json').read_text())
BOARD = cv.aruco.CharucoBoard(tuple(CFG['squares']), CFG['square_m'], CFG['marker_m'],
                              cv.aruco.getPredefinedDictionary(getattr(cv.aruco, CFG['dictionary'])))
CENTER = np.r_[np.array(CFG['squares']) * CFG['square_m'] / 2, 0.]
CAMERAS = json.loads((ROOT / 'config/camera_intrinsics.json').read_text())['cameras']


class Camera:
    def __init__(self, serial):
        self.detector = cv.aruco.CharucoDetector(BOARD)
        self.overhead = CAMERAS[serial]['model'].endswith('D435')
        c = CAMERAS[serial]['color']
        self.intr = rs.intrinsics()
        for name in ('width', 'height', 'ppx', 'ppy', 'fx', 'fy', 'coeffs'):
            setattr(self.intr, name, c[name])
        self.intr.model = getattr(rs.distortion, c['model'].split('.')[-1])
        self.f = np.array([c['fx'], c['fy']])
        self.pp = np.array([c['ppx'], c['ppy']])

    def undistort(self, xy):
        rays = [rs.rs2_deproject_pixel_to_point(self.intr, p.tolist(), 1.)[:2] for p in xy]
        return np.asarray(rays) * self.f + self.pp

    def project(self, xyz):
        ideal = xyz[:, :2] / xyz[:, 2:] * self.f + self.pp
        pixels = ideal.copy()
        for _ in range(10):
            delta = ideal - self.undistort(pixels)
            pixels += delta
            if np.max(np.abs(delta)) < .001:
                break
        if not np.isfinite(pixels).all() or np.max(np.abs(delta)) > .02:
            raise ValueError('projection outside calibrated field')
        return pixels

    def pose(self, ids, pixels):
        obj = BOARD.getChessboardCorners()[ids].astype(float)
        mat = np.diag([*self.f, 1.])
        mat[:2, 2] = self.pp
        ok, r, t = cv.solvePnP(obj, self.undistort(pixels), mat, None)
        if not ok:
            raise ValueError('PnP failed')
        rot = cv.Rodrigues(r)[0]
        xyz = obj @ rot.T + t.ravel()
        center = rot @ CENTER + t.ravel()
        if np.min(xyz[:, 2]) <= 0 or center[2] <= .05:
            raise ValueError('invalid depth')
        residual = self.project(xyz) - pixels
        rms = np.sqrt(np.mean(np.sum(residual**2, axis=1)))
        axes = self.project(center + np.vstack([np.zeros(3), np.eye(3)]) @ rot.T * .04)
        return dict(rms_px=round(float(rms), 3), distance_m=round(float(np.linalg.norm(center)), 4),
                    center_m=center.tolist(), rvec_rad=r.ravel().tolist(),
                    tvec_m=t.ravel().tolist()), axes

    def annotate(self, frame, *, include_points=False):
        if frame.shape[:2] != (self.intr.height, self.intr.width):
            raise ValueError('Color resolution differs from calibration')
        gray = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
        corners, ids, markers, mid = self.detector.detectBoard(gray)
        # Small distant tags: refine a bounded crop, preserving pixel centers.
        if not len(markers) and self.overhead:
            seed = self.detector.detectBoard(cv.resize(gray, None, fx=2, fy=2, interpolation=cv.INTER_CUBIC))
            corners, ids, markers, mid = seed
            markers = [(p + .5) / 2 - .5 for p in markers]
            if ids is not None:
                corners = (corners + .5) / 2 - .5
        if len(markers) and (ids is None or ids.size < 30):
            points = np.asarray(markers).reshape(-1, 2)
            lo = np.maximum(0, points.min(axis=0).astype(int)-128)
            hi = points.max(axis=0).astype(int)+129
            crop = gray[lo[1]:hi[1], lo[0]:hi[0]]
            factor = 4 if crop.size < 200000 else 2
            enlarged = cv.resize(crop, None, fx=factor, fy=factor, interpolation=cv.INTER_CUBIC)
            sub, sid, sm, sj = self.detector.detectBoard(enlarged)
            if sid is not None and (ids is None or sid.size > ids.size):
                def original(p):
                    return ((p + .5) / factor - .5 + lo).astype(np.float32)
                corners, ids = original(sub), sid
                markers, mid = [original(p) for p in sm], sj
        info = dict(markers=len(markers), corners=0 if ids is None else ids.size)
        if len(markers):
            cv.aruco.drawDetectedMarkers(frame, markers, np.asarray(mid).reshape(-1, 1))
        if ids is None:
            return info
        pts = corners.reshape(-1, 2)
        for p in pts:
            cv.circle(frame, tuple(np.rint(p).astype(int)), 3, (0, 200, 255), -1)
        if ids.size < 6 or np.linalg.matrix_rank(np.diff(BOARD.getChessboardCorners()[ids.ravel(), :2], axis=0)) < 2:
            return info
        try:
            pose, axes = self.pose(ids.ravel(), pts)
        except (cv.error, ValueError):
            return info
        info.update(pose)
        if include_points:
            info.update(ids=ids.ravel().tolist(), pixels=pts.tolist())
        origin, *tips = np.rint(axes).astype(int)
        for tip, color in zip(tips, ((0, 0, 255), (0, 255, 0), (255, 80, 0))):
            cv.arrowedLine(frame, tuple(origin), tuple(tip), color, 3, cv.LINE_AA)
        return info


if __name__ == '__main__':
    image = cv.imread(str(ROOT / CFG['reference']))
    corners, ids, markers, mid = cv.aruco.CharucoDetector(BOARD).detectBoard(image)
    assert sorted(mid.ravel()) == list(range(63)) and sorted(ids.ravel()) == list(range(104))
    print('Photo: 63 markers, 104 corners')
    R = cv.Rodrigues(np.array([.25, -.12, .08]))[0]
    for serial in CAMERAS:
        cam = Camera(serial)
        pts = cam.project(BOARD.getChessboardCorners() @ R.T + [-.14, -.09, .52])
        pose, _ = cam.pose(np.arange(len(pts)), pts)
        assert pose['rms_px'] < .01 and np.linalg.norm(np.array(pose['tvec_m']) - [-.14,-.09,.52]) < .0001
        assert cam.annotate(np.zeros((480,848,3), np.uint8))['corners'] == 0
        print(serial, 'synthetic pose and empty frame OK')

