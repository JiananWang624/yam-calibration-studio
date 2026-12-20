"""Studio-side operator console. The detached collector owns the robot."""
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import shlex
import signal
import socket
import subprocess as sp
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from studio.linux import STATE_HOME, ROBOT_IP
from studio.recordings import recording_routes


@dataclass
class Config:
    runtime: str = field(default_factory=lambda: os.getenv('YAM_STUDIO_TELEOP', 'remote'))
    karma_dir: Path | None = None
    work_dir: Path | None = None
    proc: Path = Path('/proc')
    net: Path = Path('/sys/class/net')
    state_dir: Path = STATE_HOME
    iface: str = 'enp0s31f6'
    adb: str = 'adb'
    ssh: str = 'ssh'
    rsync: str = 'rsync'
    turnserver: Path | None = None
    turn_lib: Path | None = None
    control_port: int = 0
    relay_port: int = 8443
    devtools_port: int = 9333
    turn_port: int = 3478
    stop_timeout: float = 40
    poll_interval: float = 1

    def __post_init__(self):
        if self.runtime not in ('remote', 'local'):
            raise ValueError('YAM_STUDIO_TELEOP must be remote or local')
        local = self.runtime == 'local'
        self.control_port = self.control_port or (8450 if local else 18450)
        if self.turnserver is None:
            self.turnserver = (Path('/usr/bin/turnserver') if local else
                               Path.home()/'.local/share/yam-studio/coturn/root/usr/bin/turnserver')
        if self.turn_lib is None:
            self.turn_lib = self.turnserver.parent.parent/'lib/x86_64-linux-gnu'


def run(*args, timeout=4, **kwargs):
    result = sp.run(args, stdin=sp.DEVNULL, capture_output=True, timeout=timeout,
                    text=True, errors='replace', **kwargs)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout or f'{args[0]} failed').strip()[-400:])
    return result.stdout.strip()


def spawn(*args, **kwargs):
    return sp.Popen(args, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL, **kwargs)


def terminate(process):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except sp.TimeoutExpired:
            process.kill()
            process.wait()


def request(port, path, data=None):
    conn = HTTPConnection('127.0.0.1', port, timeout=.65)
    try:
        if data is None:
            conn.request('GET', path)
        else:
            conn.request('POST', path, json.dumps(data), {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if path == '/':
            return response.status == 200
        if response.status != 200 and not (path == '/command' and response.status == 400):
            raise RuntimeError(f'HTTP {response.status}')
        value = json.loads(response.read(1024 * 1024))
        if path == '/command':
            if not isinstance(value, dict) or not isinstance(value.get('accepted'), bool):
                raise ValueError('Invalid command reply')
            return JSONResponse(value, status_code=response.status)
        return value
    finally:
        conn.close()


def listening(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=.2):
            return True
    except OSError:
        return False


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def checked_group(raw):
    if not raw or not re.fullmatch(r'[1-9][0-9]{0,9}', raw) or not 1 < int(raw) < 2 ** 31:
        raise ValueError('Invalid collect.pgid')
    return int(raw)


def collector(cmdline, programs):
    args = cmdline.strip('\x00').split('\x00')
    return any(Path(arg).name in programs and following == 'collect'
               for arg, following in zip(args, args[1:]))


class Local:
    relay_ip = '127.0.0.1'

    def __init__(self, cfg, devices):
        self.cfg = cfg
        self.root = cfg.karma_dir or Path(os.getenv('KARMA_V4_ROOT', Path.home()/'karma-v4'))
        self.work = cfg.work_dir or Path(os.getenv('KARMA_WORK_DIR', self.root/'work'))
        self.file = self.work/'run/collect.pgid'

    def session(self):
        try:
            group = checked_group(self.file.read_text().strip())
            os.killpg(group, 0)
            return group, self.file.stat().st_mtime
        except (FileNotFoundError, ProcessLookupError):
            return None, None

    def signal(self, group):
        cmdline = read(self.cfg.proc/str(group)/'cmdline') or ''
        if not collector(cmdline, {'karma', 'run.sh'}) or os.getpgid(group) != group:
            return False
        os.killpg(group, signal.SIGINT)
        return True

    def start(self, task):
        if os.getenv('YAM_SSH_PAGE') == '1':
            # On the host, run.sh owns the container bind paths and preflight lock.
            run('bash', 'operator/collect-start.sh', task, cwd=self.root, timeout=15)
            return
        env = dict(os.environ, KARMA_WORK_DIR=str(self.work), KARMA_WORKSPACE=str(self.work),
                   KARMA_V4_ROOT=str(self.root))
        run('bash', 'operator/collect-start.sh', '--in-image', task, cwd=self.root, env=env, timeout=15)

    def monitor_command(self):
        return [os.getenv('KARMA_BIN', 'karma'), 'relay', '--host', '127.0.0.1', '--port', '8443']

    def control_ready(self):
        return True

    def link(self, reachable):
        can = {name: read(self.cfg.net/name/'operstate') for name in ('can0', 'can1')}
        return dict(host_reachable=True, iface=None, speed_mbps=None, speed_warn=False,
                    control_tunnel=None, relay_tunnel=None, can=can)

    def pull(self, name, destination):
        path = self.work/'datasets'/name
        if not path.is_dir() or path.is_symlink():
            raise ValueError('dataset_not_found')
        return path

    def close(self):
        pass


class Remote:
    relay_ip = '192.168.50.2'

    def __init__(self, cfg, devices):
        self.cfg = cfg
        self.devices = devices
        self.root = shlex.quote(str(cfg.karma_dir)) if cfg.karma_dir else '~/karma-v4'
        self.work = shlex.quote(str(cfg.work_dir)) if cfg.work_dir else self.root+'/work'
        self.tunnels = {}
        self.lock = threading.Lock()
        self.closed = False

    def ssh(self):
        if self.devices.demo:
            return [self.cfg.ssh, f'taco@{ROBOT_IP}']
        if not self.devices.ssh:
            raise RuntimeError('Connect Studio to the robot first')
        return [self.cfg.ssh, *self.devices.ssh]

    def session(self):
        # One round trip. Missing PID file and an unreachable station are distinct.
        path = self.work+'/run/collect.pgid'
        result = run(*self.ssh(), f'if [ -f {path} ]; then '
                     f'p=$(cat {path}) || exit 1; '
                     '[[ "$p" =~ ^([2-9]|[1-9][0-9]{1,8})$ ]] || exit 2; '
                     f'if kill -0 -- "-$p" 2>/dev/null; then echo "$p" "$(stat -c %Y {path})"; fi; fi')
        if not result:
            return None, None
        raw, started = result.split()
        return checked_group(raw), float(started)

    def signal(self, group):
        ssh = self.ssh()
        cmdline = run(*ssh, f'cat /proc/{group}/cmdline')
        if not collector(cmdline, {'run.sh'}):
            return False
        run(*ssh, f'kill -INT -- -{group}')
        return True

    def start(self, task):
        run(*self.ssh(), f'cd {self.root} && bash operator/collect-start.sh {shlex.quote(task)}',
            timeout=15)

    def tunnel(self, port, target):
        with self.lock:
            if self.closed:
                return False
            child = self.tunnels.get(port)
            if not child or child.poll() is not None:
                if not self.devices.demo and listening(port):
                    # Never proxy a motor command into an unrelated local listener.
                    return False
                ssh = self.ssh()
                child = self.tunnels[port] = spawn(*ssh[:-1], '-N', '-o', 'ExitOnForwardFailure=yes',
                    '-L', f'127.0.0.1:{port}:127.0.0.1:{target}', ssh[-1])
            return child.poll() is None and listening(port)

    def monitor_command(self):
        # A dedicated PTY lets us interrupt only this foreground relay, never collect.
        ssh = self.ssh()
        return [*ssh[:-1], '-tt', ssh[-1],
                f'cd {self.root} && exec bash run.sh relay --host 127.0.0.1 --port 8443']

    def control_ready(self):
        return self.tunnel(self.cfg.control_port, 8450)

    def link(self, reachable):
        cfg = self.cfg
        raw = read(cfg.net/cfg.iface/'speed')
        speed = int(raw) if raw and raw.isdigit() else None
        return dict(host_reachable=reachable, iface=cfg.iface, speed_mbps=speed,
                    speed_warn=speed is not None and speed < 1000,
                    control_tunnel=reachable and self.control_ready(),
                    relay_tunnel=reachable and self.tunnel(cfg.relay_port, 8443))

    def pull(self, name, destination):
        ssh = self.ssh()
        path = destination/name
        path.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise ValueError('invalid_destination')
        source = self.work.removeprefix('~/')
        run(self.cfg.rsync, '-rt', '-e', shlex.join(ssh[:-1]), '--',
            f'{ssh[-1]}:{source}/datasets/{name}/', str(path)+'/', timeout=1800)
        return path

    def close(self):
        with self.lock:
            self.closed = True
            for child in self.tunnels.values():
                terminate(child)
            self.tunnels.clear()


FAILURES = (OSError, ValueError, RuntimeError, sp.SubprocessError, HTTPException, WebSocketException)


def reply(ok, message, **extra):
    return dict(ok=ok, message=message, **extra)


class Teleop:
    def __init__(self, studio, config):
        self.studio = studio
        self.cfg = config
        self.runtime = (Local if config.runtime == 'local' else Remote)(config, studio.devices)
        self.monitor = None
        self.turn = None
        self.setup_lock = threading.Lock()
        self.stop_lock = threading.Lock()
        self.stopping = dict(state='idle', message=None, elapsed_s=None)
        self.last_session = (None, None)
        self.last_snapshot = None
        self.closed = threading.Event()
        self.router = APIRouter(prefix='/api/teleop')
        roots = [] if studio.devices.demo else [(Path.home()/'Videos/YAM', True)]
        roots.append((studio.library.root/'teleop-datasets', False))
        if isinstance(self.runtime, Local):
            roots.append((self.runtime.work/'datasets', False))
        self.router.include_router(recording_routes(roots))
        self.router.get('/status')(self.status)
        self.router.get('/setup-checks')(self.checks)
        self.router.post('/command')(self.command)
        self.router.post('/start-session')(self.start)
        self.router.post('/stop')(self.stop)
        self.router.post('/setup-action')(self.setup)
        self.router.post('/exit-vr')(self.exit_vr)
        self.router.post('/pull-dataset')(self.pull)

    def close(self):
        self.closed.set()
        self.runtime.close()
        with self.setup_lock:
            self.stop_monitor()
            terminate(self.turn)

    def monitoring(self):
        return self.monitor is not None and self.monitor.poll() is None

    def stop_monitor(self):
        child = self.monitor
        if child is None:
            return
        if child.poll() is None:
            try:
                if isinstance(self.runtime, Remote):
                    child.stdin.write(b'\x03')
                    child.stdin.flush()
                else:
                    child.send_signal(signal.SIGINT)
                child.wait(timeout=8)
            except (BrokenPipeError, sp.TimeoutExpired):
                terminate(child)
        child.stdin.close()
        self.monitor = None

    def monitor_action(self, enable):
        if self.studio.devices.demo or not self.studio.gate.acquire(False):
            return reply(False, 'busy')
        try:
            if not enable:
                self.stop_monitor()
                return reply(True, 'stopped')
            if self.monitoring():
                return reply(True, 'already_running')
            d = self.studio.devices
            if d.teach != 'off' or d.arm_proc or self.studio.closed.is_set():
                return reply(False, 'busy')
            self.require_idle()
            if self.runtime.link(True)['relay_tunnel'] is False:
                return reply(False, 'link_down')
            self.stop_monitor()
            self.cfg.state_dir.mkdir(parents=True, exist_ok=True)
            with (self.cfg.state_dir/'monitor.log').open('wb') as log:
                if self.preview():
                    d.video(False)
                self.monitor = sp.Popen(self.runtime.monitor_command(), stdin=sp.PIPE,
                    stdout=log, stderr=sp.STDOUT, start_new_session=True)
            deadline = time.monotonic()+18
            while self.monitoring() and time.monotonic()<deadline and not self.closed.is_set():
                try:
                    if request(self.cfg.relay_port, '/') and self.monitoring():
                        return reply(True, 'monitor_ready')
                except FAILURES:
                    pass
                time.sleep(.25)
            self.stop_monitor()
            return reply(False, f"Check {self.cfg.state_dir/'monitor.log'}")
        finally:
            self.studio.gate.release()

    def require_idle(self, *, switching=False):
        if self.monitoring() and not switching:
            raise ValueError('Stop shared preview first')
        try:
            if self.runtime.session()[0] is None:
                return
        except FAILURES as exc:
            raise ValueError(f'Cannot verify teleop state: {exc}') from exc
        raise ValueError('session_running')

    def preview(self):
        d = self.studio.devices
        return d.camera in ('starting', 'running') or bool(d.cam_proc and d.cam_proc.poll() is None)

    def start(self, data: dict):
        task = data.get('task', '')
        if not isinstance(task, str) or '\0' in task or task == '--in-image':
            return reply(False, 'invalid_task')
        if not self.studio.gate.acquire(False):
            return reply(False, 'busy')
        try:
            if self.preview():
                return reply(False, 'preview_running')
            d = self.studio.devices
            if d.teach != 'off' or d.arm_proc or self.studio.closed.is_set():
                return reply(False, 'busy')
            self.require_idle(switching=True)
            self.stop_monitor()
            self.runtime.start(task)
            self.last_session = self.runtime.session()
            if self.last_session[0] is None:
                return reply(False, 'Collect exited. Check work/run/collect.log')
            self.stopping = dict(state='idle', message=None, elapsed_s=None)
            return reply(True, 'started', pgid=self.last_session[0])
        except FAILURES as exc:
            return reply(False, str(exc))
        finally:
            self.studio.gate.release()

    def stop(self):
        with self.stop_lock:
            if self.stopping['state'] == 'stopping':
                return reply(True, 'stopping')
            try:
                group, _ = self.runtime.session()
                if group is None:
                    self.stopping = dict(state='not_running', message='not_running', elapsed_s=None)
                    return reply(False, 'not_running')
                if not self.runtime.signal(group):
                    raise ValueError('Process group does not belong to karma collect')
            except FAILURES as exc:
                self.stopping = dict(state='refused', message=str(exc), elapsed_s=None)
                return reply(False, 'refused')
            self.stopping = dict(state='stopping', message=None, elapsed_s=0.)
            threading.Thread(target=self._watch_stop, args=(group, self.stopping), daemon=True).start()
            return reply(True, 'stopping')

    def _watch_stop(self, group, progress):
        start = time.monotonic()
        while not self.closed.wait(self.cfg.poll_interval):
            try:
                if self.runtime.session()[0] != group:
                    progress.update(state='stopped', elapsed_s=time.monotonic()-start)
                    return
            except FAILURES:
                # Losing SSH is not evidence of a powered-down robot.
                pass
            progress['elapsed_s'] = time.monotonic()-start
            if progress['elapsed_s'] >= self.cfg.stop_timeout:
                progress.update(state='timeout', message='仍未退出，请拍急停')
                return

    def command(self, data: dict):
        try:
            if not self.runtime.control_ready():
                raise RuntimeError('link_down')
            return request(self.cfg.control_port, '/command', {**data, 'id': uuid4().hex})
        except FAILURES:
            return JSONResponse(dict(accepted=False, reason='link_down', seq=None), status_code=502)

    def pull(self, data: dict):
        name = data.get('name')
        if not isinstance(name, str) or not re.fullmatch('[0-9]{8}-[0-9]{6}', name):
            return reply(False, 'invalid_name')
        try:
            self.require_idle()
            path = self.runtime.pull(name, self.studio.library.root/'teleop-datasets')
            return reply(True, 'ready', path=str(path))
        except FAILURES as exc:
            return reply(False, str(exc))

    def adb(self, *args):
        return run(self.cfg.adb, *args, timeout=2)

    def page(self):
        tabs = request(self.cfg.devtools_port, '/json')
        return next((item for item in tabs if item.get('type') == 'page'
                     and item.get('url', '').startswith('http://localhost:8443/')), None)

    def forward_devtools(self):
        self.adb('forward', f'tcp:{self.cfg.devtools_port}', 'localabstract:chrome_devtools_remote')

    def exit_vr(self):
        failure = reply(False, '当前不在 VR 里')
        try:
            self.forward_devtools()
            tab = self.page()
            if not tab:
                return failure
            url = tab.get('webSocketDebuggerUrl', '')
            target = urlsplit(url)
            if target.scheme != 'ws' or target.hostname not in ('localhost', '127.0.0.1'):
                return failure
            expression = ("(()=>{const b=[...document.querySelectorAll('button')]"
                          ".find(x=>x.textContent.trim()==='Stop Teleop');"
                          "if(!b)return false;b.click();return true})()")
            with connect(url, proxy=None, open_timeout=2, close_timeout=1) as ws:
                ws.send(json.dumps(dict(id=1, method='Runtime.evaluate',
                                        params=dict(expression=expression, returnByValue=True))))
                deadline = time.monotonic()+3
                while time.monotonic() < deadline:
                    response = json.loads(ws.recv(timeout=max(0., deadline-time.monotonic())))
                    if response.get('id') == 1:
                        value = response.get('result', {}).get('result', {}).get('value')
                        if value is True or value == '已退出 VR（机器人仍上电保持）':
                            return reply(True, '已退出 VR（机器人仍上电保持）')
                        break
        except FAILURES:
            pass
        return failure

    def ports(self):
        return {'8443': self.cfg.relay_port, '3478': self.cfg.turn_port}

    def quest(self):
        result = dict(adb_state='absent', serial=None, reverse={'8443': False, '3478': False},
                      page_open=False)
        try:
            for line in self.adb('devices').splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[1] in ('device', 'unauthorized', 'offline'):
                    result.update(serial=parts[0], adb_state=parts[1])
                    break
            if result['adb_state'] == 'device':
                rules = [line.split()[-2:] for line in self.adb('reverse', '--list').splitlines()]
                result['reverse'] = {port: [f'tcp:{port}', f'tcp:{target}'] in rules
                                     for port, target in self.ports().items()}
                result['page_open'] = bool(self.page())
        except FAILURES:
            pass
        return result

    def turn_status(self):
        owned = self.turn is not None and self.turn.poll() is None
        active = listening(self.cfg.turn_port)
        return dict(running=owned or active, owned=owned, listening=active,
                    binary_found=os.access(self.cfg.turnserver, os.X_OK))

    def start_turn(self):
        cfg = self.cfg
        state = self.turn_status()
        if state['owned']:
            return reply(True, 'already_running')
        if state['listening']:
            return reply(False, 'port_in_use')
        if not state['binary_found']:
            return reply(False, f'turnserver missing: {cfg.turnserver}')
        cfg.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        env = dict(os.environ, LD_LIBRARY_PATH=str(cfg.turn_lib))
        self.turn = spawn(cfg.turnserver, '-n', '--listening-ip=127.0.0.1',
                          f'--listening-port={cfg.turn_port}', f'--relay-ip={self.runtime.relay_ip}',
                          '--lt-cred-mech', '--user=rap:rapturn', '--realm=rap',
                          '--no-tls', '--no-dtls', '--no-cli', f'--log-file={cfg.state_dir}/turn.log',
                          f'--pidfile={cfg.state_dir}/turn.pid', env=env)
        for _ in range(40):
            if self.turn.poll() is not None:
                break
            if listening(cfg.turn_port):
                return reply(True, 'started')
            time.sleep(.05)
        terminate(self.turn)
        return reply(False, f'Check {cfg.state_dir}/turn.log')

    def setup(self, data: dict):
        action = data.get('action')
        with self.setup_lock:
            try:
                if action in ('monitor_start', 'monitor_stop'):
                    return self.monitor_action(action == 'monitor_start')
                if action == 'turn_start':
                    return self.start_turn()
                if action == 'turn_stop':
                    if not self.turn or self.turn.poll() is not None:
                        return reply(False, 'not_owned')
                    terminate(self.turn)
                    return reply(True, 'stopped')
                if action == 'adb_reverse':
                    for port, target in self.ports().items():
                        self.adb('reverse', f'tcp:{port}', f'tcp:{target}')
                elif action == 'open_headset_page':
                    self.adb('shell', 'am', 'start', '-a', 'android.intent.action.VIEW',
                             '-d', 'http://localhost:8443/?xr=vr', 'com.oculus.browser')
                else:
                    return reply(False, 'unknown_action')
                self.forward_devtools()
                return reply(True, 'ok')
            except FAILURES as exc:
                return reply(False, str(exc))

    def status(self):
        try:
            self.last_session = self.runtime.session()
            reachable = True
        except FAILURES:
            reachable = False
        group, started = self.last_session
        preview = self.preview()
        link = self.runtime.link(reachable)
        if self.studio.devices.demo:
            link['relay_port'] = self.cfg.relay_port
        link.update(host_ok=False, host_status_age_s=None, relay_page=False)
        host = None
        link['monitoring'] = self.monitoring()
        if reachable and (group or link['monitoring']) and link['relay_tunnel'] is not False:
            try:
                link['relay_page'] = request(self.cfg.relay_port, '/')
            except FAILURES:
                pass
        if reachable and group and link['control_tunnel'] is not False:
            try:
                host = request(self.cfg.control_port, '/status')
                if not isinstance(host, dict) or not isinstance(host.get('t'), (float, int)):
                    raise ValueError('Invalid status')
                # Remote wall clocks can differ. Measure time since the last distinct snapshot.
                if self.last_snapshot is None or self.last_snapshot[0] != host['t']:
                    self.last_snapshot = (host['t'], time.monotonic())
                age = time.monotonic()-self.last_snapshot[1]
                link.update(host_ok=bool(host.get('server_ok')) and age <= 1.5, host_status_age_s=age)
            except FAILURES:
                host = None
        session = dict(alive=bool(group), pgid=group, started_at=started, stop=self.stopping.copy())
        return dict(mode='teleop' if group else 'preview' if preview else 'idle',
                    runtime=self.cfg.runtime, preview_running=preview, session=session,
                    link=link, quest=self.quest(), turn=self.turn_status(), host=host)

    def checks(self):
        state = self.status()
        link, quest, turn = state['link'], state['quest'], state['turn']
        steps = []

        def add(name, status, detail):
            steps.append(dict(id=name, state=status, detail=detail))

        adb = quest['adb_state']
        add('quest_usb', 'ok' if adb == 'device' else 'fail',
            'Allow USB debugging in Quest' if adb == 'unauthorized' else f"{quest['serial'] or ''} {adb}".strip())
        if 'can' in link:
            can = link['can']
            add('host_link', 'ok' if all(v == 'up' for v in can.values()) else 'fail',
                ', '.join(f'{name} {value or "missing"}' for name, value in can.items()))
        else:
            add('host_link', 'fail' if not link['host_reachable'] else 'warn' if link['speed_warn'] else 'ok',
                f"{ROBOT_IP} · {link['speed_mbps'] or '?'} Mb/s" if link['host_reachable'] else 'SSH unavailable')
        missing = [key for key, value in quest['reverse'].items() if not value]
        missing += [key for key in ('control_tunnel', 'relay_tunnel') if link[key] is False]
        add('port_forward', 'fail' if missing else 'ok', 'Missing: '+', '.join(missing) if missing else 'OK')
        add('turn', 'ok' if turn['listening'] and turn['binary_found'] else 'fail',
            f"127.0.0.1:{self.cfg.turn_port}" if turn['binary_found'] else f'turnserver missing: {self.cfg.turnserver}')
        active = state['session']['alive']
        add('session', 'ok' if active else 'unknown', f"PGID {state['session']['pgid']}" if active else 'not started')
        add('headset_page', 'ok' if quest['page_open'] else 'fail',
            'http://localhost:8443/' if quest['page_open'] else 'page not open')
        return dict(steps=steps)
