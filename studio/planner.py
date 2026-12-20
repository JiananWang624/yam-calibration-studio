"""Generate a reproducible, non-executable pose template from a frozen candidate."""
import json
from pathlib import Path
import numpy as np
from calibration import yam_calibrate as cal
from studio.workspace import CONFIG,check_dual
from studio.motion import check_limits, LIMITS

TEMPLATE=CONFIG/'templates/yam_dual_v1.json'
ARMS=('left','right')


def generate(source):
    report=json.loads(source.read_text(encoding='utf8'))
    fk=cal.FK()
    points=[]
    board=[]
    for rel in sorted(report['samples'].values()):
        side,split,_=rel.split('/')
        path=source.parents[1]/rel
        if cal.digest(path)!=report['inputs_sha256'][str(Path(rel))]:
            raise ValueError('Sample hash mismatch: '+rel)
        with np.load(path,allow_pickle=False) as z:
            detection=json.loads(str(z['metadata']))['board']
            if side=='top':
                if split=='train':
                    board.append(detection['center_m'])
                continue
            q=cal.joints(z['joint_ns'],z['q_rad'],int(z['image_ns']))
        original=np.degrees(q).tolist()
        target=original.copy()
        if target[3]<-96:
            target[3]=-94.
        check_limits(target)
        points.append(dict(side=side,split=split,source=rel,degrees=target,
                           original=original,base_T_gripper=fk(np.radians(target)).tolist(),
                           expected_center_m=detection['center_m']))
    # Seed alternatives from valid historical views; keep the originals for audit.
    rng=np.random.default_rng(185919)
    transforms=report['transforms_m']
    board_pose=np.array(transforms['left_base_T_top_color'])@cal.mean([
        cal.load(source.parents[1]/rel,fk,'top',cal.Camera(cal.SERIAL['top']))['C']
        for rel in sorted(report['samples'].values()) if rel.startswith('top/train/')])
    neutral=np.radians([0,90,90,0,0,0])
    for side in ARMS:
        accepted=[]
        rejected=[]
        camera=cal.Camera(cal.SERIAL[side])
        base=np.eye(4) if side=='left' else np.array(transforms['left_base_T_right_base'])
        x=np.array(transforms[side+'_gripper_T_color'])
        def accept(pt,target):
            if any(np.max(np.abs(target-prev))<2.3 for prev in accepted):
                return False
            q=np.radians(target)
            try:
                check_limits(target.tolist())
                check_dual(side,q,q,neutral)
            except ValueError:
                return False
            c=np.linalg.inv(base@fk(q)@x)@board_pose
            pts=cal.BOARD.getChessboardCorners()@c[:3,:3].T+c[:3,3]
            if pts[:,2].min()<.05:
                return False
            uv=camera.project(pts)
            visible=int(np.all((uv>[15,15])&(uv<[833,465]),axis=1).sum())
            if visible<35:
                return False
            pt.update(degrees=target.tolist(),base_T_gripper=fk(q).tolist(),
                      predicted_corners=visible,expected_center_m=pts.mean(axis=0).tolist())
            accepted.append(target)
            return True
        for pt in sorted(points,key=lambda p:p['split']=='holdout'):
            if pt['side']==side and not accept(pt,np.array(pt['degrees'])):
                rejected.append(pt)
        seeds=np.array(accepted)
        if not len(seeds):
            raise ValueError('No valid source poses')
        for pt in rejected:
            for _ in range(200):
                seed=seeds[rng.integers(len(seeds))]
                target=seed+rng.uniform(-1,1,6)*[3,4,3,6,6,12]
                if accept(pt,target):
                    pt['replacement']=True
                    break
            else:
                raise ValueError('Unable to plan replacement')
    steps=[]
    last={}
    for split in ('train','holdout'):
        for side in (ARMS if split=='train' else ARMS[::-1]):
            pool=[p for p in points if p['split']==split and p['side']==side]
            while pool:
                ref=last.get(side,pool[0]['degrees'])
                pt=min(pool,key=lambda p:max(abs(x-y) for x,y in zip(p['degrees'],ref)))
                last[side]=pt['degrees']
                steps.append(pt)
                pool.remove(pt)
            if (side,split) in [('left','train'),('right','holdout')]:
                steps.append(dict(side=side,split='transit',degrees=np.degrees(neutral).tolist()))
    return dict(version=1,reference=transforms,board_world=board_pose.tolist(),task=report['task'],candidate=source.name,sha256=cal.digest(source),
                top_center_m=np.mean(board,axis=0).tolist(),steps=steps)


def validate(plan,start,guard=None):
    q={k:np.array(start[k]) for k in ARMS}
    for k in ARMS:
        check_limits(np.degrees(q[k]).tolist(),start=True)
        check_dual(k,q[k],q[k],q[ARMS[1-ARMS.index(k)]])
    for i,step in enumerate(plan):
        if guard:
            guard()
        side=step['side']
        check_limits(step['degrees'])
        target=np.radians(step['degrees'])
        try:
            check_dual(side,q[side],target,q[ARMS[1-ARMS.index(side)]])
        except ValueError as exc:
            raise ValueError(f'Step {i+1}: {exc}') from exc
        q[side]=target


def adapt(template,top_T_board):
    """Offline IK feasibility only. Never install an unverified alternate route."""
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation
    fk=cal.FK()
    ref=template['reference']
    world=np.array(ref['left_base_T_top_color'])@top_T_board
    delta=world@np.linalg.inv(template['board_world'])
    limits=np.radians(LIMITS).T
    result=[]
    for i,step in enumerate(template['steps']):
        if step['split']=='transit':
            result.append(step)
            continue
        base=np.eye(4) if step['side']=='left' else np.array(ref['left_base_T_right_base'])
        target=np.linalg.inv(base)@delta@base@step['base_T_gripper']
        def residual(q):
            actual=fk(q)
            rot=Rotation.from_matrix(target[:3,:3].T@actual[:3,:3]).as_rotvec()
            return np.r_[actual[:3,3]-target[:3,3],.2*rot]
        seed=np.radians(step['degrees'])
        q=least_squares(residual,seed,bounds=limits,max_nfev=80).x
        if np.linalg.norm(residual(q))>.0005 or np.max(np.abs(q-seed))>np.radians(15):
            raise ValueError(f'Step {i+1}: IK outside local solution')
        if any(row['side']==step['side'] and row['split']!='transit' and
               np.max(np.abs(q-np.radians(row['degrees'])))<.035 for row in result):
            raise ValueError(f'Step {i+1}: repeated pose')
        result.append(dict(step,degrees=np.degrees(q).tolist(),base_T_gripper=fk(q).tolist()))
    return result


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate',type=Path,nargs='?')
    parser.add_argument('--board-frame',type=Path,help='Overhead NPZ: evaluate adaptive IK without installing it')
    args=parser.parse_args()
    if args.board_frame:
        template=json.loads(TEMPLATE.read_text(encoding='utf8'))
        top=cal.load(args.board_frame,cal.FK(),'top',cal.Camera(cal.SERIAL['top']))
        poses=adapt(template,top['C'])
        validate(poses,{k:np.radians([0,90,90,0,0,0]) for k in ARMS})
        print(json.dumps(dict(preview_only=True,frame=cal.digest(args.board_frame),poses=poses)))
        raise SystemExit()
    if not args.candidate:
        parser.error('Supply a candidate JSON or --board-frame')
    template=generate(args.candidate)
    TEMPLATE.parent.mkdir(exist_ok=True)

    steps=template['steps']
    validate(steps,{k:np.radians([0,90,90,0,0,0]) for k in ARMS})
    TEMPLATE.write_text(json.dumps(template,indent=2),encoding='utf8')
    print(len(steps),'pose checks passed from paired reference, not live start')
