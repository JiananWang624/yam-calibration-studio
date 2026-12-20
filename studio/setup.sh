#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

python=${YAM_PYTHON:-python3.13}
if ! "$python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))'; then
    echo "Put Python 3.13 on PATH or set YAM_PYTHON to its executable." >&2
    exit 1
fi
if ! node -e 'process.exit(process.versions.node.split(".")[0] === "24" ? 0 : 1)' || ! command -v npm >/dev/null; then
    echo "Put Node.js 24 and npm on PATH." >&2
    exit 1
fi
"$python" - <<'PY'
import socket

for port in (8766, 8767):
    with socket.socket() as sock:
        sock.settimeout(.5)
        if sock.connect_ex(('127.0.0.1', port)) == 0:
            raise SystemExit(f'Stop Studio before setup. Port {port} is active.')
PY

if [[ ! -x studio/.venv/bin/python ]]; then
    "$python" -m venv studio/.venv
fi
studio/.venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))' ||
    { echo "studio/.venv must use Python 3.13." >&2; exit 1; }
studio/.venv/bin/python -m pip install -r studio/requirements.txt
npm --prefix studio/frontend ci
npm --prefix studio/frontend run build
echo "Start the simulation with studio/.venv/bin/python -B -m studio.launcher --demo"
