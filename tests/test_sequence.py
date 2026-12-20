"""Offline checks only. Never opens a real dataset or transport."""
import json
import tempfile
import time
import unittest
from pathlib import Path
import numpy as np
from studio.server import Studio
from studio.datasets import Library
from studio.planner import ARMS, TEMPLATE, validate, adapt
from studio.motion import check_limits


class Workflow(unittest.TestCase):
    def test_restore_and_purge(self):
        with tempfile.TemporaryDirectory() as temp:
            lib=Library(temp)
            lib.action('new',dict(name='keep'))
            keep=lib.active
            lib.action('new',dict(name='remove'))
            task=lib.active
            with self.assertRaises(ValueError):
                lib.action('trash',dict(id=task))
            arg=dict(id=task,confirmed=True)
            lib.action('trash',arg)
            self.assertIsNone(lib.active)
            lib=Library(temp)
            with self.assertRaises(ValueError):
                lib.action('resume',arg)
            lib.action('restore',arg)
            lib.action('resume',arg)
            lib.action('trash',arg)
            with self.assertRaises(ValueError):
                lib.action('purge',dict(arg,name='wrong'))
            lib.action('purge',dict(arg,name='remove'))
            self.assertFalse((Path(temp)/task).exists())
            self.assertEqual([keep],[v['id'] for v in Library(temp).state()['datasets']])

    def test_sequence_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Studio(True,tmp)
            s.token='owner'
            s.clients[s.token]=time.monotonic()
            payload=dict(speed=3,confirmed=True)
            with self.assertRaises(ValueError):
                s.execute('sequence',payload,s.token)
            seq=s.sequence
            seq.active=True
            for op in ('move','new','auto','capture','trash','sequence'):
                with self.assertRaises(ValueError):
                    s.execute(op,payload,s.token)
            s.execute('halt',{},s.token)
            self.assertTrue(seq.stop.is_set())
            self.assertTrue(s.devices.motion.cancel.is_set())

    def test_offline_ik(self):
        template=json.loads(TEMPLATE.read_text())
        top=np.linalg.inv(template['reference']['left_base_T_top_color'])@template['board_world']
        for a,b in zip(adapt(template,top),template['steps']):
            np.testing.assert_allclose(a['degrees'],b['degrees'],atol=1e-5)
        top[0,3]+=2
        with self.assertRaises(ValueError):
            adapt(template,top)

    def test_template_mismatch_and_visibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Studio(True,tmp)
            d=s.devices
            d.connect();d.start();d.wrist("both",True,True)
            d.camera="running"
            s.token="demo"
            s.clients[s.token]=time.monotonic()
            with self.assertRaisesRegex(ValueError,"Template changed"):
                s.execute("sequence",dict(speed=3,confirmed=True,template="old"),s.token)
            s.clients[s.token]=0
            with self.assertRaises(ValueError):
                s.execute("sequence",dict(speed=3,confirmed=True,template=s.sequence.digest),s.token)
            self.assertFalse(s.sequence.active)
            self.assertIsNone(d.motion.side)
            d.end()

    def test_plan(self):
        steps=json.loads(TEMPLATE.read_text())['steps']
        self.assertEqual(len(steps),52)
        for k in ARMS:
            q=[]
            rows=[p for p in steps if p['side']==k and p['split']!='transit']
            self.assertEqual([p['split'] for p in rows],['train']*20+['holdout']*5)
            for p in rows:
                check_limits(p['degrees'])
                self.assertGreaterEqual(p['predicted_corners'],35)
                self.assertTrue(all(max(abs(np.array(p['degrees'])-old))>2 for old in q))
                q.append(p['degrees'])
        validate(steps,{k:np.radians([0,90,90,0,0,0]) for k in ARMS})

