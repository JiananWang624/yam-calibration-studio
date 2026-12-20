"""T051 API regression tests, using only local fake services and processes."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from websockets.sync.client import connect

from fake_karma import CAMERAS, DATASET, FakeKarma
from studio.server import Studio, create_app
from studio.teleop import Config


URL = 'http://127.0.0.1:8767'
API = '/api/teleop/'
TASK = "pick a 'part' $(echo unsafe); test"


@contextmanager
def client_for(config, root):
    studio = Studio(True, root, teleop_config=config)
    studio.token = 'test-controller'
    studio.devices.connect()
    with TestClient(create_app(studio, 8767, False), base_url=URL) as client:
        client.get('/open', params={'key': studio.key}, follow_redirects=False)
        client.headers.update({'origin': URL, 'X-YAM-Token': studio.token})
        try:
            yield studio, client
        finally:
            studio.close()


class RuntimeChecks:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fake = FakeKarma(self.root, self.mode)
        self.addCleanup(self.fake.close)
        self.config = self.fake.config
        self.studio, self.client = self.enterContext(client_for(self.config, self.root/'data'))

    def post(self, route, status=200, **body):
        response = self.client.post(API + route, json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def status(self):
        return self.client.get(API + 'status').json()

    def start(self):
        result = self.post('start-session', task=TASK)
        self.assertEqual(result, dict(ok=True, message='started', pgid=self.fake.process.pid))
        args = next(e['args'] for e in self.fake.events() if e.get('binary') == 'collect-start.sh')
        self.assertEqual(args, ['--in-image', TASK] if self.mode == 'local' else [TASK])
        return result['pgid']

    def wait_stop(self, expected):
        for _ in range(25):
            stop = self.status()['session']['stop']
            if stop['state'] == expected:
                return
            time.sleep(.04)
        self.fail(f'Expected {expected}, received {stop}')

    def test_all_commands_and_stop_without_control_link(self):
        self.assertEqual(self.post('stop'), dict(ok=False, message='not_running'))
        pid = self.start()
        state = self.status()
        self.assertEqual((state['runtime'], state['mode']), (self.mode, 'teleop'))
        self.assertTrue(state['session']['alive'])
        self.assertEqual(state['session']['pgid'], pid)
        self.assertEqual(state['host']['loop_hz'], 30.)
        self.assertTrue(state['link']['host_ok'])
        self.assertEqual(self.post('pull-dataset', name=DATASET), dict(ok=False, message='session_running'))
        for seq, payload in enumerate([dict(cmd='pause'), dict(cmd='home', arm='left'), dict(cmd='resume'),
                                       dict(cmd='start', task=TASK), dict(cmd='save'),
                                       dict(cmd='start'), dict(cmd='discard')], start=1):
            self.assertEqual(self.post('command', **payload), dict(accepted=True, reason=None, seq=seq))
        events = [e for e in self.fake.events() if 'cmd' in e]
        self.assertEqual(len(events), 7)
        self.assertTrue(all(isinstance(e.get('id'), str) and e['id'] for e in events))
        self.assertEqual(events[1]['arm'], 'left')
        self.assertEqual(events[3]['task'], TASK)
        self.assertEqual(self.post('command', cmd='resume'),
                         dict(accepted=False, reason='not_paused', seq=8))
        self.fake.down = True
        self.assertEqual(self.post('command', status=502, cmd='pause'),
                         dict(accepted=False, reason='link_down', seq=None))
        self.assertIsNone(self.status()['host'])
        with patch('os.killpg', wraps=os.killpg) as killpg:
            self.assertEqual(self.post('stop'), dict(ok=True, message='stopping'))
            self.wait_stop('stopped')
            if self.mode == 'local':
                killpg.assert_any_call(pid, signal.SIGINT)
        stops = [e for e in self.fake.events() if e.get('cmd') == 'stop']
        self.assertEqual(stops, [dict(cmd='stop', pgid=pid, signal=signal.SIGINT)])
        if self.mode == 'remote':
            commands = [e['args'][-1] for e in self.fake.events() if e.get('binary') == 'ssh']
            self.assertEqual([c for c in commands if c.startswith('kill -INT')], [f'kill -INT -- -{pid}'])
        self.assertFalse(self.post('pull-dataset', name='../escape')['ok'])
        pulled = self.post('pull-dataset', name=DATASET)
        self.assertTrue(pulled['ok'], pulled)
        path = Path(pulled['path'])
        if self.mode == 'local':
            self.assertEqual(path, self.fake.karma_dir/'work/datasets'/DATASET)
        else:
            self.assertEqual(path.parent.name, 'teleop-datasets')
            self.assertTrue((path/'demo.txt').is_file())

    def test_wrong_owner_refused_and_stuck_collector_times_out(self):
        pid = self.start()
        cmdline = self.config.proc/str(pid)/'cmdline'
        original = cmdline.read_bytes()
        cmdline.write_bytes(b'other-run.sh\0collect\0')
        self.assertFalse(self.post('stop')['ok'])
        self.wait_stop('refused')
        self.assertTrue(self.fake.alive())
        self.assertFalse(any(e.get('cmd') == 'stop' for e in self.fake.events()))
        cmdline.write_bytes(original)
        (self.root/'hang').touch()
        self.assertTrue(self.post('stop')['ok'])
        self.wait_stop('timeout')
        self.assertTrue(self.fake.alive())

    def test_token_required_for_every_write(self):
        del self.client.headers['X-YAM-Token']
        for route in ['command', 'start-session', 'stop', 'exit-vr', 'setup-action', 'pull-dataset']:
            with self.subTest(route=route):
                self.assertEqual(self.post(route, status=403), dict(ok=False, message='read-only window'))
        self.assertEqual(self.status()['mode'], 'idle')
        self.assertFalse(self.fake.alive())

    def test_preview_exclusion_in_both_directions(self):
        self.studio.devices.camera = 'starting'
        self.studio.devices.cam_start = time.monotonic()
        self.assertEqual(self.status()['mode'], 'preview')
        self.assertFalse(self.post('start-session', task=TASK)['ok'])
        self.assertFalse(self.fake.alive())
        self.studio.devices.camera = 'off'
        self.start()
        response = self.client.post('/api/camera', json={'enabled': True})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.studio.devices.camera, 'off')

    def test_setup_adb_and_exit_vr(self):
        (self.root/'adb-state').write_text('unauthorized')
        state = self.status()
        self.assertEqual(state['quest']['adb_state'], 'unauthorized')
        link = state['link']
        steps = self.client.get(API + 'setup-checks').json()['steps']
        self.assertEqual([s['id'] for s in steps],
                         ['quest_usb', 'host_link', 'port_forward', 'turn', 'session', 'headset_page'])
        self.assertTrue(all(s['state'] in {'ok', 'warn', 'fail', 'unknown'} for s in steps))
        if self.mode == 'local':
            self.assertEqual(link['can'], dict(can0='up', can1='up'))
            self.assertTrue(link['host_reachable'])
            self.assertTrue(all(link[i] is None for i in ('iface', 'speed_mbps', 'control_tunnel', 'relay_tunnel')))
            self.assertEqual(steps[1]['state'], 'ok')
            (self.config.net/'can1/operstate').write_text('down')
            self.assertEqual(self.client.get(API + 'setup-checks').json()['steps'][1]['state'], 'fail')
        else:
            self.assertEqual(link['speed_mbps'], 100)
            self.assertTrue(link['speed_warn'])
            self.assertEqual(steps[1]['state'], 'warn')
        (self.root/'adb-state').write_text('device')
        self.assertEqual(self.post('exit-vr'), dict(ok=False, message='当前不在 VR 里'))
        for action in ('adb_reverse', 'open_headset_page'):
            self.assertTrue(self.post('setup-action', action=action)['ok'])
        self.assertEqual(self.post('exit-vr'), dict(ok=True, message='已退出 VR（机器人仍上电保持）'))
        adb = [e['args'] for e in self.fake.events() if e.get('binary') == 'adb']
        adb = [a[2:] if a[0] == '-s' else a for a in adb]
        self.assertIn(['reverse', 'tcp:8443', f'tcp:{self.config.relay_port}'], adb)
        self.assertIn(['reverse', 'tcp:3478', f'tcp:{self.config.turn_port}'], adb)
        self.assertIn(['shell', 'am', 'start', '-a', 'android.intent.action.VIEW', '-d',
                       'http://localhost:8443/?xr=vr', 'com.oculus.browser'], adb)
        self.assertIn(['forward', f'tcp:{self.config.devtools_port}', 'localabstract:chrome_devtools_remote'], adb)
        cdp = next(e['cdp'] for e in self.fake.events() if 'cdp' in e)
        self.assertEqual(cdp['method'], 'Runtime.evaluate')
        self.assertIn('Stop Teleop', cdp['params']['expression'])
        self.assertIn('.click()', cdp['params']['expression'])
        self.assertEqual(self.status()['quest']['reverse'], {'8443': True, '3478': True})

    def test_turn_ownership_and_missing_binary(self):
        with socket.create_server(('127.0.0.1', self.config.turn_port)) as other:
            self.assertFalse(self.status()['turn']['owned'])
            self.post('setup-action', action='turn_stop')
            with socket.create_connection(other.getsockname(), timeout=.5):
                pass
        self.assertTrue(self.post('setup-action', action='turn_start')['ok'])
        turn = self.status()['turn']
        self.assertTrue(turn['listening'] and turn['owned'], turn)
        args = next(e['args'] for e in self.fake.events() if e.get('binary') == 'turnserver')
        self.assertIn('--relay-ip=' + ('127.0.0.1' if self.mode == 'local' else '192.168.50.2'), args)
        self.assertTrue(self.post('setup-action', action='turn_stop')['ok'])
        self.assertFalse(self.status()['turn']['running'])
        self.config.turnserver.unlink()
        self.assertFalse(self.post('setup-action', action='turn_start')['ok'])
        self.assertFalse(self.status()['turn']['binary_found'])


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux collector process groups')
class LocalTests(RuntimeChecks, unittest.TestCase):
    mode = 'local'

    def test_restart_adopts_detached_group(self):
        # The other Studio process starts the session, closes and exits entirely.
        source = """
import json, sys
from pathlib import Path
from test_teleop import Config, client_for
fields = json.loads(sys.argv[1])
for key in ('karma_dir', 'work_dir', 'proc', 'net', 'state_dir', 'turnserver', 'turn_lib'):
    fields[key] = Path(fields[key])
with client_for(Config(**fields), Path(sys.argv[2])) as (_, client):
    result = client.post('/api/teleop/start-session', json={'task': 'demo'}).json()
    assert result['ok'], result
"""
        subprocess.run([sys.executable, '-B', '-c', source, json.dumps(vars(self.config), default=str),
                        str(self.root/'previous')], check=True, timeout=20,
                       env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent)))
        self.assertTrue(self.fake.alive())
        with client_for(self.config, self.root/'next') as (_, client):
            session = client.get(API + 'status').json()['session']
            self.assertTrue(session['alive'])
            self.assertEqual(session['pgid'], self.fake.process.pid)
            self.assertTrue(client.post(API + 'stop', json={}).json()['ok'])
            self.fake.process.wait(timeout=3)

    def test_fake_relay_protocol(self):
        with connect(f'ws://127.0.0.1:{self.config.relay_port}/ws', proxy=None) as ws:
            self.assertEqual(json.loads(ws.recv(timeout=2))['type'], 'camera_list')
            self.assertEqual(json.loads(ws.recv(timeout=2))['type'], 'ik_state')
            ws.send(json.dumps(dict(type='webrtc_request', enabled_cameras=list(CAMERAS))))
            self.assertEqual(json.loads(ws.recv(timeout=2))['type'], 'webrtc_offer')


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux collector process groups')
class RemoteTests(RuntimeChecks, unittest.TestCase):
    mode = 'remote'
