[CmdletBinding()]
param(
    [ValidateRange(0,60)][double]$Minutes = 30,
    [ValidateRange(1,12)][int]$MinimumCycles = 3,
    [ValidateRange(1024,65535)][int]$Port = 8765,
    [string]$TargetAddress = '',
    [string]$PythonPath = '',
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64\local\ssh-ident')
)
. "$PSScriptRoot\common.ps1"
if (-not $TargetAddress) {
    Import-QnxEnvironment (Join-Path $env:USERPROFILE 'qnx800')
    $TargetAddress = Get-QnxAddress (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64')
}
Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath | Out-Null
$PythonPath = Resolve-FaultLabPython $PythonPath
Write-Host 'Leave the workbench running. This session owns sequential test requests; use the dashboard for viewing.'
Write-Host 'Each completed run is archived and hash-verified before duplicate guest logs are retired.'
& $PythonPath (Join-Path $ProjectRoot 'host\reliability.py') --port $Port --target $TargetAddress `
    --minutes $Minutes --min-cycles $MinimumCycles --key $KeyPath --known-hosts $KnownHostsPath
if ($LASTEXITCODE -ne 0) { throw 'Reliability acceptance failed or the session was interrupted; inspect its report.json.' }
