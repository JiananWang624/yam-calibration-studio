"""Offline checks for Windows -> SSH -> worker motion frames, no CAN or SSH."""
import base64
import zlib
import importlib.util
import json
import math
import os
from pathlib import Path
import struct
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.remote import yam_teach as teach

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('teach_console', root/'scripts/windows/teach-console.py')
console = importlib.util.module_from_spec(spec)
spec.loader.exec_module(console)


def frame(q, side=b'1',speed=3,seq=7):
    return console.wire_action(side+b'M'+struct.pack('!6fBI', *q,speed,seq).hex().encode()+b'\n',True)


class Transport(unittest.TestCase):
    def setUp(self):
        self.q = [0., 1., 1., 0., 0., 0., .5]
        self.cmd = SimpleNamespace(kp=[0]*7,kd=[0]*7,pos=[0.]*6+[.8],vel=[0.]*7)
        self.arm = SimpleNamespace(
            _commands=self.cmd, _command_lock=threading.Lock(), _state_lock=threading.Lock(),
            _joint_state=SimpleNamespace(pos=self.q, vel=[0.]*7,eff=[0.]*7),
            _joint_limits=[(-4.,4.)]*6, _kp=[80]*3+[10]*3, _kd=[5]*3+[1.5]*3,
            _server_thread=SimpleNamespace(is_alive=lambda:True),
            motor_chain=SimpleNamespace(state=object(),running=True),
            get_joint_pos=lambda:self.q)

    def test_framing(self):
        source=Path(teach.__file__).read_bytes()
        encoded=console.encode_source(source)
        self.assertLess(len(encoded)+4096,32767)
        self.assertEqual(zlib.decompress(base64.b64decode(encoded)),source)
        a,b = frame(self.q[:6]),frame(self.q[:6],b'2')
        raw=b'.3P'+a+b+b'1F'
        for split in range(len(raw)+1):
            partial=bytearray()
            keys=list(teach.frames(partial,raw[:split]))+list(teach.frames(partial,raw[split:]))
            self.assertEqual(keys,[b'.',b'3',b'P',a,b,b'1',b'F'])
        self.assertEqual(list(teach.frames(bytearray(),b'!3M1FHP\n'+a)),[a])
        self.assertIsNone(frame(self.q[:6],b'3'))
        self.assertIsNone(console.wire_action(a[1:],False))
        self.assertEqual(console.wire_action(b'2H\n',False),b'2H')

    def test_limits_and_hold(self):
        q=self.q
        cmd=q[:5]+[.006]
        step=teach.move_step
        self.assertFalse(step(self.arm,cmd,None,q))
        self.assertFalse(step(self.arm,cmd,{5:0},q))
        target=teach.wrist(self.arm,b'P',None)
        self.assertIsNone(teach.segment(frame(cmd),'can1',target))
        self.assertFalse(step(self.arm,cmd,target,q[:5]+[.05]))
        for x in (.009, math.nan, math.inf):
            self.assertFalse(step(self.arm,q[:5]+[x],target,q))
        self.arm._joint_limits[5]=(-1.,.004)
        self.assertFalse(step(self.arm,cmd,target,q))
        self.assertEqual(self.cmd.pos,q[:6]+[.8])
        self.arm._joint_limits[5]=(-4.,4.)
        self.assertTrue(step(self.arm,cmd,target,q))
        self.assertAlmostEqual(self.cmd.pos[5],.006)
        self.assertEqual(self.cmd.pos[6],.8)
        for i,(lo,hi) in enumerate(teach.LIMITS_DEG):
            for limit,sign in ((lo,-1),(hi,1)):
                v=q[:6]
                v[i]=math.radians(limit)
                self.cmd.pos[:6]=v
                target=dict(enumerate(v))
                self.assertTrue(step(self.arm,v,target,v))
                bad=v.copy()
                bad[i]+=.002*sign
                self.assertFalse(step(self.arm,bad,target,v))

    def test_low_shoulder(self):
        self.q[1]=math.radians(.5)
        target=teach.wrist(self.arm,b'P',None)
        goal=self.q[:6]
        goal[1]=math.radians(1.1)
        _,points=teach.segment(frame(goal,speed=15),'can0',target)
        for point in points:
            self.assertTrue(teach.move_step(self.arm,point,target,self.q))

    def test_recovery_only_inward(self):
        self.q[1:3]=[0,math.radians(.05)]
        hold=teach.wrist(self.arm,b'P',None)
        goal=self.q[:6]
        goal[2]=math.radians(.04)
        self.assertIsNone(teach.segment(frame(goal),'can0',hold))
        self.assertFalse(teach.move_step(self.arm,goal,hold,self.q))
        for v in (.08,.15):
            goal[1:3]=[math.radians(v)]*2
            _,points=teach.segment(frame(goal),'can0',hold)
            for point in points:
                self.assertTrue(teach.move_step(self.arm,point,hold,self.q))
        goal[1]=math.radians(.09)
        self.assertIsNone(teach.segment(frame(goal),'can0',hold))
        self.q[2]=-.0001
        self.assertFalse(teach.move_step(self.arm,points[-1],hold,self.q))

    def test_negative_rest_recovery(self):
        self.q[1:3]=list(map(math.radians,[-1,-.00766]))
        hold=teach.wrist(self.arm,b'P',None)
        recovering={1,2}
        goal=self.q[:6]
        goal[1]-=.0001
        self.assertIsNone(teach.segment(frame(goal),'can0',hold))
        for angle in (-.5,0,.1):
            goal[1:3]=list(map(math.radians,[angle,.1]))
            _,points=teach.segment(frame(goal,speed=15),'can0',hold)
            for point in points:
                self.assertTrue(teach.move_step(self.arm,point,hold,self.q,recovering=recovering))
                self.q[:6]=point
        self.q[2]=-.0001
        self.assertFalse(teach.move_step(self.arm,goal,hold,self.q,recovering=set()))
        self.assertFalse(teach.allowed_increment(1,math.radians(-1.1),0))

    def test_microsteps(self):
        target=teach.wrist(self.arm,b'P',None)
        for speed in range(3,16):
            end=self.q[:5]+[math.radians(speed*.04)]
            _,points=teach.segment(frame(end,speed=speed),'can0',target)
            self.assertEqual(len(points),4)
            self.assertAlmostEqual(math.degrees(points[-1][5]),speed*.04)
        for speed in (0,2,16,20,21):
            self.assertIsNone(teach.segment(frame(self.q[:6],speed=speed),'can0',target))
        for delta in (.003, math.nan, math.inf):
            self.assertIsNone(teach.segment(frame(self.q[:5]+[delta]),'can0',target))
        with patch.object(teach,'REAL_SPEED',20):
            seq,steps=teach.segment(frame(self.q[:5]+[math.radians(.8)],speed=20),'can0',target)
        self.assertEqual((seq,len(steps)),(7,4))
        for i,step in enumerate(steps):
            self.assertAlmostEqual(math.degrees(step[5]),(i+1)*.2)
            self.assertTrue(teach.move_step(self.arm,step,target,self.q))

    def test_ack_and_rate(self):
        step=frame(self.q[:5]+[.002],b'2')
        keys=iter([b'P',step,False,False,False,False,True])
        def poll(_):
            self.arm.motor_chain.state=object()
            self.arm._joint_state=SimpleNamespace(**vars(self.arm._joint_state))
            return next(keys)
        with patch.dict(os.environ,YAM_STUDIO='1'),patch.object(teach.os,'write') as output, \
                patch.object(teach.time,'monotonic',side_effect=[2.,2.1,2.11,2.12,2.13,2.14]):
            teach.monitor(self.arm,poll,'can1',lambda:None)
        packets=[json.loads(call.args[1][10:]) for call in output.call_args_list]
        self.assertEqual([p['motionAck'] for p in packets],[None,None,7])
        self.assertAlmostEqual(packets[-1]['goal'][5],.002)
        self.assertTrue(all(p['motionReady'] and p['status']=='POSE' for p in packets))

    def test_interruption_reports_sequence_and_retains_hold(self):
        for scenario,detail in (("lag","J6 tracking"),("deadline","Segment deadline"),("stale","Stale feedback")):
            with self.subTest(scenario=scenario):
                self.cmd.kp=[0]*7
                self.q[5]=0.
                keys=iter([b'P',frame(self.q[:5]+[.002],b'2'),False,True])
                def poll(_):
                    key=next(keys)
                    if key is False and scenario=="lag":
                        self.q[5]=-.0399
                    if key is not False or scenario!="stale":
                        self.arm.motor_chain.state=object()
                        self.arm._joint_state=SimpleNamespace(**vars(self.arm._joint_state))
                    return key
                end={"lag":2.11,"deadline":2.23,"stale":2.15}[scenario]
                with patch.dict(os.environ,YAM_STUDIO="1"),patch.object(teach.os,"write") as output, \
                        patch.object(teach.time,"monotonic",side_effect=[2.,2.1,end]):
                    teach.monitor(self.arm,poll,'can1',lambda:None)
                last=json.loads(output.call_args_list[-1].args[1][10:])
                self.assertEqual(last["motionReject"][0],7)
                self.assertIn(detail,last["motionReject"][1])
                self.assertIsNone(last["motionAck"])
                self.assertEqual(last["status"],"POSE")
                self.assertEqual(last["goal"][5],0.)

    def test_trim_bounded_and_frozen(self):
        hold=teach.wrist(self.arm,b'P',None)
        q=self.q[:6]
        q[2]-=math.radians(1)
        vel=[0.]*6
        offset={}
        for _ in range(200):
            offset=teach.trim(self.arm,hold,offset,q,vel,.1)
        self.assertAlmostEqual(offset[2],teach.TRIM_TORQUE[2]/80)
        self.assertTrue(all(offset[i]==0 for i in (0,1,3,4,5)))
        self.assertEqual(teach.trim(self.arm,hold,{},q,[0,0,.06,0,0,0],.1)[2],0)
        q[2]=hold[2]-math.radians(3)
        self.assertEqual(teach.trim(self.arm,hold,{},q,vel,.1)[2],0)
        q[2]=hold[2]-math.radians(.05)
        self.assertEqual(teach.trim(self.arm,hold,{2:.01},q,vel,.1)[2],.01)
        q[2]=hold[2]-math.radians(1)
        self.assertAlmostEqual(teach.trim(self.arm,hold,{},q,vel,.1)[2],math.radians(.1))
        self.assertTrue(teach.apply_trim(self.arm,hold,{},offset))
        self.assertAlmostEqual(self.cmd.pos[2],hold[2]+teach.TRIM_TORQUE[2]/80)
        self.assertFalse(teach.apply_trim(self.arm,hold,{},offset))
        goal=self.q[:6]
        goal[0]+=.001
        self.assertTrue(teach.move_step(self.arm,goal,hold,self.q,offset=offset))
        self.assertAlmostEqual(self.cmd.pos[2],hold[2]+teach.TRIM_TORQUE[2]/80)
        self.assertAlmostEqual(self.cmd.pos[0],goal[0])
        self.assertFalse(teach.move_step(self.arm,goal,hold,self.q))

    def test_preload_follows_planned_direction(self):
        o={}
        for _ in range(100):
            o=teach.preload(self.arm,o,[0,.01,-.01,0,0,.01],.01)
        self.assertAlmostEqual(o[1],1.5/80)
        self.assertAlmostEqual(o[2],-1.5/80)
        self.assertNotIn(5,o)  # wrist axes: PI only
        self.assertEqual(teach.preload(self.arm,{},[0,.01,0,0,0,0],.01,[0,.01,0,0,0,0]),{})  # already leading
        self.assertNotIn(0,o)
        self.assertAlmostEqual(teach.preload(self.arm,{},[0,.01,0,0,0,0],.01)[1],math.radians(.05))
        self.assertEqual(teach.preload(self.arm,{3:.2},[0]*6,.01),{3:.2})
        self.assertEqual(teach.preload(self.arm,{2:.05},[0,0,.01,0,0,0],.01),{2:.05})
        self.assertAlmostEqual(teach.preload(self.arm,{2:-.01},[0,0,.01,0,0,0],.01)[2],-.01+math.radians(.05))

    def test_trim_tracks_while_moving(self):
        hold=teach.wrist(self.arm,b'P',None)
        q=self.q[:6]
        q[2]-=math.radians(1)
        fast=[0,0,.06,0,0,0]
        self.assertEqual(teach.trim(self.arm,hold,{},q,fast,.1)[2],0)
        self.assertAlmostEqual(teach.trim(self.arm,hold,{},q,fast,.1,True)[2],math.radians(.2))
        q[2]+=math.radians(2)
        self.assertAlmostEqual(teach.trim(self.arm,hold,{2:.01},q,fast,.1,True)[2],.01-math.radians(.5))  # fast unwind

    def test_trim_never_below_zero_on_shoulder(self):
        self.q[1:3]=[math.radians(.1)]*2
        hold=teach.wrist(self.arm,b'P',None)
        self.assertEqual(teach.commanded(self.arm,2,hold[2],-.03),0.)
        self.assertEqual(teach.commanded(self.arm,2,-.001,-.03),-.001)
        self.assertEqual(teach.commanded(self.arm,0,hold[0],-.03),-.03)

    def test_trim_in_monitor_waits_and_resets(self):
        self.q[2]=1-math.radians(1)
        self.arm.enter_gravity_comp_idle=lambda:None
        keys=iter([b'P',False,False,False,False,b'F',False,True])
        def poll(_):
            self.arm.motor_chain.state=object()
            self.arm._joint_state=SimpleNamespace(**vars(self.arm._joint_state))
            key=next(keys)
            if key==b'P':
                self.q[2]=1.
            elif key is False and self.q[2]==1.:
                self.q[2]=1-math.radians(1)
            return key
        with patch.dict(os.environ,YAM_STUDIO='1'),patch.object(teach.os,'write') as output, \
                patch.object(teach.time,'monotonic',side_effect=[1.,1.1,1.2,1.3,1.4,1.5,1.6]):
            teach.monitor(self.arm,poll,'can1',lambda:None)
        packets=[json.loads(c.args[1][10:]) for c in output.call_args_list]
        trims=[p['trim'][2] for p in packets]
        self.assertGreater(max(trims),0)
        self.assertLessEqual(max(trims),math.degrees(teach.TRIM_TORQUE[2]/80))
        self.assertEqual(trims[-1],0)
        self.assertEqual(packets[-1]['status'],'FREE')

    def test_startup_matches_motor_without_resend(self):
        def reply(motor,status=1):
            return SimpleNamespace(arbitration_id=motor+16,data=bytes([status*16+motor])+bytes(7),
                is_error_frame=False,is_remote_frame=False,is_extended_id=False)
        class Interface:
            channel="can0"
            receive_mode=SimpleNamespace(get_receive_id=lambda m:m+16)
            def _receive_message(self,motor_id,timeout,supress_warning):
                self.waits.append(timeout)
                return next(self.frames)
        class Chain:
            def _motor_on(self):
                return self.motor_interface._receive_message(4,timeout=.01)
        driver=SimpleNamespace(DMChainCanInterface=Chain)
        chain=Chain()
        bus=chain.motor_interface=Interface()
        old=Chain._motor_on
        for frames in ([reply(3),reply(4)],[reply(1,0),reply(4)],[None],[reply(3,8)]):
            bus.waits=[]
            bus.frames=iter(frames)
            if len(frames)==2:
                result=teach.start_robot(lambda:chain._motor_on(),driver,{})
                self.assertEqual(result.arbitration_id,20)
                self.assertTrue(0<bus.waits[1]<=bus.waits[0]<=.01)
            elif frames[0] is None:
                self.assertIsNone(teach.start_robot(lambda:chain._motor_on(),driver,{}))
            else:
                with self.assertRaisesRegex(RuntimeError,"fault"):
                    teach.start_robot(lambda:chain._motor_on(),driver,{})
            self.assertIs(Chain._motor_on,old)
            self.assertNotIn("_receive_message",vars(bus))
