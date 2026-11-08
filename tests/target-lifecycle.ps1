[CmdletBinding()]
param(
    [string]$TargetAddress,
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$TargetDirectory = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64'),
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath,
    [switch]$NoBuild
)
. "$PSScriptRoot\..\scripts\common.ps1"
if (-not $NoBuild) { & "$ProjectRoot\scripts\build.ps1" -SdpPath $SdpPath }
if (-not $TargetAddress) { Import-QnxEnvironment $SdpPath; $TargetAddress = Get-QnxAddress $TargetDirectory }
if (-not $KnownHostsPath) { $KnownHostsPath = Join-Path $TargetDirectory 'local\ssh-ident' }
$sshOptions = Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath
$ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
$scp = Join-Path $env:SystemRoot 'System32\OpenSSH\scp.exe'
$destination = "root@$TargetAddress"
$id = 'lifecycle-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ')
$directory = Join-Path $ProjectRoot "artifacts\$id"
$deployment = "/data/home/root/faultlab/deploy/$id"
New-Item -ItemType Directory -Path $directory | Out-Null
function Remote([string]$Command) {
    $lines = & $ssh @sshOptions $destination $Command
    if ($LASTEXITCODE -ne 0) { throw "Guest command failed: $Command" }
    return ($lines -join "`n")
}
function Status([string]$RunId) {
    return (Remote "cat /data/home/root/faultlab/runs/$RunId/status.json" | ConvertFrom-Json)
}
function Events([string]$RunId) {
    $text = Remote "cat /data/home/root/faultlab/runs/$RunId/events.jsonl"
    return @($text -split "`n" | Where-Object {$_} | ForEach-Object {$_ | ConvertFrom-Json})
}
function Start-Run([string]$RunId, [string]$Profile, [string]$Hook, [int]$Failures=0, [string]$Mode='exit') {
    Remote "cd $deployment && ./faultlab_runner start /data/home/root/faultlab/runs/$RunId $Profile $Hook 0 $Failures $Mode" | Out-Null
}
function Wait-Event([string]$RunId, [string]$Name, [int]$Seconds) {
    if ($Name -notmatch '^[a-z_]+$') { throw 'Invalid event name' }
    # Avoid embedded double quotes: Windows PowerShell 5.1 strips them while
    # marshalling native SSH arguments. The three separators are JSON ":".
    $pattern = 'event...(ready|' + $Name + ')[^a-z_]'
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        Start-Sleep -Milliseconds 300
        # Read only readiness and the trigger, not megabytes of JSON before an
        # abort whose recovery window is only two seconds.
        $lines = & $ssh @sshOptions $destination "grep -E '$pattern' /data/home/root/faultlab/runs/$RunId/events.jsonl"
        if ($LASTEXITCODE -notin @(0,1)) { throw 'Event polling failed' }
        $records = @($lines | Where-Object {$_} | ForEach-Object {$_ | ConvertFrom-Json})
        if (@($records | Where-Object event -eq $Name).Count -gt 0) { return $records }
        if ((Status $RunId).state -eq 'ERROR') { throw "Run failed before $Name" }
    } while ((Get-Date) -lt $deadline)
    throw "Timed out waiting for $Name"
}
function Wait-Final([string]$RunId, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $state = Status $RunId
        if ($state.state -in @('COMPLETE','ERROR')) { return $state }
        Start-Sleep -Milliseconds 400
    } while ((Get-Date) -lt $deadline)
    throw "Timed out waiting for final status: $RunId"
}
function Save-Run([string]$RunId) {
    $local = Join-Path $directory $RunId
    New-Item -ItemType Directory -Path $local | Out-Null
    foreach ($file in @('status.json','config.json','events.jsonl','runner.log')) {
        & $scp @sshOptions "${destination}:/data/home/root/faultlab/runs/$RunId/$file" (Join-Path $local $file)
        if ($LASTEXITCODE -ne 0) { throw "Could not save $RunId/$file" }
    }
}
function Assert-Gone([long[]]$ProcessIds) {
    foreach ($ownedPid in $ProcessIds) {
        if ($ownedPid -le 1) { throw 'Invalid owned process identity' }
        Remote "test ! -d /proc/$ownedPid" | Out-Null
    }
}
$checks = @()
try {
    Remote "umask 077; mkdir -p $deployment /data/home/root/faultlab/runs" | Out-Null
    $binaries = @('runner','sensor','controller','plant','load','storage') | ForEach-Object {Join-Path $ProjectRoot "build\qnx-x86_64\faultlab_$_"}
    & $scp @sshOptions @binaries "${destination}:$deployment/"
    if ($LASTEXITCODE -ne 0) { throw 'Deployment failed' }
    Remote "chmod 700 $deployment/faultlab_*" | Out-Null
    @{binaries=@($binaries | ForEach-Object {@{file=(Split-Path $_ -Leaf); sha256=(Get-FileHash -LiteralPath $_).Hash.ToLowerInvariant()}})} |
        ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $directory 'manifest.json') -Encoding UTF8

    # Abort the deliberately SEND/REPLY-blocked baseline only after its owned sensor stops.
    $abortId = "$id-abort"
    Start-Run $abortId 'baseline' 'after'
    $records = @(Wait-Event $abortId 'fault_stopped' 10)
    $abortStatus = Status $abortId
    $abortPids = @([long]$abortStatus.runner_pid) + @($records | Where-Object event -eq 'ready' | ForEach-Object {[long]$_.a})
    if ($abortPids.Count -ne 4) { throw 'Expected runner and three owned ready children' }

    $overlapId = "$id-overlap"
    Start-Run $overlapId 'hardened' 'none'
    $overlap = Wait-Final $overlapId 3
    if ($overlap.state -ne 'ERROR' -or $overlap.runner_pid -ne 0 -or (Status $abortId).state -ne 'RUNNING') {
        throw 'Concurrent run was not rejected without interrupting the first run'
    }
    $overlap | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $directory 'overlap-status.json') -Encoding UTF8
    $checks += @{name='concurrent_run_rejected'; verdict='PASS'; run_id=$overlapId}

    Remote "$deployment/faultlab_runner abort /data/home/root/faultlab/runs/$abortId" | Out-Null
    $aborted = Wait-Final $abortId 6
    Save-Run $abortId
    $records = @(Events $abortId)
    $finals = @($records | Where-Object {$_.event -eq 'final' -and $_.a -eq '0' -and $_.b -eq '0'})
    $exits = @($records | Where-Object {$_.event -eq 'child_exit' -and $_.c -eq '0'})
    if ($aborted.state -ne 'ERROR' -or $finals.Count -ne 3 -or $exits.Count -ne 3 -or
        @($records | Where-Object event -eq 'aborted').Count -ne 1) { throw 'Abort did not cleanly finish all owned children' }
    Assert-Gone $abortPids
    $checks += @{name='abort_stalled_baseline_cleanup'; verdict='PASS'; run_id=$abortId; owned_pids=$abortPids}
    Write-Host 'PASS concurrent-run rejection and abort of stalled baseline'

    # Each launch SSH session has ended. Freeze only this new run's recorded runner.
    $watchdogId = "$id-watchdog"
    $elapsed = [Diagnostics.Stopwatch]::StartNew()
    Start-Run $watchdogId 'hardened' 'cpu'
    $records = @(Wait-Event $watchdogId 'load_sample' 10)
    $running = Status $watchdogId
    $runnerPid = [long]$running.runner_pid
    $ownedPids = @($runnerPid) + @($records | Where-Object event -eq 'ready' | ForEach-Object {[long]$_.a})
    $watchdogConfig = Remote "cat /data/home/root/faultlab/runs/$watchdogId/config.json" | ConvertFrom-Json
    if ($running.state -ne 'RUNNING' -or $runnerPid -le 1 -or $ownedPids.Count -ne (4 + $watchdogConfig.load_workers)) { throw 'Invalid watchdog test readiness' }
    Remote "kill -STOP $runnerPid" | Out-Null
    $ended = Wait-Final $watchdogId 30
    $elapsed.Stop()
    Save-Run $watchdogId
    Assert-Gone $ownedPids
    if ($ended.state -ne 'ERROR' -or $ended.exit_code -ne 2 -or $elapsed.Elapsed.TotalSeconds -lt 22 -or
        $elapsed.Elapsed.TotalSeconds -gt 35) { throw 'Watchdog did not enforce the expected bounded error termination' }
    $checks += @{name='stopped_runner_under_load_watchdog_cleanup'; verdict='PASS'; run_id=$watchdogId;
        owned_pids=$ownedPids; host_observed_elapsed_ms=$elapsed.ElapsedMilliseconds; guest_deadline_ms=23000}
    Write-Host 'PASS stopped-runner watchdog and owned-process cleanup'

    $recoveryAbortId = "$id-recovery-abort"
    Start-Run $recoveryAbortId 'hardened' 'crash' 3 'hang'
    $records = @(Wait-Event $recoveryAbortId 'start_blocked' 10)
    $running = Status $recoveryAbortId
    Remote "$deployment/faultlab_runner abort /data/home/root/faultlab/runs/$recoveryAbortId" | Out-Null
    $ended = Wait-Final $recoveryAbortId 6
    Save-Run $recoveryAbortId
    $records = @(Events $recoveryAbortId)
    $aborts = @($records | Where-Object event -eq 'aborted')
    $attempts = @($records | Where-Object event -eq 'restart_attempt')
    $ownedPids = @([long]$running.runner_pid) + @($records | Where-Object event -eq 'ready' | ForEach-Object {[long]$_.a}) +
        @($attempts | ForEach-Object {[long]$_.c})
    Assert-Gone @($ownedPids | Select-Object -Unique)
    if ($ended.state -ne 'ERROR' -or $aborts.Count -ne 1 -or $attempts.Count -lt 1 -or
        @($records | Where-Object event -eq 'restart_exhausted').Count -ne 0 -or
        @($attempts | Where-Object {[long]$_.time_ns -gt [long]$aborts[0].time_ns}).Count -ne 0) {
        throw 'Abort did not interrupt active recovery without further attempts'
    }
    $checks += @{name='abort_during_recovery_cleanup'; verdict='PASS'; run_id=$recoveryAbortId;
        owned_pids=@($ownedPids | Select-Object -Unique)}
    Write-Host 'PASS abort during sensor recovery and owned-process cleanup'

    foreach ($phase in @('before','during')) {
        $loadId = "$id-cpu-abort-$phase"
        Start-Run $loadId 'hardened' 'cpu'
        $event = if ($phase -eq 'before') {'run_start'} else {'load_sample'}
        $records = @(Wait-Event $loadId $event 10)
        $running = Status $loadId
        $config = Remote "cat /data/home/root/faultlab/runs/$loadId/config.json" | ConvertFrom-Json
        $ownedPids = @([long]$running.runner_pid) + @($records | Where-Object event -eq 'ready' | ForEach-Object {[long]$_.a})
        if ($ownedPids.Count -ne (4 + $config.load_workers)) { throw 'Not all load workers registered' }
        if ($phase -eq 'during') {
            # Check the expected guest exit code on the guest; PowerShell 5.1
            # treats redirected native stderr as a terminating ErrorRecord.
            Remote ("$deployment/faultlab_storage inspect $loadId >/dev/null 2>&1; test " + '$?' + ' -eq 2') | Out-Null
            $checks += @{name='retention_refuses_active_run'; verdict='PASS'; run_id=$loadId}
        }
        Remote "$deployment/faultlab_runner abort /data/home/root/faultlab/runs/$loadId" | Out-Null
        $ended = Wait-Final $loadId 6
        Save-Run $loadId
        $records = @(Events $loadId)
        Assert-Gone $ownedPids
        $finals = @($records | Where-Object {$_.event -eq 'final' -and $_.a -eq '0' -and $_.b -eq '0'})
        $exits = @($records | Where-Object {$_.event -eq 'child_exit' -and $_.c -eq '0'})
        if ($ended.state -ne 'ERROR' -or $finals.Count -ne (3+$config.load_workers) -or
            $exits.Count -ne (3+$config.load_workers) -or @($records | Where-Object event -eq 'aborted').Count -ne 1) {
            throw "Load abort $phase did not cleanly terminate all owned children"
        }
        $begins = @($records | Where-Object event -eq 'load_begin')
        $ends = @($records | Where-Object {$_.event -eq 'load_end' -and $_.d -eq '1'})
        if (($phase -eq 'before' -and $begins.Count -ne 0) -or
            ($phase -eq 'during' -and ($begins.Count -ne $config.load_workers -or $ends.Count -ne $config.load_workers))) {
            throw "Load abort $phase did not exercise the declared boundary"
        }
        $checks += @{name="abort_${phase}_cpu_load_cleanup"; verdict='PASS'; run_id=$loadId; owned_pids=$ownedPids}
        Write-Host "PASS abort $phase CPU load and owned-process cleanup"
    }
} catch {
    $checks += @{name='lifecycle_test'; verdict='FAIL'; detail=$_.Exception.Message}
    Write-Warning $_.Exception.Message
} finally {
    $passed = @($checks | Where-Object verdict -eq 'FAIL').Count -eq 0 -and $checks.Count -eq 7
    @{schema_version=1; verdict=$(if($passed){'PASS'}else{'FAIL'}); checks=$checks} |
        ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $directory 'report.json') -Encoding UTF8
    Write-Host "Lifecycle evidence: $directory"
}
if (-not $passed) { exit 1 }
exit 0
