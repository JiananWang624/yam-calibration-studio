"""Studio device owner. The browser never owns a camera process or the CAN heartbeat."""
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import subprocess as sp
import sys
import threading
import time

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

from calibration import yam_preview as view
from calibration.yam_fk import FK
from calibration.yam_calibrate import SERIAL
from studio import linux
from studio.motion import Motion, LIMITS, REAL_SPEED, START_LIMITS_DEG

ROOT = view.ROOT
WIN = ROOT/'scripts/windows'
WINDOWS = sys.platform == 'win32'
SSH = 'ssh.exe' if WINDOWS else 'ssh'
HIDDEN = getattr(sp,'CREATE_NO_WINDOW',0)
HOST = 'taco-Amd-Am5'


def launch(fn,*args):
    thread = threading.Thread(target=fn,args=args,daemon=True)
    thread.start()
    return thread


def ps(operation):
    cmd = ['powershell.exe','-NoProfile','-NonInteractive','-File',str(WIN/'robot-connect.ps1'),'-'+operation]
    run = sp.run(cmd, cwd=ROOT, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.STDOUT,
                 timeout=190, creationflags=HIDDEN)
    text = run.stdout.decode('utf8',errors='replace')
    if run.returncode:
        raise RuntimeError('连接或预检失败，请检查网线、主机和终端占用。'+text[-550:])
    return text


def pose(fk, packet):
    try:
        t = fk(packet['q'])
        packet.update(baseGrip=t.tolist(),xyz=t[:3,3].tolist(),rpy=Rotation.from_matrix(t[:3,:3]).as_euler('xyz',degrees=True).tolist())
    except ValueError:
        packet.update(baseGrip=None,xyz=[],rpy=[],fkIssue='超出模型范围')
    return packet


class Devices:
    def __init__(self, log, demo=False):
        self.log, self.demo = log, demo
        self.connected = False
        self.network = '未连接'
        self.host = HOST if not demo else 'Studio Simulator'
        self.camera = self.teach = 'off'
        self.arms = {}
        self.fk = FK()
        self.motion = Motion(self)
        self.cam_proc = self.arm_proc = self.reader = None
        self.cam_start = 0
        self.guard = None
        self.arm_lock = threading.RLock()
        self.ended = threading.Event()
        self.ssh = []
        self.local_station = False
        self.owns_link = False
        self.home = Path(os.environ.get('LOCALAPPDATA',str(ROOT)))/'YAM' if WINDOWS else linux.STATE_HOME
        self.teach_password = None
        self.require_teleop_idle = None
        self.dry = False
        view.errors = []

    def connect(self):
        if self.connected:
            self.ping()
            if self.connected:
                return '连接已就绪'
        if not self.demo:
            if self.teach not in ('off','fault') or self.arm_proc:
                raise ValueError('示教运行中，禁止重配网络')
            if self.local_station:
                if not linux.station_identity(HOST):
                    raise RuntimeError('Local mode requires the configured robot PC and account')
                self.network = '本机已连接'
                self.connected = True
                return self.network
            if WINDOWS:
                inactive = 'Inactive' in ps('Status')
                self.owns_link |= inactive
                output = ps('StudioLink')
                lines = output.splitlines()
                key = next((x[8:] for x in lines if x.startswith('YAM_KEY ')),None)
                if not key or HOST not in lines or 'taco' not in lines:
                    raise RuntimeError('SSH 身份或主机名不符')
                hosts = self.home/'studio.known_hosts'
                hosts.write_text(key+'\n',encoding='ascii')
                self.ssh = ['-F','NUL','-b','192.168.50.2','-o','BatchMode=yes','-o','ConnectTimeout=6',
                            '-o','StrictHostKeyChecking=yes','-o','IdentitiesOnly=yes','-o','HostKeyAlgorithms=ssh-ed25519',
                            '-o','UserKnownHostsFile="'+hosts.as_posix()+'"','-o','ServerAliveInterval=2',
                            '-o','ServerAliveCountMax=2','-i',str(Path.home()/'.ssh/yam_taco'),'-T','taco@192.168.50.1']
            else:
                self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
                ssh = linux.ssh_options(self.home)
                result = sp.run([SSH, *ssh, 'hostname; whoami'], stdin=sp.DEVNULL,
                                capture_output=True, timeout=10)
                if result.returncode or result.stdout.splitlines() != [HOST.encode(), b'taco']:
                    raise RuntimeError('SSH 身份或主机名不符：'+result.stderr.decode('utf8','replace')[-300:])
                self.ssh = ssh
        self.connected = True
        self.network = '演示连接' if self.demo else 'SSH 已连接'
        return self.network

    def ping(self):
        if self.demo or not self.connected or self.arm_proc:
            return
        if self.local_station:
            self.connected = linux.station_identity(HOST)
            if not self.connected:
                self.network = '未连接'
            return
        try:
            response = sp.run([SSH, *self.ssh, 'hostname'], stdin=sp.DEVNULL, capture_output=True,
                              creationflags=HIDDEN, timeout=10)
            ok = not response.returncode and response.stdout.strip()==HOST.encode()
        except (OSError,sp.TimeoutExpired):
            ok = False
        if not ok and not self.arm_proc:
            self.connected = False
            self.network = 'SSH 连接中断'
            self.log('SSH 探测失败，请检查直连网络')

    def disconnect(self):
        if self.teach != 'off' or self.arm_proc:
            raise ValueError('请先结束示教，故障时先检查设备及 CAN')
        self.video(False)
        if not self.demo and WINDOWS:
            ps('Stop')
        self.owns_link = self.connected = False
        self.network = '未连接'
        return '已断开连接'

    def check(self):
        if self.arm_proc or self.teach not in ('off','fault'):
            raise ValueError('示教期间不执行静态检查')
        if not self.demo:
            if WINDOWS:
                ps('TeachCheck')
            else:
                if not self.connected or not (self.ssh or self.local_station):
                    raise ValueError('请先连接机器人')
                report = linux.teach_check(self.ssh, local=self.local_station)
                reports = ROOT/'reports'
                reports.mkdir(exist_ok=True)
                stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
                (reports/f'{stamp}--teach-check.json').write_text(json.dumps(report, indent=2)+'\n',
                                                               encoding='utf8')
                if report.get('dirty'):
                    self.log('远端工作区存在变更：'+', '.join(report['dirty']))
        self.teach = 'off'
        self.arms.clear()
        return '已核对驱动基线、映射与静态模型。两路 CAN 均 DOWN'

    def video(self, enabled):
        if not enabled:
            self.camera = 'off'
            view.stop.set()
            if self.cam_proc and self.cam_proc.poll() is None:
                self.cam_proc.terminate()
                self.cam_proc.wait(timeout=5)
            if self.reader:
                self.reader.join(timeout=5)
                if self.reader.is_alive():
                    raise RuntimeError('相机线程尚未退出')
            view.latest.clear()
            self.reader = self.cam_proc = None
            self.camera = 'off'
            return '已关闭相机'
        if not self.connected:
            raise ValueError('请先连接机器人')
        if self.camera in ('starting','running'):
            return '相机已启动'
        if self.require_teleop_idle:
            self.require_teleop_idle()
        self.video(False)
        view.stop.clear()
        view.errors.clear()
        self.cam_start = time.monotonic()
        self.camera = 'starting'
        try:
            if self.demo:
                from studio.demo import render_loop
                self.reader = launch(render_loop, self)
            else:
                cmd = linux.station_python() if self.local_station else [SSH,*self.ssh,linux.REMOTE_PYTHON]
                self.cam_proc = sp.Popen(cmd, cwd=linux.station_dir() if self.local_station else None,
                    stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE,creationflags=HIDDEN,
                    start_new_session=not WINDOWS)
                launch(self._errors, self.cam_proc.stderr)
                self.cam_proc.stdin.write((ROOT/'scripts/remote/yam_stream.py').read_bytes())
                self.cam_proc.stdin.close()
                self.reader = launch(view.receive, self.cam_proc.stdout)
        except Exception:
            self.video(False)
            self.camera = 'error'
            raise
        return '三路相机启动中'

    def _errors(self, pipe):
        for line in pipe:
            self.log(line.decode('utf8','replace').strip()[:240])

    def _teach(self, proc):
        down = ready = False
        try:
            for raw in proc.stdout:
                line = raw.decode('utf8','replace').strip()
                if line.startswith('YAM_STATE '):
                    try:
                        data = json.loads(line[10:])
                        side = {'can0':'left','can1':'right'}[data.pop('channel')]
                        if len(data['q']) != 6 or not all(math.isfinite(x) for x in data['q']):
                            raise ValueError()
                        json.dumps(data,allow_nan=False)
                        self.arms[side] = (time.monotonic(),pose(self.fk,data))
                        if ready and len(self.arms)==2 and self.teach=='starting':
                            self.teach = 'running'
                    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                        self.log('忽略异常遥测')
                    continue
                if line.startswith('READY can0 can1'):
                    ready = True
                if 'FAULT:' in line:
                    self.teach = 'fault'
                if 'can0 DOWN, can1 DOWN' in line or (self.dry and 'EOF PASS' in line):
                    down = True
                if line and not line.startswith('YAM_KEY'):
                    self.log(line[:230])
        finally:
            code = proc.wait()
            with self.arm_lock:
                clean = down and code==0 and self.teach=='stopping'
                self.teach = 'off' if clean else 'fault'
                self.arm_proc = None
                self.arms.clear()
                if self.guard:
                    self.guard.close()
                    self.guard = None
                self.log('示教结束，两路 CAN 已关闭' if clean else '示教异常，请核对两臂实际状态和 CAN，禁止自动重启')
                self.ended.set()

    def start(self, dry=False, authorized=lambda: True):
        if self.local_station:
            raise ValueError("Use the laptop teaching launcher for gravity compensation.")
        if self.require_teleop_idle:
            self.require_teleop_idle()
        if not self.connected or self.teach!='off' or self.arm_proc:
            raise ValueError('请先连接并确认未运行其他示教')
        if not (self.demo or WINDOWS or dry or self.teach_password):
            raise ValueError('Linux 真机示教需要从终端以 --enable-teaching 启动 Studio。')
        self.check()
        if not authorized():
            raise ValueError("控制页面已变更，启动已取消")
        self.dry = dry
        self.ended.clear()
        self.teach = 'starting'
        if self.demo:
            for side in ('left','right'):
                packet=dict(q=np.radians([0,90,90,0,0,0]).tolist(),vel=[0.]*6,eff=[0.]*6,
                            gripper=.5,hold=False,error=0.,status='FREE')
                self.arms[side]=(time.monotonic(),pose(self.fk,packet))
            self.teach = 'running'
            return '演示双臂运行中'
        try:
            self.guard = ExitStack()
            if WINDOWS:
                import win32crypt, win32file
                handle = win32file.CreateFile(str(self.home/'teaching.lock'),win32file.GENERIC_READ|win32file.GENERIC_WRITE,
                    0,None,win32file.OPEN_ALWAYS,0,None)
                self.guard.callback(handle.Close)
                if dry:
                    password = b'test-only'
                else:
                    stored = (self.home/'taco-sudo.dpapi').read_text(encoding='ascii')
                    password = win32crypt.CryptUnprotectData(bytes.fromhex(stored),None,None,None,0)[1].decode('utf-16-le').encode()
            else:
                import fcntl
                lock = self.guard.enter_context((self.home/'teaching.lock').open('a'))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                password = b'test-only' if dry else self.teach_password
            proc = sp.Popen([sys.executable,'-Bu',str(ROOT/'scripts/teach-console.py'),'both',
                            '--studio-test' if dry else '--studio',*self.ssh],
                            cwd=ROOT,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.STDOUT,creationflags=HIDDEN,
                            start_new_session=not WINDOWS)
            self.arm_proc = proc
            launch(self._teach,proc)
            proc.stdin.write(password+b'\n')
            proc.stdin.flush()
        except Exception:
            if self.arm_proc:
                self.arm_proc.stdin.close()
            else:
                if self.guard:
                    self.guard.close()
                    self.guard = None
                self.teach = 'off'
            raise RuntimeError('无法启动示教，请检查示教占用、已存凭据与 SSH')
        return '等待两臂独立反馈'

    def end(self):
        with self.arm_lock:
            if self.demo:
                self.teach = 'off'
                self.arms.clear()
                return '已结束演示'
            if not self.arm_proc:
                raise ValueError('无活动控制进程，故障时请核对实物并执行预检')
            self.teach = 'stopping'
            self.arm_proc.stdin.close()
        if not self.ended.wait(12) or self.teach!='off':
            raise RuntimeError('停止未确认，请核查两臂与总线')
        return '示教已退出'

    def feedback_ready(self):
        now = time.monotonic()
        return self.teach=='running' and all(
            k in self.arms and now-self.arms.get(k,(-math.inf,))[0]<1
            for k in ('left','right'))

    def setpoint(self,side,raw,expected):
        if self.demo:
            packet=dict(self.arms[side][1],q=expected,goal=expected,errors=[0.]*6)
            self.arms[side]=(time.monotonic(),pose(self.fk,packet))
        else:
            pipe=self.arm_proc.stdin
            pipe.write({'left':b'1M','right':b'2M'}[side]+raw.hex().encode()+b'\n')
            pipe.flush()

    def wrist(self,side,hold,full=False):
        target = {'left':b'1','right':b'2','both':b'3'}[side]
        if not self.feedback_ready():
            raise ValueError('两臂反馈未就绪')
        if self.demo:
            for key,(_,data) in self.arms.copy().items():
                if key==side or side=='both':
                    data['hold']=hold
                    data.update(goal=data['q'] if hold and full else None,motionReady=True)
                    data['status']=('POSE' if full else 'HOLD') if hold else 'FREE'
        else:
            self.arm_proc.stdin.write(target+((b'P' if full else b'H') if hold else b'F')+b'\n')
            self.arm_proc.stdin.flush()
        return '请求已发送，请以反馈状态为准'

    def state(self):
        now = time.monotonic()
        if self.demo and self.teach=='running' and self.camera=='off':
            for side,(_,packet) in self.arms.copy().items():
                self.arms[side]=(now,self.arms.get(side,(now,packet))[1])
        cameras = {}
        for side,s in SERIAL.items():
            item = view.latest.get(s)
            if item:
                info,t = item[:2]
                cameras[side] = {k:info[k] for k in ('serial','fps','valid','gaps','board')}
                cameras[side].update(pairMs=info['sync'].get('pair_ms'),jointHz=info['sync'].get('joint_hz'),
                                     age=now-t,issue=view.issues.get(info['sync'].get('issue'),''))
        if self.camera in ('starting','running'):
            if view.stop.is_set() or ((self.camera=='running' or now-self.cam_start>25)
                                      and (len(cameras)<3 or any(x['age']>6 for x in cameras.values()))):
                self.camera = 'error'
                self.log('相机中断，请检查 USB、占用及 SSH 后重启相机')
            elif len(cameras)==3:
                self.camera = 'running'
        arms = {k:dict(d,age=now-t,motionTarget=self.motion.target if self.motion.side==k else None,
                       motion='moving' if self.motion.side==k else 'idle')
                for k,(t,d) in self.arms.copy().items()}
        return dict(demo=self.demo,connected=self.connected,network=self.network,host=self.host,
                    speedLimit=20 if self.demo else REAL_SPEED,jointLimits=LIMITS,startLimits=START_LIMITS_DEG,fromToleranceDeg=1,
                    armActive=self.arm_proc is not None or (self.demo and self.teach=='running'),
                    camera=self.camera,teach=self.teach,arms=arms,cameras=cameras)

