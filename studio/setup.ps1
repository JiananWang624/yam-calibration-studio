param([switch]$ShortcutOnly)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$python=Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (!$ShortcutOnly) {
    if (Get-NetTCPConnection -State Listen -LocalPort 8766,8767 -ErrorAction SilentlyContinue) {
        throw 'Exit Studio and Demo from the tray before setup (ports 8766/8767).'
    }
    Get-Command npm.cmd -ErrorAction Stop | Out-Null
    if (!(Test-Path $python)) {
        python -c "import sys; sys.exit(sys.version_info[:2] != (3, 13))"
        if ($LASTEXITCODE) {throw 'Use Python 3.13 on PATH'}
        python -m venv (Join-Path $PSScriptRoot '.venv')
        if ($LASTEXITCODE) {throw 'Python 3.13 required'}
    }
    & $python -m pip install -r studio/requirements.txt
    if ($LASTEXITCODE) {throw 'Python setup failed'}
    Push-Location studio/frontend
    try {
        npm.cmd ci
        if ($LASTEXITCODE) {throw 'npm ci failed'}
        npm.cmd run build
        if ($LASTEXITCODE) {throw 'UI build failed'}
    } finally {Pop-Location}
}
$target = Join-Path $PSScriptRoot '.venv/Scripts/pythonw.exe'
if (!(Test-Path -LiteralPath $target) -or !(Test-Path -LiteralPath 'studio/frontend/dist/index.html')) {
    throw 'Run the full studio/setup.ps1 installation first.'
}
& $python -B -c "from studio.launcher import icon_image; icon_image().save('studio/yam.ico')"
if ($LASTEXITCODE) {throw 'Failed to generate Studio icon'}
$ws = New-Object -ComObject WScript.Shell
$link = $ws.CreateShortcut((Join-Path $root 'YAM Studio.lnk'))
$link.TargetPath = $target
$link.WorkingDirectory = $root
$link.Arguments = '-B -m studio.launcher'
$link.IconLocation = (Join-Path $PSScriptRoot 'yam.ico') + ',0'
$link.Save()
Write-Host 'Ready. Double-click YAM Studio in the project folder.'
