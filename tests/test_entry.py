"""Validate the generated shortcut without starting the robot service."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "win32", "Windows shortcut")
class Entry(unittest.TestCase):
    def test_setup(self):
        script = r"""
        $ErrorActionPreference = 'Stop'
        $path = Join-Path $PWD 'YAM Studio.lnk'
        if (!(Test-Path -LiteralPath $path)) {exit 77}
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
        if ($link.TargetPath -ne (Join-Path $PWD 'studio\.venv\Scripts\pythonw.exe') -or
            $link.WorkingDirectory -ne $PWD.Path -or $link.Arguments -ne '-B -m studio.launcher' -or
            $link.IconLocation.Split(',')[0] -ne (Join-Path $PWD 'studio\yam.ico')) {throw 'Stale shortcut'}
        """
        status = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], cwd=ROOT)
        if status.returncode == 77:
            self.skipTest("Shortcut generated locally by setup")
        status.check_returncode()
