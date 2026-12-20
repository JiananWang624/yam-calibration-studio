"""Read installed DM configuration without enabling or reconfiguring any motor."""
import datetime
import hashlib
import json
from pathlib import Path
import socket
import sys

FIELDS = 'Gr PMAX VMAX TMAX CTRL_MODE ESC_ID MST_ID TIMEOUT KT_Value GREF OC_Value hw_ver sw_ver sub_ver dir xout p_m NPP Rs Ls Flux Damp Inertia I_BW IQ_c1 VL_c1 UV_Value OT_Value OV_Value'.split()


def check(report):
    """Check host/drive agreement, not motion quality or mechanical condition."""
    errors = list(report['errors'])
    for bus in ('can0', 'can1'):
        rows = report['arms'].get(bus, [])
        if [row['motor'] for row in rows] != list(range(1, 8)):
            errors.append(f'{bus}: incomplete or unordered motor list')
            continue
        for row in rows:
            j = row['motor']
            gear, speed, torque = (40, 10, 28) if j <= 3 else (10, 30, 10)
            expected = dict(Gr=gear, PMAX=12.5, VMAX=speed, TMAX=torque,
                            CTRL_MODE=1, ESC_ID=j, MST_ID=j+16)
            for field, value in expected.items():
                if row.get(field) != value:
                    errors.append(f'{bus} motor {j} {field}: {row.get(field)} != {value}')
    return errors


def audit():
    from i2rt.motor_config_tool import dm_motor_registers as dm
    digest = hashlib.sha256(Path(dm.__file__).read_bytes()).hexdigest()
    if digest != '424c8c620c77ce1edb25eef84aa9a0e9698e9594d8f0b3a1d0d098e77da66306':
        raise RuntimeError('Verify the installed register reader version first')
    report = dict(host=socket.gethostname(), utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  reader=digest, arms={}, errors=[])
    for channel in ('can0', 'can1'):
        rows = report['arms'][channel] = []
        with dm._open_bus(channel) as bus:
            for motor in range(1, 8):
                row = {'motor': motor}
                rows.append(row)
                for field in FIELDS:
                    try:
                        row[field] = dm.read_register(bus, motor, field)
                    except Exception as exc:
                        report['errors'].append([channel, motor, field, str(exc)])
                        continue
    return report


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--check':
        errors = check(json.loads(Path(sys.argv[2]).read_text(encoding='utf8')))
        print(json.dumps(dict(mismatches=errors)))
        sys.exit(int(bool(errors)))
    if sys.argv[1:] != ['--read-config']:
        raise SystemExit('Use --check REPORT or --read-config on idle, isolated CAN buses')
    report = audit()
    print('YAM_REPORT ' + json.dumps(report, allow_nan=False))
    sys.exit(int(bool(check(report))))

