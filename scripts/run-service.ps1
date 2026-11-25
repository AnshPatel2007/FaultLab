[CmdletBinding()]
param(
    [ValidateRange(1,100)][int]$Iterations = 5,
    # Any contracts/services/<name>-vN.json with examples/<name>/service.c; see host/service.py --list.
    [ValidatePattern('^[a-z][a-z0-9]*(-[a-z0-9]+)*-v[1-9][0-9]*$')][string]$Service = 'increment-v1',
    [string]$TargetAddress,
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$TargetDirectory = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64'),
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath,
    [string]$PythonPath = (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'),
    [string]$RunId,
    [string]$FetchRunId,
    [switch]$NoBuild,
    [switch]$WorkbenchOwned
)
. "$PSScriptRoot\common.ps1"
if (-not (Test-Path -LiteralPath $PythonPath)) { throw "Python executable missing: $PythonPath" }
$contractPath = Join-Path $ProjectRoot "contracts\services\$Service.json"
if (-not (Test-Path -LiteralPath $contractPath)) { throw "Unknown service contract: $Service" }
$serviceContract = Get-Content -LiteralPath $contractPath -Raw | ConvertFrom-Json
if (-not $FetchRunId) {
    if ($Iterations -lt $serviceContract.vectors.Count) {
        throw "$Service requires at least $($serviceContract.vectors.Count) iterations to cover every test input."
    }
    # The shared host registry validates the contract and names the adapter build output.
    $serviceDescription = & $PythonPath (Join-Path $ProjectRoot 'host\service.py') --describe $Service
    if ($LASTEXITCODE -ne 0) { throw "$Service cannot be launched; see the message above." }
    $serviceDescription = $serviceDescription | ConvertFrom-Json
}
if (-not $NoBuild -and -not $FetchRunId) { & "$PSScriptRoot\build.ps1" -SdpPath $SdpPath }
Import-QnxEnvironment $SdpPath
if (-not $TargetAddress) { $TargetAddress = Get-QnxAddress $TargetDirectory }
if (-not $KnownHostsPath) { $KnownHostsPath = Join-Path $TargetDirectory 'local\ssh-ident' }
$sshOptions = Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath
$ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
$scp = Join-Path $env:SystemRoot 'System32\OpenSSH\scp.exe'
$destination = "root@$TargetAddress"
if ($FetchRunId) { $RunId = $FetchRunId }
if (-not $RunId) {
    $RunId = 'service-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
}
if ($RunId -notmatch '^[A-Za-z0-9_-]{1,80}$') { throw 'Invalid run ID' }
$remote = "/data/home/root/faultlab/runs/$RunId"
$deployment = "/data/home/root/faultlab/deploy/$RunId"
$artifactDirectory = Join-Path $ProjectRoot "artifacts\$RunId"
if (-not $FetchRunId -and (Test-Path -LiteralPath $artifactDirectory)) {
    $existing = @(Get-ChildItem -LiteralPath $artifactDirectory -Force)
    if (-not $WorkbenchOwned -or -not (Test-Path -LiteralPath (Join-Path $artifactDirectory 'web-job.json')) -or
        @($existing | Where-Object {$_.Name -notin @('web-job.json','web-job.tmp','workbench.log')}).Count -gt 0) {
        throw 'Run already exists; use a new ID or fetch it.'
    }
}
New-Item -ItemType Directory -Path $artifactDirectory -Force | Out-Null
if (-not $FetchRunId) {
    Assert-QnxDeploymentStorage $ssh $sshOptions $destination
    $identity = & $ssh @sshOptions $destination 'uname -a; use -i /proc/boot/procnto-smp-instr; pidin info'
    if ($LASTEXITCODE -ne 0) { throw 'Target identity check failed' }
    $identity | Set-Content -LiteralPath (Join-Path $artifactDirectory 'target.txt') -Encoding UTF8
    & $ssh @sshOptions $destination "umask 077; mkdir -p /data/home/root/faultlab/runs /data/home/root/faultlab/deploy && mkdir $remote $deployment"
    if ($LASTEXITCODE -ne 0) { throw 'Guest run already exists or cannot be created' }
    $contract = Get-Content -LiteralPath (Join-Path $ProjectRoot 'contracts\ipc-service-v1.json') -Raw | ConvertFrom-Json
    [ordered]@{schema_version=1; fixture='ipc-service-v1'; run_id=$RunId; iterations=$Iterations; contract=$contract; service_contract=$serviceContract} |
        ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $artifactDirectory 'config.json') -Encoding UTF8
    $buildDirectory = Join-Path $ProjectRoot 'build\qnx-x86_64'
    $serverName = $serviceDescription.binary
    $generatedOracle = 'build/qnx-x86_64/generated/faultlab_service_contracts.h'
    foreach ($required in @((Join-Path $buildDirectory $serverName), (Join-Path $ProjectRoot $generatedOracle))) {
        if (-not (Test-Path -LiteralPath $required)) { throw "Build output missing: $required. Run scripts\build.ps1 (or omit -NoBuild)." }
    }
    # Keep stable deployed names for the ownership/retention helpers. Record the
    # original build filename as well as the exact deployed binary hash.
    $binaries = @(@{source=(Join-Path $buildDirectory 'faultlab_ipc_check'); file='faultlab_ipc_check'},
                  @{source=(Join-Path $buildDirectory $serverName); file='faultlab_ipc_server'})
    foreach ($binary in $binaries) {
        & $scp @sshOptions $binary.source "${destination}:$deployment/$($binary.file)"
        if ($LASTEXITCODE -ne 0) { throw 'Service binary deployment failed' }
    }
    & $scp @sshOptions (Join-Path $artifactDirectory 'config.json') "${destination}:$remote/config.json"
    if ($LASTEXITCODE -ne 0) { throw 'Contract deployment failed' }
    $binaryHashes = @($binaries | ForEach-Object {$hash=Get-FileHash -LiteralPath $_.source -Algorithm SHA256; @{file=$_.file; build_file=(Split-Path $_.source -Leaf); sha256=$hash.Hash.ToLowerInvariant()}})
    $sourceFiles = @('CMakeLists.txt','cmake/qnx-x86_64.cmake','cmake/faultlab_services.cmake','src/ipc_protocol.h',
                     'src/ipc_check.c','src/ipc_server.c','src/service_adapter.h','src/service_vectors.h',$generatedOracle) +
                   @($serviceDescription.sources) +
                   @($serviceDescription.contract,
                     'host/contracts.py','host/service.py','host/evaluate.py','host/reporting.py','host/report.py',
                     'contracts/ipc-service-v1.json','scripts/common.ps1','scripts/build.ps1','scripts/run-service.ps1')
    $sourceHashes = @($sourceFiles | ForEach-Object {$hash=Get-FileHash -LiteralPath (Join-Path $ProjectRoot $_) -Algorithm SHA256; @{file=$_; sha256=$hash.Hash.ToLowerInvariant()}})
    [ordered]@{schema_version=1; run_id=$RunId; milestone='reusable-service-contracts'; target=$TargetAddress;
        created_utc=(Get-Date).ToUniversalTime().ToString('o'); guest_directory=$remote; deployment_directory=$deployment;
        binaries=$binaryHashes; sources=$sourceHashes} | ConvertTo-Json -Depth 6 |
        Set-Content -LiteralPath (Join-Path $artifactDirectory 'manifest.json') -Encoding UTF8
    # The native parent holds the cross-fixture lock and supervises an owned process group.
    # Single-quoted PowerShell format text preserves the remote shell's dollar variables.
    $command = 'chmod 700 {0}/faultlab_ipc_check {0}/faultlab_ipc_server && {{ {0}/faultlab_ipc_check {0}/faultlab_ipc_server {1} {2} {4} > {3}/events.jsonl 2> {3}/runner.log; code=$?; state=ERROR; if [ "$code" -le 1 ]; then state=COMPLETE; fi; printf ''{{"schema_version":1,"state":"%s","exit_code":%s}}\n'' "$state" "$code" > {3}/status.tmp; mv {3}/status.tmp {3}/status.json; exit "$code"; }}' -f $deployment,$Iterations,$RunId,$remote,$Service
    # Transfer the literal script to avoid Windows PowerShell 5.1's native-argv
    # quote removal corrupting the guest JSON printf format.
    $launcher = Join-Path $artifactDirectory 'run.sh'
    [IO.File]::WriteAllText($launcher, $command + "`n", (New-Object System.Text.UTF8Encoding($false)))
    & $scp @sshOptions $launcher "${destination}:$remote/run.sh"
    if ($LASTEXITCODE -ne 0) { throw 'Service launcher deployment failed' }
    Write-Host "Running $($Iterations*5) measured $Service cases on $TargetAddress; run $RunId ..."
    & $ssh @sshOptions $destination "sh $remote/run.sh"
    $transportExit = $LASTEXITCODE
    [ordered]@{ssh_exit_code=$transportExit; completed_utc=(Get-Date).ToUniversalTime().ToString('o')} |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $artifactDirectory 'launch.json') -Encoding UTF8
}
$transferComplete = $true
foreach ($file in @('config.json','status.json','events.jsonl','runner.log')) {
    & $scp @sshOptions "${destination}:$remote/$file" (Join-Path $artifactDirectory $file)
    if ($LASTEXITCODE -ne 0) { $transferComplete = $false; Write-Warning "Could not fetch $file; evidence remains inconclusive." }
}
[ordered]@{complete=$transferComplete; fetched_utc=(Get-Date).ToUniversalTime().ToString('o')} |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $artifactDirectory 'transport.json') -Encoding UTF8
& $PythonPath (Join-Path $ProjectRoot 'host\evaluate.py') $artifactDirectory
$verdictCode = $LASTEXITCODE
& $PythonPath (Join-Path $ProjectRoot 'host\report.py') $artifactDirectory --format html
& $PythonPath (Join-Path $ProjectRoot 'host\report.py') $artifactDirectory --format junit
Write-Host "Evidence and HTML/JSON/JUnit reports: $artifactDirectory"
exit $verdictCode
