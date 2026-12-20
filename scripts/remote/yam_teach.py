"""Independent gravity teaching workers with J6 or full pose hold."""
import math
import json
import os
from pathlib import Path
import re
import select
import signal
import struct
import subprocess
import sys
import time


LIMITS_DEG = ((-149,179),(.1,209),(.1,179),(-96,89),(-89,89),(-119,119))
# A resting encoder may read below nominal zero. Only the initial hold
# and inward interpolation use this band, never a requested destination.
START_LIMITS_DEG = tuple((-1 if i in (1,2) else lo, hi)
                         for i,(lo,hi) in enumerate(LIMITS_DEG))
REAL_SPEED = 15  # Command ceiling in degrees/s, not measured tracking speed.
SEGMENT_PERIOD = .04
SEGMENT = re.compile(rb'![12]M[0-9a-f]{58}\n')
# Bounded settle trim. A PD hold leaves residual = unmodeled torque / kp
# (left J3 measured ~1.4 N·m -> ~1 deg). A slow integral on the static residual
# shifts only the commanded position, never the reported goal, and is frozen
# while segments arrive or the axis moves. Extra torque never exceeds TRIM_TORQUE.
TRIM_TORQUE = (4.,4.,4.,.5,.5,.5)  # N·m above the model at hold stiffness
# While segments run the same integral tracks the moving setpoint (bounded PI):
# no velocity gate, faster slew. Lead lowers the offset again.
MOTION_GAIN = 4.
MOTION_RATE = math.radians(2)
# Coulomb preload while segments run, in the planned direction only. Measured
# 2026-12-19 22:19: left J3 needed ~3.1 N·m above model to start upward while
# holding still at zero extra torque, i.e. mostly static friction.
# Wrist axes: 22:35 run showed J4 leading 1.0-1.4 deg under a 0.15 N·m preload,
# so their friction is below that; they rely on the PI alone.
FRICTION = (1.5,1.5,1.5,0.,0.,0.)  # N·m
UNWIND_GAIN = 8.  # 1/s when the offset pushes away from the goal (overshoot)
UNWIND_RATE = math.radians(5)
PRELOAD_RATE = math.radians(5)  # rad/s offset slew while preloading
TRIM_GAIN = 2.  # 1/s on the residual
TRIM_RATE = math.radians(1)  # rad/s offset slew ceiling
TRIM_DEADBAND = math.radians(.1)
TRIM_WINDOW = math.radians(2.5)  # larger residuals are a fault, never trimmed
TRIM_QUIET = .3  # s after the last accepted segment


def frames(partial, data):
    """Parse the SSH and worker byte streams; never interpret payload bytes as keys."""
    for byte in data:
        if partial or byte == 33:  # !
            if len(partial) < 63:
                partial.append(byte)
            if byte == 10:
                if SEGMENT.fullmatch(partial):
                    yield bytes(partial)
                partial.clear()
        else:
            yield bytes([byte])


def allowed_increment(i, previous, value):
    lo,hi=map(math.radians,LIMITS_DEG[i])
    floor=math.radians(START_LIMITS_DEG[i][0])
    if not floor <= previous <= hi or not math.isfinite(value):
        return False
    if previous < lo:
        return previous-2e-7 <= value <= hi+2e-7  # float32; move_step clamps to previous
    return lo-2e-7 <= value <= hi+2e-7


def segment(key,channel,target):
    """Decode one bounded 40 ms segment. No queued trajectory on disconnect."""
    if (not target or len(target)!=6 or not SEGMENT.fullmatch(key) or
            {b'1':'can0',b'2':'can1'}[key[1:2]]!=channel):
        return None
    *end,speed,seq=struct.unpack('!6fBI',bytes.fromhex(key[3:-1].decode('ascii')))
    if not 3<=speed<=min(20,REAL_SPEED):
        return None
    start=[target[i] for i in range(6)]
    for i,v in enumerate(end):
        if not allowed_increment(i,start[i],v) or abs(v-start[i])>math.radians(speed)*SEGMENT_PERIOD+3e-7:
            return None
    return seq,[[a+(b-a)*n/4 for a,b in zip(start,end)] for n in range(1,5)]


def commanded(robot, i, goal, offset):
    """Position sent for a held axis: goal plus trim inside driver limits.
    J2/J3 are never trimmed below zero while their goal is at or above zero."""
    lo, hi = robot._joint_limits[i]
    if i in (1,2):
        lo = max(lo, min(goal, 0.))
    return min(hi, max(lo, goal+offset))


def trim(robot, target, offset, q, vel, dt, moving=False):
    """One tick of the bounded trim; returns new offsets per held axis.
    Static: only on still axes. Moving: tracks the current setpoint."""
    gain, rate = (MOTION_GAIN, MOTION_RATE) if moving else (TRIM_GAIN, TRIM_RATE)
    updated = {}
    for i, goal in target.items():
        o = offset.get(i, 0.)
        e = goal-q[i]
        if TRIM_DEADBAND < abs(e) < TRIM_WINDOW and (moving or abs(vel[i]) < .05):
            cap = TRIM_TORQUE[i]/robot._kp[i]
            g, r = (UNWIND_GAIN, UNWIND_RATE) if e*o < 0 else (gain, rate)
            step = max(-r*dt, min(r*dt, g*e*dt))
            o = max(-cap, min(cap, o+step))
        updated[i] = o
    return updated


def preload(robot, offset, direction, dt, lead=None):
    """Raise moving axes' offset toward at least FRICTION in their planned
    direction. Never lowers an offset that already pushes that way, and skips
    an axis already ahead of its setpoint (lead[i] = q - setpoint)."""
    updated = dict(offset)
    for i, d in enumerate(direction):
        if lead is not None and lead[i]*math.copysign(1., d) > TRIM_DEADBAND:
            continue
        if abs(d) > 1e-6 and FRICTION[i] > 0:
            s = math.copysign(1., d)
            o = offset.get(i, 0.)
            short = FRICTION[i]/robot._kp[i]-o*s
            if short > 0:
                updated[i] = o+s*min(PRELOAD_RATE*dt, short)
    return updated


def apply_trim(robot, target, old, new):
    with robot._command_lock:
        cmd = robot._commands
        if any(cmd.kp[i] != robot._kp[i] or cmd.kd[i] != robot._kd[i] or
               abs(cmd.pos[i]-commanded(robot,i,target[i],old.get(i,0.))) > 1e-6 for i in target):
            return False
        for i in target:
            cmd.pos[i] = commanded(robot, i, target[i], new[i])
    return True


def move_step(robot, values, target, q, errors=None, recovering=None, offset=None):
    """Single validated increment of an existing P hold. Never release on refusal."""
    offset = offset or {}
    def fail(msg):
        if errors is not None:
            errors.append(msg)
        return False
    if not target or len(target)!=6 or len(values)!=6:
        return fail("Full hold required")
    proposed = {}
    for i, value in enumerate(values):
        if not math.isfinite(value):
            return fail(f"J{i+1} invalid target")
        lo, hi = map(math.radians,LIMITS_DEG[i])
        # Represent exact endpoints sent in single precision without exceeding them.
        if not allowed_increment(i,target[i],value):
            return fail(f"J{i+1} target outside limits")
        value = min(hi,max(min(lo,target[i]),value))
        floor=math.radians(START_LIMITS_DEG[i][0])
        if i in (1,2) and (i not in recovering if recovering is not None else target[i]>=0):
            if q[i]<0:
                return fail(f"J{i+1} feedback below zero after startup")
        dlo, dhi = robot._joint_limits[i]
        if not all(floor <= x <= hi and dlo <= x <= dhi for x in (q[i],target[i],value)):
            return fail(f"J{i+1} limit: q={q[i]:.5f} hold={target[i]:.5f} next={value:.5f} rad")
        if abs(value-target[i]) > .008:
            return fail(f"J{i+1} step too large")
        gap=max(abs(value-q[i]),abs(target[i]-q[i]))
        if gap > .04:
            return fail(f"J{i+1} tracking error {gap:.5f} rad > 0.04")
        proposed[i] = value
    with robot._command_lock:
        cmd = robot._commands
        if any(cmd.kp[i] != robot._kp[i] or cmd.kd[i] != robot._kd[i] or
               abs(cmd.pos[i]-commanded(robot,i,target[i],offset.get(i,0.))) > 1e-6 for i in proposed):
            return fail("Hold command or gains changed")
        for i,value in proposed.items():
            cmd.pos[i] = commanded(robot, i, value, offset.get(i,0.))
        target.update(proposed)
    return True


def wrist(robot, key, target):
    if key == b'F':
        robot.enter_gravity_comp_idle()
        return None
    if key not in (b'H', b'P') or target is not None:
        return target
    axes = range(6) if key == b'P' else (5,)
    with robot._state_lock:
        positions = {i: float(robot._joint_state.pos[i]) for i in axes}
        for i, pos in positions.items():
            lo, hi = robot._joint_limits[i]
            if not (lo <= pos <= hi and abs(robot._joint_state.vel[i]) <= .05):
                print(f'J{i+1} moving or outside limits; hold refused', flush=True)
                return None
    with robot._command_lock:
        cmd = robot._commands
        kp = (80,80,80,10,10,10)
        kd = (5,5,5,1.5,1.5,1.5)
        if any(robot._kp[i] != kp[i] or robot._kd[i] != kd[i] or cmd.kp[i] != 0 for i in axes):
            print('Unexpected gains; hold refused', flush=True)
            return None
        for i, pos in positions.items():
            cmd.pos[i] = pos
            cmd.vel[i] = 0
            cmd.kd[i] = robot._kd[i]
            cmd.kp[i] = robot._kp[i]
    return positions


def temperatures(state):
    """Hottest of MOS and rotor per motor (°C), or None when the driver has no readings."""
    mos, rotor = getattr(state, 'temp_mos', None), getattr(state, 'temp_rotor', None)
    try:
        return [float(max(a, b)) for a, b in zip(mos, rotor)]
    except (TypeError, ValueError):
        return None


def monitor(robot, stop, channel, pulse):
    chain = robot.motor_chain
    last = None
    shown = 0
    target = None
    recovering = set()
    studio = os.getenv('YAM_STUDIO')=='1'
    pending = None
    ack = rejected = None
    peak = 0.
    reason = ''
    offset = {}
    moved = tick = -math.inf
    while True:
        key = stop(SEGMENT_PERIOD/4 if pending else .04 if studio else .05)
        if key is True:
            return
        now = time.monotonic()
        current = (chain.state, robot._joint_state)
        if not chain.running or not robot._server_thread.is_alive():
            raise RuntimeError('Driver thread stopped')
        if last is None:
            changed = [now, now]
        for i, state in enumerate(current):
            if last is None or state is not last[i]:
                changed[i] = now
            if state is None or now - changed[i] > .3:
                raise RuntimeError('Stale motor or joint state')
        last = current
        q = tuple(robot.get_joint_pos())
        if len(q) != 7 or not all(map(math.isfinite, q)):
            raise RuntimeError('Invalid joint feedback')
        # A lagging encoder may cross zero later than its command. Revoke
        # the exception per axis as soon as both are back in range.
        recovering = {i for i in recovering if target and (q[i]<0 or target[i]<0)}
        if key and key.startswith(b'!'):
            pending = segment(key,channel,target) if studio and not pending else None
            if not pending:
                rejected=[int(key[-9:-1],16),"Invalid segment or hold"]
                print(channel, 'Motion step refused; no setpoint update', flush=True)
            else:
                direction = [pending[1][-1][i]-target[i] for i in range(6)]
            started = moved = now
        elif key:
            pending = None
            if key in (b'H',b'P') and target is None:
                peak = 0.
            acquiring = target is None and key == b'P'
            target = wrist(robot, key, target)
            if target is None or acquiring:
                offset = {}
            if acquiring and target:
                recovering = {i for i in (1,2) if math.radians(START_LIMITS_DEG[i][0]) <= target[i] < 0}
            reason = 'HOLD REFUSED' if key != b'F' and target is None else ''
        elif pending:
            seq,steps=pending
            failure=[]
            age=max(now-ts for ts in changed)
            if now-started>.12:
                failure.append(f"Segment deadline {(now-started)*1000:.1f} ms > 120")
            elif age>.04:
                failure.append(f"Stale feedback {age*1000:.1f} ms > 40")
            else:
                updated = preload(robot, offset, direction, min(.1, now-tick),
                                  [q[i]-target[i] for i in range(6)])
                if updated != offset and apply_trim(robot, target, offset, updated):
                    offset = updated
                move_step(robot,steps.pop(0),target,q,failure,recovering,offset)
                moved = now
            if failure:
                pending=None
                rejected=[seq,failure[0]]
                shown=-math.inf
                print(channel,'Motion interrupted; holding last setpoint:',failure[0],flush=True)
            elif not steps:
                ack=seq
                rejected=None
                pending=None
                shown=-math.inf
        if studio and target and len(target)==6:
            vel = robot._joint_state.vel
            updated = trim(robot, target, offset, q, vel, min(.1, now-tick), now-moved <= TRIM_QUIET)
            if updated != offset and apply_trim(robot, target, offset, updated):
                offset = updated
        tick = now
        errors = {i: q[i]-pos for i,pos in (target or {}).items()}
        if errors:
            worst = max(errors, key=lambda i: abs(errors[i]))
            peak = max(peak, abs(errors[worst]))
            if abs(errors[worst]) > .1:
                reason = f'AUTO-RELEASE J{worst+1} peak={math.degrees(peak):.2f}deg'
                print(channel, reason, flush=True)
                target = wrist(robot, b'F', target)
                pending=None
                offset = {}
                errors = {}
        pulse()
        if key or now - shown >= (.04 if studio else .25):
            if studio:
                state = robot._joint_state
                packet = dict(channel=channel, q=list(map(float,q[:6])), gripper=float(q[6]),
                              motionReady=True, motionAck=ack, motionReject=rejected,
                              goal=[float(target[i]) for i in range(6)] if target and len(target)==6 else None,
                              hold=target is not None, error=math.degrees(errors.get(5,0.)),
                              trim=[math.degrees(offset.get(i,0.)) for i in range(6)],
                              temp=temperatures(state),
                              errors=[math.degrees(errors[i]) for i in errors],
                              vel=list(map(float,state.vel[:6])), eff=list(map(float,state.eff[:6])),
                              status=reason or ('POSE' if len(errors)==6 else 'HOLD' if target is not None else 'FREE'))
                os.write(1, ('YAM_STATE '+json.dumps(packet)+'\n').encode())
                shown = now
                continue
            mode = (f'FREE {reason} [H hold]' if target is None else
                    ' '.join(f'J{i+1} HOLD err={math.degrees(e):+.2f}deg' for i,e in errors.items()))
            print(channel, 'J1-J6 rad', *(round(float(v), 4) for v in q[:6]), mode, flush=True)
            shown = now


def run_driver(stop, factory, channel, pulse):
    if stop(0):
        return
    arm = factory(channel=channel, zero_gravity_mode=True)
    try:
        monitor(arm, stop, channel, pulse)
    finally:
        arm.close()


def supervise(worker, heartbeat=0, cleanup_fd=None):
    # One process per bus. No shared driver objects, threads or command arrays.
    jobs = worker if isinstance(worker, dict) else {'single': worker}
    active = {}
    fault = False
    selection = b'3'
    partial = bytearray()
    try:
        for name, task in jobs.items():
            rd, wr = os.pipe()
            feedback, tx = os.pipe()
            pid = os.fork()
            if not pid:
                try:
                    if cleanup_fd is not None:
                        os.close(cleanup_fd)
                    for other in active.values():
                        os.close(other['wr'])
                        os.close(other['feedback'])
                    os.close(wr)
                    os.close(feedback)
                    os.close(heartbeat)
                    signal.signal(signal.SIGHUP, signal.SIG_IGN)

                    worker_partial = bytearray()
                    pending = []
                    def poll(wait):
                        if pending:
                            return pending.pop(0)
                        if not select.select([rd], [], [], wait)[0]:
                            return False
                        raw = os.read(rd, 4096)
                        if not raw:
                            return True
                        pending.extend(frames(worker_partial,raw))
                        return pending.pop(0) if pending else False

                    task(poll, lambda: os.write(tx, b'+'))
                except BaseException:
                    import traceback
                    traceback.print_exc()
                    os._exit(1)
                os._exit(0)
            os.close(rd)
            os.close(tx)
            active[name] = dict(pid=pid, wr=wr, feedback=feedback,
                                due=time.monotonic()+20, ready=False)
        announced = False
        while active:
            for name, job in list(active.items()):
                fd = job['feedback']
                if job.get('closing'):
                    if not os.waitpid(job['pid'], os.WNOHANG)[0]:
                        if time.monotonic() < job['closing']:
                            continue
                        os.kill(job['pid'], signal.SIGKILL)
                        os.waitpid(job['pid'], 0)
                    os.close(fd)
                    del active[name]
                    continue
                if select.select([fd], [], [], 0)[0] and os.read(fd,4096):
                    job.update(ready=True, due=time.monotonic()+1)
                exited = os.waitpid(job['pid'], os.WNOHANG)[0]
                if exited or time.monotonic() >= job['due']:
                    fault = True
                    print(name, 'FAULT: feedback lost. Other active arm remains powered until Q or fault.', flush=True)
                    os.close(job['wr'])
                    if not exited:
                        job.update(closing=time.monotonic()+2, ready=False)
                        continue
                    os.close(fd)
                    del active[name]
            if not active:
                break
            if not announced and not fault and all(j['ready'] for j in active.values()):
                print('READY', ' '.join(active), flush=True)
                announced = True
            if not select.select([heartbeat], [], [], .8)[0]:
                raise RuntimeError('Heartbeat timeout')
            data = os.read(heartbeat, 4096)
            if not data:
                break
            for key in frames(partial, data):
                if key == b'.':
                    continue
                if key.startswith(b'!'):
                    if not fault and announced and len(active)==2 and os.getenv('YAM_STUDIO')=='1':
                        job = active[{'1':'can0','2':'can1'}[chr(key[1])]]
                        try:
                            os.write(job['wr'], key)
                        except BrokenPipeError:
                            fault = True
                    continue
                if key in (b'1', b'2', b'3') and 'single' not in active:
                    selection = key
                    print('Arm selection', {b'1':'LEFT', b'2':'RIGHT', b'3':'BOTH'}[key], flush=True)
                    continue
                if key not in (b'H', b'P', b'F'):
                    raise RuntimeError('Invalid heartbeat')
                for name, job in active.items():
                    if job['ready'] and selection in (b'3', {'can0':b'1','can1':b'2'}.get(name)):
                        try:
                            os.write(job['wr'], key)
                        except BrokenPipeError:
                            fault = True
    finally:
        for job in active.values():
            if not job.get('closing'):
                os.close(job['wr'])
        until = time.monotonic() + 2
        forced = False
        while active:
            for name, job in list(active.items()):
                done, status = os.waitpid(job['pid'], os.WNOHANG)
                if not done:
                    if time.monotonic() < until:
                        continue
                    os.kill(job['pid'], signal.SIGKILL)
                    os.waitpid(job['pid'], 0)
                    forced = True
                fault |= bool(status)
                os.close(job['feedback'])
                del active[name]
            if active:
                time.sleep(.02)
        if forced:
            raise RuntimeError('Forced driver exit; unloading unconfirmed')
    if fault:
        raise RuntimeError('Driver failed; verify physical state')


def check_links():
    for dev, serial in [('can0','2080378445465006'), ('can1','208D37804546500A')]:
        actual = (Path('/sys/class/net')/dev/'device/../serial').read_text().strip()
        state = subprocess.check_output(['ip','-brief','link','show',dev], text=True).split()
        if actual != serial or state[:2] != [dev,'DOWN']:
            raise RuntimeError(f'Unexpected identity or state: {dev}')
    for kind in ('all','eff','err','fil','inv','sff'):
        for row in Path('/proc/net/can/rcvlist_' + kind).read_text().splitlines():
            if row.split()[:1] in (['any'], ['can0'], ['can1']):
                raise RuntimeError('CAN receiver already active')


def publish(robot, channel, done):
    """Observe fresh chain states outside the control loop. Never block on the viewer."""
    import socket
    import json
    from collections import deque
    chain = robot.motor_chain
    seen = None
    transitions = deque(maxlen=3)
    address = '\0yam-joints-' + str(os.getuid())
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        while not done.wait(.001):
            with chain.state_lock:
                if chain.state is seen:
                    continue
                seen = chain.state
                positions = chain.absolute_positions.copy()
                transitions.append(time.monotonic_ns())
            if len(transitions) < 3:
                continue
            q = robot.remapper.to_command_joint_pos_space(chain._joint_position_real_to_sim(positions))
            packet = [channel, os.getpid(), transitions[0], transitions[-1], q.tolist()]
            try:
                sock.sendto(json.dumps(packet, allow_nan=False).encode(), address)
            except OSError:
                done.wait(.01)


def startup_receive(interface, original, motor_id=None, timeout=.009, supress_warning=False):
    """Match only the driver's 10 ms bring-up request. Leave drains and cleanup alone."""
    if supress_warning or timeout != .01 or motor_id not in range(1,8):
        return original(motor_id,timeout,supress_warning)
    expected=interface.receive_mode.get_receive_id(motor_id)
    deadline=time.monotonic()+timeout
    skipped=[]
    result=None
    while True:
        remaining=deadline-time.monotonic()
        if remaining<=0:
            break
        message=original(motor_id,remaining,True)
        if message is None:
            break
        ident=message.arbitration_id
        data=message.data
        if (message.is_error_frame or message.is_remote_frame or message.is_extended_id
                or len(data)!=8 or not 1<=data[0]&15<=7
                or interface.receive_mode.get_receive_id(data[0]&15)!=ident):
            raise RuntimeError(f'{interface.channel} J{motor_id}: invalid CAN reply {ident:#x}')
        if ident==expected:
            result=message
            break
        # DM status 0 = disabled, 1 = enabled. Other IDs can still be
        # disabled during sequential bring-up. Neither can ACK this request.
        if data[0]>>4 not in (0,1):
            raise RuntimeError(f'{interface.channel} unexpected motor fault {ident:#x} status {data[0]>>4}')
        skipped.append((ident,data[0]>>4))
    if skipped or result is None:
        print(f'CAN_INIT {interface.channel} J{motor_id} expected={expected:#x} '
              f'other={skipped[:8]} matched={result is not None}',flush=True)
    return result


def start_robot(factory,driver,options):
    # Worker-local only. No patch to the installed package or runtime control loop.
    chain=driver.DMChainCanInterface
    original=chain._motor_on
    def bring_up(self):
        interface=self.motor_interface
        receive=interface._receive_message
        interface._receive_message=lambda *a,**kw: startup_receive(interface,receive,*a,**kw)
        try:
            return original(self)
        finally:
            del interface._receive_message
    chain._motor_on=bring_up
    try:
        return factory(**options)
    finally:
        chain._motor_on=original


def hardware(stop, pulse, channel):
    import threading
    from i2rt.robots.get_robot import get_yam_robot
    done = threading.Event()

    def factory(**options):
        from i2rt.motor_drivers import dm_driver
        arm = start_robot(get_yam_robot,dm_driver,options)
        try:
            threading.Thread(target=publish, args=(arm, channel, done), daemon=True).start()
            return arm
        except BaseException:
            arm.close()
            raise
    try:
        run_driver(stop, factory, channel, pulse)
    finally:
        done.set()


# Acquire permission once. No password, renewal or sudo timestamp needed at exit.
LINK_SCRIPT = """
set -eu
case "$1" in can0|can1) devices=$1 ;; both) devices="can0 can1" ;; *) exit 2 ;; esac
opened=""
cleanup() {
    rc=$?
    trap - EXIT
    for dev in $opened; do ip link set "$dev" down || rc=1; done
    exit "$rc"
}
trap cleanup EXIT
for dev in $devices; do
    ip link set "$dev" up type can bitrate 1000000
    opened="$opened $dev"
done
echo READY
read -r unused || :
"""


def with_link(command, worker, heartbeat=0):
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as link:
        try:
            if not select.select([link.stdout], [], [], 5)[0] or link.stdout.readline() != b'READY\n':
                raise RuntimeError('CAN setup failed')
            supervise(worker, heartbeat, cleanup_fd=link.stdin.fileno())
        finally:
            link.stdin.close()
            if link.wait(timeout=5):
                raise RuntimeError('CAN helper failed; verify interface state')


def main(channel, dry=False):
    if channel not in ('can0','can1','both'):
        raise ValueError('Unknown arm')
    devices = ('can0','can1') if channel == 'both' else (channel,)
    import fcntl
    import socket
    if socket.gethostname() != 'taco-Amd-Am5' or os.isatty(0):
        raise RuntimeError('Use the Windows teach console')
    with open(Path.home()/'.yam-teach.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_links()
        password = sys.stdin.buffer.readline(4096)
        if not password.endswith(b'\n'):
            raise RuntimeError('Incomplete authentication')
        if dry:
            if password != b'test-only\n':
                raise RuntimeError('Invalid test input')
            def simulated(stop, pulse, dev):
                keys = []
                while True:
                    key = stop(.05)
                    if key is True:
                        expected = [b'H', b'F'] if channel != 'both' else ([b'H',b'F'] if dev == 'can0' else [b'F'])
                        if keys != expected:
                            raise RuntimeError(f'Unexpected key sequence: {keys}')
                        return
                    if key:
                        keys.append(key)
                    pulse()
            if not select.select([0], [], [], 1)[0] or not os.read(0,4096):
                raise RuntimeError('No test heartbeat')
            supervise({dev: lambda stop, pulse, d=dev: simulated(stop, pulse, d) for dev in devices})
            check_links()
            print(channel, 'SSH heartbeat, H/F and EOF PASS')
            return
        subprocess.run(['sudo','-k'], check=True, timeout=3)
        subprocess.run(['sudo','-S','-p','','-v'], input=password, check=True, timeout=5)
        del password
        pulse = os.read(0,4096) if select.select([0], [], [], 1)[0] else b''
        if not pulse or pulse.strip(b'.'):
            raise RuntimeError('No start heartbeat')
        check_links()
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        with_link(['sudo','-n','/bin/sh','-c',LINK_SCRIPT,'yam-link',channel],
                  {dev: lambda stop, pulse, d=dev: hardware(stop, pulse, d) for dev in devices})
        check_links()
        print('can0 DOWN, can1 DOWN. Driver session ended.')


if __name__ == '__main__' and sys.argv[1:] != ['--test']:
    if len(sys.argv) != 3 or sys.argv[2] not in ('--dry', '--live'):
        raise SystemExit('Explicit mode required')
    main(sys.argv[1], dry=sys.argv[2] == '--dry')


