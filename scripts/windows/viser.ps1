# Requires existing direct connection and saved credentials. Single left arm.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'yam-sudo.ps1')
$dest='taco@192.168.50.1'
$known=Join-Path $env:LOCALAPPDATA 'YAM/studio.known_hosts'
if (!(Test-Path "$env:LOCALAPPDATA/YAM/taco-sudo.dpapi")) {throw 'Missing saved YAM credentials'}
if (((ssh-keygen.exe -lf $known) -split ' ')[1] -cne 'SHA256:ht34xx2VFelNhizLJxZ1Zi1Ixeqqlm/FLD9FsKyrzlo') {throw 'Host fingerprint mismatch'}
$opts=@('-F','NUL','-b','192.168.50.2','-o','ConnectTimeout=6','-o',"UserKnownHostsFile=$known",'-o','HostKeyAlgorithms=ssh-ed25519','-o','StrictHostKeyChecking=yes','-o','IdentitiesOnly=yes','-i',"$HOME/.ssh/yam_taco",'-o','ExitOnForwardFailure=yes','-L','127.0.0.1:8080:127.0.0.1:18080','-L','[::1]:8080:127.0.0.1:18080')
$cleanupOpts=$opts
$opts+=@('-o','ServerAliveInterval=15','-o','ServerAliveCountMax=4')
$src=[Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path "$PSScriptRoot/../remote/yam_viser.py").Path))
$body=@'
set -eu
cd ~/newt-starter-yam-bimanual
test "$(cat /sys/class/net/can0/device/../serial)" = 2080378445465006 || { echo 'Wrong USB device on can0'; exit 1; }
ip link show can0 | grep -q 'state DOWN' || { echo 'can0 already up; check existing controller'; exit 1; }
test -z "$(ss -Hlnt 'sport = :18080')" || { echo 'Remote 18080 already occupied'; exit 1; }
for table in /proc/net/can/rcvlist_{all,eff,err,fil,inv,sff}; do
 awk '$1=="can0" || $1=="any" {busy=1} END {exit busy}' "$table"
done
sudo -v
restore() {
    if ! sudo -n ip link set can0 down; then echo YAM_CAN0_AUTH_EXPIRED; fi
    ip -br link show type can
}
trap restore EXIT
sudo -n ip link set can0 up type can bitrate 1000000
echo YAM_SOURCE | base64 -d | .venv-control/bin/python -Bu -
'@
$needsCleanup=$false
try {
    Invoke-YamSudoScript ($body.Replace('YAM_SOURCE',$src)) | ForEach-Object {
        if ($_ -eq 'YAM_CAN0_AUTH_EXPIRED') { $needsCleanup=$true } else { $_ }
    }
} finally {
    if ($needsCleanup) {
        # A long Viser session can outlive sudo's ticket. Never re-run the driver.
        $opts=$cleanupOpts
        Invoke-YamSudoScript @'
set -eu
test "$(cat /sys/class/net/can0/device/../serial)" = 2080378445465006
test -z "$(ss -Hlnt 'sport = :18080')"
for table in /proc/net/can/rcvlist_{all,eff,err,fil,inv,sff}; do
 awk '$1=="can0" || $1=="any" {busy=1} END {exit busy}' "$table"
done
sudo -v
sudo -n ip link set can0 down
ip -br link show type can
'@
    }
}
