[CmdletBinding()]
param([string]$TargetAddress, [switch]$NoBuild)
. "$PSScriptRoot\common.ps1"
if (-not $NoBuild) { & "$PSScriptRoot\build.ps1" }
$id = 'cpu-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ')
$directory = Join-Path $ProjectRoot "artifacts\$id"
New-Item -ItemType Directory -Path $directory | Out-Null
$runs = @()
foreach ($case in @('unloaded-before','loaded','unloaded-after')) {
    $hook = if ($case -eq 'loaded') { 'cpu' } else { 'none' }
    $runId = "$id-$case"
    & "$PSScriptRoot\run-conveyor.ps1" -Hook $hook -RunId $runId -TargetAddress $TargetAddress -NoBuild
    $runDirectory = Join-Path $ProjectRoot "artifacts\$runId"
    $runs += [pscustomobject]@{case=$case; run_id=$runId;
        report=(Get-Content -LiteralPath (Join-Path $runDirectory 'report.json') -Raw | ConvertFrom-Json);
        config=(Get-Content -LiteralPath (Join-Path $runDirectory 'config.json') -Raw | ConvertFrom-Json);
        manifest=(Get-Content -LiteralPath (Join-Path $runDirectory 'manifest.json') -Raw | ConvertFrom-Json)}
}
$configs = @($runs | ForEach-Object {$_.config | Select-Object -Property * -ExcludeProperty hook,load_workers | ConvertTo-Json -Compress} | Select-Object -Unique)
$binaries = @($runs | ForEach-Object {$_.manifest.binaries | Sort-Object file | ConvertTo-Json -Compress} | Select-Object -Unique)
$accepted = $configs.Count -eq 1 -and $binaries.Count -eq 1 -and @($runs | Where-Object {$_.report.verdict -ne 'PASS'}).Count -eq 0
[ordered]@{schema_version=1; comparison_id=$id; acceptance=$(if($accepted){'PASS'}else{'FAIL'});
    same_configuration_except_load=($configs.Count -eq 1); same_binaries=($binaries.Count -eq 1);
    note='Three sequential observations; differences do not establish causation or worst-case bounds.';
    runs=@($runs | ForEach-Object {@{case=$_.case; run_id=$_.run_id; report=$_.report}})} |
    ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $directory 'comparison.json') -Encoding UTF8
$rows = foreach ($run in $runs) {
    foreach ($role in @('controller','plant')) {
        $stats = $run.report.metrics.($role + '_timing').during
        [pscustomobject]@{case=$run.case; role=$role; verdict=$run.report.verdict;
            p99_ms=$(if($null -eq $stats.p99_ns){'unmeasured'}else{[math]::Round([double]$stats.p99_ns/1e6,3)});
            max_ms=$(if($null -eq $stats.max_ns){'unmeasured'}else{[math]::Round([double]$stats.max_ns/1e6,3)});
            missed_periods=$stats.missed_periods}
    }
}
$rows | Format-Table -AutoSize
Write-Host "CPU comparison: $directory"
if (-not $accepted) { exit 1 }
exit 0
