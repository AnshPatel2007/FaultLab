[CmdletBinding()]
param([string]$TargetAddress, [switch]$NoBuild)
. "$PSScriptRoot\..\scripts\common.ps1"
if (-not $NoBuild) { & "$ProjectRoot\scripts\build.ps1" }
$id = 'recovery-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ')
$directory = Join-Path $ProjectRoot "artifacts\$id"
New-Item -ItemType Directory -Path $directory | Out-Null
$cases = @(
    @{name='hold'; failures=0; mode='exit'; rearm=0; expected='PASS'; attempts=1},
    @{name='rearm'; failures=0; mode='exit'; rearm=11000; expected='PASS'; attempts=1},
    @{name='retry-early-rearm'; failures=2; mode='exit'; rearm=5050; expected='PASS'; attempts=3},
    @{name='exhaust-exit'; failures=3; mode='exit'; rearm=11000; expected='FAIL'; attempts=3},
    @{name='exhaust-hang'; failures=3; mode='hang'; rearm=11000; expected='FAIL'; attempts=3}
)
$results = @()
foreach ($case in $cases) {
    $runId = "$id-$($case.name)"
    & "$ProjectRoot\scripts\run-conveyor.ps1" -NoBuild -TargetAddress $TargetAddress -RunId $runId -Hook crash `
        -RestartFailures $case.failures -RestartFailureMode $case.mode -RearmAtMs $case.rearm
    $reportPath = Join-Path $ProjectRoot "artifacts\$runId\report.json"
    if (-not (Test-Path -LiteralPath $reportPath)) { throw "Missing report: $runId" }
    $report = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
    $required = @('evidence_complete','motion_before_fault','controller_cycle_budget','plant_cycle_budget',
        'deterministic_fault','bounded_restart_policy','controller_plant_continuity',
        'fault_to_brake','fault_to_stationary','no_automatic_rearm')
    if ($case.failures) { $required += 'restart_failure_injection' }
    if ($case.rearm -eq 5050 -or $case.failures -eq 3) { $required += 'premature_rearm_rejected' }
    elseif ($case.rearm) { $required += 'explicit_rearm' }
    $accepted = $report.verdict -eq $case.expected -and $report.metrics.restart_attempts -eq $case.attempts
    foreach ($name in $required) {
        $matched = @($report.checks | Where-Object {$_.name -eq $name -and $_.verdict -eq 'PASS'})
        $accepted = $accepted -and $matched.Count -eq 1
    }
    $recovery = @($report.checks | Where-Object name -eq 'sensor_recovery')
    $accepted = $accepted -and $recovery.Count -eq 1 -and $recovery[0].verdict -eq $case.expected
    if ($case.failures -eq 3) { $accepted = $accepted -and $report.metrics.restart_exhausted }
    $results += [ordered]@{case=$case.name; run_id=$runId; expected=$case.expected; actual=$report.verdict;
        acceptance=$(if($accepted){'PASS'}else{'FAIL'}); metrics=$report.metrics}
}
$passed = @($results | Where-Object acceptance -ne 'PASS').Count -eq 0
[ordered]@{schema_version=1; acceptance=$(if($passed){'PASS'}else{'FAIL'}); cases=$results} |
    ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $directory 'recovery.json') -Encoding UTF8
$results | ForEach-Object {[pscustomobject]@{case=$_.case; expected=$_.expected; actual=$_.actual; acceptance=$_.acceptance}} |
    Format-Table -AutoSize
Write-Host "Recovery evidence: $directory"
if (-not $passed) { exit 1 }
exit 0
