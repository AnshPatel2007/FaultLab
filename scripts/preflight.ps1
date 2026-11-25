[CmdletBinding()]
param(
    [ValidateRange(1,100)][int]$Iterations = 5,
    [string]$TargetAddress,
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$TargetDirectory = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64'),
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath,
    [switch]$NoBuild
)
. "$PSScriptRoot\common.ps1"
if (-not $NoBuild) { & "$PSScriptRoot\build.ps1" -SdpPath $SdpPath }
Import-QnxEnvironment $SdpPath
if (-not $TargetAddress) { $TargetAddress = Get-QnxAddress $TargetDirectory }
if (-not $KnownHostsPath) { $KnownHostsPath = Join-Path $TargetDirectory 'local\ssh-ident' }
$sshOptions = Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath
$ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
$scp = Join-Path $env:SystemRoot 'System32\OpenSSH\scp.exe'
$destination = "root@$TargetAddress"
$runId = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$remote = "/data/home/root/faultlab/preflight/$runId"
$artifactDirectory = Join-Path $ProjectRoot "artifacts\$runId"
New-Item -ItemType Directory -Path $artifactDirectory -Force | Out-Null

Assert-QnxDeploymentStorage $ssh $sshOptions $destination
$identity = & $ssh @sshOptions $destination 'uname -a; use -i /proc/boot/procnto-smp-instr; pidin info'
if ($LASTEXITCODE -ne 0) { throw 'SSH preflight failed' }
$identity | Set-Content -LiteralPath (Join-Path $artifactDirectory 'target.txt') -Encoding UTF8
& $ssh @sshOptions $destination "umask 077; mkdir -p $remote"
if ($LASTEXITCODE -ne 0) { throw 'Cannot create guest run directory' }

$buildDirectory = Join-Path $ProjectRoot 'build\qnx-x86_64'
$binaries = @((Join-Path $buildDirectory 'faultlab_ipc_check'), (Join-Path $buildDirectory 'faultlab_ipc_server'))
& $scp @sshOptions @binaries "${destination}:$remote/"
if ($LASTEXITCODE -ne 0) { throw 'SCP deployment failed' }

Write-Host "Running $($Iterations * 5) native IPC checks on $TargetAddress ..."
$output = & $ssh @sshOptions $destination "chmod 700 $remote/faultlab_ipc_check $remote/faultlab_ipc_server && $remote/faultlab_ipc_check $remote/faultlab_ipc_server $Iterations"
$guestExitCode = $LASTEXITCODE
$output | Set-Content -LiteralPath (Join-Path $artifactDirectory 'events.jsonl') -Encoding UTF8
$records = @($output | ForEach-Object { $_ | ConvertFrom-Json })
$cases = @($records | Where-Object { $_.type -eq 'case' })
$summary = @($records | Where-Object { $_.type -eq 'summary' })
$expectedCases = @('normal_reply','send_blocked_timeout','reply_blocked_timeout','server_crash','fresh_server_after_crash')
$valid = $guestExitCode -eq 0 -and $summary.Count -eq 1 -and $cases.Count -eq ($Iterations * 5)
if ($valid) {
    $valid = $summary[0].verdict -eq 'PASS' -and $summary[0].cases -eq $cases.Count -and $summary[0].failures -eq 0
    for ($iteration = 1; $iteration -le $Iterations; $iteration++) {
        foreach ($name in $expectedCases) {
            $matchesForCase = @($cases | Where-Object { $_.case -eq $name -and $_.iteration -eq $iteration })
            if ($matchesForCase.Count -ne 1 -or $matchesForCase[0].verdict -ne 'PASS') { $valid = $false }
        }
    }
}
$hashes = @($binaries | ForEach-Object { $hash = Get-FileHash -LiteralPath $_ -Algorithm SHA256; @{file=(Split-Path $_ -Leaf); sha256=$hash.Hash.ToLowerInvariant()} })
$sourceFiles = @('CMakeLists.txt','cmake/qnx-x86_64.cmake','src/ipc_protocol.h','src/ipc_server.c','src/ipc_check.c','src/service_adapter.h','src/service_vectors.h','examples/increment/service.c','scripts/common.ps1','scripts/build.ps1','scripts/preflight.ps1')
$sourceHashes = @($sourceFiles | ForEach-Object { $hash = Get-FileHash -LiteralPath (Join-Path $ProjectRoot $_) -Algorithm SHA256; @{file=$_; sha256=$hash.Hash.ToLowerInvariant()} })
$manifest = [ordered]@{
    schema_version=1; milestone='native-ipc-preflight'; run_id=$runId;
    created_utc=(Get-Date).ToUniversalTime().ToString('o'); target=$TargetAddress;
    guest_directory=$remote; iterations=$Iterations; guest_exit_code=$guestExitCode;
    verdict=$(if($valid){'PASS'}else{'FAIL'}); binaries=$hashes; sources=$sourceHashes
}
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $artifactDirectory 'manifest.json') -Encoding UTF8
$cases | Select-Object iteration,case,verdict,@{Name='elapsed_ms';Expression={[math]::Round([double]$_.elapsed_ns / 1000000,3)}} | Format-Table -AutoSize
Write-Host "Evidence saved to $artifactDirectory"
if (-not $valid) { throw "IPC preflight failed or evidence was incomplete (guest exit $guestExitCode)." }
Write-Host "PASS: $($cases.Count) checks, including both timeout states, server crash, and fresh-server recovery."
