[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][ValidatePattern('^[A-Za-z0-9_-]{1,80}$')][string]$RunId,
    [Parameter(Mandatory=$true)][ValidateSet('rearm','abort')][string]$Action,
    [string]$TargetAddress,
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$TargetDirectory = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64'),
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath
)
. "$PSScriptRoot\common.ps1"
if (-not $TargetAddress) { Import-QnxEnvironment $SdpPath; $TargetAddress = Get-QnxAddress $TargetDirectory }
if (-not $KnownHostsPath) { $KnownHostsPath = Join-Path $TargetDirectory 'local\ssh-ident' }
$sshOptions = Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath
$ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
$remote = "/data/home/root/faultlab/runs/$RunId"
$executable = "/data/home/root/faultlab/deploy/$RunId/faultlab_runner"
$statusText = & $ssh @sshOptions "root@$TargetAddress" "cat $remote/status.json"
if ($LASTEXITCODE -ne 0) { throw 'Cannot read the selected run status' }
$status = ($statusText -join "`n") | ConvertFrom-Json
if ($status.state -ne 'RUNNING') { throw "Run is $($status.state); controls require a running experiment" }
& $ssh @sshOptions "root@$TargetAddress" "$executable $Action $remote"
if ($LASTEXITCODE -ne 0) { throw 'Control request was not accepted by the runner command' }
Write-Host "$Action requested for $RunId. The event report records whether the controller accepted it."
