# Elevated network helper only. Never run SSH or camera tools as administrator.
param([Parameter(Mandatory)][string]$Signal)
$ErrorActionPreference='Stop'
$a=Get-NetAdapter -InterfaceIndex 18
if($a.MacAddress -ne 'B0-25-AA-85-3B-1C' -or $a.Status -ne 'Up' -or
(Get-NetIPInterface -InterfaceIndex 18 -AddressFamily IPv4).Dhcp -ne 'Enabled' -or
(Get-NetRoute -DestinationPrefix '192.168.50.0/24' -ErrorAction SilentlyContinue) -or
(Get-NetUDPEndpoint -LocalPort 67 -ErrorAction SilentlyContinue)){exit 9}
$r='YAM-Direct-Temp-18-502'
try {
    for ($i=0; $i -lt 100; $i++) {
        if ((Get-Content -LiteralPath $Signal -ErrorAction SilentlyContinue) -eq [string]$PID) {break}
        Start-Sleep -Milliseconds 100
    }
    if ($i -eq 100) {exit 8}
    $local = New-NetIPAddress -InterfaceIndex 18 -IPAddress 192.168.50.2 -PrefixLength 24 -PolicyStore ActiveStore
    Start-Sleep 3
    $rule=New-NetFirewallRule -Name $r -DisplayName $r -InterfaceAlias $a.Name -Direction Inbound -Action Allow -Protocol UDP -LocalPort 67 -RemotePort 68 -Program (Join-Path $PSHOME 'powershell.exe') -PolicyStore ActiveStore
    $u=[Net.Sockets.UdpClient]::new(67)
    $u.Client.ReceiveTimeout=3000
    $u.Client.SetSocketOption([Net.Sockets.SocketOptionLevel]::IP,[Net.Sockets.SocketOptionName]::PacketInformation,$true)
    $u.EnableBroadcast=$true
    while((Test-Path -LiteralPath $Signal) -and ((Get-Content -LiteralPath $Signal -ErrorAction SilentlyContinue) -eq [string]$PID)){
        $b=[byte[]]::new(1500)
        [Net.EndPoint]$ep=[Net.IPEndPoint]::new([ipaddress]::Any,0)
        $f=[Net.Sockets.SocketFlags]::None
        $info=[Net.Sockets.IPPacketInformation]::new()
        try{$n=$u.Client.ReceiveMessageFrom($b,0,1500,[ref]$f,[ref]$ep,[ref]$info)}catch{if($_.Exception.InnerException.SocketErrorCode -eq 'TimedOut'){continue};throw}
        if($info.Interface -ne 18 -or $ep.Port -ne 68 -or $n -lt 244 -or $b[0] -ne 1 -or $b[2] -ne 6){continue}
        $t=0
        $valid=$true
        $requested=$null
        for($i=240;$i -lt $n;){
            $k=$b[$i++]
            if($k -eq 255){break}
            if(!$k){continue}
            $l=$b[$i++];if($i+$l -gt $n){$valid=$false;break}
            if($k -eq 54 -and ($l -ne 4 -or [BitConverter]::ToString($b,$i,4) -ne 'C0-A8-32-02')){$valid=$false}
            if($k -eq 50){$requested=[BitConverter]::ToString($b,$i,$l)}
            if($k -eq 53){$t=$b[$i]}
            $i+=$l
        }
        if($t -eq 3 -and $requested -and $requested -ne 'C0-A8-32-01'){continue}
        if(!$valid -or $t -notin 1,3){continue}
        $m=[BitConverter]::ToString($b,28,6)
        if($m -ne '30-56-0F-25-1B-10' -or [BitConverter]::ToString($b,236,4) -ne '63-82-53-63'){continue}
        $reply=if($t -eq 1){2}else{5}
        # BOOTP reply, broadcast flag, client address and server address.
        $p=[byte[]]::new(300);[array]::Copy($b,$p,240);$p[0]=2;$p[10]=128
        ([byte[]]@(192,168,50,1,192,168,50,2)).CopyTo($p,16)
        # DHCP type, server ID, 300-second lease and subnet mask. No gateway or DNS.
        ([byte[]]@(53,1,$reply,54,4,192,168,50,2,51,4,0,0,1,44,1,4,255,255,255,0,255)).CopyTo($p,240)
        [void]$u.Send($p,300,'192.168.50.255',68)

    }
}finally{
    if($u){$u.Close()}
    if($rule){Remove-NetFirewallRule -Name $r -PolicyStore ActiveStore -ErrorAction Continue}
    if($local){
        Remove-NetIPAddress -InterfaceIndex 18 -IPAddress 192.168.50.2 -PolicyStore ActiveStore -Confirm:$false -ErrorAction Continue
        Set-NetIPInterface -InterfaceIndex 18 -AddressFamily IPv4 -Dhcp Enabled
    }
}

