"""No SSH, motors or camera needed."""
import math
import tempfile
import time
import unittest
from unittest.mock import patch
from scripts.remote.yam_teach import LIMITS_DEG
from studio.server import Studio
from studio.motion import LIMITS, trajectory, PERIOD, tracking_lag


class MotionTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=Studio(True,tmp.name)
        self.s.token='owner'
        self.d=self.s.devices
        self.d.connect()
        self.d.start()
        self.d.wrist('both',True,True)
        self.addCleanup(self.d.motion.halt)
        self.q=list(map(math.degrees,self.d.arms['left'][1]['q']))
        self.s.clients['owner']=time.monotonic()

    def move(self,delta=1,speed=3):
        end=self.q.copy()
        end[1]+=delta
        self.s.execute('move',{'side':'left','speed':speed,'degrees':end,'from':self.q,
                               'edited':[False,True,False,False,False,False]},'owner')

    def finish(self):
        deadline=time.monotonic()+3
        while self.d.motion.side and time.monotonic()<deadline:
            self.d.state()
            self.s.clients['owner']=time.monotonic()
            time.sleep(.02)
        self.assertIsNone(self.d.motion.side)

    def test_bounds(self):
        self.assertEqual(tuple(LIMITS),LIMITS_DEG)
        for delta in (150,-120,math.inf,math.nan):
            with self.assertRaises(ValueError):
                self.move(delta)
        self.q[0]+=2
        with self.assertRaises(ValueError):
            self.move()
        self.d.wrist('right',False)
        with self.assertRaises(ValueError):
            self.move()

    def test_low_shoulder_and_cruise(self):
        from studio.motion import check_limits,REAL_SPEED
        self.assertEqual(REAL_SPEED,15)
        check_limits([0,.5,90,0,0,0])
        check_limits([-22.1083,.579209,.27321174,-4.12003,-1.71577,-36.55573])
        check_limits([0,.1,.1,0,0,0])
        with self.assertRaises(ValueError):
            check_limits([0,.5,.099,0,0,0])
        with self.assertRaises(ValueError):
            check_limits([0,0,90,0,0,0])
        times=[len(list(trajectory([0.]*6,[math.radians(30)]*6,v)))*PERIOD for v in (3,10,15)]
        self.assertTrue(times[0]>times[1]>times[2])
        self.assertLessEqual(times[2],2.3)

    def test_resting_margin_is_not_a_target(self):
        from studio.motion import check_limits
        for axis in (1,2):
            q=[0,20,30,0,0,0]
            for q[axis] in (-1,-.439,-.00766,0,.05,.099):
                check_limits(q,start=True)
                with self.assertRaises(ValueError):
                    check_limits(q)
            q[axis]=-1.001
            with self.assertRaises(ValueError):
                check_limits(q,start=True)

    def test_stable_residual_and_stall_are_distinct(self):
        from studio.motion import arrival_issues
        rad=lambda *q:list(map(math.radians,q))
        goal=rad(3.1,20.4,30.7,-46.8,5.2,16.7)
        q=rad(3.0053,20.3597,30.1298,-47.2656,5.2785,16.9063)
        arm=dict(q=q,vel=[0.]*6)
        before=q.copy()
        before[1]-=math.radians(3)
        held=goal.copy()
        held[1]-=math.radians(3)
        self.assertEqual(arrival_issues(arm,goal,before,held),[])
        self.assertIn(2,arrival_issues(arm,goal,q,q))
        arm['vel'][3]=.06
        self.assertIn(3,arrival_issues(arm,goal,before,held))
        arm['vel'][3]=0
        arm['q'][2]-=math.radians(.5)
        self.assertIn(2,arrival_issues(arm,goal,before,held))

    def test_acknowledged_small_move_without_displacement(self):
        def ack(side,raw,expected):
            self.d.arms[side][1].update(goal=expected)
        with patch.object(self.d,'setpoint',side_effect=ack):
            self.move(.8)
            self.finish()
        self.assertFalse(self.d.motion.arrived)
        self.assertIn('J2',self.d.motion.error)

    def test_speed(self):
        last=[math.radians(x) for x,y in LIMITS]
        end=[math.radians(y) for x,y in LIMITS]
        for step in trajectory(last,end):
            self.assertTrue(all(a<=x<=b+1e-12 and x-a<=math.radians(3)*PERIOD
                                for a,x,b in zip(last,step,end)))
            last=step
        self.assertLess(max(abs(x-y) for x,y in zip(last,end)),1e-10)

    def test_ack_and_selection(self):
        other=self.d.arms['right'][1]['q'].copy()
        self.move()
        with self.assertRaises(ValueError):
            self.move()
        self.finish()
        self.assertAlmostEqual(math.degrees(self.d.arms['left'][1]['q'][1]),self.q[1]+1,places=4)
        self.assertEqual(other,self.d.arms['right'][1]['q'])
        self.assertTrue(self.d.motion.arrived)
        self.assertIsNone(self.d.motion.target)

    def test_speed_profiles(self):
        for speed in (True,0,2,21,4.5,'4',math.nan):
            with self.assertRaises(ValueError):
                self.move(speed=speed)
        with patch.object(self.d,'demo',False):
            with self.assertRaises(ValueError):
                self.move(speed=16)
        for speed in (3,8,10,15,20):
            for angle in (1,10,90):
                q=0.
                vel=0.
                for step in trajectory([0.]*6,[math.radians(angle)]*6,speed):
                    current=math.degrees(step[0])
                    rate=(current-q)/PERIOD
                    self.assertLessEqual(rate,speed+1e-9)
                    self.assertLessEqual(abs(rate-vel),60*PERIOD+1e-9)
                    q,vel=current,rate
                self.assertAlmostEqual(q,angle)
        self.move(6,speed=20)
        self.assertIsNotNone(self.d.motion.target)
        self.finish()
        self.assertTrue(self.d.motion.arrived)

    def test_no_ack(self):
        with patch.object(self.d,'setpoint') as send:
            self.move(20)
            self.finish()
            self.assertEqual(send.call_count,1)
            self.assertFalse(self.d.motion.arrived)

    def test_preflight_halt_and_peer_drift(self):
        def interrupt(*_):
            self.d.motion.halt()
        def drift(*_):
            self.d.arms['right'][1]['q'][0]+=.02  # > DRIFT (1 deg); trim settling stays below it
        for abort in (interrupt,drift):
            with patch('studio.motion.check_dual',side_effect=abort),patch.object(self.d,'setpoint') as send:
                with self.assertRaises(ValueError):
                    self.move()
                send.assert_not_called()
                self.assertIsNone(self.d.motion.side)
                self.assertIsNone(self.d.motion.target)
                self.assertFalse(self.d.motion.arrived)

    def test_halt_and_loss_of_control(self):
        for pause in (True,False):
            self.move(30)
            time.sleep(.16)
            if pause:
                self.s.execute('halt',{},'owner')
            else:
                self.s.token=''
            self.finish()
            arm=self.d.arms['left'][1]
            self.assertEqual(arm['status'],'POSE')
            self.assertLess(math.degrees(arm['q'][1]),self.q[1]+1)

    def test_driver_refusal_stops_without_retry(self):
        def refuse(side,raw,expected):
            seq=int.from_bytes(raw[-4:],"big")
            self.d.arms[side][1].update(motionReject=[seq,"J2 tracking error"])
        with patch.object(self.d,"setpoint",side_effect=refuse) as send:
            self.move()
            self.finish()
            self.assertEqual(send.call_count,1)
            self.assertIn("J2 tracking error",self.d.motion.error)
            self.assertFalse(self.d.motion.arrived)

    def test_ack_without_motion_does_not_overrun_feedback(self):
        sent=[]
        def lag(side,raw,expected):
            arm=self.d.arms[side][1]
            arm.update(goal=expected)
            sent.append(abs(expected[1]-arm["q"][1]))
        with patch.object(self.d,"setpoint",side_effect=lag):
            self.move(10,15)
            self.finish()
        self.assertGreater(len(sent),1)
        self.assertLessEqual(max(sent),.035)
        self.assertIn("J2",self.d.motion.error)
        self.assertFalse(self.d.motion.arrived)

    def test_transient_lag_catches_up_without_replaying(self):
        import threading
        sent=[]
        catchup=[]
        def delayed(side,raw,expected):
            arm=self.d.arms[side][1]
            arm.update(goal=expected)
            sent.append(expected[1])
            if catchup:
                arm.update(q=expected)
            elif expected[1]-arm["q"][1]>.026:
                timer=threading.Timer(.12,lambda:arm.update(q=expected))
                catchup.append(timer)
                timer.start()
        with patch.object(self.d,"setpoint",side_effect=delayed):
            self.move(4,15)
            self.finish()
        self.assertTrue(catchup)
        self.assertTrue(self.d.motion.arrived)
        self.assertEqual(sent,sorted(set(sent)))

    def test_v1_lag_is_not_a_limit_violation(self):
        from studio.motion import check_limits
        degrees=[-35.6159,1.9999,10.4148,-45.2548,.6448,-36.4464]
        goal=[-35.2494,2.4374,12.3883,-44.1813,1.0448,-35.4795]
        check_limits(degrees)
        check_limits(goal)
        arm=dict(q=list(map(math.radians,degrees)),goal=list(map(math.radians,goal)))
        target=list(map(math.radians,[-33.631,118.27,129.058,-77.65,-2.38,-34.20]))
        first=next(trajectory(arm["goal"],target,3))
        self.assertIn("J3",tracking_lag(arm,first))
        self.assertFalse(tracking_lag(arm,arm["q"]))
