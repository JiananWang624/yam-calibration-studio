import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from studio import linux


class LinuxClient(unittest.TestCase):
    def test_pinned_key_required_before_replacing_known_hosts(self):
        key = b'192.168.50.1 ssh-ed25519 station-key\n'
        scan = subprocess.CompletedProcess([], 0, stdout=key)
        fingerprint = subprocess.CompletedProcess([], 0, stdout=b'256 SHA256:other (ED25519)\n')
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            hosts = home/'studio.known_hosts'
            hosts.write_bytes(b'previous key')
            with patch.object(linux.subprocess, 'run', side_effect=[scan, fingerprint]) as commands:
                with self.assertRaisesRegex(RuntimeError, '指纹不符'):
                    linux.ssh_options(home)
                self.assertEqual(hosts.read_bytes(), b'previous key')
                self.assertEqual({p.name for p in home.iterdir()}, {hosts.name})
                self.assertEqual([call.args[0][0] for call in commands.call_args_list],
                                 ['ssh-keyscan', 'ssh-keygen'])

            fingerprint.stdout = b'256 '+linux.HOST_KEY+b' (ED25519)\n'
            with patch.object(linux.subprocess, 'run', side_effect=[scan, fingerprint]):
                arguments = linux.ssh_options(home)
            self.assertEqual(hosts.read_bytes(), key)
            self.assertIn('StrictHostKeyChecking=yes', arguments)
            self.assertIn('BatchMode=yes', arguments)
            self.assertIn(f'UserKnownHostsFile="{hosts}"', arguments)

    def test_station_preflight_rejects_mismatches(self):
        root = Path(__file__).resolve().parents[1]
        baseline = json.loads((root/'config/teach_baseline.json').read_text(encoding='utf8'))
        linux.validate_teach_report(baseline, baseline)
        for path, bad in (
            (('commit',), 'different'),
            (('adapters', 'can0'), baseline['adapters']['can1']),
            (('can', 1), 'can1 UP <UP,LOWER_UP>'),
            (('files', 'get_robot.py', 'sha256'), 'different'),
            (('gravity_check', 'max_errors_Nm', 0), float('nan')),
            (('gravity_check', 'max_errors_Nm', 0), 1.1e-6),
        ):
            with self.subTest(path=path, bad=bad):
                report = copy.deepcopy(baseline)
                modified = report
                for field in path[:-1]:
                    modified = modified[field]
                modified[path[-1]] = bad
                with self.assertRaises(ValueError):
                    linux.validate_teach_report(report, baseline)

    def test_local_station_avoids_ssh_and_checks_identity(self):
        from studio.devices import Devices
        station = Devices(lambda _: None)
        station.local_station = True
        with patch.object(linux, 'ssh_options', side_effect=AssertionError('unexpected SSH')), \
                patch.object(linux, 'station_identity', side_effect=[False, True, True, False]):
            with self.assertRaisesRegex(RuntimeError, 'configured robot'):
                station.connect()
            self.assertFalse(station.connected)
            station.connect()
            station.ping()
            self.assertTrue(station.connected)
            self.assertEqual(station.ssh, [])
            station.ping()
            self.assertFalse(station.connected)
