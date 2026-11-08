[CmdletBinding()]
param(
    [string]$TargetAddress = '192.168.209.128',
    [ValidateRange(1024,65535)][int]$Port = 8765,
    [string]$PythonPath = (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'),
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64\local\ssh-ident'),
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$CMakePath = (Join-Path $env:USERPROFILE 'QNXProjects\tools\cmake-4.4.5-windows-x86_64\bin\cmake.exe'),
    [string]$NinjaPath = (Join-Path $env:USERPROFILE 'QNXProjects\tools\ninja-1.13.2\ninja.exe'),
    [switch]$NoBuild
)
. "$PSScriptRoot\common.ps1"
if (-not $NoBuild) { & "$PSScriptRoot\build.ps1" -SdpPath $SdpPath -CMakePath $CMakePath -NinjaPath $NinjaPath }
if (-not (Test-Path -LiteralPath $PythonPath)) { throw 'Python executable not found' }
Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath | Out-Null
Write-Host "Open http://127.0.0.1:$Port in your browser. Keep this window running; Ctrl+C stops the workbench."
& $PythonPath (Join-Path $ProjectRoot 'host\workbench.py') --port $Port --target $TargetAddress --key $KeyPath --known-hosts $KnownHostsPath --sdp $SdpPath
if ($LASTEXITCODE -ne 0) { throw 'Workbench exited with an error; see the console above.' }
