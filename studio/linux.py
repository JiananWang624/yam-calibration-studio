"""Linux client access to the existing YAM station."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile

STATE_HOME = Path(os.environ.get('XDG_STATE_HOME') or Path.home()/'.local/state')/'yam-studio'
ROBOT_IP = '192.168.50.1'
HOST_KEY = b'SHA256:ht34xx2VFelNhizLJxZ1Zi1Ixeqqlm/FLD9FsKyrzlo'
REMOTE_PYTHON = 'cd ~/newt-starter-yam-bimanual && .venv-control/bin/python -B -'


def ssh_options(home):
    scan = subprocess.run(['ssh-keyscan', '-T', '4', '-t', 'ed25519', ROBOT_IP],
                          capture_output=True, timeout=8)
    lines = [line for line in scan.stdout.splitlines() if line and not line.startswith(b'#')]
    if scan.returncode or len(lines) != 1:
        raise RuntimeError('无法读取机器人 SSH 主机密钥，请检查 YAM 专线连接。')
    with NamedTemporaryFile(dir=home, delete=False) as pending:
        pending.write(lines[0]+b'\n')
    keyfile = Path(pending.name)
    hosts = home/'studio.known_hosts'
    try:
        fingerprint = subprocess.run(['ssh-keygen', '-E', 'sha256', '-lf', str(keyfile)],
                                     capture_output=True, timeout=5)
        if fingerprint.returncode or fingerprint.stdout.split()[1:2] != [HOST_KEY]:
            raise RuntimeError('机器人 SSH 主机指纹不符。')
        keyfile.replace(hosts)
    finally:
        keyfile.unlink(missing_ok=True)
    return ['-F', '/dev/null', '-b', '192.168.50.2', '-T',
            '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=6',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'IdentitiesOnly=yes',
            '-o', 'HostKeyAlgorithms=ssh-ed25519', '-o', 'GlobalKnownHostsFile=/dev/null',
            '-o', f'UserKnownHostsFile="{hosts}"', '-o', 'ServerAliveInterval=2',
            '-o', 'ServerAliveCountMax=2', '-i', str(Path.home()/'.ssh/yam_taco'),
            f'taco@{ROBOT_IP}']


def validate_teach_report(report, baseline):
    for field in ('host', 'commit', 'i2rt'):
        if report[field] != baseline[field]:
            raise ValueError(f'Review changed {field} before teaching')
    if report['home_exists'] is not baseline['home_exists']:
        raise ValueError('Review changed home_exists before teaching')
    for device in ('can0', 'can1'):
        if report['adapters'][device] != baseline['adapters'][device]:
            raise ValueError(f'Unexpected USB adapter on {device}')
        states = [line.split() for line in report['can'] if line.split()[:1] == [device]]
        if len(states) != 1 or states[0][:2] != [device, 'DOWN']:
            raise ValueError(f'Expected {device} DOWN')
    for name, expected in baseline['files'].items():
        if report['files'][name]['sha256'] != expected['sha256']:
            raise ValueError(f'Review changed file {name}')
    gravity = report['gravity_check']
    errors = gravity['max_errors_Nm']
    if (gravity['mujoco'] != baseline['gravity_check']['mujoco'] or len(errors) != 3 or
            any(type(error) not in (int, float) or not 0 <= error <= 1e-6 for error in errors)):
        raise ValueError('Missing, changed or invalid MuJoCo gravity check')


def station_dir():
    return Path.home()/'newt-starter-yam-bimanual'


def station_python():
    return [str(station_dir()/'.venv-control/bin/python'), '-B', '-']


def station_identity(host):
    import pwd
    import socket
    return socket.gethostname() == host and pwd.getpwuid(os.geteuid()).pw_name == 'taco'


def teach_check(ssh, *, local=False):
    from calibration.yam_preview import ROOT

    source = ROOT/'scripts/remote/yam_teach_check.py'
    cmd = station_python() if local else ['ssh', *ssh, REMOTE_PYTHON]
    result = subprocess.run(cmd, cwd=station_dir() if local else None, input=source.read_bytes(),
                            capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError('远端静态检查失败：'+result.stderr.decode('utf8', 'replace')[-450:])
    try:
        report = json.loads(result.stdout)
        baseline = json.loads((ROOT/'config/teach_baseline.json').read_text(encoding='utf8'))
        validate_teach_report(report, baseline)
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError(f'示教基线检查失败：{error}') from error
    return report
