"""Deterministic offline fixtures. No SSH, network setup or robot driver."""
import time
import cv2
import numpy as np
from scipy.spatial.transform import Rotation
from calibration.yam_calibrate import BOARD, rigid, SERIAL
from calibration import yam_preview as view
from studio.devices import pose


def render_loop(device):
    pattern = BOARD.generateImage((1400,900))
    vertices = np.array([[0.,0,0],[.28,0,0],[.28,.18,0],[0,.18,0]])
    src = np.float32([[0,0],[1400,0],[1400,900],[0,900]])
    home = np.radians([0,90,90,0,0,0])
    C = rigid(Rotation.from_rotvec([.18,-.1,.04]).as_matrix(), [-.14,-.09,.55])
    X = rigid(Rotation.from_rotvec([.1,.04,-.03]).as_matrix(), [.01,.015,.03])
    B = device.fk(home)@X@C
    rng = np.random.default_rng(404)
    cache = {}
    started = time.monotonic()
    from studio.planner import TEMPLATE
    import json
    layout=json.loads(TEMPLATE.read_text())
    ref=layout['reference']
    step = -1
    index = 0
    while not view.stop.is_set():
        index += 1
        scripted=getattr(device,'scripted',False)
        next_step = (scripted, int((time.monotonic()-started)/(0.25 if scripted else 2)))
        if step != next_step:
            step = next_step
            for side,serial in SERIAL.items():
                # Rendering three views exceeds Motion's 0.15 s feedback-gap check;
                # keep held simulated arms fresh like the 25 Hz real telemetry.
                for key,(_,held) in list(device.arms.items()):
                    if held.get('status')=='POSE':
                        device.arms[key]=(time.monotonic(),held)
                cam = view.CAM[serial]
                q = home + rng.uniform(-.15,.15,6)
                current = device.arms.get(side,(0,{}))[1]
                if current.get('hold'):
                    if current['status']=='POSE':
                        q[:] = current['q']
                    else:
                        q[5] = current['q'][5]
                board = C if side=='top' else np.linalg.inv(device.fk(q)@X)@B
                if scripted:
                    base=np.eye(4) if side!='right' else np.array(ref['left_base_T_right_base'])
                    pose_cam=(np.array(ref['left_base_T_top_color']) if side=='top' else
                              base@device.fk(q)@np.array(ref[side+'_gripper_T_color']))
                    board=np.linalg.inv(pose_cam)@np.array(layout['board_world'])
                points=vertices@board[:3,:3].T+board[:3,3]
                try:
                    pixels = cam.project(points) if np.min(points[:,2])>.01 else np.zeros((4,2))
                except ValueError:
                    pixels = np.zeros((4,2))
                H = cv2.getPerspectiveTransform(src,pixels.astype(np.float32))
                rgb = cv2.cvtColor(cv2.warpPerspective(pattern,H,(848,480),borderValue=218),cv2.COLOR_GRAY2BGR)
                rgb[:,:,0] = cv2.add(rgb[:,:,0],10)
                marked = rgb.copy()
                with view.detector_lock:
                    detection = cam.annotate(marked)
                z = np.tile(np.linspace(400,700,848,dtype=np.uint16),(480,1))
                depth = cv2.applyColorMap(((z-400)*.8).astype('uint8'),cv2.COLORMAP_TURBO)
                pair = tuple(cv2.imencode('.jpg',np.vstack((a,depth)))[1].tobytes() for a in (marked,rgb))
                cache[side]=(q,pair,rgb,z,detection)
        for side, serial in SERIAL.items():
            q,pair,rgb,z,detection=cache[side]
            ts=time.monotonic_ns()
            sync=dict(image_ns=ts, simulation=True)
            if side!='top':
                if device.teach=='running':
                    hold=device.arms.get(side,(0,{}))[1].get('hold',False)
                    packet=dict(q=q.tolist(),vel=[0.]*6,eff=[0.]*6,gripper=.5,hold=hold,error=0.,status=device.arms.get(side,(0,{}))[1].get('status','FREE') if hold else 'FREE')
                    current=device.arms.get(side,(0,{}))[1]
                    if current.get('status')=='POSE':
                        device.arms[side]=(time.monotonic(),current)
                    else:
                        device.arms[side]=(time.monotonic(),pose(device.fk,packet))
                    if current.get('status')=='POSE' and not np.allclose(q,current['q']):
                        sync['issue']='moving'
                    else:
                        sync['bracket']=[[1,ts-4000000,ts-2000000,q.tolist()+[.5]],[1,ts+2000000,ts+4000000,q.tolist()+[.5]]]
                else:
                    sync['issue']='joints'
            info=dict(serial=serial,fps=8,valid=100,gaps=[0,0],board=detection,sync=sync,ids=[index,index],scripted=scripted)
            view.latest[serial]=(info,time.monotonic(),pair,rgb,z)
        view.stop.wait(.05)
