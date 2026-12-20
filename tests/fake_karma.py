"""Loopback-only T051 fixtures. The relay simulates signalling, not video."""
import json
import os
from pathlib import Path
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time


DATASET = '20261220-221500'
CAMERAS = ('top', 'left_wrist', 'right_wrist')


def record(root, **event):
    with (root/'events.jsonl').open('a') as log:
        print(json.dumps(event, ensure_ascii=False), file=log)


def executable(root, name, args):
    """Entry point of the temporary binaries, independent of the workstation."""
    record(root, binary=name, args=args)
    if name == 'adb':
        if args[:1] == ['-s']:
            args = args[2:]
        if args[0] == 'devices':
            print('List of devices attached')
            state = (root/'adb-state').read_text()
            if state != 'absent':
                print('QUEST-DEMO\t' + state)
        elif args[:2] == ['reverse', '--list']:
            for path in sorted(root.glob('tcp:*')):
                print('UsbFfs', path.name, path.read_text())
        elif args[0] == 'reverse':
            (root/args[1]).write_text(args[2])
        elif args[:3] == ['shell', 'am', 'start']:
            (root/'headset').touch()
        return
    if name == 'turnserver':
        port = next(i.split('=')[1] for i in args if i.startswith('--listening-port='))
        with socket.create_server(('127.0.0.1', int(port))) as server:
            while True:
                server.accept()[0].close()
    if name == 'rsync':
        dest = Path(args[-1])
        dest.mkdir(parents=True, exist_ok=True)
        (dest/'demo.txt').write_text('simulated dataset')
        return
    if name == 'ssh':
        if '-N' in args:
            signal.pause()
            return
        command = args[-1].replace('/proc/', shlex.quote(str(root/'proc')) + '/')
        os.environ['HOME'] = str(root)
        os.execl('/bin/bash', 'bash', '-c', command)
    if name in ('karma', 'run.sh'):
        pid = os.getpid()
        proc = root/'proc'/str(pid)
        proc.mkdir()
        def stop(sig, frame):
            record(root, cmd='stop', pgid=pid, signal=sig)
            if not (root/'hang').exists():
                (proc/'cmdline').unlink()
                proc.rmdir()
                sys.exit(0)
        signal.signal(signal.SIGINT, stop)
        (proc/'cmdline').write_bytes(b'\0'.join(os.fsencode(i) for i in [name, *args]) + b'\0')
        while True:
            signal.pause()
    if name == 'collect-start.sh':
        # The test service owns and reaps only the fake child it started.
        import http.client
        conn = http.client.HTTPConnection('127.0.0.1', int((root/'port').read_text()), timeout=4)
        conn.request('POST', '/launch', body=json.dumps(args), headers={'Content-Type': 'application/json'})
        reply = conn.getresponse()
        print(json.loads(reply.read()))
        sys.exit(int(reply.status != 200))
    raise ValueError(name)


if __name__ == '__main__':
    executable(Path(sys.argv[1]), sys.argv[2], sys.argv[3:])
    sys.exit(0)


def serve(app):
    import uvicorn
    sockets = [socket.create_server(('127.0.0.1', 0)) for _ in range(3)]
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level='error',
                                           ws='websockets-sansio', lifespan='off'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': sockets}, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(.01)
    else:
        raise RuntimeError('Fake service did not start')
    def close():
        server.should_exit = True
        thread.join(3)
        for sock in sockets:
            sock.close()
    return [sock.getsockname()[1] for sock in sockets], close


class FakeKarma:
    def __init__(self, root, runtime='local'):
        from studio.teleop import Config
        self.root = Path(root)
        self.karma_dir = self.root/'karma-v4'
        self.pgid_file = self.karma_dir/'work/run/collect.pgid'
        self.pgid_file.parent.mkdir(parents=True)
        (self.karma_dir/'work/datasets'/DATASET).mkdir(parents=True)
        (self.root/'proc').mkdir()
        (self.root/'adb-state').write_text('device')
        for device, key, value in [('can0', 'operstate', 'up'), ('can1', 'operstate', 'up'),
                                   ('fake0', 'speed', '100')]:
            folder = self.root/'net'/device
            folder.mkdir(parents=True)
            (folder/key).write_text(value + '\n')
        def binary(name):
            path = self.karma_dir/'operator'/name if name == 'collect-start.sh' else self.root/name
            path.parent.mkdir(exist_ok=True)
            cmd = shlex.join([sys.executable, '-B', str(Path(__file__).resolve()), str(self.root), name])
            path.write_text('#!/bin/sh\nexec ' + cmd + ' "$@"\n')
            path.chmod(0o700)
            return str(path)
        for name in ('karma', 'run.sh', 'collect-start.sh'):
            binary(name)
        self.process = None
        self.down = False
        self.seq = 0
        self.paused = False
        self.recording = dict(active=False, frames=0, task='', started=0, saved=0, discarded=0,
                              last_message=None, last_event=None)
        (port, relay, debug), self.stop_server = serve(self.app())
        (self.root/'port').write_text(str(port))
        with socket.create_server(('127.0.0.1', 0)) as sock:
            turn_port = sock.getsockname()[1]
        self.config = Config(runtime=runtime, karma_dir=self.karma_dir, proc=self.root/'proc',
                             net=self.root/'net', state_dir=self.root/'state', work_dir=self.karma_dir/'work',
                             adb=binary('adb'), ssh=binary('ssh'),
                             rsync=binary('rsync'), turnserver=Path(binary('turnserver')),
                             iface='fake0', control_port=port, relay_port=relay, devtools_port=debug,
                             turn_port=turn_port, stop_timeout=.5, poll_interval=.03)

    def alive(self):
        return self.process is not None and self.process.poll() is None

    def launch(self, args):
        from fastapi.responses import JSONResponse
        if self.alive():
            return JSONResponse('already running', status_code=409)
        name = 'karma' if args[:1] == ['--in-image'] else 'run.sh'
        self.process = subprocess.Popen([self.root/name, 'collect', '--task', args[-1]],
                                        start_new_session=True, stdin=subprocess.DEVNULL)
        threading.Thread(target=self.process.wait, daemon=True).start()
        pid = self.process.pid
        for _ in range(100):
            if (self.root/'proc'/str(pid)/'cmdline').is_file():
                break
            time.sleep(.01)
        else:
            raise RuntimeError('Fake session did not start')
        self.pgid_file.write_text(str(pid) + '\n')
        self.paused = False
        self.recording.update(active=False, frames=0, task=args[-1])
        return f'Collect process group {pid}, dataset {self.karma_dir}/work/datasets/{DATASET}'

    def events(self):
        log = self.root/'events.jsonl'
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def close(self):
        self.stop_server()
        if self.alive():
            self.process.terminate()
            self.process.wait(timeout=3)

    def app(self):
        from fastapi import FastAPI, WebSocket, WebSocketDisconnect
        from fastapi.responses import JSONResponse
        app = FastAPI()
        @app.post('/launch')
        async def launch(args: list[str]):
            return self.launch(args)

        @app.get('/')
        async def relay_page():
            return 'Fake KARMA'

        @app.get('/status')
        async def status():
            if self.down or not self.alive():
                return JSONResponse({}, status_code=503)
            arm = dict(measured_rad=[.01, .52, .48, 0, 0, 0], measured_gripper_native=.98,
                       measured_gripper_dataset=.02, target_rad=[.01, .52, .48, 0, 0, 0],
                       target_gripper_native=1., target_gripper_dataset=0., state_age_s=.004,
                       grip_held=False, frozen=self.paused, rest_rad=[0]*6)
            if self.recording['active']:
                self.recording['frames'] = int(30 * (time.monotonic() - self.started))
            return dict(t=time.time(), seq_last=self.seq, paused=self.paused,
                        paused_since=self.since if self.paused else None, resume_block_reason=None,
                        homing=dict(active=False, arms=[], progress=0., return_to_paused=False),
                        arms=dict(left=arm, right=arm), quest=dict(xr_frame_age_s=.011),
                        cameras={key: dict(last_new_frame_age_s=.02) for key in CAMERAS},
                        recording=self.recording, loop_hz=30., server_ok=True, console_error=None,
                        dataset_root='/workspace/datasets/' + DATASET)

        @app.post('/command')
        async def command(payload: dict):
            if self.down or not self.alive():
                return JSONResponse({}, status_code=503)
            record(self.root, **payload)
            self.seq += 1
            cmd = payload.get('cmd')
            reason = None
            if cmd == 'pause':
                self.since, self.paused = time.time(), True
            elif cmd == 'resume':
                if not self.paused:
                    reason = 'not_paused'
                self.paused = False
            elif cmd in ('start', 'save', 'discard'):
                event = dict(start='started', save='saved', discard='discarded')[cmd]
                if cmd == 'start':
                    self.started = time.monotonic()
                    self.recording.update(frames=0, task=payload.get('task') or self.recording['task'])
                self.recording[event] += 1
                self.recording.update(active=cmd == 'start', last_message=event, last_event=event)
            elif cmd != 'home':
                reason = 'unknown_command'
            return JSONResponse(dict(accepted=reason is None, reason=reason, seq=self.seq),
                                status_code=400 if reason == 'unknown_command' else 200)

        @app.get('/json')
        @app.get('/json/list')
        async def pages():
            if not (self.root/'headset').exists():
                return []
            return [dict(type='page', url='http://localhost:8443/?xr=vr',
                         webSocketDebuggerUrl=f'ws://127.0.0.1:{self.config.devtools_port}/debug')]

        @app.websocket('/debug')
        async def debug(ws: WebSocket):
            await ws.accept()
            msg = await ws.receive_json()
            record(self.root, cdp=msg)
            await ws.send_json(dict(id=msg['id'], result=dict(result=dict(
                type='string', value='已退出 VR（机器人仍上电保持）'))))
            await ws.close()

        @app.websocket('/ws')
        async def relay(ws: WebSocket):
            await ws.accept()
            cameras = [dict(id=i, label=i) for i in CAMERAS]
            await ws.send_json(dict(type='camera_list', cameras=cameras))
            await ws.send_json(dict(type='ik_state', engaged=False))
            try:
                while True:
                    msg = await ws.receive_json()
                    record(self.root, relay=msg)
                    if msg['type'] == 'webrtc_request':
                        # A session-only SDP exercises signalling without claiming a media stream.
                        await ws.send_json(dict(type='webrtc_offer', cameras=cameras, sdp_type='offer',
                            sdp='v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\n'))
            except WebSocketDisconnect:
                pass
        return app


def demo_config(root):
    """Used by the Studio demo launcher. All process state is temporary."""
    folder = Path(root)/'fake-karma'
    folder.mkdir(exist_ok=True, parents=True)
    temp = tempfile.TemporaryDirectory(dir=folder)
    fake = FakeKarma(temp.name)
    (fake.root/'events.jsonl').symlink_to((folder/'events.jsonl').resolve())
    if os.getenv('YAM_STUDIO_FAKE_RUNNING') == '1':
        fake.launch(['--in-image', 'Demo'])
        (fake.root/'headset').touch()
    def cleanup():
        fake.close()
        temp.cleanup()
    return fake.config, cleanup
