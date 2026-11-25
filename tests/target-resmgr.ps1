[CmdletBinding()]
param(
    [string]$TargetAddress = '192.168.209.128',
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64\local\ssh-ident'),
    [string]$CMakePath = (Join-Path $env:USERPROFILE 'QNXProjects\tools\cmake-4.4.5-windows-x86_64\bin\cmake.exe'),
    [switch]$NoBuild
)
. "$PSScriptRoot\..\scripts\common.ps1"
if (-not $NoBuild) { & "$ProjectRoot\scripts\build.ps1" -SdpPath $SdpPath -CMakePath $CMakePath }
Import-QnxEnvironment $SdpPath
& $CMakePath --build "$ProjectRoot\build\qnx-x86_64" --target faultlab_resmgr_check --parallel 2
if ($LASTEXITCODE -ne 0) { throw 'Resource-manager probe build failed' }
$sshOptions = Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath
$ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
$scp = Join-Path $env:SystemRoot 'System32\OpenSSH\scp.exe'
$destination = "root@$TargetAddress"
$id = 'resmgr-check-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ')
$directory = Join-Path $ProjectRoot "artifacts\$id"
$deployment = "/data/home/root/faultlab/deploy/$id"
$binary = Join-Path $ProjectRoot 'build\qnx-x86_64\faultlab_resmgr_check'
New-Item -ItemType Directory -Path $directory | Out-Null
& $ssh @sshOptions $destination "test ! -e /dev/faultlab/status && umask 077 && mkdir $deployment"
if ($LASTEXITCODE -ne 0) { throw 'Target unavailable or resource manager already active' }
& $scp @sshOptions $binary "${destination}:$deployment/"
if ($LASTEXITCODE -ne 0) { throw 'Resource-manager probe upload failed' }
$output = & $ssh @sshOptions $destination "chmod 700 $deployment/faultlab_resmgr_check && $deployment/faultlab_resmgr_check"
$code = $LASTEXITCODE
$output | Set-Content -LiteralPath (Join-Path $directory 'probe.log') -Encoding UTF8
& $ssh @sshOptions $destination 'test ! -e /dev/faultlab/status && test ! -e /dev/faultlab/control'
$cleaned = $LASTEXITCODE -eq 0
$passed = $code -eq 0 -and $cleaned -and ($output -join "`n").StartsWith('PASS:')
[ordered]@{
    schema_version = 1
    verdict = $(if ($passed) { 'PASS' } else { 'FAIL' })
    exit_code = $code
    device_paths_removed = $cleaned
    target = $TargetAddress
    binary_sha256 = (Get-FileHash -LiteralPath $binary).Hash.ToLowerInvariant()
    sources = @('src/runner_resmgr.c', 'tests/resmgr_check.c', 'tests/target-resmgr.ps1') | ForEach-Object {
        @{ file = $_; sha256 = (Get-FileHash -LiteralPath (Join-Path $ProjectRoot $_)).Hash.ToLowerInvariant() }
    }
    checks = @('immutable snapshot across byte reads', 'seek beyond EOF', 'rewind snapshot', 'reopen sees new status',
               'embedded NUL rejected', 'valid rearm', 'abort precedence', 'closed controls return EBUSY', 'device path cleanup')
} | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $directory 'report.json') -Encoding UTF8
Write-Output ($output -join "`n")
Write-Output "Resource-manager evidence: $directory"
if (-not $passed) { exit 1 }
