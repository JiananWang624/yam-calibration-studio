"""Run inside YAM .venv-control. No CAN or robot driver construction."""
import datetime
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import socket
import subprocess

import i2rt.robots.utils as utils
import mujoco as mj
import numpy as np

arm, grip = utils.ArmType.YAM, utils.GripperType.LINEAR_4310
hw = utils._load_arm_config(arm)
path = Path(utils.combine_arm_and_gripper_xml(arm, grip))
try:
    model = mj.MjModel.from_xml_path(str(path))
finally:
    # This is the unique temporary merged file created by this call.
    if path.parent == Path('/tmp') and path.name.startswith('i2rt_yam_linear_4310_'):
        path.unlink()
data = mj.MjData(model)
names = ['joint' + str(i) for i in range(1, 7)]
indices = [model.joint(n).id for n in names]
qidx = model.jnt_qposadr[indices]
ranges = model.jnt_range[indices]
if not all(model.jnt_type[i] == mj.mjtJoint.mjJNT_HINGE for i in indices):
    raise RuntimeError('Expected six revolute joints')
if not np.allclose(model.qpos0[qidx], 0) or model.body('gripper').id != model.jnt_bodyid[indices[-1]]:
    raise RuntimeError('Unexpected reference pose or gripper frame')


def transform(body):
    b = data.body(body)
    T = np.eye(4)
    T[:3, :3] = b.xmat.reshape(3, 3)
    T[:3, 3] = b.xpos
    return T


def forward(q):
    data.qpos[qidx] = q
    mj.mj_forward(model, data)
    return np.linalg.inv(transform('base')) @ transform('gripper')


home = forward(np.zeros(6))
base = transform('base')
anchors = (data.xanchor[indices] - base[:3, 3]) @ base[:3, :3]
axes = data.xaxis[indices] @ base[:3, :3]
root = Path(utils.__file__).resolve().parents[1]
files = [Path(arm.get_xml_path()), Path(grip.get_xml_path()), root/'robots/utils.py',
         root/'robots/config/yam_v1.yml', root/'robots/config/linear_4310.yml',
         root/'robots/get_robot.py', root/'motor_drivers/dm_driver.py',
         root/'motor_config_tool/dm_motor_registers.py']
hashes = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
rng = np.random.default_rng(42)
points = np.vstack([np.zeros(6), ranges.T, rng.uniform(*ranges.T, size=(16, 6))])
report = dict(stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
              host=socket.gethostname(), commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),
              i2rt=version('i2rt'), mujoco=mj.__version__, sources_sha256=hashes,
              arm=arm.name, gripper=grip.name, frame='base_T_gripper',
              joint_names=names, directions=hw.directions, motors=hw.motor_list,
              limits_rad=ranges.tolist(), axes=axes.tolist(), anchors_m=anchors.tolist(),
              home=home.tolist(), seed=42, reference=[dict(q_rad=q.tolist(), T=forward(q).tolist()) for q in points])
print(json.dumps(report, indent=2, allow_nan=False))

