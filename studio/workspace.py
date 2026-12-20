"""Conservative world-space bounds for Studio joint moves. SI units internally."""
from functools import lru_cache
from itertools import product
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
from scipy.spatial.transform import Rotation
from scipy.spatial import ConvexHull, QhullError

CONFIG = Path(__file__).resolve().parents[1]/'config'
STATION = json.loads((CONFIG/'station.json').read_text(encoding='utf8'))
NAME = 'yam_station_linear_4310_d405'
URDF = CONFIG/'robot/station'/NAME/(NAME+'.urdf')
BITS = np.array(list(product([False,True],repeat=3)))


def vec(text):
    return np.asarray(text.split(),float)


def origin(node):
    tag=node.find('origin')
    return Rotation.from_euler('xyz',vec(tag.get('rpy'))).as_matrix(),vec(tag.get('xyz'))


@lru_cache(None)
def mesh_cells(file):
    # Each cell encloses complete triangles, including those crossing cell faces.
    raw=file.read_bytes()
    count=int.from_bytes(raw[80:84],'little')
    if not count or len(raw)!=84+50*count:
        raise ValueError('STL 网格数据异常')
    tri=np.ndarray((count,3,3),'<f4',raw,96,(50,12,4)).astype(float)
    if not np.isfinite(tri).all():
        raise ValueError('网格顶点无效')
    _,labels=np.unique(np.floor(tri.mean(1)/.035),axis=0,return_inverse=True)
    low=np.full((int(labels.max())+1,3),np.inf)
    high=-low
    np.minimum.at(low,labels.ravel(),tri.min(1))
    np.maximum.at(high,labels.ravel(),tri.max(1))
    order=np.argsort(labels.ravel())
    cells=np.split(tri[order],np.cumsum(np.bincount(labels.ravel()))[:-1])
    return np.where(BITS,high[:,None,:],low[:,None,:]), [
        np.unique(cell.reshape(-1,3),axis=0) for cell in cells]


@lru_cache(None)
def chain(side):
    if side not in ('left','right'):
        raise ValueError('未知机械臂')
    root=ET.parse(URDF)
    parts=[]
    # The six hinge links, both fingers over their complete travel, wrist D405.
    for i,name in enumerate([f'joint{j}' for j in range(1,9)]+['camera_joint']):
        joint=root.find(f"joint[@name='{side}_{name}']")
        child=joint.find('child').get('link')
        visual=root.find(f"link[@name='{child}']/visual")
        mesh=visual.find('geometry/mesh')
        boxes,cells=mesh_cells((URDF.parent/mesh.get('filename')).resolve())
        scale=vec(mesh.get('scale','1 1 1'))
        points=boxes*scale
        r,t=origin(visual)
        points=points@r.T+t
        cells=[(cell*scale)@r.T+t for cell in cells]
        axis=vec(joint.find('axis').get('xyz')) if i<8 else None
        if i in (6,7):
            offsets=[axis*float(joint.find('limit').get(k)) for k in ('lower','upper')]
            points=np.concatenate([points+d for d in offsets],axis=1)
            cells=[np.concatenate([cell+d for d in offsets]) for cell in cells]
        parts.append((child,*origin(joint),axis,points,cells))
    return parts


def bodies(side,q,details=False):
    if len(q)!=6 or not np.isfinite(q).all():
        raise ValueError('关节反馈无效')
    base=np.array([0,0 if side=='left' else -STATION['base_spacing_mm']/1000,0])
    rot=np.eye(3)

    for i,(name,r,t,axis,points,cells) in enumerate(chain(side)):
        p=base+rot@t
        a=rot@r
        if i<6:
            a=a@Rotation.from_rotvec(axis*q[i]).as_matrix()
            rot,base=a,p
        world=points@a.T+p
        yield (name,world,a,p,cells) if details else (name,world)


def gap(side,q):
    post=STATION['post']
    table=STATION['table_z_mm']/1000
    radius=post['radius_mm']/1000
    x=post['center_x_mm']
    y=post['center_y_mm']/1000
    closest=(np.inf,'')
    for name,world in bodies(side,q):
        dz=world[:,:,2].min()-table
        if x is None:
            dr=(world[:,:,1].min()-y if side=='left' else y-world[:,:,1].max())-radius
        else:
            xy=world[:,:,:2]-[x/1000,y]
            nearest=np.maximum(0,np.maximum(xy.min(1),-xy.max(1)))
            dr=np.linalg.norm(nearest,axis=1).min()-radius
        closest=min(closest,(dz,name+' 接近桌面'),(dr,name+' 接近相机立柱保护区'))
    return closest


def bounds(side,q):
    return [(name,w.min(axis=1),w.max(axis=1),r,t,cells,{})
            for name,w,r,t,cells in bodies(side,q,True)]


def clearance(a,b,margin):
    # Broad phase, then test individual triangle-covering boxes.
    _,lo,hi=a[:3]
    _,low,high=b[:3]
    if np.any(lo.min(0)>high.max(0)+margin) or np.any(low.min(0)>hi.max(0)+margin):
        return True
    return not np.any(np.all((lo[:,None]<=high+margin)&(hi[:,None]>=low-margin),axis=2))


# A separating direction proves clearance for every triangle in the cell.
# The two endpoints also bound the full linear finger sweep. Failure to
# find a separating direction is NOT permission to pass.
_axes=np.array([v for v in product(range(-2,3),repeat=3) if v>(0,0,0)],float)
AXES=_axes/np.linalg.norm(_axes,axis=1)[:,None]


def projections(body,index):
    r,t,cells,cache=body[3:]
    if index not in cache:
        values=(cells[index]@r.T+t)@AXES.T
        cache[index]=(values.min(0),values.max(0))
    return cache[index]


@lru_cache(None)
def face_axes(name,index):
    side=name.split('_')[0]
    pts=next(part[-1][index] for part in chain(side) if part[0]==name)
    try:
        normals=ConvexHull(pts).equations[:,:3]
    except QhullError:  # A flat cell can still supply its plane normal.
        normals=np.linalg.svd(pts-pts.mean(0),full_matrices=False)[2]
    return np.unique(np.round(normals,7),axis=0)


def separated(a,i,b,j,margin):
    x=a[5][i]@a[3].T+a[4]
    y=b[5][j]@b[3].T+b[4]
    axes=np.vstack([face_axes(body[0],index)@body[3].T for body,index in ((a,i),(b,j))])
    # Reproject actual vertices, not rounded hull offsets.
    for chunk in range(0,len(axes),64):
        directions=axes[chunk:chunk+64]
        gap=margin*np.linalg.norm(directions,axis=1)
        u=x@directions.T
        v=y@directions.T
        if np.any((u.min(0)>v.max(0)+gap)|(v.min(0)>u.max(0)+gap)):
            return True
    return False


def self_clearance(a,b,margin):
    if clearance(a,b,margin):
        return True
    if margin>.06:  # subdivide large sweeps before the detailed test
        return False
    lo,hi=a[1:3]
    low,high=b[1:3]
    pairs=np.all((lo[:,None]<=high+margin)&(hi[:,None]>=low-margin),axis=2)
    for i,j in zip(*np.nonzero(pairs)):
        x,y=projections(a,i)
        u,v=projections(b,j)
        if not np.any((x>v+margin)|(u>y+margin)) and not separated(a,i,b,j,margin):
            return False
    return True


@lru_cache(None)
def hinge_reach(side,i):
    """Upper bound on distance to each hinge, including the finger stroke."""
    parts=chain(side)
    reach=np.linalg.norm(parts[i][4],axis=2).max()
    radii=np.zeros(6)
    if i>=6:  # both fingers and the camera are children of the gripper
        reach+=np.linalg.norm(parts[i][2])
    for h in range(min(i,5),-1,-1):
        radii[h]=reach
        reach+=np.linalg.norm(parts[h][2])
    return radii


def check_dual(side,start,end,other):
    try:
        _check_dual(side,start,end,other)
    except ValueError as exc:
        # Classify only on failure; a clear endpoint never waives the swept check.
        for label,q in (("Start pose",start),("Target pose",end)):
            try:
                _check_dual(side,q,q,other)
            except ValueError as why:
                raise ValueError(f"{label}: {why}") from why
        raise ValueError(f"Path: {exc}") from exc


def overhead_hit(lo,hi,margin):
    """Boxes (rows of lo/hi corners, left-base frame) touching the overhead camera
    head: a vertical cylinder on the post axis, user-specified 2026-12-19."""
    head=STATION['overhead']
    cx=(STATION['post']['center_x_mm'] or 0)/1000
    cy=STATION['post']['center_y_mm']/1000
    radius=head['radius_mm']/1000+margin
    dx=np.maximum.reduce([lo[:,0]-cx,np.zeros(len(lo)),cx-hi[:,0]])
    dy=np.maximum.reduce([lo[:,1]-cy,np.zeros(len(lo)),cy-hi[:,1]])
    return ((dx*dx+dy*dy<=radius*radius)&(lo[:,2]<=head['max_z_mm']/1000+margin)
            &(hi[:,2]>=head['min_z_mm']/1000-margin))


def _check_dual(side,start,end,other):
    padding=STATION['clearance_mm']/1000
    check_path(side,start,end)
    fixed=bounds('right' if side=='left' else 'left',other)
    pending=[(np.asarray(start),np.asarray(end),0)]
    while pending:
        a,b,depth=pending.pop()
        mid=(a+b)/2
        moving=bounds(side,mid)
        delta=np.abs(a-b)
        sweep=.75*delta.sum()
        reason=''
        for i,obj in enumerate(moving):
            margin=padding+sweep
            if np.any(overhead_hit(obj[1],obj[2],margin)):
                reason='Overhead envelope: '+obj[0]
                break
            for peer in fixed:
                if not clearance(obj,peer,margin):
                    reason='Arm overlap: '+obj[0]+' / '+peer[0]
                    break
            # Exclude adjacent joint housings and the rigid wrist assembly.
            for j,peer in enumerate(moving[:max(0,min(i,5)-2)]):
                # In the earlier link frame all shared upstream rotations cancel.
                # Bound each remaining hinge by its downstream chain length.
                relative=hinge_reach(side,i)[j+1:]@delta[j+1:]/2
                if not self_clearance(obj,peer,.005+relative):
                    reason='Self overlap: '+obj[0]+' / '+peer[0]
                    break
            if reason:
                break
        if reason:
            if depth>=16 or sweep<.00005:
                raise ValueError(reason)
            pending.extend(((mid,b,depth+1),(a,mid,depth+1)))


def check_path(side,start,end):
    # A point moves at most reach * sum(abs(delta_q)). Bound the swept
    # interval from its midpoint; subdivide only where clearance is tight.
    margin=STATION['clearance_mm']/1000
    pending=[(np.asarray(start),np.asarray(end),0)]
    while pending:
        a,b,depth=pending.pop()
        mid=(a+b)/2
        distance,reason=gap(side,mid)
        sweep=1.5*np.abs(a-b).sum()/2
        if distance>margin+sweep:
            continue
        if not np.isfinite(distance) or distance<=margin or depth>=12:
            raise ValueError(reason+'，未通过净空检查，请调整姿态')
        pending.extend(((mid,b,depth+1),(a,mid,depth+1)))
