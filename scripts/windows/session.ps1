# The launcher owns the marker. Only the matching DHCP process may reuse it.
function Test-YamLink([int]$Id) {
    return ($Id -gt 0 -and
        (Get-NetUDPEndpoint -LocalPort 67 -OwningProcess $Id -ErrorAction SilentlyContinue) -and
        (Get-NetIPAddress -InterfaceIndex 18 -IPAddress 192.168.50.2 -ErrorAction SilentlyContinue) -and
        ((Get-NetAdapter -InterfaceIndex 18).MacAddress -eq 'B0-25-AA-85-3B-1C'))
}

function Test-YamRestored {
    return ((Get-NetIPInterface -InterfaceIndex 18 -AddressFamily IPv4).Dhcp -eq 'Enabled' -and
        !(Get-NetIPAddress -InterfaceIndex 18 -IPAddress 192.168.50.2 -ErrorAction SilentlyContinue) -and
        !(Get-NetFirewallRule -Name 'YAM-Direct-Temp-18-502' -PolicyStore ActiveStore -ErrorAction SilentlyContinue))
}

function Invoke-YamSession([switch]$Stop,[switch]$Status) {
    $dir = Join-Path $env:LOCALAPPDATA 'YAM'
    $marker = Join-Path $dir 'direct-18.pid'
    $lock = [Threading.Mutex]::new($false,'Local\YAM.Direct18')
    $held = $false
    $guard = $null
    try {
        try {$held = $lock.WaitOne(60000)} catch [Threading.AbandonedMutexException] {$held = $true}
        if (!$held) {throw 'Session busy. Check the pending UAC prompt.'}
        $id = 0
        if (Test-Path -LiteralPath $marker) {
            $id = [int](Get-Content -LiteralPath $marker -Raw)
        }
        if ($Stop) {
            if (Test-Path -LiteralPath $dir) {
                try {
                    $guard = [IO.File]::Open((Join-Path $dir 'teaching.lock'),'OpenOrCreate','ReadWrite','None')
                } catch {throw 'Teaching may be active. Network shutdown blocked.'}
            }
            if ($id) {
                Remove-Item -LiteralPath $marker
                # A normal user may not have a wait handle to the elevated process.
                # Check the actual network state instead.
            }
        } elseif (Test-YamLink $id) {
            Write-Host "Active YAM session PID $id. Finish with scripts\windows\robot-connect.ps1 -Stop."
            return
        }
        $timer = [Diagnostics.Stopwatch]::StartNew()
        while (!(Test-YamRestored)) {
            if (!$Stop -or $timer.Elapsed.TotalSeconds -gt 25) {
                throw 'Unexpected Ethernet state. Check adapter 18 DHCP, temporary IP and firewall rule before retrying.'
            }
            Start-Sleep -Milliseconds 500
        }
        if ($Status -or $Stop) {Write-Host 'Inactive. DHCP enabled, temporary IP and rule absent.'; return}
        if ($id -and (Get-Process -Id $id -ErrorAction SilentlyContinue)) {throw 'Stale session. Run -Stop first.'}
        $null = New-Item -ItemType Directory -Force -Path $dir
        $helper = Join-Path $PSScriptRoot 'direct-link.ps1'
        $arguments = '-NoProfile -File "' + $helper + '" -Signal "' + $marker + '"'
        $server = Start-Process powershell.exe -ArgumentList $arguments -Verb RunAs -WindowStyle Hidden -PassThru
        try {
            Set-Content -LiteralPath $marker -Value $server.Id -Encoding ASCII
            for ($i=0; $i -lt 25; $i++) {
                if ($server.HasExited) {throw "DHCP helper exited ($($server.ExitCode)). Check Ethernet 18, cable, UDP 67 and subnet conflicts."}
                if (Test-YamLink $server.Id) {
                    Write-Host "Started YAM session PID $($server.Id). Finish with scripts\windows\robot-connect.ps1 -Stop."
                    return
                }
                Start-Sleep 1
            }
            throw 'DHCP startup timed out.'
        } catch {
            Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue
            if (!$server.WaitForExit(15000)) {Write-Warning 'Check Ethernet cleanup with -Status.'}
            throw
        }
    } finally {
        if ($Stop -and $guard) {$guard.Dispose()}
        if ($held) {$lock.ReleaseMutex()}
        $lock.Dispose()
    }
}
