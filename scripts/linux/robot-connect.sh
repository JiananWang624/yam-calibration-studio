#!/bin/bash
set -e

IFACE="enp0s31f6"
PROFILE="YAM-Direct"
ROBOT_IP="192.168.50.1"
UNIT="yam-direct-dhcp"

hold=false
if [[ ${1:-} == --hold && $# -le 2 ]]; then
    hold=true
    IFACE=${2:-$IFACE}
elif [[ $# -ne 0 ]]; then
    echo "Usage: $0 [--hold [ethernet-interface]]" >&2
    exit 2
fi
if $hold && [[ ! -t 0 ]]; then
    echo "--hold requires an interactive terminal." >&2
    exit 2
fi

sudo -v

if systemctl is-active --quiet "$UNIT" ||
    nmcli -t -f NAME con show --active | grep -Fxq "$PROFILE"; then
    echo "YAM direct link is already active. Reuse it without starting a new helper." >&2
    exit 1
fi

if ! nmcli con show "$PROFILE" >/dev/null 2>&1; then
    sudo nmcli con add type ethernet \
        ifname "$IFACE" \
        con-name "$PROFILE" \
        ipv4.method manual \
        ipv4.addresses 192.168.50.2/24 \
        ipv4.never-default yes \
        ipv6.method disabled \
        connection.autoconnect no
elif [[ $(nmcli -g connection.interface-name con show "$PROFILE") != "$IFACE" ]]; then
    echo "Existing NetworkManager profile $PROFILE is bound to another interface." >&2
    exit 1
fi

link_up=false
dhcp_started=false
cleanup() {
    if $dhcp_started; then sudo systemctl stop "$UNIT" 2>/dev/null || true; fi
    if $link_up; then sudo nmcli con down "$PROFILE" 2>/dev/null || true; fi
}
trap cleanup EXIT

sudo nmcli con up "$PROFILE"
link_up=true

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
dhcp_started=true

echo "Waiting for YAM robot..."

for i in {1..30}; do
    if ping -I "$IFACE" -c 1 -W 1 "$ROBOT_IP" >/dev/null; then
        echo "Robot connected!"
        if $hold; then
            read -r -p "Leave this terminal open while using Studio. Press Enter to release the link. "
        else
            ssh -b 192.168.50.2 taco@"$ROBOT_IP"
        fi
        exit
    fi
    sleep 1
done

echo "Robot connection failed."
exit 1
