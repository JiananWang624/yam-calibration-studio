"""Studio RGB-D stream decoding and per-camera sample checks."""
import json
import threading
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
from calibration.yam_charuco import Camera, CAMERAS, CFG
from calibration.yam_calibrate import SERIAL, save_sample
CAM = {serial: Camera(serial) for serial in CAMERAS}
latest = {}
stop = threading.Event()
detector_lock = threading.Lock()
issues = {'clock':'等待相机时钟同步', 'joints':'未收到关节反馈，请检查双臂补偿',
          'stale':'关节反馈滞后', 'early':'缺曝光前反馈', 'late':'缺曝光后反馈',
          'restart':'关节反馈源切换', 'gap':'关节配对超出时间窗', 'history':'等待连续关节反馈', 'moving':'请保持静止'}
labels = {'left':'左腕','right':'右腕','top':'顶部'}


class Dataset:
    def __init__(self, folder):
        self.folder = folder
        self.count = {side: dict(train=0,holdout=0) for side in SERIAL}
        self.poses = {side: [] for side in SERIAL}
        self.stamps = set()

    def add(self, side, split, item):
        x, received, _, rgb, depth = item
        serial = SERIAL[side]
        sync = x['sync']
        if x['serial'] != serial or time.monotonic()-received > 2:
            return '画面过期'
        if 'intrinsics' in x and x['intrinsics'] != CAMERAS[serial]:
            return 'Camera parameters differ. Check Settings > Camera intrinsics.'
        if 'issue' in sync:
            return issues[sync['issue']]
        if (serial,sync['image_ns']) in self.stamps:
            return '重复帧'
        if x['board'].get('rms_px', float('inf')) > 2:
            return '请调整板的可见范围'
        arrays = dict(serial=serial, image_ns=np.int64(sync['image_ns']), clock='host_monotonic_ns',
                      bgr=rgb, depth_z16=depth, metadata=json.dumps(x), sync_verified=False)
        if side != 'top':
            pair = sync['bracket']
            q = np.array([row[3][:6] for row in pair], dtype=float)
            if any(np.max(np.abs(q.mean(axis=0)-prev)) < .035 for prev in self.poses[side]):
                return '姿态重复，请换角度'
            arrays.update(q_rad=q, source='driver_joint_rad',
                          joint_ns=np.array([pair[0][2],pair[1][1]], dtype=np.int64))
        elif self.count[side][split] >= 3:
            return '本组已满'
        with detector_lock:
            save_sample(self.folder, side, split, **arrays)
        self.stamps.add((serial,sync['image_ns']))
        if side != 'top':
            self.poses[side].append(q.mean(axis=0))
        self.count[side][split] += 1
        return '已保存'


def receive(stream):
    try:
        while line := stream.readline():
            x = json.loads(line)
            serial = x['serial']
            n = 848 * 480
            raw = stream.read(n * 5)
            if len(raw) != n * 5:
                break
            rgb = np.frombuffer(raw, np.uint8, n*3).reshape(480, 848, 3)
            z = np.frombuffer(raw, '<u2', n, n*3).reshape(480, 848)
            x['valid'] = round(100 * np.count_nonzero(z) / n, 1)
            limit = 2 if serial == '262522072199' else .6
            color = cv2.applyColorMap((255*(1-np.minimum(z*x['scale']/limit, 1))).astype('uint8'),
                                      cv2.COLORMAP_TURBO)
            color[z == 0] = 0
            marked = rgb.copy()
            with detector_lock:
                x['board'] = CAM[serial].annotate(marked)
            depth = color
            pair = tuple(cv2.imencode('.jpg', np.vstack((img,depth)))[1].tobytes()
                         for img in (marked,rgb))
            latest[serial] = (x, time.monotonic(), pair, rgb, z)
    finally:
        if not stop.is_set():
            errors.append('SSH camera stream ended unexpectedly')
        stop.set()
