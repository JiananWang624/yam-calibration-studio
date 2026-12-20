"""Synthetic URDF checks only. No device I/O."""
import json
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from studio.workspace import bounds, clearance, check_dual, check_path, gap, STATION
from studio.planner import TEMPLATE, validate
from studio.server import Studio


class WorkspaceTest(unittest.TestCase):
    def test_overhead_cylinder(self):
        from studio.workspace import overhead_hit
        y=STATION['post']['center_y_mm']/1000
        box=lambda lo,hi:(np.array([lo],float),np.array([hi],float))
        self.assertTrue(overhead_hit(*box([-.01,y-.01,.68],[.01,y+.01,.69]),0)[0])
        self.assertFalse(overhead_hit(*box([.06,y-.01,.68],[.08,y+.01,.69]),0)[0])  # beside, d=100 mm
        self.assertTrue(overhead_hit(*box([.06,y-.01,.68],[.08,y+.01,.69]),.02)[0])  # within clearance
        self.assertFalse(overhead_hit(*box([-.01,y-.01,.72],[.01,y+.01,.80]),0)[0])  # above head
        self.assertFalse(overhead_hit(*box([-.01,y-.01,.55],[.01,y+.01,.65]),0)[0])  # below head
        self.assertFalse(overhead_hit(*box([.04,y+.04,.68],[.06,y+.06,.69]),0)[0])  # corner outside radius

    def test_return_from_v1_point_two(self):
        # 22:29 real rejection by the old 300 mm square column above Z 550 mm.
        rest=np.radians([-4.142,.514,.273,-2.852,12.404,7.224])
        point=np.radians(json.loads(TEMPLATE.read_bytes())["steps"][2]["degrees"])
        check_dual('left',point,rest,np.radians([3.202,.361,.426,-3.814,-.47,-10.677]))
    def test_folded_start_for_manual_and_automatic(self):
        # Held goals from the reported step-zero rejection, degrees. No live device.
        start = dict(left=np.radians([-37.4955786,.51363806,10.30554667,-45.29850578,-1.3223448,-27.52881449]),
                     right=np.radians([4.3604593,.29506867,9.82469402,-42.91609944,-2.19662235,-1.16934623]))
        for side,peer in (("left","right"),("right","left")):
            q=start[side]
            bodies=bounds(side,q)
            self.assertFalse(clearance(bodies[4],bodies[0],.005))  # original false positive
            check_dual(side,q,q+np.radians([5,0,0,0,0,0]),start[peer])
            check_dual(side,q,q+np.radians([0,0,3,0,0,0]),start[peer])
            tight=q.copy()
            tight[2]=np.radians(9)
            with self.assertRaisesRegex(ValueError,"Target pose: Self overlap"):
                check_dual(side,q,tight,start[peer])
            with self.assertRaisesRegex(ValueError,"Start pose: Self overlap"):
                check_dual(side,tight,q,start[peer])
        for profile in (TEMPLATE,TEMPLATE.with_name("yam_diverse.json")):
            validate(json.loads(profile.read_bytes())["steps"],start)

    def test_table_and_post(self):
        start=np.radians([0,90,90,0,0,0])
        for side,sign in [('left',-1),('right',1)]:
            check_path(side,start,np.radians([-sign*30,90,90,0,0,0]))
            with self.assertRaisesRegex(ValueError,'桌面'):
                check_path(side,start,np.radians([0,170,140,0,0,0]))
            # Forward of the post, the old full-depth strip blocked this path.
            check_path(side,start,np.radians([sign*60,90,90,0,0,0]))
            with self.assertRaisesRegex(ValueError,'立柱'):
                check_path(side,start,np.radians([sign*90,90,90,0,0,0]))
            self.assertIn('camera',gap(side,np.radians([0,195,10,0,0,0]))[1])

    def test_interior_crossing(self):
        a=np.radians([-60,90,90,0,0,0])
        b=np.radians([-120,90,90,0,0,0])
        for q in (a,b):
            self.assertGreater(gap('left',q)[0],STATION['clearance_mm']/1000)
        with self.assertRaisesRegex(ValueError,'立柱'):
            check_path('left',a,b)

    def test_backend_cannot_skip_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio=Studio(True,tmp)
            d=studio.devices
            d.connect()
            d.start()
            d.wrist('both',True,True)
            payload={'side':'left','from':[0,90,90,0,0,0],
                     'degrees':[0,170,140,0,0,0],'edited':[True]*6}
            with patch.object(d,'setpoint') as send:
                with self.assertRaisesRegex(ValueError,'桌面'):
                    d.motion.start(payload,lambda:True)
                send.assert_not_called()
                self.assertIsNone(d.motion.side)
