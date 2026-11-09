[CmdletBinding()]
param(
    [ValidateSet('before','after','both','delay')][string]$Hook = 'both',
    [ValidateRange(1000,12000)][int]$FaultAtMs = 5000,
    [ValidateRange(100,9000)][int]$FaultDurationMs = 3000,
    [ValidateRange(0,1000)][int]$DelayMs = 0,
    [string]$TargetAddress,
    [switch]$NoBuild
)
. "$PSScriptRoot\common.ps1"
if (($Hook -eq 'delay') -ne ($DelayMs -gt 0)) { throw '-DelayMs (1-1000) is required with, and only with, -Hook delay' }
if (-not $NoBuild) { & "$PSScriptRoot\build.ps1" }
$comparisonId = 'comparison-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ')
$directory = Join-Path $ProjectRoot "artifacts\$comparisonId"
New-Item -ItemType Directory -Path $directory | Out-Null
$hooks = if ($Hook -eq 'both') {@('before','after')} else {@($Hook)}
$comparisons = @()
foreach ($boundary in $hooks) {
    $pair = @{}
    foreach ($profile in @('baseline','hardened')) {
        $id = "$comparisonId-$boundary-$profile"
        & "$PSScriptRoot\run-conveyor.ps1" -NoBuild -TargetAddress $TargetAddress -Profile $profile -Hook $boundary -RunId $id `
            -FaultAtMs $FaultAtMs -FaultDurationMs $FaultDurationMs -DelayMs $DelayMs
        $code = $LASTEXITCODE
        $runDirectory = Join-Path $ProjectRoot "artifacts\$id"
        $reportPath = Join-Path $runDirectory 'report.json'
        if (-not (Test-Path -LiteralPath $reportPath)) { throw "Missing report for $id (exit $code)" }
        $pair[$profile] = @{
            run_id=$id; report=(Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json);
            config=(Get-Content -LiteralPath (Join-Path $runDirectory 'config.json') -Raw | ConvertFrom-Json);
            manifest=(Get-Content -LiteralPath (Join-Path $runDirectory 'manifest.json') -Raw | ConvertFrom-Json)
        }
    }
    $baselineConfig = $pair.baseline.config | Select-Object -Property * -ExcludeProperty profile | ConvertTo-Json -Compress
    $hardenedConfig = $pair.hardened.config | Select-Object -Property * -ExcludeProperty profile | ConvertTo-Json -Compress
    $baselineBinaries = $pair.baseline.manifest.binaries | Sort-Object file | ConvertTo-Json -Compress
    $hardenedBinaries = $pair.hardened.manifest.binaries | Sort-Object file | ConvertTo-Json -Compress
    $baselineFailures = @($pair.baseline.report.checks | Where-Object {$_.verdict -eq 'FAIL'} | ForEach-Object {$_.name})
    $baselineComplete = @($pair.baseline.report.checks | Where-Object {$_.name -eq 'evidence_complete' -and $_.verdict -eq 'PASS'}).Count -eq 1
    $hardenedComplete = @($pair.hardened.report.checks | Where-Object {$_.name -eq 'evidence_complete' -and $_.verdict -eq 'PASS'}).Count -eq 1
    $matched = $baselineConfig -eq $hardenedConfig -and $baselineBinaries -eq $hardenedBinaries
    if ($boundary -eq 'delay') {
        # A slow reply may be tolerated or stopped by either profile; the pair records both measured responses.
        $accepted = $matched -and $baselineComplete -and $hardenedComplete -and $pair.hardened.report.verdict -eq 'PASS'
    } else {
        $accepted = $matched -and $baselineComplete -and $pair.baseline.report.verdict -eq 'FAIL' -and
            'fault_to_brake' -in $baselineFailures -and 'fault_to_stationary' -in $baselineFailures -and
            $pair.hardened.report.verdict -eq 'PASS'
    }
    $comparisons += [ordered]@{
        hook=$boundary; acceptance=$(if($accepted){'PASS'}else{'FAIL'});
        same_configuration_except_sensor_timeout=($baselineConfig -eq $hardenedConfig);
        same_binaries=($baselineBinaries -eq $hardenedBinaries);
        baseline=@{run_id=$pair.baseline.run_id; verdict=$pair.baseline.report.verdict; metrics=$pair.baseline.report.metrics};
        hardened=@{run_id=$pair.hardened.run_id; verdict=$pair.hardened.report.verdict; metrics=$pair.hardened.report.metrics}
    }
}
$accepted = @($comparisons | Where-Object {$_.acceptance -ne 'PASS'}).Count -eq 0
[ordered]@{schema_version=1; comparison_id=$comparisonId; acceptance=$(if($accepted){'PASS'}else{'FAIL'}); pairs=$comparisons} |
    ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $directory 'comparison.json') -Encoding UTF8
$rows = foreach ($pair in $comparisons) {
    foreach ($profile in @('baseline','hardened')) {
        $item = $pair[$profile]
        [pscustomobject]@{hook=$pair.hook; profile=$profile; verdict=$item.verdict;
            brake_ms=$(if ($null -eq $item.metrics.fault_to_brake_ns) {'unmeasured'} else {[math]::Round([double]$item.metrics.fault_to_brake_ns/1000000,3)});
            stationary_ms=$(if ($null -eq $item.metrics.fault_to_stationary_ns) {'unmeasured'} else {[math]::Round([double]$item.metrics.fault_to_stationary_ns/1000000,3)});
            comparison=$pair.acceptance}
    }
}
$rows | Format-Table -AutoSize
Write-Host "Comparison evidence: $directory"
if (-not $accepted) { exit 1 }
exit 0
