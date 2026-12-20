$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../scripts/windows/teach-check.ps1')
$json = Get-Content -Raw (Join-Path $PSScriptRoot '../config/teach_baseline.json')
$base = $json | ConvertFrom-Json
Assert-YamTeachReport ($json | ConvertFrom-Json) $base
foreach ($change in @(
    { $r.adapters.can0 = $r.adapters.can1 }
    { $r.can[1] = 'can1 UP <ECHO>' }
    { $r.can = @($r.can[0]) }
    { $r.files.'can_interface.py'.sha256 = 'changed' }
    { $r.gravity_check.max_errors_Nm[0] = 0.01 }
    { $r.home_exists = $true }
)) {
    $r = $json | ConvertFrom-Json
    & $change
    try { Assert-YamTeachReport $r $base } catch { Write-Host $_.Exception.Message; continue }
    throw "Unexpectedly accepted $change"
}
