# Called only after SSH host fingerprint and key verification.
function Invoke-YamSudoScript([string]$Body) {
    $dir = Join-Path $env:LOCALAPPDATA 'YAM'
    $file = Join-Path $dir 'taco-sudo.dpapi'
    $new = !(Test-Path -LiteralPath $file)
    if ($new) {
        $secret = Read-Host 'One-time setup: enter taco sudo password for encrypted Windows storage' -AsSecureString
        if (!$secret.Length) {throw 'Empty password. Cancelled.'}
    } else {
        $secret = Get-Content -LiteralPath $file | ConvertTo-SecureString
    }
    $OutputEncoding = [Text.UTF8Encoding]::new($false)
    $auth = "sudo -k`nsudo -S -p '' -v || exit 83`necho YAM_AUTH_OK"
    if (!$Body.Contains('sudo -v')) {throw 'Missing sudo validation step'}
    $bodyText = $Body.Replace("`r",'').Replace('sudo -v',$auth)
    $payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($bodyText))
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    try {
        [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) |
            ssh.exe @opts -T -o BatchMode=yes $dest "sed '1s/^\xEF\xBB\xBF//;s/\r$//' | bash <(echo $payload | base64 -d)" |
            ForEach-Object {
                if ($_ -eq 'YAM_AUTH_OK') {
                    if ($new) {
                        $null = New-Item -ItemType Directory -Force -Path $dir
                        $secret | ConvertFrom-SecureString | Set-Content -Encoding ASCII -LiteralPath $file
                        Write-Host 'Saved encrypted sudo credential for this Windows user.'
                    }
                } else { $_ }
            }
        if ($LASTEXITCODE -eq 83) {throw "sudo authentication failed. Reset stored credential: Remove-Item -LiteralPath '$file'"}
        if ($LASTEXITCODE) {throw "Remote operation failed: $LASTEXITCODE"}
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
        $secret.Dispose()
    }
}
