# Appended to yam_teach.py by -TestTeach. No hardware factory or sudo.
from types import SimpleNamespace
from unittest.mock import Mock
import inspect
from i2rt.robots.get_robot import get_yam_robot

assert sys.argv[1:] == ['--test']
check_links()
import numpy as np
import threading
from i2rt.robots.motor_chain_robot import JointCommands, MotorChainRobot

for angle in (-1.78, .32):
    rig = SimpleNamespace(_state_lock=threading.Lock(), _command_lock=threading.Lock(),
        _joint_state=SimpleNamespace(pos=np.array([0.]*5+[angle, .7]), vel=np.zeros(7)),
        _joint_limits=[(-2.0944,2.0944)]*6, motor_chain=range(7),
        _kp=[80,80,80,10,10,10,20], _kd=[5,5,5,1.5,1.5,1.5,.5],
        _grav_comp_kd=np.array([.1,.1,.1,.3,.05,.05,0.]))
    rig.enter_gravity_comp_idle = lambda: MotorChainRobot.enter_gravity_comp_idle(rig)
    rig.enter_gravity_comp_idle()
    assert wrist(rig,b'H',None) == {5:angle}
    cmd = rig._commands
    assert np.array_equal(cmd.kp,[0,0,0,0,0,10,0])
    assert np.array_equal(cmd.pos,[0,0,0,0,0,angle,0])
    assert np.array_equal(cmd.kd,[.1,.1,.1,.3,.05,1.5,0])
    assert not np.any(cmd.vel) and not np.any(cmd.torques)
    assert wrist(rig,b'F',angle) is None
    assert not np.any(rig._commands.kp) and rig._commands.kd[5] == .05
    rig._joint_state.vel[5] = .3
    assert wrist(rig,b'H',None) is None and not np.any(rig._commands.kp)
print('PASS J6 hold, release, moving refusal and other axes unchanged')
from contextlib import redirect_stdout
from io import StringIO
rig._joint_state.vel[5] = 0
for axis in range(6):
    rig._joint_state.vel[axis] = .08
    assert wrist(rig,b'P',None) is None and not np.any(rig._commands.kp)
    rig._joint_state.vel[axis] = 0
rig._joint_state.pos[:5] = [.1,.2,.3,.4,.5]
held = wrist(rig,b'P',None)
assert len(held)==6 and np.array_equal(rig._commands.pos[:6],rig._joint_state.pos[:6])
assert list(rig._commands.kp)==[80,80,80,10,10,10,0]
assert list(rig._commands.kd)==[5,5,5,1.5,1.5,1.5,0]
assert wrist(rig,b'F',held) is None and not np.any(rig._commands.kp)
print('PASS six-axis pose, gripper excluded, refusal and release')
rig._server_thread = SimpleNamespace(is_alive=lambda: True)
rig.get_joint_pos = lambda: rig._joint_state.pos
class Chain(list):
    running = True
    state = object()
rig.motor_chain = Chain(range(7))
def events():
    yield b'H'
    rig._joint_state.pos[5] += .04
    yield False
    assert rig._commands.kp[5] == 10
    rig._joint_state.pos[5] += .07
    yield False
    assert rig._commands.kp[5] == 0
    yield True
keys = events()
with redirect_stdout(StringIO()) as log:
    monitor(rig, lambda _: next(keys), 'can1', lambda: None)
assert 'AUTO-RELEASE' in log.getvalue() and 'J6 HOLD' in log.getvalue()
print('PASS J6 0.04 rad held, 0.11 rad released')
from unittest.mock import patch
rig._joint_state.eff = np.arange(7)
with patch.dict(os.environ, {'YAM_STUDIO':'1'}), patch.object(os,'write') as output:
    keys = iter([False,True])
    monitor(rig, lambda _: next(keys), 'can0', lambda: None)
    raw = output.call_args.args[1]
    assert raw.startswith(b'YAM_STATE ')
    packet = json.loads(raw[10:])
    assert packet['channel']=='can0' and packet['eff']==list(range(6))
    assert packet['q']==rig.get_joint_pos()[:6].tolist() and not packet['hold']
print('PASS Studio telemetry')
for dev in ['can0', 'can1']:
    inspect.signature(get_yam_robot).bind(channel=dev, zero_gravity_mode=True)
    sim = get_yam_robot(channel=dev, sim=True, zero_gravity_mode=True)
    try:
        assert len(sim.get_joint_pos()) == 7
    finally:
        sim.close()
    arm = Mock()
    arm.motor_chain = SimpleNamespace(state=object(), running=True)
    arm.get_joint_pos.return_value = [0.0]*7
    factory = Mock(return_value=arm)
    waits = iter([False, False, True])
    pulse = Mock()
    run_driver(lambda t: next(waits), factory, dev, pulse)
    factory.assert_called_once_with(channel=dev, zero_gravity_mode=True)
    arm.close.assert_called_once()
    pulse.assert_called_once()
    arm.motor_chain.running = False
    try:
        run_driver(lambda t: False, factory, dev, pulse)
    except RuntimeError as e:
        assert 'thread stopped' in str(e)
    else:
        raise AssertionError('Thread failure ignored')
    assert arm.close.call_count == 2
    arm.motor_chain.running = True
    try:
        run_driver(lambda t: False, factory, dev, pulse)
    except RuntimeError as e:
        assert 'Stale' in str(e)
    else:
        raise AssertionError('Stale feedback accepted')
    assert arm.close.call_count == 3
    print(dev, 'simulation, dispatch, close and stale feedback PASS')


def fake_worker(stop, pulse):
    while not stop(.02):
        pulse()


# Unprivileged shell, stub ip; exercise the same EOF cleanup as a long session.
import tempfile
with tempfile.TemporaryDirectory() as folder:
    log = Path(folder)/'calls'
    for dev in ('can0','can1','both'):
        rd, wr = os.pipe()
        os.close(wr)
        stub = 'ip() { echo "$@" >> "$LOG"; }\n'
        with_link(['env', 'LOG='+str(log), 'PATH=/nonexistent', '/bin/sh', '-c',
                   stub+LINK_SCRIPT, 'test-link', dev], fake_worker, rd)
        os.close(rd)
        devices = ['can0','can1'] if dev == 'both' else [dev]
        assert log.read_text().splitlines() == ([f'link set {d} up type can bitrate 1000000' for d in devices]
                                                + [f'link set {d} down' for d in devices])
        log.unlink()
    stub = 'ip() { echo "$@" >> "$LOG"; if [ "$3 $4" = "can1 up" ]; then return 1; fi; }\n'
    failure = subprocess.run(['env','LOG='+str(log),'PATH=/nonexistent','/bin/sh','-c',
                              stub+LINK_SCRIPT,'test-link','both'],input=b'',capture_output=True)
    assert failure.returncode and not failure.stdout
    assert log.read_text().splitlines()[-1] == 'link set can0 down'
print('PASS simulated link cleanup on both channels')

rd, wr = os.pipe()
writer = os.fork()
if not writer:
    os.close(rd)
    for _ in range(12):
        os.write(wr, b'.')
        time.sleep(.05)
    os._exit(0)
os.close(wr)
start = time.monotonic()
try:
    supervise({'can0':lambda stop,pulse: None,'can1':fake_worker},rd)
except RuntimeError as e:
    assert 'Driver failed' in str(e) and time.monotonic()-start >= .5
else:
    raise AssertionError('Partial failure hidden')
finally:
    os.close(rd)
    os.waitpid(writer,0)
print('PASS failed worker isolated until explicit EOF')

for case in ('eof','timeout','hang'):
    rd, wr = os.pipe()
    if case != 'timeout':
        os.close(wr)
    try:
        supervise((lambda stop, pulse: time.sleep(4)) if case == 'hang' else fake_worker, rd)
        assert case == 'eof'
    except RuntimeError as e:
        assert (case == 'timeout' and 'Heartbeat' in str(e)) or (case == 'hang' and 'Forced' in str(e))
    finally:
        os.close(rd)
        if case == 'timeout':
            os.close(wr)
    print(case, 'PASS')
check_links()
print('PASS both CAN interfaces remain DOWN')
