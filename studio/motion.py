"""One outstanding absolute setpoint. No trajectory queue on the robot."""
import math
import secrets
import struct
import threading
import time
from studio.workspace import check_path, check_dual
from scripts.remote.yam_teach import LIMITS_DEG, START_LIMITS_DEG, REAL_SPEED, SEGMENT_PERIOD as PERIOD


LIMITS = list(LIMITS_DEG)
# After arrival the robot-side hold trim keeps closing the last residual (<1 deg/s),
# so both arms may creep a few tenths of a degree; 1 deg matches the request check.
DRIFT = math.radians(1)
MAX_SPEED = 20
ARRIVAL_RAD = math.radians(1)
SETTLE_SECONDS = .2
MAX_ACCELERATION = 60  # deg/s², nominal trapezoidal reference; interruption can stop immediately


def vector(values):
    if not isinstance(values,list) or len(values)!=6 or not all(
            type(x) in (float,int) and abs(x)<1000 for x in values):
        raise ValueError('需要六个有限的关节角')
    return values


def check_limits(deg, *, start=False):
    limits = START_LIMITS_DEG if start else LIMITS
    for i,(x,(lo,hi)) in enumerate(zip(vector(deg),limits),1):
        if not lo-1e-12<=x<=hi+1e-12:
            raise ValueError(f'J{i} 超出软件范围 {lo}° 至 {hi}°，请先手动调整')


def distance(a,b):
    return max(abs(x-y) for x,y in zip(a,b))


def trajectory(start,end,speed=3):
    # Synchronized triangular/trapezoidal profile; never catch up after a late ACK.
    if type(speed) is not int or not 3 <= speed <= MAX_SPEED:
        raise ValueError('速度必须在 3–20 °/s 之间')
    delta=math.degrees(distance(start,end))
    if delta==0:
        yield list(end)
        return
    peak=min(speed,math.sqrt(delta*MAX_ACCELERATION))
    ramp=peak/MAX_ACCELERATION
    duration=delta/peak+ramp
    n=math.ceil(max(.32,duration)/PERIOD)
    for i in range(1,n+1):
        t=duration*i/n
        edge=min(t,duration-t)
        travel=(.5*MAX_ACCELERATION*edge**2 if edge<ramp else peak*(edge-ramp/2))
        fraction=travel/delta if t<=duration/2 else 1-travel/delta
        yield [x+(y-x)*fraction for x,y in zip(start,end)]


def tracking_lag(arm,point):
    q,goal=arm['q'],arm['goal']
    lag=[abs(point[i]-q[i]) if abs(point[i]-q[i])>abs(goal[i]-q[i])
         else 0 for i in range(6)]
    if max(lag)>.035:
        axis=lag.index(max(lag))
        return (f'J{axis+1} · tracking lag {lag[axis]:.5f} rad; holding '
                f'(q={math.degrees(q[axis]):.3f}°, goal={math.degrees(goal[axis]):.3f}°)')
    return ''


def arrival_issues(arm, end, initial, start):
    """Require real progress, not just an ACK inside the arrival band."""
    issues = []
    attempted = []
    responded = False
    for i,(actual,goal,before,held,vel) in enumerate(zip(
            vector(arm['q']),end,initial,start,vector(arm['vel']))):
        delta = goal-before
        changed = abs(goal-held)>1e-6
        missed = False
        if changed and abs(delta)>1e-6:
            attempted.append(i)
            missed = (actual-before)*delta < .5*delta*delta
            responded |= not missed and abs(actual-before)>math.radians(.025)
        if (i in (1,2) and actual<0) or (missed and abs(delta)>math.radians(.5)) or abs(actual-goal)>ARRIVAL_RAD or abs(vel)>=.05:
            issues.append(i)
    return issues or ([] if responded else attempted)


def arrival_error(side, arm, end, axes):
    # An acknowledged command is not evidence of encoder movement.
    q, vel = arm['q'], arm['vel']
    detail = '; '.join(
        f'J{i+1} q={math.degrees(q[i]):.3f}° goal={math.degrees(end[i]):.3f}° '
        f'v={vel[i]:.3f} rad/s' for i in axes)
    return f'指令已发送，实测角度未确认到位 · {side} · {detail or "Unstable feedback"}'


class Motion:
    def __init__(self,devices):
        self.d=devices
        self.side=None
        self.target=None
        self.arrived=False
        self.error=""
        self.lock=threading.Lock()
        self.cancel=threading.Event()
        for (lo,hi),(a,b) in zip(LIMITS,devices.fk.limits):
            if not a<math.radians(lo)<math.radians(hi)<b:
                raise ValueError('运动范围与模型不一致')

    def read(self,side,lease,seq=None):
        if not lease():
            raise ValueError('控制页失焦或失联，保持最后指令')
        if not self.d.feedback_ready():
            raise ValueError('双臂反馈未就绪')
        for key in ('left','right'):
            ts,arm=self.d.arms[key]
            if (time.monotonic()-ts>.65 or not arm['hold'] or arm['status']!='POSE'
                    or not arm.get('motionReady')):
                raise ValueError('两臂均需六轴保持且反馈在线，请核对版本与状态')
            q,goal=vector(arm['q']),vector(arm['goal'])
            refusal=arm.get('motionReject')
            if key==side and seq is not None and refusal and refusal[0]==seq:
                raise ValueError(f"{side} · {refusal[1]}")
            if distance(q,goal)>.04:
                axis=max(range(6),key=lambda i:abs(q[i]-goal[i]))
                raise ValueError(f'{key} J{axis+1} · 保持偏差过大，暂停运动 ({distance(q,goal):.5f} rad)')
            if key==side:
                check_limits(list(map(math.degrees,q)),start=True)
                check_limits(list(map(math.degrees,goal)),start=True)
                selected=arm
        return selected

    def start(self,data,lease):
        side=data.get('side')
        speed=data.get('speed',3)
        if type(speed) is not int or not 3 <= speed <= MAX_SPEED:
            raise ValueError('速度必须在 3–20 °/s 之间')
        if not self.d.demo and speed>REAL_SPEED:
            raise ValueError('超过真机已开放的速度范围')
        if side not in ('left','right'):
            raise ValueError('一次只可移动一臂')
        degrees=vector(data.get('degrees'))
        check_limits(degrees)
        reference=vector(data.get('from'))
        edited=data.get('edited')
        if not isinstance(edited,list) or len(edited)!=6 or any(type(v)!=bool for v in edited):
            raise ValueError('请刷新页面，重新选择要编辑的轴')
        with self.lock:
            if self.side:
                raise ValueError('已有运动正在执行')
            arm=self.read(side,lease)
            if distance(reference,list(map(math.degrees,arm['q'])))>1:
                raise ValueError('实际姿态已变化，请重新读取当前角度')
            if max(map(abs,vector(arm['vel'])))>.05:
                raise ValueError('请等待机械臂静止')
            end=[math.radians(value) if edited[i] else arm['goal'][i]
                 for i,value in enumerate(degrees)]
            check_limits(list(map(math.degrees,end)))
            if distance(end,arm['goal'])<1e-6:
                raise ValueError('目标没有变化')
            peer='right' if side=='left' else 'left'
            other=self.d.arms[peer][1]
            fixed=vector(other['q']).copy()
            if max(map(abs,vector(other['vel'])))>.05:
                raise ValueError('请等待机械臂静止')
            self.cancel.clear()
            self.arrived=False
            self.error=""
            self.target=end
            self.side=side
        # Reserve the motion slot but leave Halt responsive during path subdivision.
        try:
            check_dual(side,arm['goal'],end,fixed)
            check_dual(side,arm['q'],arm['goal'],fixed)
            with self.lock:
                current=self.read(side,lease)
                stationary=self.d.arms[peer][1]
                if (self.cancel.is_set() or distance(current['goal'],arm['goal'])>1e-6 or
                        distance(current['q'],arm['q'])>DRIFT or
                        distance(stationary['q'],fixed)>DRIFT or
                        max(map(abs,vector(current['vel'])+vector(stationary['vel'])))>.05):
                    raise ValueError('实际姿态已变化，请重新读取当前角度')
                threading.Thread(target=self.run,args=(side,arm['goal'],end,lease,speed,peer,fixed),
                                 daemon=True).start()
        except BaseException:
            with self.lock:
                self.side=self.target=None
            raise
        return '开始逐步发送目标，请保持工作台在前台'

    def halt(self):
        with self.lock:
            self.cancel.set()
        return '已停止发送新目标，请核对保持反馈'

    def run(self,side,start,end,lease,speed,peer,fixed):
        try:
            began=time.monotonic()
            initial=self.read(side,lease)['q'][:]
            seq=secrets.randbits(32)
            for point in trajectory(start,end,speed):
                # ACK means the driver accepted a setpoint, not that the arm
                # reached it. Never queue or retransmit a segment while lagging.
                until=time.monotonic()+.5
                while True:
                    with self.lock:
                        if self.cancel.is_set():
                            self.d.log('运动已暂停，请核对实际姿态')
                            return
                        measured=self.read(side,lease)
                        if distance(self.d.arms[peer][1]['q'],fixed)>DRIFT:
                            raise ValueError('实际姿态已变化，请重新读取当前角度')
                        lag=tracking_lag(measured,point)
                        if not lag:
                            check_path(side,measured['q'],point)
                            sent=time.monotonic()
                            seq=(seq+1)&0xffffffff
                            raw=struct.pack('!6fBI',*point,speed,seq)
                            expected=list(struct.unpack_from('!6f',raw))
                            self.d.setpoint(side,raw,expected)
                            break
                    if time.monotonic()>=until:
                        raise ValueError(side+' '+lag)
                    if self.cancel.wait(.01):
                        return
                while not self.cancel.wait(.005):
                    arm=self.read(side,lease,seq)
                    elapsed=time.monotonic()-sent
                    if elapsed>.75:
                        raise ValueError('未及时确认目标，已停止下发')
                    if (elapsed>=PERIOD and (self.d.demo or arm.get('motionAck')==seq)
                            and distance(arm['goal'],expected)<2e-7):
                        break
                else:
                    return
            deadline=time.monotonic()+2
            settled=None
            while not self.cancel.wait(.05):
                arm=self.read(side,lease)
                if distance(self.d.arms[peer][1]['q'],fixed)>DRIFT:
                    raise ValueError('实际姿态已变化，请重新读取当前角度')
                issues=arrival_issues(arm,end,initial,start)
                stamp=self.d.arms[side][0]
                if issues:
                    settled=None
                elif (settled is None or stamp-settled[2]>.15 or
                      distance(settled[1],arm['q'])>math.radians(.1)):
                    settled=(stamp,arm['q'][:],stamp)
                elif stamp-settled[0]>=SETTLE_SECONDS:
                    check_dual(side,arm['q'],arm['q'],self.d.arms[peer][1]['q'])
                    if self.cancel.is_set() or not lease():
                        return
                    self.arrived=True
                    elapsed=time.monotonic()-began
                    average=math.degrees(distance(initial,arm['q']))/max(.001,elapsed)
                    error=math.degrees(distance(arm['q'],end))
                    self.d.log(f'已稳定，最大偏差 {error:.3f}° · 指令上限 {speed}°/s · 耗时 {elapsed:.2f}s · 最大轴平均速度 {average:.2f}°/s')
                    return
                else:
                    settled=(settled[0],settled[1],stamp)
                if time.monotonic()>deadline:
                    raise ValueError(arrival_error(side, arm, end, issues))
        except Exception as exc:
            self.error='运动中止：'+str(exc)
            self.d.log(self.error)
        finally:
            with self.lock:
                self.target=None
                self.side=None
