set -eu
test "$(id -un)" = taco
test "$(id -gn)" = taco
rule=/etc/udev/rules.d/99-yam-realsense.rules
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
nodes=()
for dir in /sys/bus/usb/devices/2-3.{1,3,4}; do
    serial=$(cat "$dir/serial")
    echo "$dir $(cat "$dir/product") serial=$serial"
    [[ "$serial" =~ ^[0-9]+$ ]] && [[ $(cat "$dir/idVendor") == 8086 ]] && grep -Eq 'RealSense.*(405|435)' "$dir/product" || exit 2
    echo "SUBSYSTEM==\"usb\", ENV{DEVTYPE}==\"usb_device\", ATTR{idVendor}==\"8086\", ATTR{serial}==\"$serial\", GROUP:=\"taco\", MODE:=\"0660\"" >> "$tmp"
    echo "SUBSYSTEM==\"video4linux\", ATTRS{idVendor}==\"8086\", ATTRS{serial}==\"$serial\", GROUP:=\"taco\", MODE:=\"0660\"" >> "$tmp"
    printf -v usb '/dev/bus/usb/%03d/%03d' "$(cat "$dir/busnum")" "$(cat "$dir/devnum")"
    nodes+=("$usb")
    for video in "$dir"/*/video4linux/video*; do
        if test -e "$video"; then nodes+=("/dev/${video##*/}"); fi
    done
done
if test -e "$rule"; then cmp "$rule" "$tmp"; fi
sudo -v
sudo -n install -o root -g root -m 0644 "$tmp" "$rule"
sudo -n udevadm control --reload-rules
sudo -n setfacl -m u:taco:rw "${nodes[@]}"
cat "$rule"
