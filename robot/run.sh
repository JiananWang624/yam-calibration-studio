#!/usr/bin/env bash
set -euo pipefail
umask 077

if (( $# == 0 )); then
    printf 'Usage: %s <karma arguments ...>\n' "$0" >&2
    exit 2
fi
if [[ $1 == zero ]]; then
    echo 'Refusing zero: it writes servo firmware calibration.' >&2
    exit 2
fi
for arg; do
    flag=${arg%%=*}
    # Argparse accepts unique prefixes of long options.
    if [[ $flag == --s* && --skip-preflight == "$flag"* ]]; then
        printf 'Refusing %s: the doctor checks are required.\n' "$arg" >&2
        exit 2
    fi
done

here=$(dirname -- "$(readlink -f -- "$0")")
# Hold the launcher lock through the command, including its shutdown.
exec 9<"$here"
if ! flock -n 9; then
    echo 'Refusing to start: another karma launcher holds the directory lock.' >&2
    exit 1
fi

python3 -I - <<'PY'
import os
import re
import sys
from pathlib import Path

proc = Path("/proc")
platform = Path.home() / "rap_yam"
platform_paths = {str(platform), str(platform.resolve())}
interfaces = ("can0", "can1")
owner_hints = ("yam_real", "i2rt", "karma", "pi_control_node", "candump", "cansend")
yam_component = re.compile(r"(?:^|[/=])yam_real(?:/|$)")
unsafe = False

def refuse(reason):
    global unsafe
    unsafe = True
    print(f"Refusing to start: {reason}", file=sys.stderr)

def can_receive_lists():
    directory = proc / "net/can"
    required = {f"rcvlist_{name}" for name in ("all", "eff", "err", "fil", "inv", "sff")}
    busy = set()
    matches = []
    try:
        names = {path.name for path in directory.iterdir() if path.name.startswith("rcvlist_")}
    except OSError as error:
        refuse(f"cannot list CAN receive lists in {directory} ({error.strerror})")
        return True

    missing = required - names
    if missing:
        refuse(f"missing CAN receive lists in {directory}: {', '.join(sorted(missing))}")
    unreadable = False
    for name in sorted(names):
        try:
            rows = (directory / name).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError) as error:
            refuse(f"cannot read CAN receive list {directory / name} ({error})")
            unreadable = True
            continue
        for raw in rows:
            row = raw.strip()
            if not row:
                continue
            if row.startswith("("):
                device, _, detail = row[1:].removesuffix(")").partition(":")
                if detail.strip() == "no entry":
                    continue
            else:
                device = row.split(maxsplit=1)[0]
            if device == "any":
                busy.update(interfaces)
            elif device in interfaces:
                busy.add(device)
            else:
                continue
            matches.append((name, raw))

    if busy:
        refuse(f"CAN busy on {', '.join(sorted(busy))}")
        for name, raw in matches:
            print(f"{name}:{raw}", file=sys.stderr)
    return bool(busy or missing or unreadable)


def cwd_of(process):
    try:
        return os.readlink(process / "cwd")
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return ""


def printable(value):
    return "".join(char if char.isprintable() else "?" for char in value)


can_refused = can_receive_lists()
candidates = []
launcher_pids = {os.getpid(), os.getppid()}
for process in proc.iterdir():
    if not process.name.isdigit() or int(process.name) in launcher_pids:
        continue
    try:
        args = (process / "cmdline").read_bytes().decode(errors="replace").split("\0")
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        args = []
    cwd = cwd_of(process)
    cwd_path = cwd.removesuffix(" (deleted)")
    in_platform = any(cwd_path == root or cwd_path.startswith(root + "/")
                      for root in platform_paths)
    # A bare yam_real component covers Python's -m yam_real form too.
    yam_path = any(yam_component.search(arg) for arg in args)
    command = printable(" ".join(arg for arg in args if arg)) or "[command line unavailable]"
    description = f"PID {process.name}, cwd {printable(cwd) or '[unavailable]'}: {command}"
    if in_platform or yam_path:
        refuse(f"rap_yam is running ({description})")
    if can_refused and (in_platform or any(hint in command for hint in owner_hints)):
        candidates.append(description)

if can_refused:
    print("Candidate CAN owners (hints only):", file=sys.stderr)
    for candidate in candidates:
        print(f"  {candidate}", file=sys.stderr)
    if not candidates:
        print("  none visible", file=sys.stderr)

sys.exit(int(unsafe))
PY

runtime=$here/apptainer-runtime/bin/apptainer
image=$here/karma-yam.sif
if [[ ! -x "$runtime" || ! -r "$image" ]]; then
    echo "Expected apptainer-runtime and karma-yam.sif next to $0." >&2
    exit 1
fi
if [[ $(findmnt -n -o OPTIONS -T "$runtime") =~ (^|,)noexec(,|$) ]]; then
    echo 'The bundled Apptainer runtime needs an executable filesystem.' >&2
    exit 1
fi
# lerobot keeps teleoperator calibration under HF_HOME; the container home is read-only.
mkdir -p "$here/work/logs" "$here/work/.cache/huggingface"

# Leave the host network namespace and /dev available to Karma.
env -i HOME="$HOME" PATH=/usr/bin:/bin TERM="${TERM:-dumb}" \
    "$runtime" exec --cleanenv --no-home --no-mount cwd \
    --env HF_HOME=/workspace/.cache/huggingface,XDG_CACHE_HOME=/workspace/.cache,YAM_XML=/opt/rap-i2rt/i2rt/robot_models/arm/yam/yam.xml,CAM_TOP=/dev/video4,CAM_LEFT=/dev/v4l/by-id/usb-Intel_R__RealSense_TM__Depth_Camera_405_Intel_R__RealSense_TM__Depth_Camera_405_262723078542-video-index4,CAM_RIGHT=/dev/v4l/by-id/usb-Intel_R__RealSense_TM__Depth_Camera_405_Intel_R__RealSense_TM__Depth_Camera_405_133323070514-video-index4 \
    --bind "$here/overrides/i2rt:/opt/rap-i2rt/i2rt:ro" \
    --bind "$here/overrides/web-client/client.js:/opt/karma/.venv/lib/python3.13/site-packages/vr_teleop_kit/relay/web/client.js:ro" \
    --bind "$here/overrides/console/console_control.py:/opt/karma/.venv/lib/python3.13/site-packages/openpi_control/console_control.py:ro" \
    --bind "$here/overrides/console/record.py:/opt/karma/.venv/lib/python3.13/site-packages/openpi_control/record.py:ro" \
    --bind "$here/overrides/console/teleop_vr.py:/opt/karma/.venv/lib/python3.13/site-packages/openpi_control/teleop_vr.py:ro" \
    --bind "$here/overrides/console/cli.py:/opt/karma/.venv/lib/python3.13/site-packages/openpi_control/cli.py:ro" \
    --bind "$here/overrides/console/bi_quest_teleop.py:/opt/karma/.venv/lib/python3.13/site-packages/vr_teleop_kit/lerobot/bi_quest_teleop.py:ro" \
    --bind "$here/work:/workspace" --pwd /workspace "$image" karma "$@"
