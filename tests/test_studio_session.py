"""Local-only session, login and device ownership regression tests."""
import tempfile
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import numpy as np
from calibration import yam_preview as view
import time
import unittest
from fastapi.testclient import TestClient
from studio.server import Studio, create_app

URL='http://127.0.0.1:8767'


class StudioTest(unittest.TestCase):
    def test_explicit_window_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Studio(True,tmp)
            s.devices.connect()
            s.devices.start()
            s.library.action('new',{'name':'handoff'})
            s.library.action('auto',{'enabled':True})
            with TestClient(create_app(s,8767,False),base_url=URL) as client:
                client.get('/open',params={'key':s.key},follow_redirects=False)
                def window():
                    return client.websocket_connect('ws://127.0.0.1:8767/ws',headers={'origin':URL})
                with window() as first, window() as second:
                    old=first.receive_json()['token']
                    self.assertTrue(old)
                    self.assertFalse(second.receive_json()['control'])
                    s.devices.motion.side='left'
                    second.send_text('claim')
                    self.assertTrue(second.receive_json()['claimNotice'])
                    self.assertEqual(s.token,old)
                    s.devices.motion.side=None
                    second.send_text('claim')
                    self.assertTrue(second.receive_json()['control'])
                    self.assertNotEqual(s.token,old)
                    with self.assertRaises(ValueError):
                        s.execute('teach',dict(enabled=False,confirmed=True),old)
                    self.assertFalse(s.library.state()['auto'])
                    self.assertEqual(s.devices.teach,'running')

    def test_depth_validity_at_stream_resolution(self):
        serial=next(iter(view.CAM))
        z=np.full((480,848),500,dtype='<u2')
        z[:120]=0
        header=json.dumps(dict(serial=serial,scale=.001)).encode()+b'\n'
        stream=io.BytesIO(header+bytes(z.size*3)+z.tobytes())
        with patch.object(view,'latest',{}), patch.object(view,'stop',threading.Event()), \
                patch.object(view,'errors',[],create=True):
            view.receive(stream)
            frame=view.latest[serial]
            self.assertEqual(frame[0]['valid'],75.)
            np.testing.assert_array_equal(frame[4],z)

    def test_priority_stop(self):
        with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(1) as pool:
            s=Studio(True,tmp)
            s.token='controller'
            s.devices.connect()
            for name in ('solve','resume'):
                s.devices.start()
                entered,done=threading.Event(),threading.Event()
                def slow(*args):
                    entered.set()
                    self.assertTrue(done.wait(5))
                    return 'done'
                with patch.object(s.library,'action',side_effect=slow):
                    job=pool.submit(s.execute,name,{},s.token)
                    try:
                        self.assertTrue(entered.wait(2))
                        with self.assertRaises(ValueError):
                            s.execute('teach',dict(enabled=False),s.token)
                        self.assertTrue(s.devices.state()['armActive'])
                        s.execute('teach',dict(enabled=False,confirmed=True),s.token)
                        self.assertFalse(s.devices.state()['armActive'])
                        self.assertEqual(s.busy,name)
                    finally:
                        done.set()
                    job.result()

    def test_auto_requires_original_controller_and_live_feedback(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Studio(True,tmp)
            s.token='first'
            d=s.devices
            d.connect()
            d.start()
            d.camera='running'
            s.execute('new',dict(name='test'),s.token)
            s.execute('auto',dict(enabled=True),s.token)
            s.token='second'
            s.sample_tick()
            self.assertFalse(s.library.state()['auto'])
            s.execute('auto',dict(enabled=True),s.token)
            d.arms['left']=(time.monotonic()-2,d.arms['left'][1])
            s.sample_tick()
            self.assertFalse(s.library.state()['auto'])
            with self.assertRaises(ValueError):
                s.execute('capture',{},s.token)
            self.assertEqual(d.teach,'running')

    def test_browser_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio=Studio(True,tmp)
            app=create_app(studio,8767,auto_start=False)
            origin={'origin':URL}
            with TestClient(app,base_url=URL) as client:
                self.assertEqual(client.post('/api/connect',json={}).status_code,403)
                client.get('/open',params={'key':studio.key},follow_redirects=False)
                with client.websocket_connect('ws://127.0.0.1:8767/ws',headers=origin) as ws:
                    first=ws.receive_json()
                    self.assertTrue(first['control'])
                    headers={**origin,'x-yam-token':first['token']}
                    def post(name,**data):
                        return client.post('/api/'+name,json=data,headers=headers)
                    self.assertEqual(client.post('/api/connect',json={},headers={**headers,'origin':'https://invalid.test'}).status_code,403)
                    with client.websocket_connect('ws://127.0.0.1:8767/ws',headers=origin) as other:
                        self.assertFalse(other.receive_json()['token'])
                    self.assertEqual(post('connect').status_code,200)
                    self.assertEqual(post('camera',enabled=True).status_code,200)
                    self.assertEqual(post('teach',enabled=True).status_code,409)
                    self.assertEqual(post('teach',enabled=True,confirmed=True).status_code,200)
                    self.assertEqual(post('disconnect').status_code,409)
                    self.assertFalse(studio.close())
                    for _ in range(40):
                        if studio.devices.state()['camera']=='running': break
                        time.sleep(.1)
                    self.assertEqual(post('wrist',side='both',hold=True).status_code,200)
                    self.assertEqual(client.get('/frame/left?mode=depth').status_code,200)
                    self.assertEqual(post('camera',enabled=False).status_code,200)
                    self.assertEqual(studio.devices.teach,'running')
                with client.websocket_connect('ws://127.0.0.1:8767/ws',headers=origin) as next_ws:
                    state=next_ws.receive_json()
                    self.assertTrue(state['control'])
                    self.assertEqual(state['teach'],'running')
                    self.assertEqual(post('teach',enabled=False,confirmed=True).status_code,403)
                    headers['x-yam-token']=state['token']
                    self.assertEqual(post('teach',enabled=False,confirmed=True).status_code,200)
                    self.assertTrue(studio.close())

