[CmdletBinding()]
param(
    [string]$TargetAddress,
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$TargetDirectory = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64'),
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath
)
. "$PSScriptRoot\common.ps1"
Import-QnxEnvironment $SdpPath
if (-not $TargetAddress) { $TargetAddress = Get-QnxAddress $TargetDirectory }
if (-not $KnownHostsPath) { $KnownHostsPath = Join-Path $TargetDirectory 'local\ssh-ident' }
$sshOptions = Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath
$ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
$scp = Join-Path $env:SystemRoot 'System32\OpenSSH\scp.exe'
$runId = 'trace-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ')
$remote = "/data/home/root/faultlab/$runId"
$artifactDirectory = Join-Path $ProjectRoot "artifacts\$runId"
New-Item -ItemType Directory -Path $artifactDirectory -Force | Out-Null
& $ssh @sshOptions "root@$TargetAddress" "umask 077; mkdir -p $remote && tracelogger -s 1 -S 2M -f $remote/smoke.kev"
if ($LASTEXITCODE -ne 0) { throw 'Bounded kernel trace capture failed' }
& $scp @sshOptions "root@${TargetAddress}:$remote/smoke.kev" (Join-Path $artifactDirectory 'smoke.kev')
if ($LASTEXITCODE -ne 0) { throw 'Trace download failed' }
$trace = Join-Path $artifactDirectory 'smoke.kev'
$decoded = Join-Path $artifactDirectory 'smoke.txt'
& (Join-Path $env:QNX_HOST 'usr\bin\traceprinter.exe') -f $trace -o $decoded
if ($LASTEXITCODE -ne 0 -or (Get-Item -LiteralPath $decoded).Length -eq 0) { throw 'Trace decoding failed' }
$eventLine = Select-String -LiteralPath $decoded -Pattern 'CPU:[0-9]+.*(KER_CALL|THREAD|PROCESS)' | Select-Object -First 1
if (-not $eventLine) { throw 'No decoded kernel/thread/process event found' }
[ordered]@{
    schema_version=1; purpose='kernel-trace-smoke'; verdict='PASS';
    capture_seconds_limit=1; capture_bytes_limit=2097152;
    trace_bytes=(Get-Item -LiteralPath $trace).Length;
    trace_sha256=(Get-FileHash -LiteralPath $trace -Algorithm SHA256).Hash.ToLowerInvariant();
    target=$TargetAddress; decoded_example=$eventLine.Line
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $artifactDirectory 'manifest.json') -Encoding UTF8
Write-Host "PASS: bounded trace captured and decoded in $artifactDirectory"
