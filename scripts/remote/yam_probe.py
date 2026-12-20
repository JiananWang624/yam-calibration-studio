"""Run via robot-connect.ps1 on YAM. Never import the motor driver."""
import datetime
import json
from pathlib import Path
import socket
import os
import time
import subprocess
import sys
from importlib.metadata import version

import numpy as np
import pyrealsense2 as rs


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def capture(serial):
    pipe = rs.pipeline()
    cfg = rs.config()
    cfg.enable_device(serial)
    for stream, fmt in [(rs.stream.color, rs.format.bgr8), (rs.stream.depth, rs.format.z16)]:
        cfg.enable_stream(stream, 848, 480, fmt, 15)
    profile = pipe.start(cfg)
    try:
        color, depth = [profile.get_stream(s).as_video_stream_profile()
                        for s in (rs.stream.color, rs.stream.depth)]
        ext = depth.get_extrinsics_to(color)
        result = dict(depth_scale_m=profile.get_device().first_depth_sensor().get_depth_scale(),
                      depth_to_color=dict(rotation_column_major=list(ext.rotation),
                                          translation_m=list(ext.translation)))
        for key, stream in [('color', color), ('depth', depth)]:
            k = stream.get_intrinsics()
            result[key] = dict(width=k.width, height=k.height, fps=stream.fps(),
                               format=str(stream.format()), fx=k.fx, fy=k.fy, ppx=k.ppx,
                               ppy=k.ppy, model=str(k.model), coeffs=list(k.coeffs))
        samples = []
        for i in range(10):
            frames = pipe.wait_for_frames(5000)
            c, d = frames.get_color_frame(), frames.get_depth_frame()
            if not c or not d:
                raise RuntimeError('Incomplete RGB-D pair')
            if i >= 5:
                rgb, z = np.asanyarray(c.get_data()), np.asanyarray(d.get_data())
                samples.append([c.get_frame_number(), d.get_frame_number(),
                                round(float(rgb.std()), 3), round(float((z > 0).mean()), 5)])
        result['samples_color_id_depth_id_rgb_std_depth_valid_fraction'] = samples
        if any(len({x[j] for x in samples}) < 5 for j in (0, 1)):
            raise RuntimeError('Repeated frame numbers')
        return result
    finally:
        pipe.stop()


if sys.argv[1:] not in (['--inspect'], ['--capture']):
    raise SystemExit('Expected --inspect or --capture')
report = dict(stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
              host=socket.gethostname(), commit=run('git', 'rev-parse', 'HEAD'),
              can=run('ip', '-brief', 'link', 'show', 'type', 'can'),
              versions={n: version(n) for n in ('i2rt', 'pyrealsense2', 'numpy')},
              cameras={}, errors=[], driver_evidence={})
root = Path('.venv-control/lib/python3.11/site-packages/i2rt')
for path in [Path('scripts/comms_check.py'), Path('yam/real_driver.py'),
             root / 'robots/get_robot.py', root / 'robots/motor_chain_robot.py']:
    if path.is_file():
        report['driver_evidence'][str(path)] = [
            [i, line.strip()] for i, line in enumerate(path.read_text().splitlines(), 1)
            if any(word in line for word in ('get_robot', 'get_joint', 'get_observation',
                                              'calibrat', 'torque', 'start()', 'set_joint',
                                              'get_yam', 'MotorChain', 'command_joint'))]
expected = {'262522072199', '262622270090', '128422272457'}
ctx = rs.context()
report['usb'] = {}
report['access'] = {'groups': run('id', '-Gn')}
for node in Path('/sys/bus/usb/devices').glob('*/product'):
    report['usb'][node.parent.name] = node.read_text().strip()
    if 'RealSense' in node.read_text():
        bus, num = [int((node.parent / key).read_text()) for key in ('busnum', 'devnum')]
        path = f'/dev/bus/usb/{bus:03}/{num:03}'
        report['access'][path] = [run('ls', '-l', path), os.access(path, os.R_OK | os.W_OK)]
for path in Path('/dev').glob('video*'):
    report['access'][str(path)] = os.access(path, os.R_OK | os.W_OK)
report['video'] = [p.name for p in Path('/dev').glob('video*')]
report['sdk_devices'] = {}
for _ in range(5):
    devices = ctx.query_devices()
    if len(devices) >= 3:
        break
    time.sleep(1)
for dev in devices:
    info = rs.camera_info
    serial = dev.get_info(info.serial_number)
    report['sdk_devices'][serial] = dev.get_info(info.name)
    if serial not in expected:
        continue
    cam = report['cameras'][serial] = dict(model=dev.get_info(info.name),
                                          firmware=dev.get_info(info.firmware_version))
    if sys.argv[1] == '--capture':
        try:
            cam.update(capture(serial))
            if any(min(s[2:]) <= 0 for s in cam['samples_color_id_depth_id_rgb_std_depth_valid_fraction']):
                report['errors'].append(serial + ': blank color or depth')
        except Exception as exc:
            report['errors'].append(f'{serial}: {exc}')
for serial in sorted(expected - report['cameras'].keys()):
    report['errors'].append('Missing ' + serial)
print(json.dumps(report, indent=2, allow_nan=False))
