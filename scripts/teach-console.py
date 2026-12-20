"""Studio SSH transport and offline protocol exercise. Password arrives once over a private pipe."""
import base64
import zlib
import subprocess
import queue
import re
import threading
import sys
import time
from pathlib import Path


def wire_action(line, allow_motion):
    """Frame motion separately so its hex digits cannot change arm selection."""
    if not line.endswith(b'\n'):
        return None
    action = line.rstrip(b'\r\n')
    if re.fullmatch(rb'[123][HFP]', action):
        return action
    if allow_motion and re.fullmatch(rb'[12]M[0-9a-f]{58}', action):
        return b'!' + action + b'\n'
    return None


def encode_source(source):
    return base64.b64encode(zlib.compress(source)).decode('ascii')


def main():
    channel = sys.argv[1]
    if channel not in ("can0", "can1", "both"):
        raise SystemExit("Unknown arm")
    source = (Path(__file__).resolve().parent/'remote/yam_teach.py').read_bytes()
    code = encode_source(source)
    command = ("cd ~/newt-starter-yam-bimanual && exec .venv-control/bin/python -Bu -c "
               f'"import base64,zlib;exec(zlib.decompress(base64.b64decode(\'{code}\')))"')
    command += " " + channel
    if sys.argv[2] not in ('--dry', '--studio', '--studio-test'):
        raise SystemExit('Explicit mode required')
    dry = sys.argv[2] == '--dry'
    studio = sys.argv[2] in ('--studio','--studio-test')
    if studio:
        command = command.replace('exec .venv-control', 'YAM_STUDIO=1 exec .venv-control')
    command += ' --dry' if dry or sys.argv[2]=='--studio-test' else ' --live'
    password = sys.stdin.buffer.raw.readline().decode('utf-8-sig').rstrip('\r\n')
    if not password:
        raise SystemExit('Missing stored credential')
    commands = queue.SimpleQueue()
    gone = threading.Event()
    def listen():
        try:
            while line := sys.stdin.buffer.raw.readline():
                action = wire_action(line, sys.argv[2]=='--studio' and channel=='both')
                if not action:
                    print('Invalid Studio command ignored', flush=True)
                    continue
                commands.put(action)
        finally:
            gone.set()
    if studio:
        threading.Thread(target=listen, daemon=True).start()
    ssh_command = "ssh.exe" if sys.platform == "win32" else "ssh"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if studio else 0
    with subprocess.Popen([ssh_command, *sys.argv[3:], command], stdin=subprocess.PIPE,
                          creationflags=flags) as ssh:
        try:
            ssh.stdin.write(password.encode() + b'\n')
            ssh.stdin.flush()
            del password
            dual = channel == 'both'
            demo = iter([''] * 18 + (['1'] if dual else []) + ['h'] + [''] * 6 +
                        (['3'] if dual else []) + ['f'] + [''] * 14 + ['q'])
            quit_requested = False
            while ssh.poll() is None:
                if studio:
                    try:
                        outgoing=commands.get(timeout=.08)
                    except queue.Empty:
                        outgoing=b'.'
                    if gone.is_set():
                        quit_requested = True
                        break
                    ssh.stdin.write(outgoing)
                    ssh.stdin.flush()
                    continue
                key = next(demo, '')
                if key == 'q':
                    quit_requested = True
                    break
                ssh.stdin.write(key.encode() if dual and key in ('1','2','3') else
                                {'p': b'P', 'h': b'H', 'f': b'F'}.get(key, b'.'))
                ssh.stdin.flush()
                time.sleep(.1)
        except KeyboardInterrupt:
            pass
        except OSError as exc:
            if not isinstance(exc,BrokenPipeError) and exc.errno != 22:
                raise
            print("SSH input pipe closed; see preceding driver output",file=sys.stderr)
        finally:
            try:
                ssh.stdin.close()
            except OSError as exc:
                if not isinstance(exc,BrokenPipeError) and exc.errno != 22:
                    raise
            try:
                result = ssh.wait(timeout=8)
            except subprocess.TimeoutExpired:
                ssh.kill()
                print('SSH timeout. Stop unconfirmed. Check CAN locally.', file=sys.stderr)
                result = 2
        return result if quit_requested else (result or 2)


if __name__ == '__main__':
    sys.exit(main())


