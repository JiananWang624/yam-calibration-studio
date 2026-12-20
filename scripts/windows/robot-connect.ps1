# Windows PowerShell 5.1. Dedicated direct cable only.
param([switch]$StudioLink,[switch]$Check,[switch]$InstallKey,[switch]$CheckCan,[switch]$Inspect,[switch]$CameraTest,[switch]$SetupCameraAccess,[switch]$ExportModel,[switch]$ReadJoints,[switch]$TestRegisters,[switch]$IdentifyCan,[switch]$TeachCheck,[switch]$LeftCheck,[switch]$RightCheck,[switch]$TestTeach,[switch]$Status,[switch]$Stop,[switch]$Shell,[switch]$Help)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'session.ps1')
if ($PSBoundParameters.Count -gt 1 -and !($SetupCameraAccess -and ($Inspect -or $CameraTest) -and $PSBoundParameters.Count -eq 2)) {
    throw 'Choose one operation per invocation.'
}
if ($SetupCameraAccess -and !($Inspect -or $CameraTest)) {throw 'Use -SetupCameraAccess with -Inspect or -CameraTest.'}
if ($args.Count) {throw 'Unknown argument. Run scripts\windows\robot-connect.ps1 -Help.'}
if (!$PSBoundParameters.Count -or $Help) {
    Write-Host @"
robot-connect.ps1   Maintenance only
  -Status | -Check | -Stop | -Shell | -InstallKey
  -Inspect | -CameraTest  (optionally add -SetupCameraAccess)
  -TeachCheck | -ExportModel | -TestRegisters | -TestTeach
  -ReadJoints | -LeftCheck | -RightCheck | -CheckCan | -IdentifyCan
"@
    return
}
if ($ReadJoints -or $LeftCheck -or $RightCheck) {
    if ($LeftCheck -or $RightCheck) { & $PSCommandPath -TeachCheck } else { & $PSCommandPath -Check }
    Write-Host '请确认电机已供电，双臂静止且安全，无其他控制、遥操作或 CAN 通信。'
    Write-Host '将发送寄存器查询帧。请保持窗口开启至两路 CAN 均恢复 DOWN。'
    if ((Read-Host '确认查询？输入 Y 继续') -ne 'Y') {return}
}
Invoke-YamSession -Stop:$Stop -Status:$Status
if ($Stop -or $Status) {return}

. (Join-Path $PSScriptRoot 'yam-sudo.ps1')
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$remote = Join-Path $PSScriptRoot '../remote'
$key = "$HOME\.ssh\yam_taco"
$Signal = [IO.Path]::GetTempFileName()
$hostsFile = "$Signal.hosts"
try {
    Write-Host 'Waiting for YAM.'
    $ready = $false
    $elapsed = [Diagnostics.Stopwatch]::StartNew()
    $nextNotice = 15
    while ($elapsed.Elapsed.TotalSeconds -lt 120) {
        if ($elapsed.Elapsed.TotalSeconds -ge $nextNotice) {
            if (!(Get-NetIPAddress -InterfaceIndex 18 -IPAddress 192.168.50.2 -ErrorAction SilentlyContinue)) {throw 'Direct session ended.'}
            Write-Host "Waiting for 192.168.50.1 ($([int]$elapsed.Elapsed.TotalSeconds)s). Check robot power and direct cable. If idle, reconnect the Ethernet cable once to renew DHCP."
            $nextNotice += 30
        }
        ping.exe -n 1 -w 500 192.168.50.1 | Out-Null
        if (Get-NetNeighbor -InterfaceIndex 18 -IPAddress 192.168.50.1 -LinkLayerAddress '30-56-0F-25-1B-10' -State Reachable -ErrorAction SilentlyContinue) {
            $ready=$true
            break
        }
        Start-Sleep 1
    }
    if (!$ready) {throw 'No YAM neighbor. Check cable, robot power and Ubuntu DHCP. Retry in this session or run scripts\windows\robot-connect.ps1 -Stop.'}
    $dest='taco@192.168.50.1'
    $opts=@('-F','NUL','-b','192.168.50.2','-o','ConnectTimeout=6','-o',"UserKnownHostsFile=$hostsFile",'-o','HostKeyAlgorithms=ssh-ed25519')
    # Collect only the host key before allowing any user authentication.
    ssh.exe @opts -o StrictHostKeyChecking=accept-new -o PreferredAuthentications=none -o BatchMode=yes -E "$Signal.probe" $dest exit
    $fp=ssh-keygen.exe -lf $hostsFile
    if (($fp -split ' ')[1] -cne 'SHA256:ht34xx2VFelNhizLJxZ1Zi1Ixeqqlm/FLD9FsKyrzlo'){throw 'SSH host fingerprint mismatch or handshake failure.'}
    $opts+=@('-o','StrictHostKeyChecking=yes','-o','IdentitiesOnly=yes')
    if ($InstallKey) {
        $pub=(Get-Content "$key.pub" -Raw).Trim()
        if ($pub -cnotmatch '^ssh-ed25519 [A-Za-z0-9+/=]+ yam-windows$'){throw 'Unexpected public key format'}
        ssh.exe @opts -o PreferredAuthentications=password $dest "umask 077; mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && (grep -qxF '$pub' ~/.ssh/authorized_keys || printf '\n%s\n' '$pub' >> ~/.ssh/authorized_keys)"
        if ($LASTEXITCODE) {throw 'Public key installation failed'}
    }
    if (Test-Path $key) {$opts+=@('-i',$key)}
    if ($TestTeach) {
        $driver = Get-Content -Raw (Join-Path $remote 'yam_teach.py')
        $tests = Get-Content -Raw (Join-Path $root 'tests/teach_remote.py')
        ($driver + "`n" + $tests) | ssh.exe @opts -T -o BatchMode=yes $dest 'cd ~/newt-starter-yam-bimanual && .venv-control/bin/python -Bu - --test'
        if ($LASTEXITCODE) {throw 'Remote simulation failed'}
        $stream = Get-Content -Raw (Join-Path $remote 'yam_stream.py')
        $stream = $stream.Substring(0,$stream.IndexOf('with ExitStack() as cleanup:'))
        $isolated = $driver.Replace("str(os.getuid())","str(os.getpid())").Replace('yam-joints-', 'yam-sync-test-')
        $sync = Get-Content -Raw (Join-Path $root 'tests/sync_remote.py')
        ($isolated + "`n" + $stream + "`n" + $sync) | ssh.exe @opts -T -o BatchMode=yes $dest 'cd ~/newt-starter-yam-bimanual && .venv-control/bin/python -Bu - --test'
        if ($LASTEXITCODE) {throw 'Synthetic feedback pairing failed'}
        foreach ($testChannel in 'can0','can1','both') {
            'test-only' | python -B (Join-Path $PSScriptRoot '../teach-console.py') $testChannel --dry @opts -T -o BatchMode=yes $dest
            if ($LASTEXITCODE) {throw "Console dry run failed on $testChannel"}
        }
    } elseif ($IdentifyCan) {
        $script = @'
set -eu
for dev in can0 can1; do
    ip link show "$dev" | grep -q 'state DOWN' || exit 2
    echo "$dev $(cat /sys/class/net/$dev/device/../serial)"
done
sudo -v
echo "Watch both adapters. Starting in 4 seconds."
sleep 4
echo "FIRST: can0 (10 seconds)"
sudo -n /usr/sbin/ethtool -p can0 10
echo "Pause (4 seconds)"
sleep 4
echo "SECOND: can1 (10 seconds)"
sudo -n /usr/sbin/ethtool -p can1 10
ip -brief link show type can
echo "Done. Report which adapter flashed FIRST."
'@
        New-Item -Force -ItemType Directory -Path (Join-Path $root 'reports') | Out-Null
        Invoke-YamSudoScript $script | Tee-Object -FilePath (Join-Path $root ("reports/{0}-can-identify.log" -f [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')))
    } elseif ($ExportModel -or $TeachCheck) {
        $probe = if ($TeachCheck) {'yam_teach_check.py'} else {'yam_export.py'}
        $kind = if ($TeachCheck) {'teach-check'} else {'model'}
        $result = Get-Content -Raw -Encoding UTF8 (Join-Path $remote $probe) |
            ssh.exe @opts -o BatchMode=yes $dest 'cd ~/newt-starter-yam-bimanual && .venv-control/bin/python -B -'
        if ($LASTEXITCODE) {throw "$kind failed"}
        $model = ($result -join "`n") | ConvertFrom-Json
        if ($ExportModel -and $model.reference.Count -ne 19) {throw 'Incomplete reference transforms'}
        $folder = New-Item -Force -ItemType Directory -Path (Join-Path $root 'reports')
        $file = Join-Path $folder.FullName "$($model.stamp)--$kind.json"
        $result | Set-Content -Encoding ASCII -Path $file
        Write-Host "Report: $file"
        if ($TeachCheck) {
            . (Join-Path $PSScriptRoot 'teach-check.ps1')
            $baseline = Get-Content -Raw (Join-Path $root 'config/teach_baseline.json') | ConvertFrom-Json
            Assert-YamTeachReport $model $baseline
            Write-Host '静态检查通过。左 can0、右 can1 均 DOWN，适配器、基线文件和重力模型检查符合预期。'
            if ($model.dirty) {Write-Warning ("远端工作区存在变更 " + ($model.dirty -join ', '))}
            Write-Warning '未使能电机。禁止默认回位。夹爪可能在驱动初始化时动作，急停和实际卸力尚未验收。'
        }
    } elseif ($Inspect -or $CameraTest) {
        $mode = if ($CameraTest) {'--capture'} else {'--inspect'}
        if ($SetupCameraAccess) {
            $sh=Get-Content -Raw (Join-Path $remote 'setup-camera-access.sh')
            Invoke-YamSudoScript $sh
            if ($LASTEXITCODE) {throw 'Camera permission setup failed'}
        }
        $report = Get-Content -Raw -Encoding UTF8 (Join-Path $remote 'yam_probe.py') |
            ssh.exe @opts -o BatchMode=yes $dest "cd ~/newt-starter-yam-bimanual && .venv-control/bin/python -B - $mode"
        if ($LASTEXITCODE) {throw 'Probe failed; no report saved.'}
        $data = ($report -join "`n") | ConvertFrom-Json
        $folder = New-Item -Force -ItemType Directory -Path (Join-Path $root 'reports')
        $file = Join-Path $folder.FullName "$($data.stamp)$mode.json"
        $report | Set-Content -Encoding ASCII -Path $file
        Write-Host "Report: $file"
        if ($data.errors) {throw ($data.errors -join '; ')}
    } elseif ($TestRegisters) {
        Get-Content -Raw (Join-Path $remote 'yam_registers.py') |
            ssh.exe @opts -o BatchMode=yes $dest 'cd ~/newt-starter-yam-bimanual && .venv-control/bin/python -B - --test'
    } elseif ($CheckCan -or $ReadJoints -or $LeftCheck -or $RightCheck) {
        # -LeftCheck and -ReadJoints send register queries. Never instantiate the motor chain.
        $test = @'
set -e
for dev in can0 can1; do
    case "$dev" in
        can0) expected=2080378445465006 ;;
        can1) expected=208D37804546500A ;;
    esac
    actual=$(cat "/sys/class/net/$dev/device/../serial") || exit 2
    if [ "$actual" != "$expected" ]; then
        echo "$dev serial mismatch: expected $expected, got $actual. Run -IdentifyCan before retrying." >&2
        exit 2
    fi
    ip link show "$dev" | grep -q 'state DOWN' || { echo "$dev is not DOWN, aborting"; exit 1; }
done
sudo -v
scope=YAM_SCOPE
if [ "$scope" != both ]; then
    for table in /proc/net/can/rcvlist_{all,eff,err,fil,inv,sff}; do
        [ -r "$table" ] || { echo "Cannot inspect $table" >&2; exit 2; }
        awk -v dev="$scope" '$1==dev || $1=="any" {busy=1} END {exit busy}' "$table" ||
            { echo "CAN receiver already present; aborting" >&2; exit 2; }
    done
fi
restore() {
    rc=$?
    if [ "$scope" != can0 ]; then sudo -n ip link set can1 down || rc=1; fi
    if [ "$scope" != can1 ]; then sudo -n ip link set can0 down || rc=1; fi
    ip -brief link show type can
    exit "$rc"
}
trap restore EXIT
trap 'exit 1' HUP INT TERM
if [ "$scope" != can1 ]; then sudo -n ip link set can0 up type can bitrate 1000000; fi
if [ "$scope" != can0 ]; then sudo -n ip link set can1 up type can bitrate 1000000; fi
sleep 2
# OPTIONAL_REGISTER_READ
ip -details -statistics link show type can
'@
        $scope = if ($LeftCheck) {'can0'} elseif ($RightCheck) {'can1'} else {'both'}
        $test = $test.Replace('YAM_SCOPE',$scope)
        $flag = if ($LeftCheck) {'--left-xout'} elseif ($RightCheck) {'--right-xout'} else {'--read-xout'}
        if ($ReadJoints -or $LeftCheck -or $RightCheck) {
            $source = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $remote 'yam_registers.py')))
            $test = $test.Replace('# OPTIONAL_REGISTER_READ', "cd ~/newt-starter-yam-bimanual`necho $source | base64 -d | timeout 15s .venv-control/bin/python -B - $flag")
        }
        if ($ReadJoints -or $LeftCheck -or $RightCheck) {
            $recorded = $false
            Invoke-YamSudoScript $test | ForEach-Object {
                if ($_ -match '^YAM_REPORT (.+)$') {
                    $json = $Matches[1]
                    $data = $json | ConvertFrom-Json
                    $folder = New-Item -Force -ItemType Directory -Path (Join-Path $root 'reports')
                    $file = Join-Path $folder.FullName "$($data.stamp)--xout.json"
                    $json | Set-Content -Encoding ASCII -Path $file
                    Write-Host "Raw xout only, not calibrated angles: $file"
                    $recorded = $true
                    if ($data.errors) {Write-Warning ($data.errors -join '; ')}
                    if (($LeftCheck -or $RightCheck) -and ($data.arms.$scope.Count -ne 7 -or @($data.arms.PSObject.Properties.Name).Count -ne 1)) {throw "Unexpected single-arm snapshot"}
                } else { Write-Host $_ }
            }
            if (!$recorded) {throw 'No register report. Verify both CAN interfaces are DOWN.'}
        } else {
            Invoke-YamSudoScript $test
        }
    } elseif ($Check -or $InstallKey -or $StudioLink) {
        if ($StudioLink) {Write-Output ("YAM_KEY " + (Get-Content -LiteralPath $hostsFile -First 1))}
        ssh.exe @opts -o BatchMode=yes $dest 'hostname; whoami; ip -brief link show type can; cd ~/newt-starter-yam-bimanual && git rev-parse --short HEAD && .venv-control/bin/python -V'
    } else {
        ssh.exe @opts $dest
    }
    if ($LASTEXITCODE) {throw "SSH exited with code $LASTEXITCODE"}
} finally {
    Remove-Item -LiteralPath $Signal,$hostsFile,"$Signal.probe" -ErrorAction SilentlyContinue

}
