# Read-only comparison. No driver or CAN operations.
function Assert-YamTeachReport($Report, $Baseline) {
    foreach ($field in 'host','commit','i2rt','home_exists') {
        if ($Report.$field -cne $Baseline.$field) {throw "Review changed $field before teaching"}
    }
    foreach ($dev in 'can0','can1') {
        if ($Report.adapters.$dev -cne $Baseline.adapters.$dev) {throw "Unexpected USB adapter on $dev"}
        $states = @($Report.can | Where-Object {$_ -match "^$dev\s+"})
        if ($states.Count -ne 1 -or $states[0] -cnotmatch "^$dev\s+DOWN\s") {throw "Expected $dev DOWN"}
    }
    foreach ($name in $Baseline.files.PSObject.Properties.Name) {
        if ($Report.files.$name.sha256 -cne $Baseline.files.$name.sha256) {throw "Review changed file $name"}
    }
    $g = $Report.gravity_check
    if ($g.mujoco -cne $Baseline.gravity_check.mujoco -or $g.max_errors_Nm.Count -ne 3) {
        throw 'Missing or changed MuJoCo check'
    }
    foreach ($e in $g.max_errors_Nm) {
        if ($null -eq $e -or !([double]$e -ge 0 -and [double]$e -le 1e-6)) {throw 'Invalid gravity check'}
    }
}
