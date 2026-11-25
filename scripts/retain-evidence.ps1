[CmdletBinding()]
param(
    [string]$TargetAddress = '',
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64\local\ssh-ident'),
    [string]$PythonPath = '',
    [string[]]$RunIds = @(),
    [switch]$Apply
)
. "$PSScriptRoot\common.ps1"
if (-not $TargetAddress) {
    Import-QnxEnvironment (Join-Path $env:USERPROFILE 'qnx800')
    $TargetAddress = Get-QnxAddress (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64')
}
$PythonPath = Resolve-FaultLabPython $PythonPath
$options = Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath
$ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
$scp = Join-Path $env:SystemRoot 'System32\OpenSSH\scp.exe'
$remote = '/data/home/root/faultlab/tools'
& $ssh @options "root@$TargetAddress" "umask 077; mkdir -p $remote"
if ($LASTEXITCODE -ne 0) { throw 'Storage helper directory failed' }
& $scp @options (Join-Path $ProjectRoot 'build\qnx-x86_64\faultlab_storage') "root@${TargetAddress}:$remote/"
if ($LASTEXITCODE -ne 0) { throw 'Storage helper deployment failed' }
& $ssh @options "root@$TargetAddress" "chmod 700 $remote/faultlab_storage"
if ($LASTEXITCODE -ne 0) { throw 'Storage helper permissions failed' }
$arguments = @('--target', $TargetAddress, '--key', $KeyPath, '--known-hosts', $KnownHostsPath)
if ($Apply) { $arguments += '--apply' }
& $PythonPath (Join-Path $ProjectRoot 'host\retain.py') @arguments @RunIds
if ($LASTEXITCODE -ne 0) { throw 'Evidence retention did not complete; review the saved receipts.' }
