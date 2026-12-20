"""Single controlled sequence; all motions use the existing lease and feedback checks."""
import json
import threading
import time
from datetime import datetime
import cv2
import numpy as np
from scipy.spatial.transform import Rotation

from calibration import yam_preview as view
from calibration.yam_calibrate import SERIAL, digest
from studio.motion import ARRIVAL_RAD, REAL_SPEED, arrival_issues, distance, trajectory, tracking_lag, check_limits
from studio.workspace import check_dual
from studio.planner import ARMS, validate
from studio.profiles import DEFAULT
from studio.intrinsics import require_match

# After arrival the arm still rings and the hold trim closes the last residual:
# capture only after both arms have been continuously still for DWELL seconds.
DWELL = 2.
DWELL_MAX = 8.
STILL_RAD_S = .05
# Transient start refusals while the peer is still settling; retry from the fresh pose.
TRANSIENT = ('实际姿态已变化', '请等待机械臂静止')
START_RETRIES = 6


class Sequence:
    def __init__(self,studio):
        self.studio=studio
        self.d=studio.devices
        self.lib=studio.library
        self.stop=threading.Event()
        self.active=False
        self.phase='idle'
        self.error=self.task=''
        self.index=0
        self.speed=3
        self.aborted=False
        self.select(DEFAULT, *studio.profiles.load(DEFAULT))

    def select(self, key, template, sha):
        self.profile, self.template, self.digest = key, template, sha
        self.plan = template["steps"]
        self.phase, self.index, self.task, self.error = "idle", 0, "", ""

    def configure(self, data, save):
        profiles = self.studio.profiles
        if save:
            self.select(*profiles.save(data, self.profile, self.template, self.digest))
            return "Profile saved"
        key = data.get("profile")
        self.select(key, *profiles.load(key))
        return "Profile selected"

    def state(self):
        return dict(active=self.active,phase=self.phase,index=self.index,total=len(self.plan),
                    error=self.error,task=self.task,speed=self.speed,template=self.digest,profile=self.profile)

    def cancel(self,abort=False):
        self.stop.set()
        if abort:
            self.aborted=True
            if not self.active:
                self.phase='stopped'
        self.d.motion.cancel.set()

    def start(self,data,token,resume):
        speed=data.get('speed')
        if (self.active or self.lib.auto or self.d.motion.side or data.get('confirmed') is not True
                or type(speed)!=int or not 3<=speed<=(20 if self.d.demo else REAL_SPEED)):
            raise ValueError('Invalid speed or busy controller')
        if not resume and self.phase=='paused':
            raise ValueError('End the paused sequence first')
        if resume and (self.phase!='paused' or not self.task or self.task!=self.lib.active):
            raise ValueError('Cannot resume this sequence')
        if digest(self.studio.profiles.path(self.profile))!=self.digest or data.get('template')!=self.digest:
            raise ValueError('Template changed; restart Studio')
        self.token=token
        self.stop.clear()
        self.aborted=False
        for k in ARMS:
            self.d.motion.read(k,self.lease)
        if not resume:
            self.index=0
            self.task=''
            self.anchor=None
            self.attempt=None
        self.speed=speed
        self.phase='checking'
        self.error=''
        self.active=True
        self.d.scripted=True
        threading.Thread(target=self.run,daemon=True).start()
        return 'Checking route'

    def lease(self):
        s=self.studio
        return (not self.stop.is_set() and not s.closed.is_set() and s.token==self.token
                and time.monotonic()-s.clients.get(self.token,0)<1 and self.d.camera=='running')

    def check(self):
        if not self.lease():
            raise ValueError('Paused: check focus and camera connection')
        for k in ARMS:
            self.d.motion.read(k,self.lease)
        if any(not view.latest.get(serial) or time.monotonic()-view.latest[serial][1]>1 for serial in SERIAL.values()):
            raise ValueError('Camera stream stale')
        if not self.d.demo:
            require_match()
        top=view.latest[SERIAL['top']][0]
        b=top['board']
        if ((self.d.demo and not top.get('scripted')) or not b.get('center_m')
                or b.get('corners',0)<12 or b.get('rms_px',99)>2
                or not np.isfinite([*b['center_m'],*b['rvec_rad'],b['rms_px']]).all()):
            raise ValueError('Top camera: fixed board not visible')
        center=np.asarray(b['center_m'])
        rot=Rotation.from_rotvec(b['rvec_rad'])
        if self.anchor is None:
            ref=self.template['reference']['left_base_T_top_color']
            expected=np.linalg.inv(ref)@self.template['board_world']
            if (np.linalg.norm(center-self.template['top_center_m'])>.015 or
                    (rot.inv()*Rotation.from_matrix(expected[:3,:3])).magnitude()>np.radians(4)):
                raise ValueError('Board outside template: restore original position and orientation')
            self.anchor=(center,rot)
        if (np.linalg.norm(center-self.anchor[0])>.005 or
                (rot.inv()*self.anchor[1]).magnitude()>np.radians(2)):
            raise ValueError('Board moved')

    def dwell(self,side,target):
        """Wait until both arms stay still (and the moved arm on target) for DWELL s."""
        self.phase='settling'
        began=time.monotonic()
        still=None
        while time.monotonic()-began<DWELL_MAX:
            self.check()
            now=time.monotonic()
            arms=[self.d.arms[k][1] for k in ARMS]
            ok=(all(max(map(abs,a['vel'][:6]))<STILL_RAD_S for a in arms)
                and distance(self.d.arms[side][1]['q'],target)<=ARRIVAL_RAD)
            still=(still or now) if ok else None
            if still and now-still>=DWELL:
                return
            if self.stop.wait(.05):
                raise ValueError('Paused: check focus and camera connection')
        # Not fully quiet within DWELL_MAX: collect() still rejects frames off target or moving.

    def start_pose(self,fallback=None):
        """Hold pose recorded when the active task started (normally the folded rest)."""
        try:
            return json.loads((self.lib.dataset.folder/'sequence.json').read_text(encoding='utf8'))['start_rad']
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            return fallback or getattr(self,'last_start',None)

    def home_lease(self):
        # Manual return: page lease only; cameras and the board are not needed to fold the arms.
        s=self.studio
        return (not self.stop.is_set() and not s.closed.is_set() and s.token==self.token
                and time.monotonic()-s.clients.get(self.token,0)<1)

    def home(self,initial,strict=True):
        """Return both arms to the start pose, farthest arm first, through the normal motion checks.

        After solving, a refused or failed return never costs the result; the arms keep holding."""
        d=self.d
        start=self.start_pose(initial)
        lease=self.lease if strict else self.home_lease
        self.phase='homing'
        for side in sorted(ARMS,key=lambda k:-distance(d.arms[k][1]['goal'],start[k])):
            target=np.degrees(start[side]).tolist()
            target[1],target[2]=max(target[1],.1),max(target[2],.1)
            if distance(d.arms[side][1]['goal'],np.radians(target))<=1e-3:
                continue
            try:
                for retry in range(START_RETRIES+1):
                    if strict:
                        self.check()
                    elif not lease():
                        raise ValueError('Paused: check focus and connection')
                    arm=d.arms[side][1]
                    try:
                        d.motion.start({'side':side,'from':np.degrees(arm['q']).tolist(),'degrees':target,
                                        'speed':self.speed,'edited':[True]*6},lease)
                        break
                    except ValueError as exc:
                        if retry==START_RETRIES or not any(m in str(exc) for m in TRANSIENT) or self.stop.wait(.5):
                            raise
                while d.motion.side:
                    self.stop.wait(.04)
                if not d.motion.arrived:
                    raise ValueError(d.motion.error or 'Arrival not confirmed')
            except ValueError as exc:
                self.studio.log(f'Return to start pose failed ({side}): {exc} - holding')
                return False
        return True

    def go_home(self,token):
        """Home button: available when idle, paused, stopped or done; Pause/halt interrupts it."""
        if self.active or self.d.motion.side:
            raise ValueError('Pause the sequence first')
        if self.start_pose() is None:
            raise ValueError('No recorded start pose: start auto calibration once from the folded rest')
        for k in ARMS:
            arm=self.d.arms[k][1]
            if arm.get('status')!='POSE' or len(arm.get('goal') or [])!=6:
                raise ValueError('Hold both arms first')
        previous,self.token=self.phase,token
        self.stop.clear()
        self.active=True

        def work():
            try:
                if self.home(None,strict=False):
                    self.studio.log('Both arms back at the start pose')
            except Exception as exc:
                self.studio.log(f'Return to start pose failed: {exc} - holding')
            finally:
                self.active=False
                self.phase=previous
        threading.Thread(target=work,daemon=True).start()
        return 'Returning to the start pose'

    def collect(self,side,split,target=None):
        self.phase='capture'
        since=time.monotonic()
        frames={}
        while time.monotonic()-since<8:
            self.check()
            item=view.latest[SERIAL[side]]
            x,t,_,rgb,_=item
            b=x['board']
            sync=x['sync']
            if t>since+.3 and not sync.get('issue') and b.get('corners',0)>=12 and b.get('rms_px',99)<=1.5:
                if target is not None:
                    q=np.mean([r[3][:6] for r in sync['bracket']],axis=0)
                    if (not np.isfinite(q).all() or distance(q,target)>ARRIVAL_RAD
                            or distance(q,self.d.arms[side][1]['q'])>np.radians(.1)):
                        frames.clear()
                        self.stop.wait(.05)
                        continue
                if t not in frames:
                    sharp=cv2.Laplacian(cv2.cvtColor(rgb,cv2.COLOR_BGR2GRAY),cv2.CV_32F).var()
                    if sharp>=10:
                        frames[t]=(b['rms_px'],item)
                if len(frames)>=3:
                    best=min(frames.values(),key=lambda x:x[0])[1]
                    self.check()
                    if self.lib.save_selected(side,split,best):
                        return
                    frames.clear()
            self.stop.wait(.05)
        raise ValueError(side+': check board, focus, pairing and pose diversity')

    def run(self):
        d=self.d
        try:
            if d.demo:
                deadline=time.monotonic()+3
                while not view.latest.get(SERIAL['top'],({},))[0].get('scripted'):
                    if self.stop.wait(.03) or time.monotonic()>deadline:
                        break
            self.check()
            initial={k:d.arms[k][1]['goal'][:] for k in ARMS}
            validate(self.plan[self.index:],initial,self.check)
            self.check()
            # Reject an already blocked first increment before creating a task
            # or spending time collecting overhead frames.
            for side in ARMS:
                step=next((r for r in self.plan[self.index:] if r['side']==side),None)
                if step is None:
                    continue
                arm=d.arms[side][1]
                point=next(trajectory(arm['goal'],np.radians(step['degrees']),self.speed))
                lag=tracking_lag(arm,point)
                if lag:
                    raise ValueError('Start pose: '+side+' '+lag)
            if not self.task:
                self.last_start=initial
                self.lib.action('new',{'name':'YAM Auto '+datetime.now().strftime('%Y-%m-%d %H-%M-%S')})
                self.task=self.lib.active
                (self.lib.dataset.folder/'sequence.json').write_text(json.dumps(dict(
                    profile=self.profile,template=self.template,sha256=self.digest,start_rad=initial,speed=self.speed)),encoding='utf8')
            while self.index<len(self.plan):
                self.check()
                step=self.plan[self.index]
                side,split=step['side'],step['split']
                if split!='transit':
                    while self.lib.state()['counts']['top'][split]<3:
                        self.collect('top',split)
                self.phase='moving'
                self.check()
                arm=d.arms[side][1]
                target=np.radians(step['degrees'])
                if distance(arm['goal'],target)>1e-6:
                    if self.attempt is None:
                        self.attempt=(arm['q'][:],arm['goal'][:])
                    for retry in range(START_RETRIES+1):
                        arm=d.arms[side][1]
                        payload={'side':side,'from':np.degrees(arm['q']).tolist(),'degrees':step['degrees'],
                                 'speed':self.speed,'edited':[True]*6}
                        try:
                            d.motion.start(payload,self.lease)
                            break
                        except ValueError as exc:
                            if retry==START_RETRIES or not any(m in str(exc) for m in TRANSIENT):
                                raise
                            if self.stop.wait(.5):
                                raise ValueError('Paused: check focus and camera connection')
                            self.check()
                    while d.motion.side:
                        self.check()
                        self.stop.wait(.04)
                    if not d.motion.arrived:
                        raise ValueError(d.motion.error or 'Arrival not confirmed')
                self.check()
                measured=d.arms[side][1]
                q=measured['q']
                if distance(q,target)>ARRIVAL_RAD or max(map(abs,measured['vel']))>=.05:
                    raise ValueError('Target tracking error')
                # A resume after the last ACK must not turn a stall into success.
                if self.attempt is not None and arrival_issues(measured,target,*self.attempt):
                    raise ValueError('Arrival not confirmed')
                if min(q[1:3]) < 0:
                    raise ValueError('J2/J3 still below zero after recovery')
                check_limits(np.degrees(q).tolist(),start=True)
                check_dual(side,q,q,d.arms['right' if side=='left' else 'left'][1]['q'])
                if split!='transit':
                    self.dwell(side,target)
                    self.collect(side,split,target)
                self.index+=1
                self.attempt=None
            self.check()
            self.phase='solving'
            self.lib.action('solve',{})
            self.home(initial)
            self.phase='done'
            self.studio.log('Automatic calibration complete')
        except Exception as exc:
            self.stop.set()
            d.motion.halt()
            self.error=str(exc)
            self.studio.log(self.error)
            self.phase='paused' if self.task and not self.aborted else 'stopped'
        finally:
            d.scripted=False
            self.active=False
