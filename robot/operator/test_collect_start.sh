#!/usr/bin/env bash
# Offline launcher coverage. The only processes launched as sessions are stubs.
set -euo pipefail

operator_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
launcher=$operator_dir/collect-start.sh
reference=$operator_dir/../run.sh
fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT

export KARMA_PREFLIGHT_SOURCE=$reference
export KARMA_WORKSPACE="$fixture/workspace"
export KARMA_PLATFORM_ROOT="$fixture/home/rap_yam"
export PATH="$fixture/bin:$PATH"
export KARMA_BIN="$fixture/bin/karma"
mkdir -p -- "$KARMA_WORKSPACE" "$KARMA_PLATFORM_ROOT/child" "$fixture/bin"

task='Pick up "part A" from shelf 2'
stamp=20261220-220000
cat > "$fixture/bin/date" <<'SH'
#!/bin/bash
printf '%s\n' 20261220-220000
SH
cat > "$KARMA_BIN" <<'SH'
#!/bin/bash
set -eu
if read -r unused; then
    echo 'Unexpected data on stdin' >&2
    exit 1
fi
printf 'stub=%s cwd=%s\n' "${0##*/}" "$PWD"
printf '%s\n' "$$" > "$TEST_SESSION/stub.pid"
printf '%s\0' "$@" > "$TEST_SESSION/argv.tmp"
mv -- "$TEST_SESSION/argv.tmp" "$TEST_SESSION/argv"
while [[ -d $TEST_SESSION && ! -e $TEST_SESSION/release ]]; do sleep 0.02; done
SH
chmod +x -- "$fixture/bin/date" "$KARMA_BIN"

make_proc() {
    export KARMA_PROC_ROOT=$1
    mkdir -p "$KARMA_PROC_ROOT/net/can"
    for kind in all eff err fil inv sff; do
        printf '(can0: no entry)\n(can1: no entry)\n' > "$KARMA_PROC_ROOT/net/can/rcvlist_$kind"
    done
}

# Compare the argv byte for byte, including the single task argument with spaces.
printf '%s\0' collect --rig yam_bimanual --arm both --quest-transport external --no-viz \
    --repo-id rap/yam_bimanual_teleop --root "$KARMA_WORKSPACE/datasets/$stamp" --task "$task" \
    --fps 30 --console-port 8450 \
    --camera-serial top=401323024190 --camera-serial left_wrist=262723078542 --camera-serial right_wrist=133323070514 --camera top=/dev/video4 \
    --camera left_wrist=/dev/v4l/by-id/usb-Intel_R__RealSense_TM__Depth_Camera_405_Intel_R__RealSense_TM__Depth_Camera_405_262723078542-video-index4 \
    --camera right_wrist=/dev/v4l/by-id/usb-Intel_R__RealSense_TM__Depth_Camera_405_Intel_R__RealSense_TM__Depth_Camera_405_133323070514-video-index4 \
    > "$fixture/expected-argv"

make_proc "$fixture/proc-clear"
for mode in legacy in-image; do
    export KARMA_V4_ROOT="$fixture/$mode"
    export TEST_SESSION="$KARMA_V4_ROOT"
    mkdir -p "$KARMA_V4_ROOT"
    mode_args=()
    expected_stub=run.sh
    expected_cwd=$KARMA_V4_ROOT
    if [[ $mode == in-image ]]; then
        mode_args=(--in-image)
        expected_stub=karma
        expected_cwd=$KARMA_WORKSPACE
    else
        cp -- "$KARMA_BIN" "$KARMA_V4_ROOT/run.sh"
    fi
    bash "$launcher" "${mode_args[@]}" "$task"
    for ((attempt=0; attempt<250; attempt++)); do
        [[ ! -f "$TEST_SESSION/argv" ]] || break
        sleep 0.02
    done
    cmp -- "$fixture/expected-argv" "$TEST_SESSION/argv"
    cmp -- "$TEST_SESSION/stub.pid" "$KARMA_V4_ROOT/work/run/collect.pgid"
    grep -Fxq -- "stub=$expected_stub cwd=$expected_cwd" "$KARMA_V4_ROOT/work/run/collect.log"
    echo "PASS: $mode argv, PGID, cwd and log"

    if bash "$launcher" "${mode_args[@]}" "$task" > "$TEST_SESSION/duplicate.log" 2>&1; then
        echo "FAIL: $mode accepted a duplicate launch" >&2
        exit 1
    fi
    grep -Fxq "Collect process group $(cat -- "$TEST_SESSION/stub.pid") is still alive." \
        "$TEST_SESSION/duplicate.log"
    touch "$TEST_SESSION/release"
    echo "PASS: $mode duplicate start refused"
done

# Rewrite only the fixture roots in a temporary copy of the original run.sh.
# Its actual shell preflight and embedded Python then serve as the reference.
assert_refusal() {
    local label=$1 expected=$2 legacy_status=0 image_status=0
    local directory="$fixture/reference-$label"
    mkdir -p "$directory"
    python3 -I - "$reference" "$directory/run.sh" "$KARMA_PROC_ROOT" "$KARMA_PLATFORM_ROOT" <<'PY'
import sys
from pathlib import Path

source, target, proc, platform = sys.argv[1:]
script = Path(source).read_text()
for original, replacement in (
    ('proc = Path("/proc")', f"proc = Path({proc!r})"),
    ('platform = Path.home() / "rap_yam"', f"platform = Path({platform!r})"),
):
    assert script.count(original) == 1
    script = script.replace(original, replacement)
Path(target).write_text(script)
PY
    export KARMA_V4_ROOT="$fixture/refusal-$label"
    export TEST_SESSION="$KARMA_V4_ROOT"
    mkdir -p "$KARMA_V4_ROOT"
    bash "$directory/run.sh" collect > "$directory/legacy.log" 2>&1 || legacy_status=$?
    bash "$launcher" --in-image "$task" > "$directory/in-image.log" 2>&1 || image_status=$?
    test "$legacy_status" -eq 1
    test "$image_status" -eq "$legacy_status"
    grep -Fq -- "$expected" "$directory/legacy.log"
    cmp -- "$directory/legacy.log" "$directory/in-image.log"
    test ! -e "$KARMA_V4_ROOT/work/run/collect.pgid"
    test ! -e "$TEST_SESSION/argv"
    echo "PASS: $label matches run.sh"
}

make_proc "$fixture/proc-busy"
printf 'can0 00000000 00000000 raw-can-owner\n' >> "$KARMA_PROC_ROOT/net/can/rcvlist_fil"
assert_refusal busy-can 'Refusing to start: CAN busy on can0'

make_proc "$fixture/proc-platform-cwd"
mkdir "$KARMA_PROC_ROOT/999999999"
ln -s -- "$KARMA_PLATFORM_ROOT/child" "$KARMA_PROC_ROOT/999999999/cwd"
printf 'python3\0worker.py\0' > "$KARMA_PROC_ROOT/999999999/cmdline"
assert_refusal platform-cwd 'Refusing to start: rap_yam is running'

make_proc "$fixture/proc-platform-cmdline"
mkdir "$KARMA_PROC_ROOT/999999999"
printf 'python3\0-m\0yam_real\0' > "$KARMA_PROC_ROOT/999999999/cmdline"
assert_refusal platform-cmdline 'Refusing to start: rap_yam is running'

make_proc "$fixture/proc-no-source"
code=0
KARMA_PREFLIGHT_SOURCE="$fixture/missing-run.sh" \
    bash "$launcher" --in-image "$task" > "$fixture/no-source.log" 2>&1 || code=$?
test "$code" -eq 1
grep -Fq 'Refusing to start: cannot load preflight' "$fixture/no-source.log"
test ! -e "$KARMA_V4_ROOT/work/run/collect.pgid"
echo 'PASS: missing preflight source prevents launch'

for extra in zero --skip-pre; do
    code=0
    bash "$launcher" --in-image "$task" "$extra" > "$fixture/extra.log" 2>&1 || code=$?
    test "$code" -eq 2
done
echo 'PASS: extra positional arguments and preflight flag prefixes are refused'
