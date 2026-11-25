[CmdletBinding()]
param(
    [ValidateSet('baseline','hardened')][string]$Profile = 'hardened',
    [ValidateSet('before','after','none','crash','cpu','delay')][string]$Hook = 'after',
    [ValidateRange(0,14999)][int]$RearmAtMs = 0,
    # Fault plan: when the fault starts, how long a stall/delay lasts, and the slow-reply delay.
    [ValidateRange(1000,12000)][int]$FaultAtMs = 5000,
    [ValidateRange(100,9000)][int]$FaultDurationMs = 3000,
    [ValidateRange(0,1000)][int]$DelayMs = 0,
    [ValidateRange(0,3)][int]$RestartFailures = 0,
    [ValidateSet('exit','hang')][string]$RestartFailureMode = 'exit',
    [string]$TargetAddress,
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$TargetDirectory = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64'),
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath,
    [string]$PythonPath = (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'),
    [string]$FetchRunId,
    [string]$RunId,
    [switch]$NoBuild,
    [switch]$LiveEvidence,
    [switch]$WorkbenchOwned,
    [switch]$DiagnosticTrace
)
. "$PSScriptRoot\common.ps1"
if ($DiagnosticTrace -and ($Profile -ne 'hardened' -or $Hook -notin @('before','after'))) {
    throw 'Diagnostic trace supports hardened before/after scenarios only.'
}
if ($Hook -eq 'cpu' -and $RearmAtMs -ne 0) { throw 'CPU scenario does not schedule rearm' }
if (-not $FetchRunId -and $RestartFailures -gt 0 -and $Hook -ne 'crash') { throw 'RestartFailures requires -Hook crash' }
if (-not $FetchRunId -and $RestartFailureMode -eq 'hang' -and $Hook -ne 'crash') { throw 'RestartFailureMode hang requires -Hook crash' }
$releaseMs = $FaultAtMs + $FaultDurationMs
$delayNs = [long]$DelayMs * 1000000
if (-not $FetchRunId) {
    if (($Hook -eq 'delay') -ne ($DelayMs -gt 0)) { throw '-DelayMs (1-1000) is required with, and only with, -Hook delay' }
    if ($releaseMs -gt 14000) { throw 'The fault must end by 14 s so recovery is observable (FaultAtMs + FaultDurationMs <= 14000)' }
    if ($Hook -in @('none','cpu') -and ($FaultAtMs -ne 5000 -or $FaultDurationMs -ne 3000)) { throw "$Hook runs use the fixed 5 s schedule" }
}
if (-not (Test-Path -LiteralPath $PythonPath)) { throw "Python executable missing: $PythonPath" }
if (-not $NoBuild -and -not $FetchRunId) { & "$PSScriptRoot\build.ps1" -SdpPath $SdpPath -DiagnosticTrace:$DiagnosticTrace }
Import-QnxEnvironment $SdpPath
if (-not $TargetAddress) { $TargetAddress = Get-QnxAddress $TargetDirectory }
if (-not $KnownHostsPath) { $KnownHostsPath = Join-Path $TargetDirectory 'local\ssh-ident' }
$sshOptions = Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath
$ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
$scp = Join-Path $env:SystemRoot 'System32\OpenSSH\scp.exe'
$destination = "root@$TargetAddress"
if ($FetchRunId) {
    if ($FetchRunId -notmatch '^[A-Za-z0-9_-]{1,80}$') { throw 'Invalid run ID' }
    $runId = $FetchRunId
} elseif ($RunId) {
    if ($RunId -notmatch '^[A-Za-z0-9_-]{1,80}$') { throw 'Invalid run ID' }
    $runId = $RunId
} else {
    $runId = 'conveyor-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
}
$remote = "/data/home/root/faultlab/runs/$runId"
$deployment = "/data/home/root/faultlab/deploy/$runId"
$artifactDirectory = Join-Path $ProjectRoot "artifacts\$runId"
if (-not $FetchRunId -and (Test-Path -LiteralPath $artifactDirectory)) {
    $existing = @(Get-ChildItem -LiteralPath $artifactDirectory -Force)
    if (-not $WorkbenchOwned -or -not (Test-Path -LiteralPath (Join-Path $artifactDirectory 'web-job.json')) -or
        @($existing | Where-Object {$_.Name -notin @('web-job.json','web-job.tmp','workbench.log')}).Count -gt 0) {
        throw 'Run ID already exists; use a new ID.'
    }
}
New-Item -ItemType Directory -Path $artifactDirectory -Force | Out-Null
$liveLine = 1
$utf8 = New-Object System.Text.UTF8Encoding($false)
if ($LiveEvidence) {
    [IO.File]::WriteAllText((Join-Path $artifactDirectory 'live-events.jsonl'), '', $utf8)
}
if (-not $FetchRunId) {
    if ($DiagnosticTrace) {
        $traceOwner = @(& $ssh @sshOptions $destination 'pidin -p tracelogger arguments')
        if ($LASTEXITCODE -ne 0) { throw 'Cannot check kernel logger ownership.' }
        if (($traceOwner -join "`n") -match '\btracelogger\b') { throw 'A tracelogger is already running; leave the existing capture untouched.' }
        $traceSpace = @(& $ssh @sshOptions $destination 'df -k /data')
        if ($LASTEXITCODE -ne 0) { throw 'Cannot check diagnostic storage.' }
        $spaceMatch = [regex]::Match(($traceSpace -join "`n"), '(?m)^\S+\s+\d+\s+\d+\s+(\d+)\s+')
        if (-not $spaceMatch.Success -or [long]$spaceMatch.Groups[1].Value -lt 8192) { throw 'Diagnostic capture requires at least 8 MiB free on /data.' }
    }
    Assert-QnxDeploymentStorage $ssh $sshOptions $destination
    $identity = & $ssh @sshOptions $destination 'uname -a; use -i /proc/boot/procnto-smp-instr; pidin info'
    if ($LASTEXITCODE -ne 0) { throw 'Target identity check failed' }
    $identity | Set-Content -LiteralPath (Join-Path $artifactDirectory 'target.txt') -Encoding UTF8
    & $ssh @sshOptions $destination "umask 077; mkdir -p $deployment /data/home/root/faultlab/runs"
    if ($LASTEXITCODE -ne 0) { throw 'Guest deployment directory creation failed' }
    $buildDirectory = Join-Path $ProjectRoot 'build\qnx-x86_64'
    if ($DiagnosticTrace) { $buildDirectory = Join-Path $ProjectRoot 'build\qnx-x86_64-trace' }
    $binaries = @('runner','sensor','controller','plant','load','probe') | ForEach-Object {Join-Path $buildDirectory "faultlab_$_"}
    & $scp @sshOptions @binaries "${destination}:$deployment/"
    if ($LASTEXITCODE -ne 0) { throw 'SCP deployment failed' }
    $binaryHashes = @($binaries | ForEach-Object {$hash=Get-FileHash -LiteralPath $_ -Algorithm SHA256; @{file=(Split-Path $_ -Leaf); sha256=$hash.Hash.ToLowerInvariant()}})
    $sourceFiles = @('CMakeLists.txt','cmake/qnx-x86_64.cmake','src/conveyor.h','src/conveyor_common.c','src/runner.c','src/runner_resmgr.c','src/runner_resmgr.h','src/sensor.c','src/controller.c','src/plant.c','src/load.c','src/probe.c','host/evaluate.py','host/contracts.py','scripts/run-conveyor.ps1','scripts/common.ps1','scripts/build.ps1')
    if ($DiagnosticTrace) { $sourceFiles += @('src/conveyor_trace.c','host/trace_correlate.py') }
    $sourceHashes = @($sourceFiles | ForEach-Object {$hash=Get-FileHash -LiteralPath (Join-Path $ProjectRoot $_) -Algorithm SHA256; @{file=$_; sha256=$hash.Hash.ToLowerInvariant()}})
    [ordered]@{schema_version=1; run_id=$runId; milestone='cpu-diagnostics'; target=$TargetAddress;
        created_utc=(Get-Date).ToUniversalTime().ToString('o'); profile=$Profile; hook=$Hook; rearm_ms=$RearmAtMs;
        restart_failures=$RestartFailures; restart_failure_mode=$RestartFailureMode; live_evidence=[bool]$LiveEvidence;
        fault_ms=$FaultAtMs; release_ms=$releaseMs; delay_ns=[string]$delayNs;
        diagnostic_trace=[bool]$DiagnosticTrace; guest_directory=$remote; deployment_directory=$deployment; binaries=$binaryHashes; sources=$sourceHashes
    } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $artifactDirectory 'manifest.json') -Encoding UTF8
    $launch = & $ssh @sshOptions $destination "chmod 700 $deployment/faultlab_* && cd $deployment && ./faultlab_runner start $remote $Profile $Hook $RearmAtMs $RestartFailures $RestartFailureMode $FaultAtMs $releaseMs $delayNs"
    if ($LASTEXITCODE -ne 0) { throw 'Guest launch failed' }
    $launch | Set-Content -LiteralPath (Join-Path $artifactDirectory 'launch.json') -Encoding UTF8
    Write-Host "Started $runId ($Profile / $Hook); guest owns timing and cleanup."
    if ($LiveEvidence) {
        & $scp @sshOptions "${destination}:$remote/config.json" (Join-Path $artifactDirectory 'config.json')
        if ($LASTEXITCODE -ne 0) { Write-Warning 'Live configuration unavailable; final retrieval will retry.' }
    }
}
$deadline = (Get-Date).AddSeconds(40)
$finished = $false
do {
    # One SSH round trip per poll: status, then (for live evidence) the next block of events.
    # Each SSH connection costs a handshake, and the live view's lag behind QNX is mostly polling.
    $lastLine = $liveLine + 999
    $remoteCommand = if ($LiveEvidence) { "cat $remote/status.json && echo @@events@@ && sed -n '${liveLine},${lastLine}p' $remote/events.jsonl" } else { "cat $remote/status.json" }
    $output = @(& $ssh @sshOptions $destination $remoteCommand)
    $polled = $LASTEXITCODE -eq 0
    $split = [Array]::IndexOf($output, '@@events@@')
    # @(...) keeps one-line results as arrays (strict mode has no .Count on a plain string).
    $statusLines = @(if ($split -gt 0) { $output[0..($split - 1)] } elseif ($split -lt 0) { $output })
    $chunk = @(if ($split -ge 0 -and $split + 1 -lt $output.Count) { $output[($split + 1)..($output.Count - 1)] })
    if ($polled -and $statusLines.Count -gt 0) {
        $status = ($statusLines -join "`n") | ConvertFrom-Json
        if ($LiveEvidence) {
            if (-not (Publish-LiveStatus $artifactDirectory $statusLines)) {
                Write-Warning 'Live status publication is delayed by local file access; final evidence retrieval continues.'
            }
        }
        if ($status.state -in @('COMPLETE','ERROR')) { $finished = $true; break }
    }
    if ($LiveEvidence) {
        if ($polled -and $split -ge 0) {
            $whole = New-Object 'System.Collections.Generic.List[string]'
            foreach ($line in $chunk) {
                # An in-flight trailing line is retried on the next poll. This file
                # is display-only; the final SCP/evaluator verifies authoritative evidence.
                if (-not $line.StartsWith('{') -or -not $line.EndsWith('}')) { break }
                $whole.Add($line)
            }
            if ($whole.Count -gt 0) {
                [IO.File]::AppendAllLines((Join-Path $artifactDirectory 'live-events.jsonl'), $whole, $utf8)
                $liveLine += $whole.Count
            }
        }
    }
    Start-Sleep -Milliseconds 250
} while ((Get-Date) -lt $deadline)
if (-not $finished) {
    Write-Host "Run is not yet retrievable. Its guest watchdog remains bounded. Fetch later with -FetchRunId $runId -NoBuild."
    exit 2
}
$transferComplete = $true
foreach ($file in @('status.json','config.json','events.jsonl','runner.log')) {
    & $scp @sshOptions "${destination}:$remote/$file" (Join-Path $artifactDirectory $file)
    if ($LASTEXITCODE -ne 0) {
        $transferComplete = $false
        Write-Warning "Could not fetch $file; evaluation will mark missing required evidence inconclusive."
    }
}
[ordered]@{complete=$transferComplete; fetched_utc=(Get-Date).ToUniversalTime().ToString('o')} |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $artifactDirectory 'transport.json') -Encoding UTF8
& $PythonPath (Join-Path $ProjectRoot 'host\evaluate.py') $artifactDirectory
$verdictCode = $LASTEXITCODE
$configPath = Join-Path $artifactDirectory 'config.json'
$config = if (Test-Path -LiteralPath $configPath) { Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json } else { $null }
if ($config -and $config.PSObject.Properties['diagnostic_trace'] -and $config.diagnostic_trace -eq $true) {
    foreach ($traceFile in @('diagnostic.kev','trace.json','trace.log')) {
        & $scp @sshOptions "${destination}:$remote/$traceFile" (Join-Path $artifactDirectory $traceFile)
        if ($LASTEXITCODE -ne 0) { Write-Warning "Could not fetch $traceFile; trace correlation will be inconclusive." }
    }
    & (Join-Path $env:QNX_HOST 'usr\bin\traceprinter.exe') -n -f (Join-Path $artifactDirectory 'diagnostic.kev') `
        -o (Join-Path $artifactDirectory 'diagnostic.txt') -p 'cycles:0x%016c CPU:%02C %-16Z:%-18z'
    if ($LASTEXITCODE -ne 0) { throw 'Diagnostic trace decoding failed; original evidence is retained.' }
    & $PythonPath (Join-Path $ProjectRoot 'host\trace_correlate.py') $artifactDirectory
    if ($LASTEXITCODE -ne 0) { $verdictCode = 2 }
}
Write-Host "Evidence and report: $artifactDirectory"
exit $verdictCode
