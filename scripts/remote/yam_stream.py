"""YAM side: full RGB-D and optional timestamped wrist observations."""
import json
import os
import socket
import struct
from collections import deque
import sys
import threading
import time
from contextlib import ExitStack

import numpy as np
import pyrealsense2 as rs

serials = ('262522072199', '262622270090', '128422272457')
lock = threading.Lock()
stop = threading.Event()
history = {s: deque(maxlen=512) for s in serials[1:]}


def receive_joints(sock):
    while not stop.is_set():
        raw, ancillary, _, _ = sock.recvmsg(4096, socket.CMSG_SPACE(12))
        if not any(level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS
                   and struct.unpack('3i', value)[1] == os.getuid()
                   for level, kind, value in ancillary):
            continue
        try:
            dev, pid, start, end, q = json.loads(raw)
            serial = {'can0': serials[1], 'can1': serials[2]}[dev]
            if len(q) == 7 and start < end and np.isfinite(q).all():
                history[serial].append((pid,start,end,q))
        except (ValueError, TypeError, KeyError):
            continue


def timing(c, d, serial, count):
    meta = dict(color_ms=c.get_timestamp(), depth_ms=d.get_timestamp(),
                domain=str(c.get_frame_timestamp_domain()), depth_domain=str(d.get_frame_timestamp_domain()))
    if count < 45 or c.get_frame_timestamp_domain() != rs.timestamp_domain.global_time:
        return dict(meta, issue='clock')
    t0 = time.monotonic_ns()
    wall = time.time_ns()
    t1 = time.monotonic_ns()
    offset = (t0+t1)//2 - wall
    image = round(meta['color_ms']*1e6) + offset
    meta.update(offset_ns=offset, received_ns=t1, image_ns=image, clock_read_ns=t1-t0)
    for key in ('sensor_timestamp','frame_timestamp','actual_exposure'):
        field = getattr(rs.frame_metadata_value,key)
        if c.supports_frame_metadata(field):
            meta[key] = c.get_frame_metadata(field)
    if 'sensor_timestamp' in meta and 'frame_timestamp' in meta:
        delta = meta['sensor_timestamp'] - meta['frame_timestamp']
        if abs(delta) > 50000:
            return dict(meta, issue='clock')
        image += round(delta*1000)
        meta['image_ns'] = image
    if not 0 <= t1-image <= 300_000_000 or t1-t0 > 500_000:
        return dict(meta, issue='clock')
    if serial not in history:
        return meta
    return pair_joints(meta, history[serial])


def pair_joints(meta, history_rows):
    image = meta['image_ns']
    limit = 20_000_000
    rows = history_rows.copy()
    if not rows:
        return dict(meta, issue='joints')
    if image - rows[-1][2] > limit:
        return dict(meta, issue='stale')
    before = next((r for r in reversed(rows) if r[2] <= image), None)
    if not before:
        return dict(meta, issue='early')
    # A frame may arrive before the next complete observation. Wait only
    # on the camera worker, never on the driver or joint receiver.
    deadline = time.monotonic_ns() + limit
    after_min = max(image, before[2]+1)
    while rows[-1][1] < after_min and time.monotonic_ns() < deadline:
        time.sleep(.001)
        rows = history_rows.copy()
    after = next((r for r in rows if r[1] >= after_min), None)
    if not after:
        return dict(meta, issue='late')
    if before[0] != after[0]:
        return dict(meta, issue='restart')
    # Match the exact joint_ns used in saved samples and offline interpolation.
    gap = after[1] - before[2]
    meta.update(pair_ms=gap/1e6, span_ms=(after[2]-before[1])/1e6)
    if not 0 < gap <= limit or max(image-before[1], after[2]-image) > limit:
        return dict(meta, issue='gap')
    window = [r for r in rows if image-100_000_000 <= r[2] <= after[2]]
    if (not window or window[0][2] > image-80_000_000 or
            any(r[0] != before[0] for r in window) or
            any(not 0 < dt <= limit for dt in np.diff([r[2] for r in window]))):
        return dict(meta, issue='history')
    meta['joint_hz'] = (len(window)-1)*1e9/(window[-1][2]-window[0][2])
    if np.ptp([r[3][:6] for r in window], axis=0).max() > .002:
        return dict(meta, issue='moving')
    return dict(meta, bracket=[before,after], window=window)


def camera_profile(serial, profile):
    device = profile.get_device()
    info = rs.camera_info
    if device.get_info(info.serial_number) != serial:
        raise RuntimeError('Unexpected camera serial')
    color, depth = [profile.get_stream(kind).as_video_stream_profile()
                    for kind in (rs.stream.color, rs.stream.depth)]
    ext = depth.get_extrinsics_to(color)
    result = dict(model=device.get_info(info.name), firmware=device.get_info(info.firmware_version),
                  depth_scale_m=device.first_depth_sensor().get_depth_scale(),
                  depth_to_color=dict(rotation_column_major=list(ext.rotation),
                                      translation_m=list(ext.translation)))
    for key, stream in [('color', color), ('depth', depth)]:
        k = stream.get_intrinsics()
        result[key] = dict(width=k.width, height=k.height, fps=stream.fps(),
                           format=str(stream.format()), fx=k.fx, fy=k.fy, ppx=k.ppx,
                           ppy=k.ppy, model=str(k.model), coeffs=list(k.coeffs))
    return result


def worker(serial, pipe, scale):
    previous = None
    missed = [0, 0]
    count = 0
    last_send = 0
    refresh = 0
    try:
        while not stop.is_set():
            frames = pipe.wait_for_frames(3000)
            c, d = frames.get_color_frame(), frames.get_depth_frame()
            if not c or not d:
                raise RuntimeError('Incomplete frameset')
            now = time.monotonic()
            if not count:
                start = now
            ids = [c.get_frame_number(), d.get_frame_number()]
            if previous:
                for i in range(2):
                    missed[i] += max(0, ids[i] - previous[i] - 1)
            previous = ids
            count += 1
            if now - last_send < 0.115:
                continue
            last_send = now
            sync = timing(c, d, serial, count)
            data = np.asanyarray(c.get_data()).tobytes() + np.asanyarray(d.get_data()).tobytes()
            if now >= refresh:
                intrinsics = camera_profile(serial, pipe.get_active_profile())
                refresh = now + 1
            header = dict(serial=serial, scale=scale, intrinsics=intrinsics, frames=count, elapsed=round(now-start, 3),
                          fps=round((count-1)/max(now-start, .001), 2), gaps=missed,
                          ids=ids, sync=sync)
            with lock:
                sys.stdout.buffer.write(json.dumps(header).encode() + b'\n' + data)
                sys.stdout.buffer.flush()
    except Exception as exc:
        print(serial, exc, file=sys.stderr)
        stop.set()


with ExitStack() as cleanup:
    sock = cleanup.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
    sock.bind('\0yam-joints-' + str(os.getuid()))
    threading.Thread(target=receive_joints, args=(sock,), daemon=True).start()
    streams = []
    for serial in serials:
        config = rs.config()
        config.enable_device(serial)
        config.enable_stream(rs.stream.color, 848, 480, rs.format.bgr8, 15)
        config.enable_stream(rs.stream.depth, 848, 480, rs.format.z16, 15)
        pipe = rs.pipeline()
        profile = pipe.start(config)
        cleanup.callback(pipe.stop)
        for sensor in profile.get_device().query_sensors():
            if sensor.supports(rs.option.global_time_enabled) and not sensor.get_option(rs.option.global_time_enabled):
                sensor.set_option(rs.option.global_time_enabled, 1)
        scale = profile.get_device().first_depth_sensor().get_depth_scale()
        streams.append(threading.Thread(target=worker, args=(serial, pipe, scale)))
    for thread in streams:
        thread.start()
    for thread in streams:
        thread.join()

