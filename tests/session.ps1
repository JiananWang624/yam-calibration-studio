# Offline session lifecycle. No network configuration, SSH or UAC.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../scripts/windows/session.ps1')
$old = $env:LOCALAPPDATA
$env:LOCALAPPDATA = Join-Path $PSScriptRoot ([guid]::NewGuid().ToString())
$script:starts = 0
$script:checks = 0
function Start-Process {
    $script:starts++
    return @{Id=98765; HasExited=$false}
}
function Get-NetUDPEndpoint($LocalPort,$OwningProcess) { return ($OwningProcess -eq 98765) }
function Get-NetAdapter { return @{MacAddress='B0-25-AA-85-3B-1C'} }
function Get-NetIPAddress { return ($script:starts -and $script:checks -lt 3) }
function Get-NetFirewallRule { return $false }
function Get-NetIPInterface {
    if ($script:starts) {$script:checks++}
    return @{Dhcp='Enabled'}
}
try {
    Invoke-YamSession -Status
    if ($script:starts) {throw 'Status started DHCP'}
    Invoke-YamSession
    Invoke-YamSession
    Invoke-YamSession -Status
    if ($script:starts -ne 1) {throw 'Expected one launch'}
    $busy = [IO.File]::Open((Join-Path $env:LOCALAPPDATA 'YAM/teaching.lock'),'OpenOrCreate','ReadWrite','None')
    try {
        Invoke-YamSession -Stop
        throw 'Unexpected shutdown'
    } catch {
        if ($_.Exception.Message -notmatch 'shutdown blocked') {throw}
    } finally { $busy.Dispose() }
    if (!(Test-Path (Join-Path $env:LOCALAPPDATA 'YAM/direct-18.pid'))) {throw 'Lost session'}
    Invoke-YamSession -Stop
    if ($script:checks -lt 3 -or (Test-Path (Join-Path $env:LOCALAPPDATA 'YAM/direct-18.pid'))) {throw 'Premature stop'}
} finally {
    $dir = Join-Path $env:LOCALAPPDATA 'YAM'
    $temp = $env:LOCALAPPDATA
    $env:LOCALAPPDATA = $old
    Remove-Item -LiteralPath (Join-Path $dir 'direct-18.pid') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $dir 'teaching.lock') -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $dir) {Remove-Item -LiteralPath $dir}
    if (Test-Path -LiteralPath $temp) {Remove-Item -LiteralPath $temp}
}
