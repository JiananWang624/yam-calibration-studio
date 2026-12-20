#!/usr/bin/env bash
set -euo pipefail
set +m
umask 077

# Collect resolves the rig cameras before starting the relay or reading CAM_*.
cam_top=/dev/video4
cam_left=/dev/v4l/by-id/usb-Intel_R__RealSense_TM__Depth_Camera_405_Intel_R__RealSense_TM__Depth_Camera_405_262723078542-video-index4
cam_right=/dev/v4l/by-id/usb-Intel_R__RealSense_TM__Depth_Camera_405_Intel_R__RealSense_TM__Depth_Camera_405_133323070514-video-index4

in_image=false
if [[ ${1:-} == --in-image ]]; then
    in_image=true
    shift
fi
# The only caller argument is the task value. Karma flags are fixed below.
if [[ $# != 1 ]]; then
    echo 'Usage from ~/karma-v4: bash operator/collect-start.sh [--in-image] "<default task description>"' >&2
    exit 2
fi
cd -- "${KARMA_V4_ROOT:-$PWD}"
if ! $in_image && [[ ! -r run.sh ]]; then
    echo 'Expected run.sh in the karma-v4 directory.' >&2
    exit 2
fi

work_dir=${KARMA_WORK_DIR:-work}
workspace=${KARMA_WORKSPACE:-/workspace}
if [[ $workspace != /* ]]; then
    workspace=$PWD/$workspace
fi
run_dir=$work_dir/run

mkdir -p -- "$run_dir"
exec 9<"$run_dir"
if ! flock -n 9; then
    echo 'Another collect launcher is starting.' >&2
    exit 1
fi
pgid_file=$(realpath -- "$run_dir")/collect.pgid
if [[ -e $pgid_file ]]; then
    pgid=$(cat -- "$pgid_file")
    if [[ ! $pgid =~ ^([2-9]|[1-9][0-9]+)$ ]]; then
        echo "Invalid process group in $pgid_file" >&2
        exit 1
    fi
    if kill -0 -- "-$pgid" 2>/dev/null; then
        echo "Collect process group $pgid is still alive." >&2
        exit 1
    fi
fi

dataset="datasets/$(date +%Y%m%d-%H%M%S)"
dataset_dir=$work_dir
session_dir=$PWD
launch=(bash run.sh)
if $in_image; then
    dataset_dir=$workspace
    session_dir=$workspace
    launch=("${KARMA_BIN:-karma}")
fi
if [[ -e $dataset_dir/$dataset || -L $dataset_dir/$dataset ]]; then
    echo "Dataset path already exists: $dataset_dir/$dataset" >&2
    exit 1
fi

if $in_image; then
    # Use the same directory lock as run.sh and inherit it into the session.
    exec 8<.
    if ! flock -n 8; then
        echo 'Refusing to start: another karma launcher holds the directory lock.' >&2
        exit 1
    fi
    # Read the deployed run.sh as the canonical preflight source. Only the
    # procfs and platform roots are substituted, so both branches use its checks.
    python3 -I - "${KARMA_PREFLIGHT_SOURCE:-$PWD/run.sh}" \
        "${KARMA_PROC_ROOT:-/proc}" "${KARMA_PLATFORM_ROOT:-$HOME/rap_yam}" <<'PY'
import sys
from pathlib import Path

source, proc_root, platform_root = map(Path, sys.argv[1:])
try:
    script = source.read_text(encoding="utf-8")
    marker = "\npython3 -I - <<'PY'\n"
    if script.count(marker) != 1:
        raise ValueError("expected one Python preflight block")
    body, end, _ = script.split(marker, 1)[1].partition("\nPY\n")
    lines = body.splitlines()
    if not end:
        raise ValueError("unterminated Python preflight block")
    for original, replacement in (
        ('proc = Path("/proc")', 'proc = proc_root'),
        ('platform = Path.home() / "rap_yam"', 'platform = platform_root'),
    ):
        if lines.count(original) != 1:
            raise ValueError(f"expected preflight path declaration {original!r}")
        lines[lines.index(original)] = replacement
    preflight = compile("\n".join(lines), f"{source}:preflight", "exec")
except (OSError, ValueError, SyntaxError) as error:
    sys.exit(f"Refusing to start: cannot load preflight from {source}: {error}")

exec(preflight, {"__name__": "__main__", "proc_root": proc_root, "platform_root": platform_root})
PY
fi

# Publish the PGID from inside the new session before releasing the startup lock.
setsid bash -c '
    set -e
    pgid_file=$1
    cd -- "$2"
    shift 2
    printf "%s\n" "$$" > "$pgid_file.$$"
    mv -T -- "$pgid_file.$$" "$pgid_file"
    exec 9<&-
    exec "$@"
' collect "$pgid_file" "$session_dir" "${launch[@]}" collect --rig yam_bimanual --arm both \
    --quest-transport external --no-viz --repo-id rap/yam_bimanual_teleop \
    --root "$workspace/$dataset" --task "$1" --fps 30 --console-port 8450 \
    --camera-serial top=401323024190 --camera-serial left_wrist=262723078542 --camera-serial right_wrist=133323070514 \
    --camera "top=$cam_top" --camera "left_wrist=$cam_left" --camera "right_wrist=$cam_right" \
    </dev/null >"$run_dir/collect.log" 2>&1 &
child=$!
while [[ $(cat -- "$pgid_file" 2>/dev/null || :) != "$child" ]]; do
    if ! kill -0 -- "$child" 2>/dev/null; then
        echo "Collect failed to start. See $run_dir/collect.log." >&2
        exit 1
    fi
    sleep 0.05
done
printf 'Collect process group %s, dataset %s/%s\n' "$child" "$dataset_dir" "$dataset"
