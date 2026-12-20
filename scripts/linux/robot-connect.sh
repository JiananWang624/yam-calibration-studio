#!/bin/bash
set -e

IFACE="enp0s31f6"
PROFILE="YAM-Direct"
ROBOT_IP="192.168.50.1"
UNIT="yam-direct-dhcp"

sudo -v

if ! nmcli con show "$PROFILE" >/dev/null 2>&1; then
    sudo nmcli con add type ethernet \
        ifname "$IFACE" \
        con-name "$PROFILE" \
        ipv4.method manual \
        ipv4.addresses 192.168.50.2/24 \
        ipv4.never-default yes \
        ipv6.method disabled \
        connection.autoconnect no
fi

cleanup() {
    sudo systemctl stop "$UNIT" 2>/dev/null || true
    sudo nmcli con down "$PROFILE" 2>/dev/null || true
}
trap cleanup EXIT

sudo nmcli con up "$PROFILE"

sudo systemd-run --unit="$UNIT" --collect \
    "$(command -v dnsmasq)" \
    --keep-in-foreground \
    --conf-file=/dev/null \
    --interface="$IFACE" \
    --bind-interfaces \
    --port=0 \
    --dhcp-authoritative \
    --dhcp-option=3 \
    --dhcp-option=6 \
    --dhcp-range=192.168.50.1,192.168.50.1,255.255.255.0,10m

echo "Waiting for YAM robot..."

for i in {1..30}; do
    if ping -I "$IFACE" -c 1 -W 1 "$ROBOT_IP" >/dev/null; then
        echo "Robot connected!"
        ssh -b 192.168.50.2 taco@"$ROBOT_IP"
        exit
    fi
    sleep 1
done

echo "Robot connection failed."
exit 1
