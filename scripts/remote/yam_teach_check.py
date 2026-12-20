"""Read the teaching path and check static dynamics. Never instantiate drivers or open CAN."""
import ast
import datetime
import hashlib
import json
from importlib.metadata import distribution
from pathlib import Path
import socket
import subprocess

pkg = distribution('i2rt')
root = Path(pkg.locate_file('i2rt'))
report = dict(stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
              host=socket.gethostname(), i2rt=pkg.version, files={},
              commit=subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip(),
              dirty=subprocess.check_output(['git','status','--short'],text=True).splitlines(),
              home_exists=(Path.home()/'yam_home.json').exists(),
              can=subprocess.check_output(['ip','-brief','link','show','type','can'],text=True).splitlines(),
              adapters={dev: (Path('/sys/class/net')/dev/'device/../serial').read_text().strip()
                        for dev in ('can0','can1')})
for file in (Path('yam/real_driver.py'), Path('yam/config.py'), Path('scripts/yam_home.py'),
             root/'robots/get_robot.py', root/'robots/motor_chain_robot.py',
             root/'motor_drivers/dm_driver.py', root/'robots/config/yam_v1.yml',
             root/'robots/config/linear_4310.yml', root/'robots/sim_robot.py',
             root/'motor_drivers/can_interface.py'):
    lines = file.read_text().splitlines()
    keys = ('gravity', 'hold_position', 'left_channel', 'right_channel', 'get_yam_robot',
            '_motor_on(', 'start_thread(', 'gripper_cal', 'needs_cal', 'control_freq',
            'set_torque', 'self._left', 'self._right', 'safe_stop', 'command_joint',
            'detect_gripper', 'mode=', 'zero_torque', 'damping', 'kdl.', 'sim:', 'if sim',
            'kp =', 'kd =', 'kp=', 'kd=', 'self._commands', 'arm_type:', 'gripper_type:',
            'HOME_', 'self._kp', 'self._kd', 'def close', 'set_commands(',
            '_check_current_qpos_in_joint_limits(', 'buffer_rad')
    evidence = {i: s.strip() for i,s in enumerate(lines,1)
                if s.strip() and (file.suffix=='.yml' or any(k in s for k in keys))}
    if file.suffix == '.py':
        if file.name == 'get_robot.py':
            evidence.update({i: s.strip() for i,s in enumerate(lines,1) if 259 <= i <= 291})
        if file.name == 'dm_driver.py':
            evidence.update({i: s.strip() for i,s in enumerate(lines,1)
                             if s.startswith(('class ', 'from i2rt.motor_drivers.can_interface'))
                             or 565 <= i <= 570})
        for node in ast.walk(ast.parse('\n'.join(lines))):
            if isinstance(node, ast.FunctionDef) and (node.name in {
                    'safe_stop', 'close', '_motor_off', 'zero_torque_mode',
                    'get_joint_pos', 'get_joint_state', '_set_torques_and_update_state',
                    '_update_absolute_positions', 'read_states', '_control_loop'}
                    or (node.name != '__init__' and any(isinstance(n, ast.Attribute)
                        and n.attr == '_stop_event' for n in ast.walk(node)))):
                evidence.update({i: lines[i-1].strip() for i in range(node.lineno, node.end_lineno+1)
                                 if lines[i-1].strip()})
        evidence.update({i: s.strip() for i, s in enumerate(lines, 1)
                         if any(k in s.lower() for k in ('offset', 'direction', 'watchdog',
                                                         'timeout', 'wrap', 'disable_motor'))})
    report['files'][file.name] = dict(sha256=hashlib.sha256(file.read_bytes()).hexdigest(), lines=dict(sorted(evidence.items())))
def gravity_check():
    # Inverse dynamics of the installed model only. No hardware API calls.
    import mujoco as mj
    import numpy as np
    from i2rt.robots.utils import ArmType, GripperType, combine_arm_and_gripper_xml
    path = Path(combine_arm_and_gripper_xml(ArmType.YAM, GripperType.LINEAR_4310))
    try:
        model = mj.MjModel.from_xml_path(str(path))
    finally:
        if path.parent == Path('/tmp') and path.name.startswith('i2rt_yam_linear_4310_'):
            path.unlink()
    data = mj.MjData(model)
    ids = [model.joint(f'joint{i}').id for i in range(1, 7)]
    qidx = model.jnt_qposadr[ids]
    vidx = model.jnt_dofadr[ids]
    low, high = model.jnt_range[ids].T
    eps = 1e-6
    def potential():
        mj.mj_forward(model, data)
        return -model.body_mass @ data.xipos @ model.opt.gravity
    errors = []
    for frac in (.25, .5, .75):
        q = low + frac*(high-low)
        data.qpos[qidx] = q
        potential()
        gravity = data.qfrc_bias[vidx].copy()
        gradient = []
        for i in qidx:
            center = data.qpos[i]
            data.qpos[i] = center + eps
            plus = potential()
            data.qpos[i] = center - eps
            minus = potential()
            data.qpos[i] = center
            gradient.append((plus-minus)/(2*eps))
        errors.append(float(np.max(np.abs(gradient-gravity))))
    if not np.isfinite(errors).all() or max(errors) > 1e-6:
        raise ValueError(f'Gravity consistency failure: {errors}')
    return dict(mujoco=mj.__version__, check='static bias vs potential gradient, unscaled',
                fractions=[.25,.5,.75], step_rad=eps, tolerance_Nm=1e-6, max_errors_Nm=errors)


report['gravity_check'] = gravity_check()
print(json.dumps(report, indent=2, allow_nan=False))

