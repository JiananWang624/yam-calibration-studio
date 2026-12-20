"""Read only DM xout. No motor enable, torque, parameter write or flash operations."""
from contextlib import contextmanager
import datetime
import hashlib
import json
import math
from pathlib import Path
import socket
import struct
import sys
import time
from types import SimpleNamespace

from i2rt.motor_config_tool import dm_motor_registers as dm

EXPECTED = '424c8c620c77ce1edb25eef84aa9a0e9698e9594d8f0b3a1d0d098e77da66306'


def snapshot(open_bus, channels=('can0', 'can1')):
    result = dict(host=socket.gethostname(), stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
                  register='xout', address=81, clock='host monotonic_ns', raw_only=True,
                  arms={}, errors=[])
    for channel in channels:
        rows = result['arms'][channel] = []
        try:
            with open_bus(channel) as bus:
                for motor in range(1, 8):
                    t0 = time.monotonic_ns()
                    value = float(dm.read_register(bus, motor, 'xout'))
                    t1 = time.monotonic_ns()
                    if not math.isfinite(value):
                        raise ValueError(f'motor {motor}: nonfinite xout')
                    rows.append(dict(motor=motor, xout=value, start_ns=t0, end_ns=t1))
        except Exception as exc:
            result['errors'].append(f'{channel}: {exc}')
    return result


class SimBus:
    def __init__(self):
        self.bus = self
        self.reply = None
        self.ids = []

    def send(self, frame):
        motor = frame.data[0]
        if frame.is_extended_id or frame.arbitration_id != 0x7ff or list(frame.data) != [motor,0,51,81,0,0,0,0]:
            raise ValueError('Unexpected CAN command')
        self.ids.append(motor)
        self.reply = SimpleNamespace(data=frame.data[:4]+struct.pack('<f', motor/8))

    def try_receive_message(self, motor):
        reply, self.reply = self.reply, None
        return reply


def test():
    buses = []

    @contextmanager
    def fake(channel):
        bus = SimBus()
        buses.append(bus)
        yield bus

    report = snapshot(fake)
    assert not report['errors'] and len(buses) == 2
    assert all(bus.ids == list(range(1,8)) for bus in buses)
    assert all(v['xout'] == v['motor']/8 for rows in report['arms'].values() for v in rows)
    failed = snapshot(lambda c: (_ for _ in ()).throw(RuntimeError('mock offline')))
    assert len(failed['errors']) == 2
    buses.clear()
    left = snapshot(fake, ('can0',))
    assert list(left['arms']) == ['can0'] and len(buses) == 1 and buses[0].ids == list(range(1,8))
    buses.clear()
    right = snapshot(fake, ('can1',))
    assert list(right['arms']) == ['can1'] and len(buses) == 1 and buses[0].ids == list(range(1,8))
    print('PASS simulated dual, left, right and outage; no SocketCAN opened')


if __name__ == '__main__':
    module = Path(dm.__file__)
    if (hashlib.sha256(module.read_bytes()).hexdigest() != EXPECTED or
            hashlib.sha256(module.with_name('utils.py').read_bytes()).hexdigest() !=
            '0cb01fdb3d1324316c2e74e9abab9364ddc851f85701e6936e11ea2de606028c'):
        raise SystemExit('Register library changed. Review protocol and retest.')
    if sys.argv[1:] == ['--test']:
        test()
    elif sys.argv[1:] in (['--read-xout'], ['--left-xout'], ['--right-xout']):
        channels = {'--left-xout': ('can0',), '--right-xout': ('can1',), '--read-xout': ('can0','can1')}
        report = snapshot(dm._open_bus, channels[sys.argv[1]])
        print('YAM_REPORT ' + json.dumps(report, allow_nan=False), flush=True)
        sys.exit(int(bool(report['errors'])))
    else:
        raise SystemExit('Choose --test or --read-xout')

